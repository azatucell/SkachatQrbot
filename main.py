"""SkachatQr: low-RAM Telegram media bot, using the official cloud Bot API."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import sys
import tempfile
import time
import traceback
import uuid
from urllib.parse import urlsplit
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Awaitable, Callable

import aiohttp
from dotenv import dotenv_values

from media import (
    AUDIO_EXT, DEFAULT_DOMAINS, MIB, MediaError, VIDEO_EXT, checked_file, convert_media,
    download_web, env_int, extract_url, parse_telegram, run_bounded, PROGRESS, report_progress,
    ensure_iphone_video, probe_media, duration_of, public_instagram_ref, normalize_platform_url,
)

from bot_extras import EXTRA, Progress, error_text, safe_traceback, progress_bar, format_job_error

ROOT = Path(__file__).resolve().parent
LOG = logging.getLogger("skachatqr")


def request_host(url: str) -> str:
    try:
        return (urlsplit(url).hostname or "")[:120]
    except ValueError:
        return "invalid_url"
ARCHIVE_REQUEST_ID = 73421
UI = {
    "kaa": {"archive":"📦 Arxiv kanalın tańlaw","status":"⚙️ Bot jaǵdayı","errors":"📋 Qátelikler","help":"ℹ️ Járdem","actions":"🎛 Media xızmetleri","pick_ok":"✅ Arxiv kanalı ulandı. Fayllar Telegramda saqlanadı.","pick_bad":"⚠️ Jeke kanal tańlań. Bot hám siz kanal admini bolıwıńız kerek; bot jazba jiberiwge ruqsatlı bolıwı kerek. Kanaldı kóshiriwden qorǵaw óshirilgen bolıwı kerek.","env_fixed":"Arxiv server sazlamasına baylanısqan.","archive_missing":"ℹ️ Arxiv kanalı ele ulanbaǵan. Fayl Telegramda qaladı.","help_text":"Silteme yamasa fayl jiberiń. Video/audio tayar bolǵanda qosımsha xızmetler ashıladı. Jeke kanalda siz hám botqa ruqsat kerek."},
    "uz": {"archive":"📦 Arxiv kanalini tanlash","status":"⚙️ Bot holati","errors":"📋 Xatoliklar","help":"ℹ️ Yordam","actions":"🎛 Media xizmatlari","pick_ok":"✅ Arxiv kanali ulandi. Fayllar Telegramda saqlanadi.","pick_bad":"⚠️ Yopiq kanalni tanlang. Siz va bot kanal administratori bo‘lishingiz, bot post yubora olishi kerak. Kanalda nusxalash himoyasi o‘chiq bo‘lsin.","env_fixed":"Arxiv server sozlamasida belgilangan.","archive_missing":"ℹ️ Arxiv kanali hali ulanmagan. Fayl Telegramda qoladi.","help_text":"Havola yoki fayl yuboring. Video/audio tayyor bo‘lgach qo‘shimcha xizmatlar ochiladi. Yopiq kanal uchun sizga va botga kirish ruxsati kerak."},
    "ru": {"archive":"📦 Выбрать канал архива","status":"⚙️ Статус бота","errors":"📋 Ошибки","help":"ℹ️ Помощь","actions":"🎛 Медиафункции","pick_ok":"✅ Канал архива подключён. Файлы хранятся в Telegram.","pick_bad":"⚠️ Выберите закрытый канал. Вы и бот должны быть администраторами; боту нужно право публикации. Защита от пересылки в архиве должна быть выключена.","env_fixed":"Архив задан в настройках сервера.","archive_missing":"ℹ️ Канал архива ещё не подключён. Файл остаётся в Telegram.","help_text":"Отправьте ссылку или файл. Дополнительные функции появятся после получения видео/аудио. Для закрытого канала нужен доступ у вас и бота."},
}
BUTTONS = {
    "kaa": ("🎧 Audio alıw", "🎥 Video xabar", "🎵 Qosıqtı tanıw", "🌐 Til", "❌ Biykar etiw"),
    "uz": ("🎧 Audio olish", "🎥 Video xabar", "🎵 Qo‘shiqni tanish", "🌐 Til", "❌ Bekor qilish"),
    "ru": ("🎧 Извлечь аудио", "🎥 Видеосообщение", "🎵 Найти песню", "🌐 Язык", "❌ Отмена"),
}
LANG = {
    "kaa": {
        "welcome": "SkachatQr\n\nVideo yamasa audio siltemesin jiberiń.\nInstagram · TikTok · YouTube · Telegram",
        "busy": "⏳ Bot házir bir media menen isleydi. Birazdan qayta urınıń.",
        "working": "⏳ Media tayarlanıp atır...",
        "done": "✅ Tayar!",
        "received": "✅ Fayl qabıl etildi. Tómendegi audio, video xabar yamasa qosıqtı tanıw túymesin basıń.",
        "last": "Aldın video yamasa audio jiberiń, yamasa siltemeden media júkleń.",
        "cancel": "❌ Biykar etildi.",
        "none": "Házir aktiv júklew joq.",
        "language": "Til tańlań: /kaa /uz /ru",
        "error": "Media tayarlanbadı. Silteme yamasa fayldı tekseriń.",
        "recognized": "🎵 Qosıq: {title}\n🎙 {artist}",
        "notfound": "Qosıqtı anıqlap bolmadı.",
    },
    "uz": {
        "welcome": "SkachatQr\n\nVideo yoki audio havolasini yuboring.\nInstagram · TikTok · YouTube · Telegram",
        "busy": "⏳ Bot hozir bitta media bilan ishlayapti. Birozdan keyin qayta urinib ko‘ring.",
        "working": "⏳ Media tayyorlanmoqda...",
        "done": "✅ Tayyor!",
        "received": "✅ Fayl qabul qilindi. Quyidan audio olish, video xabar yoki qo‘shiqni tanish tugmasini bosing.",
        "last": "Avval video yoki audio yuboring yoki havoladan media yuklang.",
        "cancel": "❌ Bekor qilindi.",
        "none": "Faol yuklash yo‘q.",
        "language": "Tilni tanlang: /kaa /uz /ru",
        "error": "Media tayyorlanmadi. Havola yoki faylni tekshiring.",
        "recognized": "🎵 Qo‘shiq: {title}\n🎙 {artist}",
        "notfound": "Qo‘shiq aniqlanmadi.",
    },
    "ru": {
        "welcome": "SkachatQr\n\nОтправьте ссылку на видео или аудио.\nInstagram · TikTok · YouTube · Telegram",
        "busy": "⏳ Бот обрабатывает один файл. Попробуйте немного позже.",
        "working": "⏳ Обрабатываю медиа...",
        "done": "✅ Готово!",
        "received": "✅ Файл принят. Выберите аудио, видеосообщение или распознавание песни.",
        "last": "Сначала отправьте видео/аудио или загрузите медиа по ссылке.",
        "cancel": "❌ Отменено.",
        "none": "Нет активных загрузок.",
        "language": "Выберите язык: /kaa /uz /ru",
        "error": "Не удалось обработать медиа. Проверьте ссылку или файл.",
        "recognized": "🎵 Песня: {title}\n🎙 {artist}",
        "notfound": "Песня не найдена.",
    },
}


class ConfigurationError(Exception):
    """Static, safe-to-log startup configuration errors (never include values)."""


class TelegramError(Exception):
    def __init__(self, code: int, detail: str):
        self.code = code
        self.detail = detail
        super().__init__(f"Telegram API: {code}")


def choose_data_dir() -> Path:
    env = os.getenv("SKACHATQR_DATA_DIR", "").strip()
    candidates = [Path(env)] if env else [Path("/data"), ROOT / "data"]
    for candidate in candidates:
        try:
            if not env and candidate == Path("/data") and not candidate.is_dir():
                continue
            candidate.mkdir(parents=True, exist_ok=True)
            if os.access(candidate, os.W_OK):
                return candidate.resolve()
        except OSError:
            if env:
                break
    raise ConfigurationError("DATA_DIR_NOT_WRITABLE: Set SKACHATQR_DATA_DIR to a writable folder, or leave it blank.")


def read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def atomic_json(path: Path, data: dict) -> None:
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    temporary.chmod(0o600)
    temporary.replace(path)


@dataclass
class Source:
    stamp: float
    path: Path | None = None
    file_id: str | None = None
    file_size: int = 0
    filename: str = "source.bin"
    peer: str | int | None = None
    message_id: int = 0
    archive_message: int = 0
    kind: str = "video"
    file_type: str = ""


class Bot:
    def __init__(self, session: aiohttp.ClientSession):
        self.session = session
        self.token = next((os.getenv(key, "").strip()
                           for key in ("BOT_TOKEN", "TELEGRAM_BOT_TOKEN", "TOKEN")
                           if os.getenv(key, "").strip()), "")
        if not self.token:
            raise ConfigurationError("BOT_TOKEN_MISSING: Create /home/container/.env with BOT_TOKEN=<BotFather token>, or set the BOT_TOKEN environment variable.")
        bot_id, sep, secret = self.token.partition(":")
        if not sep or not bot_id.isdigit() or not secret or any(c.isspace() for c in self.token):
            raise ConfigurationError("BOT_TOKEN_INVALID: Use the full BotFather token (number:secret). Never print or share the token.")
        try:
            self.admin = int(os.getenv("ADMIN_ID", "") or "0")
        except ValueError:
            raise ConfigurationError("ADMIN_ID_INVALID: Use a numeric Telegram user ID or leave ADMIN_ID blank.") from None
        try:
            self.api_id = int(os.getenv("API_ID", "") or "0")
        except ValueError:
            raise ConfigurationError("API_ID_INVALID: Use a numeric Telegram API ID or leave API_ID blank.") from None
        self.api_hash = os.getenv("API_HASH", "").strip()
        self.session_string = os.getenv("SESSION_STRING", "").strip()
        self.archive = os.getenv("ARCHIVE_CHANNEL_ID", "").strip()
        try:
            self.private_users = {int(x.strip()) for x in os.getenv("ALLOWED_TELEGRAM_USERS", "").split(",") if x.strip()}
        except ValueError:
            raise ConfigurationError("ALLOWED_TELEGRAM_USERS_INVALID: Use comma-separated numeric IDs or leave it blank.") from None
        if self.admin:
            self.private_users.add(self.admin)
        self.max_bytes = env_int("MAX_MEDIA_MB", 45, 1, 48) * MIB
        self.height = env_int("MAX_VIDEO_HEIGHT", 1080, 144, 1080)
        self.duration = env_int("MAX_DURATION_SECONDS", 900, 30, 3600)
        self.timeout = env_int("JOB_TIMEOUT_SECONDS", 420, 30, 1800)
        extra = tuple(x.strip().lower().rstrip(".") for x in os.getenv("EXTRA_ALLOWED_DOMAINS", "").split(",") if x.strip())
        self.allowed_domains = DEFAULT_DOMAINS + extra
        self.data = choose_data_dir()
        self.archive_env = self.archive
        self.archive_path = self.data / "archive_config.json"
        saved_archive = str(read_json(self.archive_path).get("channel_id", ""))
        if not self.archive and saved_archive.startswith("-100") and saved_archive[1:].isdigit():
            self.archive = saved_archive
        self.work = self.data / "lite_work"
        self.cache = self.data / "lite_cache"
        for folder in (self.work, self.cache):
            folder.mkdir(exist_ok=True)
            # Only this application's temporary media directories are cleared at startup.
            for child in folder.iterdir():
                if child.is_dir() and not child.is_symlink() and child.name.startswith("job-"):
                    shutil.rmtree(child, ignore_errors=True)
                # Remove obsolete application-owned cache after migrating metadata.
        self.languages_path = self.data / "languages.json"
        self.languages = read_json(self.languages_path)
        self.sources_path = self.data / "sources.json"
        self.errors_path = self.data / "diagnostics.json"
        self.errors = read_json(self.errors_path)
        self.history_path = self.data / "instagram_deliveries.json"
        self.history = read_json(self.history_path)
        self.last: dict[int, Source] = {}
        self.active_downloads: dict[int, asyncio.Task] = {}
        self.slot = asyncio.Semaphore(1)
        self.archive_ready = False
        self.bot_id = 0
        for uid, item in read_json(self.sources_path).items():
            try:
                data = dict(item)
                name = data.pop("path", None)
                if name and Path(name).name == name and name.startswith("cached-"):
                    data["path"] = self.cache / name
                source = Source(**data)
                if source.path and not source.path.is_file():
                    source.path = None
                if source.path or source.file_id or source.peer is not None:
                    self.last[int(uid)] = source
            except (TypeError, ValueError, OSError):
                continue
        self.purge_cache()
        for child in self.cache.glob("cached-*"):
            if child.is_file() and not child.is_symlink():
                child.unlink(missing_ok=True)

    async def api(self, method: str, payload: dict | aiohttp.FormData | None = None,
                  *, timeout: int = 45) -> Any:
        params = {"data": payload} if isinstance(payload, aiohttp.FormData) else {"json": payload or {}}
        async with self.session.post(f"https://api.telegram.org/bot{self.token}/{method}",
                                     timeout=aiohttp.ClientTimeout(total=timeout), **params) as response:
            data = await response.json(content_type=None)
            if not data.get("ok"):
                raise TelegramError(int(data.get("error_code", response.status)), str(data.get("description", "")))
            return data.get("result")

    def language(self, user: int) -> str:
        lang = self.languages.get(str(user), "kaa")
        return lang if isinstance(lang, str) and lang in LANG else "kaa"

    def t(self, user: int, key: str) -> str:
        return LANG[self.language(user)].get(key) or EXTRA[self.language(user)].get(key, key)

    def keyboard(self, user: int, *, post: bool = False, admin_menu: bool = False) -> dict:
        a, b, c, d, _ = BUTTONS[self.language(user)]
        ui = UI[self.language(user)]
        source = self.last.get(user)
        if admin_menu and self.admin and user == self.admin:
            keyboard = [[{"text": ui["archive"], "request_chat": {
                "request_id": ARCHIVE_REQUEST_ID, "chat_is_channel": True,
                "chat_has_username": False, "bot_is_member": True,
            }}], [{"text": self.t(user, "menu")}]]
        else:
            if post and source and source.kind in {"video", "audio"}:
                rows = [[c], [b, a], [self.t(user, "menu")]] if source.kind == "video" else [[c], [self.t(user, "menu")]]
            else:
                rows = [[d]]
            keyboard = [[{"text": label} for label in row] for row in rows]
        return {"keyboard": keyboard, "resize_keyboard": True, "is_persistent": True}

    async def tell(self, user: int, text: str, *, keyboard: bool = False, post: bool = False,
                   markup: dict | None = None, admin_menu: bool = False) -> dict | None:
        payload = {"chat_id": user, "text": text[:4000], "link_preview_options": {"is_disabled": True}}
        if markup:
            payload["reply_markup"] = markup
        elif keyboard:
            payload["reply_markup"] = self.keyboard(user, post=post, admin_menu=admin_menu)
        try:
            return await self.api("sendMessage", payload)
        except Exception as exc:
            LOG.warning("Could not deliver message: %s", type(exc).__name__)
            return None

    async def choose_language(self, user: int) -> None:
        await self.tell(user, "Til / Til tańlań / Язык", markup={"inline_keyboard": [[
            {"text": "🇺🇿 O‘zbekcha", "callback_data": "lang:uz"},
            {"text": "Qaraqalpaqsha", "callback_data": "lang:kaa"},
            {"text": "Русский", "callback_data": "lang:ru"}]]})

    async def welcome(self, user: int, name: str = "") -> None:
        label = (name or "").strip()[:64]
        text = self.t(user, "welcome")
        if label:
            text = self.t(user, "hello").format(name=label) + "\n\n" + text
        await self.tell(user, text, keyboard=True)

    def save_sources(self) -> None:
        data = {}
        for uid, source in self.last.items():
            item = vars(source).copy()
            item["path"] = None
            data[str(uid)] = item
        atomic_json(self.sources_path, data)

    def remove_source(self, user: int) -> None:
        source = self.last.pop(user, None)
        if source and source.path and source.path.parent == self.cache:
            source.path.unlink(missing_ok=True)

    def purge_cache(self) -> None:
        changed = False
        for user, source in list(self.last.items()):
            if source.path:
                if source.path.parent == self.cache and source.path.name.startswith("cached-"):
                    source.path.unlink(missing_ok=True)
                source.path = None
                changed = True
            if not source.file_id and not (source.peer is not None and source.message_id):
                self.last.pop(user, None)
                changed = True
        if changed:
            self.save_sources()

    def remember(self, user: int, source: Source) -> None:
        self.remove_source(user)
        self.last[user] = source
        self.save_sources()
        self.purge_cache()

    def remember_path(self, user: int, path: Path, source: Source | None = None) -> None:
        # Work files are scoped to TemporaryDirectory and never retained.
        if source and (source.file_id or (source.peer is not None and source.message_id)):
            source.path = None
            self.remember(user, source)

    @staticmethod
    def source_from_message(message: dict, *, kind: str = "video", peer=None, archive_message=0) -> Source:
        for field in ("video", "audio", "document", "animation", "voice", "video_note", "photo", "sticker"):
            item = message.get(field) or {}
            if field == "photo":
                item = item[-1] if isinstance(item, list) and item else {}
            if item.get("file_id"):
                mime = str(item.get("mime_type", ""))
                suffix = Path(item.get("file_name") or "").suffix.lower()
                if field in {"audio", "voice"} or mime.startswith("audio/") or suffix in AUDIO_EXT:
                    actual_kind = "audio"
                elif field in {"video", "animation", "video_note"} or mime.startswith("video/") or suffix in VIDEO_EXT:
                    actual_kind = "video"
                else:
                    actual_kind = field
                return Source(time.time(), file_id=item["file_id"], file_size=int(item.get("file_size") or 0),
                              filename=item.get("file_name") or ("input.mp4" if actual_kind == "video" else "input.bin"),
                              peer=peer, message_id=int(message.get("message_id") or 0),
                              archive_message=archive_message, kind=actual_kind, file_type=field)
        return Source(time.time(), peer=peer, message_id=int(message.get("message_id") or 0), archive_message=archive_message, kind=kind)

    async def check_archive(self, bot_id: int, candidate=None, *, verify_admin=False) -> bool:
        channel = candidate if candidate is not None else self.archive
        if not channel:
            return False
        try:
            chat = await self.api("getChat", {"chat_id": channel})
            if (chat.get("type") != "channel" or chat.get("username") or chat.get("active_usernames")
                    or chat.get("has_protected_content")):
                LOG.warning("Archive needs a private channel with forwarding enabled.")
                return False
            membership = await self.api("getChatMember", {"chat_id": channel, "user_id": bot_id})
            if not (membership.get("status") == "creator" or
                    membership.get("status") == "administrator" and membership.get("can_post_messages", False)):
                return False
            if verify_admin:
                owner = await self.api("getChatMember", {"chat_id": channel, "user_id": self.admin})
                if owner.get("status") not in {"administrator", "creator"}:
                    return False
            return True
        except Exception as exc:
            LOG.warning("Archive unavailable: %s", type(exc).__name__)
            return False

    async def select_archive(self, user: int, shared: dict) -> None:
        if not self.admin or user != self.admin or shared.get("request_id") != ARCHIVE_REQUEST_ID:
            return
        ui = UI[self.language(user)]
        candidate = str(shared.get("chat_id", ""))
        if self.archive_env and self.archive_env != candidate:
            await self.tell(user, ui["env_fixed"], keyboard=True, admin_menu=True)
            return
        if not candidate.startswith("-100") or not candidate[1:].isdigit():
            await self.tell(user, ui["pick_bad"], keyboard=True, admin_menu=True)
            return
        identity = await self.api("getMe")
        if not await self.check_archive(int(identity["id"]), candidate, verify_admin=True):
            await self.tell(user, ui["pick_bad"], keyboard=True, admin_menu=True)
            return
        atomic_json(self.archive_path, {"channel_id": candidate})
        self.archive = candidate
        self.archive_ready = True
        await self.tell(user, ui["pick_ok"], keyboard=True)

    async def publish_media(self, user: int, path: Path, work: Path) -> None:
        await report_progress("inspect", None)
        info = await probe_media(path)
        kind = "video" if any(s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic") for s in info["streams"]) else "audio"
        if kind == "video":
            path = await ensure_iphone_video(path, work, self.max_bytes, self.timeout)
        await report_progress("upload", None)
        source = None
        if self.archive_ready:
            archive = self.archive
            try:
                archived = await self.send_file(archive, path)
                archive_id = int(archived["message_id"])
                await self.api("copyMessage", {"chat_id": user, "from_chat_id": archive, "message_id": archive_id})
                source = self.source_from_message(archived, kind=kind, peer=archive, archive_message=archive_id)
            except Exception as exc:
                LOG.warning("Archive delivery fallback: %s", type(exc).__name__)
                await self.record_error(user, "archive", exc)
        if source is None:
            delivered = await self.send_file(user, path)
            source = self.source_from_message(delivered, kind=kind)
        source.kind = kind
        self.remember_path(user, path, source)

    async def send_file(self, user: int, path: Path, kind: str = "") -> dict:
        checked_file(path, self.max_bytes)
        suffix = path.suffix.lower()
        method, field = ("sendVideoNote", "video_note") if kind == "note" else (
            ("sendVideo", "video") if suffix == ".mp4" else
            ("sendAudio", "audio") if suffix in {".mp3", ".m4a"} else ("sendDocument", "document")
        )

        async def upload(m: str, f: str) -> dict:
            with path.open("rb") as stream:
                form = aiohttp.FormData()
                form.add_field("chat_id", str(user))
                form.add_field(f, stream, filename=path.name)
                if m == "sendVideo":
                    form.add_field("supports_streaming", "true")
                if m == "sendVideoNote":
                    form.add_field("length", "480")
                return await self.api(m, form, timeout=self.timeout)

        try:
            return await upload(method, field)
        except TelegramError as exc:
            if method in {"sendVideo", "sendAudio"} and exc.code == 400:
                return await upload("sendDocument", "document")
            raise

    async def get_bot_file(self, source: Source, work: Path) -> Path:
        await report_progress("telegram_fetch", None)
        # Official cloud Bot API downloads up to 20 MB. Do not read the whole stream into RAM.
        limit = min(self.max_bytes, 20 * MIB)
        if source.file_size > limit:
            raise MediaError("Telegram bul fayldı ózgertiw ushın júdá úlken.", "size")
        info = await self.api("getFile", {"file_id": source.file_id})
        remote = str(info.get("file_path", ""))
        if not remote or int(info.get("file_size") or 0) > limit:
            raise MediaError("Telegram faylı 20 MB sheginnen úlken.", "size")
        suffix = Path(source.filename).suffix.lower() or Path(remote).suffix.lower() or ".bin"
        if len(suffix) > 10 or not suffix[1:].isalnum():
            suffix = ".bin"
        target = work / ("input" + suffix)
        async with self.session.get(f"https://api.telegram.org/file/bot{self.token}/{remote}",
                                    timeout=aiohttp.ClientTimeout(total=self.timeout)) as response:
            response.raise_for_status()
            total = 0
            with target.open("wb") as out:
                async for chunk in response.content.iter_chunked(64 * 1024):
                    total += len(chunk)
                    if total > limit:
                        raise MediaError("Telegram faylı 20 MB sheginnen úlken.", "size")
                    out.write(chunk)
                    if source.file_size:
                        await report_progress("download", min(99, int(total/source.file_size*100)))
        expected = int(info.get("file_size") or source.file_size or 0)
        if expected and total != expected:
            raise MediaError("Telegram fayli to‘liq olinmadi.", "invalid_media")
        return checked_file(target, limit)

    def user_client(self):
        if not (self.api_id and self.api_hash and self.session_string):
            raise MediaError("Bot bu Telegram kanalidagi postga kira olmadi. Ruxsatli postni botga forward qiling yoki faylni yuboring.", "telegram_access")
        from pyrogram import Client
        return Client("skachatqr_lite", api_id=self.api_id, api_hash=self.api_hash,
                      session_string=self.session_string, in_memory=True, no_updates=True,
                      sleep_threshold=5, max_concurrent_transmissions=1)

    @staticmethod
    def tg_attachment(message: Any) -> Any:
        for name in ("video", "audio", "document", "animation", "voice", "video_note", "photo", "sticker"):
            media = getattr(message, name, None)
            if media:
                return media
        return None

    async def read_tg(self, user: int, peer: str | int, msg_id: int, work: Path,
                      *, copy_only: bool = False) -> Path | None:
        archive_owned = bool(self.last.get(user) and self.last[user].archive_message == msg_id and str(peer) == str(self.last[user].peer))
        if isinstance(peer, int) and user not in self.private_users and not archive_owned:
            raise MediaError("Jeke Telegram kanal siltemesi tek ruxsatlı paydalanıwshılar ushın.", "telegram_access")
        async with self.user_client() as client:
            target_peer = int(peer) if isinstance(peer, str) and peer.lstrip("-").isdigit() else peer
            message = await client.get_messages(target_peer, msg_id)
            if not message or getattr(message, "empty", False):
                raise MediaError("Telegram jazbası tabılmadı.")
            if (getattr(message, "has_protected_content", False) or getattr(message.chat, "has_protected_content", False)
                    or getattr(message, "ttl_seconds", None) or getattr(message, "paid_media", None)):
                raise MediaError("Bul jazba saqlawdan qorǵalǵan. Kóshiriwge ruqsat joq.", "protected")
            attachment = self.tg_attachment(message)
            if not attachment:
                raise MediaError("Jazbada media joq.")
            if copy_only and self.archive_ready:
                archive_id = int(self.archive) if self.archive.lstrip("-").isdigit() else self.archive
                # Native server-side copy avoids downloading the media to the host.
                archived = await client.copy_message(archive_id, peer, msg_id)
                await self.api("copyMessage", {"chat_id": user, "from_chat_id": archive_id,
                                               "message_id": archived.id})
                return None
            size = int(getattr(attachment, "file_size", 0) or 0)
            if size > self.max_bytes:
                raise MediaError("Media host cheklovidan katta. Arxiv kanali orqali nusxalashni sozlang.")
            async def progress(current, total):
                if current > self.max_bytes or total > self.max_bytes:
                    client.stop_transmission()
                if total:
                    await report_progress("download", min(99, int(current / total * 100)))
            downloaded = await client.download_media(message, file_name=str(work) + os.sep, progress=progress)
            if not downloaded:
                raise MediaError("Telegram media yuklanmadi.")
            result = checked_file(Path(downloaded), self.max_bytes)
            if size and result.stat().st_size != size:
                raise MediaError("Telegram fayli to‘liq olinmadi.", "invalid_media")
            return result

    async def telegram_link(self, user: int, peer: str | int, msg_id: int, work: Path) -> None:
        # Telegram itself enforces message protection. Never fall back to a
        # different transport to work around a failed forward.
        await report_progress("telegram_fetch", None)
        if str(peer) == str(self.archive) and user != self.admin:
            raise MediaError("Private archive access denied.", "telegram_access")
        try:
            chat = await self.api("getChat", {"chat_id": peer})
        except TelegramError:
            if isinstance(peer, int):
                raise MediaError("Private channel access unavailable.", "telegram_access", reason="CHANNEL_ACCESS_REQUIRED") from None
            chat = {}
        if chat.get("has_protected_content"):
            raise MediaError("Protected post.", "protected", reason="FORWARD_RESTRICTED")
        # Private channel/group: verify the requesting user's actual membership.
        if isinstance(peer, int) or chat and not (chat.get("username") or chat.get("active_usernames")):
            try:
                member = await self.api("getChatMember", {"chat_id": peer, "user_id": user})
                if member.get("status") not in {"member", "administrator", "creator"} and not (member.get("status") == "restricted" and member.get("is_member")):
                    raise MediaError("Private channel membership required.", "telegram_access", reason="CHANNEL_ACCESS_REQUIRED")
            except TelegramError:
                raise MediaError("Private channel membership could not be verified.", "telegram_access", reason="CHANNEL_ACCESS_REQUIRED") from None
        archive = self.archive if self.archive_ready else None
        target = archive or user
        try:
            forwarded = await self.api("forwardMessage", {"chat_id": target, "from_chat_id": peer, "message_id": msg_id})
        except TelegramError as exc:
            detail = exc.detail.lower()
            if "forwards restricted" in detail or "protected" in detail or "can't be forwarded" in detail:
                raise MediaError("Protected post.", "protected", reason="FORWARD_RESTRICTED") from None
            if exc.code in {400, 403}:
                raise MediaError("Telegram post inaccessible.", "telegram_access", reason="CHANNEL_ACCESS_REQUIRED") from None
            raise
        source = self.source_from_message(forwarded, peer=peer)
        mid = int(forwarded.get("message_id") or 0)
        if not source.file_id or forwarded.get("has_protected_content") or forwarded.get("paid_media"):
            if mid:
                try:
                    await self.api("deleteMessage", {"chat_id": target, "message_id": mid})
                except Exception:
                    pass
            raise MediaError("No transferable media.", "protected" if forwarded.get("has_protected_content") or forwarded.get("paid_media") else "invalid_media")
        source.message_id = msg_id
        if archive:
            source.archive_message = mid
            source.peer = archive
            source.message_id = mid
            await report_progress("upload", None)
            await self.api("copyMessage", {"chat_id": user, "from_chat_id": archive, "message_id": mid})
        if not archive and user == self.admin:
            await self.tell(user, UI[self.language(user)]["archive_missing"])
        # No getFile or FFmpeg: native Telegram forwarding keeps the original,
        # including very large documents, without a host upload/download.
        self.remember(user, source)

    async def resolve_source(self, user: int, work: Path) -> Path:
        self.purge_cache()
        source = self.last.get(user)
        if not source or source.kind not in {"video", "audio"}:
            raise MediaError(self.t(user, "last"), "no_source")
        if source.file_id and source.file_size <= min(self.max_bytes, 20 * MIB):
            try:
                return await self.get_bot_file(source, work)
            except MediaError as exc:
                if exc.code != "size":
                    raise
        if source.peer is not None and source.file_size <= self.max_bytes and self.api_id and self.api_hash and self.session_string:
            path = await self.read_tg(user, source.peer, source.message_id, work)
            if path:
                return path
        if source.file_size > 20 * MIB or source.file_id:
            raise MediaError("Telegram cloud processing limit.", "size", reason="TELEGRAM_PROCESS_LIMIT")
        raise MediaError(self.t(user, "last"), "no_source")

    def instagram_delivery_key(self, user: int, url: str, audio: bool) -> str:
        try:
            parts = urlsplit(url)
            if parts.scheme not in {"http", "https"} or parts.username or parts.password or parts.port not in (None,80,443):
                return ""
        except ValueError:
            return ""
        ref = public_instagram_ref(normalize_platform_url(url))
        return f"{user}:{ref}:{'audio' if audio else 'video'}" if ref else ""

    def remember_instagram_delivery(self, key: str, source: Source) -> None:
        if not key or not source.file_id or source.file_type not in {"video", "audio", "document"}:
            return
        now = time.time()
        # Store only Telegram message/file references, never media or raw URLs.
        # Each entry belongs to the original requesting user; no shared cache.
        self.history = {k:v for k,v in self.history.items() if isinstance(v,dict)
                        and isinstance(v.get("saved"),(int,float)) and now-v["saved"] <= 86400}
        self.history[key] = {"saved":now, "source":{**vars(source),"path":None}}
        if len(self.history) > 500:
            self.history = dict(sorted(self.history.items(),key=lambda item:item[1]["saved"],reverse=True)[:500])
        try:
            atomic_json(self.history_path, self.history)
        except OSError:
            LOG.warning("Could not save delivered Instagram references.")

    async def replay_instagram_delivery(self, user: int, key: str) -> bool:
        if not key or not key.startswith(f"{user}:"):
            return False
        item = self.history.get(key)
        if not isinstance(item,dict) or not isinstance(item.get("saved"),(int,float)) or time.time()-item["saved"] > 86400:
            return False
        try:
            source = Source(**item["source"])
        except (KeyError, TypeError, ValueError):
            return False
        methods = {"video":"sendVideo", "audio":"sendAudio", "document":"sendDocument"}
        if not source.file_id or source.file_type not in methods:
            return False
        await report_progress("upload", None)
        archive = self.archive if self.archive_ready else None
        if archive and str(source.peer) == str(archive) and source.archive_message:
            # Reuse an already delivered original from the current private archive.
            try:
                await self.api("copyMessage",{"chat_id":user,"from_chat_id":archive,"message_id":source.archive_message})
                self.remember(user,replace(source,stamp=time.time(),path=None))
                return True
            except TelegramError as exc:
                if exc.code not in {400,403}:
                    raise
        target = archive or user
        try:
            sent = await self.api(methods[source.file_type],{"chat_id":target,source.file_type:source.file_id})
        except TelegramError as exc:
            if exc.code not in {400,403}:
                raise
            # Missing/revoked Telegram reference: only then fetch the original URL again.
            return False
        if archive:
            mid = int(sent["message_id"])
            await self.api("copyMessage",{"chat_id":user,"from_chat_id":archive,"message_id":mid})
            current = self.source_from_message(sent,peer=archive,archive_message=mid)
        else:
            current = self.source_from_message(sent)
        current.kind = source.kind
        self.remember(user,current)
        return True

    async def handle_link(self, user: int, url: str, work: Path, audio: bool = False) -> None:
        tg = parse_telegram(url)
        if tg:
            await self.telegram_link(user, *tg, work)
            if audio:
                await self.transform(user, work, "audio")
            return
        key = self.instagram_delivery_key(user, url, audio)
        if await self.replay_instagram_delivery(user, key):
            return
        path = await download_web(url, work, max_bytes=self.max_bytes, height=self.height,
                                  seconds=self.duration, timeout=self.timeout,
                                  allowed=self.allowed_domains, audio=audio)
        if audio:
            converted = await convert_media(path, work, "audio", self.max_bytes, self.timeout)
            await self.publish_media(user, converted, work)
        else:
            await self.publish_media(user, path, work)
        if key and user in self.last:
            self.remember_instagram_delivery(key,self.last[user])

    async def transform(self, user: int, work: Path, kind: str) -> None:
        source = await self.resolve_source(user, work)
        if kind != "recognize":
            output = await convert_media(source, work, kind, self.max_bytes, self.timeout)
            await report_progress("upload", None)
            await self.send_file(user, output, kind)
            return
        import importlib.util
        if importlib.util.find_spec("shazamio") is None:
            raise MediaError("Recognition unavailable.", "runtime")
        info = await probe_media(source)
        duration = duration_of(info)
        count = min(5, max(1, int(duration // 12)))
        offsets = [0] if count == 1 else list(dict.fromkeys(round(i * max(0, duration - 12) / (count - 1), 1) for i in range(count)))
        samples = []
        for index, offset in enumerate(offsets):
            samples.append(await convert_media(source, work, kind, self.max_bytes, self.timeout,
                                               sample_start=offset, sample_index=index))
        result = work / "song.json"
        await report_progress("recognize", None)
        await run_bounded([sys.executable, str(ROOT / "recognizer.py"), str(samples[0]), str(result), *map(str, samples[1:])],
                          work, self.max_bytes * 3, min(self.timeout, 120))
        data = read_json(result)
        matches = data.get("matches") or ([data] if data.get("title") else [])
        if not matches:
            await self.tell(user, self.t(user, "notfound"))
        else:
            lines, links = [], []
            for item in matches[:5]:
                lines.append(self.t(user, "recognized").format(title=str(item["title"])[:160], artist=str(item.get("artist", ""))[:160]))
                url = item.get("url") or ""
                if url.startswith("https://www.shazam.com/") or url.startswith("https://shazam.com/"):
                    links.append([{"text": str(item["title"])[:50] + " · Shazam", "url": url}])
            await self.tell(user, "\n\n".join(lines), markup={"inline_keyboard": links} if links else None)

    async def record_error(self, user: int, service: str, exc: BaseException, request: str = "") -> None:
        code = exc.code if isinstance(exc, MediaError) else (f"telegram_{exc.code}" if isinstance(exc, TelegramError) else type(exc).__name__)
        stage = getattr(exc, "stage", "") or ""
        reason = getattr(exc, "reason", "") or code.upper()
        public_ref = getattr(exc, "public_ref", "") or ""
        key = f"{user}:{service}:{code}:{stage}:{reason}:{public_ref}"
        previous = self.errors.get(key) or {}
        count = int(previous.get("count", 0)) + 1
        item = {"id": previous.get("id") or uuid.uuid4().hex[:12], "user": user, "service": service,
                "code": code, "stage": stage, "reason": reason, "exit_code": getattr(exc,"exit_code",None),
                "public_ref": public_ref,
                "request": request[:150], "trace": safe_traceback(exc),
                "count": count, "time": int(time.time())}
        self.errors[key] = item
        if len(self.errors) > 200:
            for old, _ in sorted(self.errors.items(), key=lambda entry: entry[1].get("time", 0))[:-200]:
                self.errors.pop(old, None)
        try:
            atomic_json(self.errors_path, self.errors)
        except OSError:
            LOG.warning("Cannot write diagnostics")
        if self.archive_ready and (count == 1 or count & (count - 1) == 0):
            if self.bot_id and not await self.check_archive(self.bot_id):
                self.archive_ready = False
                return
            try:
                import html
                summary = self.error_summary(item)
                await self.api("sendMessage", {"chat_id": self.archive,
                    "text": "<pre>"+html.escape(summary[:3500])+"</pre>", "parse_mode": "HTML",
                    "reply_markup": {"inline_keyboard": [[{"text": "📋 Qátelikti kóshiriw / Copy error", "callback_data": "err:"+item["id"]}]]}})
            except Exception as notify_error:
                LOG.warning("Archive diagnostic unavailable: %s", type(notify_error).__name__)

    @staticmethod
    def error_summary(item: dict) -> str:
        value = {**item, "stage": item.get("stage") or "-", "reason": item.get("reason") or item.get("code"), "exit_code": item.get("exit_code"),"public_ref":item.get("public_ref") or "-"}
        return ("Service: {service}\nUser: {user}\nJob: {id}\nRequest: {request}\nPublic post: {public_ref}\nStage: {stage}\nError: {code}\nReason: {reason}\nExit: {exit_code}\nCount: {count}\n{trace}").format(**value)

    async def run_job(self, user: int, func: Callable[[Path], Awaitable[None]], service: str, request: str = "") -> None:
        progress = Progress(self, user, service)
        try:
            await progress.open(queued=self.slot.locked())
            async with self.slot:
                if self.archive and self.bot_id:
                    self.archive_ready = await self.check_archive(self.bot_id)
                await progress.update("working", 0, force=True)
                token = PROGRESS.set(progress.update)
                try:
                    if service not in {"telegram_file"} and request not in {"t.me", "telegram.me", "www.t.me", "resolve", "privatepost"} and shutil.disk_usage(self.work).free < 4 * self.max_bytes + 32 * MIB:
                        raise MediaError("Disk joyi yetarli emas.", "disk")
                    with tempfile.TemporaryDirectory(prefix="job-", dir=self.work) as name:
                        await asyncio.wait_for(func(Path(name)), timeout=self.timeout + 30)
                finally:
                    PROGRESS.reset(token)
            if service in {"download", "telegram_file"} or (service == "audio" and request):
                await self.tell(user, self.t(user, "done"), keyboard=True, post=bool(self.last.get(user) and self.last[user].kind in {"video", "audio"}))
        except asyncio.CancelledError:
            await self.tell(user, self.t(user, "cancel"), keyboard=True)
        except Exception as exc:
            if not getattr(exc, "stage", ""):
                try:
                    exc.stage = progress.current_stage or "working"
                except (AttributeError, TypeError):
                    pass
            await self.record_error(user, service, exc, request)
            code = exc.code if isinstance(exc, MediaError) else ("timeout" if isinstance(exc, asyncio.TimeoutError) else "telegram" if isinstance(exc, TelegramError) else "media_error")
            stage = getattr(exc, "stage", "") or progress.current_stage or "working"
            reason = getattr(exc, "reason", "") or (f"TELEGRAM_{exc.code}" if isinstance(exc, TelegramError) else code.upper())
            exit_code = getattr(exc, "exit_code", None)
            LOG.warning("Media job rejected: service=%s stage=%s code=%s reason=%s", service, stage, code, reason)
            await self.tell(user, format_job_error(self.language(user), service, request, stage, code, reason, exit_code, getattr(exc,"public_ref","")), keyboard=True)
        finally:
            await progress.close()

    async def start_job(self, user: int, func: Callable[[Path], Awaitable[None]], service: str = "media", request: str = "") -> None:
        if user in self.active_downloads:
            await self.tell(user, self.t(user, "busy"))
            return
        if len(self.active_downloads) >= 12:
            await self.tell(user, self.t(user, "queue_full"))
            return
        task = asyncio.create_task(self.run_job(user, func, service, request))
        self.active_downloads[user] = task
        def finished(done):
            if self.active_downloads.get(user) is done:
                self.active_downloads.pop(user, None)
        task.add_done_callback(finished)

    async def accept_attachment(self, user: int, message: dict, source: Source, work: Path) -> None:
        if message.get("has_protected_content") or message.get("paid_media") or message.get("is_paid_post"):
            raise MediaError("Protected file.", "protected")
        if self.archive_ready:
            archive = self.archive
            copied = await self.api("copyMessage", {"chat_id": archive, "from_chat_id": user,
                                     "message_id": message["message_id"]})
            source.archive_message = int(copied["message_id"])
            source.peer = archive
            source.message_id = source.archive_message
            await self.api("copyMessage", {"chat_id": user, "from_chat_id": archive,
                                           "message_id": source.archive_message})
        else:
            source.peer = user
            source.message_id = int(message["message_id"])
            if user == self.admin:
                await self.tell(user, UI[self.language(user)]["archive_missing"])
        self.remember(user, source)

    async def handle_callback(self, callback: dict) -> None:
        user = int(callback["from"]["id"])
        data = str(callback.get("data") or "")
        try:
            await self.api("answerCallbackQuery", {"callback_query_id": callback["id"]})
        except Exception:
            pass
        if data.startswith("lang:") and data[5:] in LANG:
            self.languages[str(user)] = data[5:]
            atomic_json(self.languages_path, self.languages)
            await self.welcome(user, callback["from"].get("first_name", ""))
        elif data == "cancel":
            task = self.active_downloads.get(user)
            if task and not task.done():
                task.cancel()
            else:
                await self.tell(user, self.t(user, "none"))
        elif data.startswith("err:") and self.admin and user == self.admin:
            item = next((e for e in self.errors.values() if e.get("id") == data[4:]), None)
            if item:
                summary = self.error_summary(item)
                await self.tell(user, summary, markup={"inline_keyboard": [[{"text": "Copy error", "copy_text": {"text": summary[:256]}}]]})

    async def handle(self, update: dict) -> None:
        if update.get("callback_query"):
            await self.handle_callback(update["callback_query"])
            return
        message = update.get("message") or {}
        chat = message.get("chat") or {}
        if chat.get("type") != "private":
            return
        user = int(chat["id"])
        text = str(message.get("text") or message.get("caption") or "")
        command, _, suffix = text.strip().partition(" ")
        command = command.split("@")[0].lower()
        self.purge_cache()

        if message.get("chat_shared"):
            await self.select_archive(user, message["chat_shared"])
            return
        name = (message.get("from") or {}).get("first_name", "")
        ui = UI[self.language(user)]
        if any(text == entry["help"] for entry in UI.values()):
            await self.tell(user, ui["help_text"], keyboard=True)
            return
        if any(text == entry["actions"] for entry in UI.values()):
            if self.last.get(user) and self.last[user].kind in {"video", "audio"}:
                await self.tell(user, self.t(user, "received"), keyboard=True, post=True)
            else:
                await self.tell(user, self.t(user, "last"), keyboard=True)
            return
        if any(text == entry["status"] for entry in UI.values()):
            command = "/status"
        elif any(text == entry["errors"] for entry in UI.values()):
            command = "/errors"
        if command == "/start":
            if str(user) not in self.languages:
                await self.choose_language(user)
            else:
                await self.welcome(user, name)
            return
        if command in {"/menu", "/help"} or any(text == item["menu"] for item in EXTRA.values()):
            await self.welcome(user, name)
            return
        if command in {"/kaa", "/uz", "/ru"}:
            self.languages[str(user)] = command[1:]
            atomic_json(self.languages_path, self.languages)
            await self.welcome(user, name)
            return
        if command in {"/language", "/lang"} or any(text == labels[3] for labels in BUTTONS.values()):
            await self.choose_language(user)
            return
        if command == "/cancel" or any(text == labels[4] for labels in BUTTONS.values()):
            task = self.active_downloads.get(user)
            if task and not task.done():
                task.cancel()
            else:
                await self.tell(user, self.t(user, "none"))
            return
        if command in {"/admin", "/status", "/errors"}:
            if self.admin and user == self.admin:
                if command == "/admin":
                    identity = await self.api("getMe")
                    self.archive_ready = await self.check_archive(int(identity["id"]))
                    status = {"kaa":"Arxiv","uz":"Arxiv","ru":"Архив"}[self.language(user)]
                    await self.tell(user, f"{status}: {chr(9989) if self.archive_ready else chr(9888)}", keyboard=True, admin_menu=True)
                elif command == "/errors":
                    if not self.errors:
                        await self.tell(user, {"kaa":"✅ Qátelik joq.","uz":"✅ Xatolik yo‘q.","ru":"✅ Ошибок нет."}[self.language(user)], keyboard=True)
                    for item in sorted(self.errors.values(), key=lambda e:e.get("time", 0), reverse=True)[:5]:
                        await self.tell(user, self.error_summary(item))
                else:
                    identity = await self.api("getMe")
                    self.archive_ready = await self.check_archive(int(identity["id"]))
                    session_ok = False
                    if self.api_id and self.api_hash and self.session_string:
                        try:
                            async def check_session():
                                async with self.user_client() as client:
                                    return bool(await client.get_me())
                            session_ok = await asyncio.wait_for(check_session(), timeout=15)
                        except Exception:
                            pass
                    await self.tell(user, f"SkachatQr\nTelegram API: OK\nArchive: {self.archive_ready}\nUser session ready: {session_ok}\nJobs: {len(self.active_downloads)} (1 active at once)\nMax: {self.max_bytes//MIB} MB\nResolution: {self.height}p")
            return

        # Do not replace a source while the owner's conversion is reading from it.
        if user in self.active_downloads:
            await self.tell(user, self.t(user, "busy"))
            return
        source = self.source_from_message(message)
        if source.file_id:
            attachment = next((message[field] for field in ("video", "audio", "video_note", "voice", "animation", "document", "sticker") if message.get(field)), {})
            if message.get("has_protected_content") or message.get("paid_media") or message.get("is_paid_post") or message.get("ttl_seconds") or attachment.get("ttl_seconds"):
                await self.tell(user, error_text(self.language(user), "protected"))
                return
            await self.start_job(user, lambda work: self.accept_attachment(user, message, source, work), "telegram_file")
            return
        for kind, index in [("audio", 0), ("note", 1), ("recognize", 2)]:
            if command == "/" + kind or any(text == labels[index] for labels in BUTTONS.values()):
                url = extract_url(suffix) if kind == "audio" else None
                if url:
                    await self.start_job(user, lambda work: self.handle_link(user, url, work, audio=True), "audio", request_host(url))
                else:
                    await self.start_job(user, lambda work, k=kind: self.transform(user, work, k), kind)
                return
        url = extract_url(text)
        if url:
            await self.start_job(user, lambda work: self.handle_link(user, url, work), "download", request_host(url))
        elif text:
            await self.tell(user, self.t(user, "welcome"), keyboard=True)

    async def poll(self) -> None:
        identity = await self.api("getMe")
        from media import node_runtime
        import importlib.util
        LOG.info("Bot started: @%s; one heavy job, %d MB / %dp; JS=%s; recognition=%s; Telegram session=%s", identity.get("username"),
                 self.max_bytes // MIB, self.height, bool(node_runtime()),
                 importlib.util.find_spec("shazamio") is not None, bool(self.api_id and self.api_hash and self.session_string))
        self.bot_id = int(identity["id"])
        self.archive_ready = await self.check_archive(self.bot_id)
        LOG.info("Archive configured=%s, private channel posting ready=%s", bool(self.archive), self.archive_ready)
        await self.api("deleteWebhook", {"drop_pending_updates": False})
        # Commands remain functional when typed, but are no longer advertised.
        for scope in ({"type": "default"}, {"type": "all_private_chats"}):
            for language in (None, "uz", "ru", "kaa"):
                try:
                    payload = {"scope": scope}
                    if language:
                        payload["language_code"] = language
                    await self.api("deleteMyCommands", payload)
                except TelegramError:
                    pass
        offset = 0
        try:
            while True:
                try:
                    updates = await self.api("getUpdates", {"offset": offset, "timeout": 25,
                                                            "allowed_updates": ["message", "callback_query"]})
                    for update in updates:
                        offset = int(update["update_id"]) + 1
                        try:
                            await self.handle(update)
                        except Exception as exc:
                            LOG.warning("Update failed: %s", type(exc).__name__)
                except TelegramError as exc:
                    LOG.warning("Polling Telegram API status %d (409 means another bot instance)", exc.code)
                    await asyncio.sleep(10 if exc.code == 409 else 3)
                except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as exc:
                    LOG.warning("Polling retry: %s", type(exc).__name__)
                    await asyncio.sleep(3)
                self.purge_cache()
        finally:
            tasks = list(self.active_downloads.values())
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)


def load_configuration(path: Path) -> None:
    # A hosting panel may expose an empty variable; allow the private .env file
    # to supply missing values without overriding a nonempty panel variable.
    for key, value in dotenv_values(path).items():
        if value is not None and not os.getenv(key, "").strip():
            os.environ[key] = value


async def main() -> None:
    load_configuration(ROOT / ".env")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
    # Limit connections and avoid a second Telegram service on the host.
    async with aiohttp.ClientSession(connector=aiohttp.TCPConnector(limit=5, limit_per_host=4)) as session:
        bot = Bot(session)
        await bot.poll()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
    except ConfigurationError as exc:
        LOG.error("Configuration failed: %s", exc)
        sys.exit(1)
    except MediaError as exc:
        LOG.error("Configuration limits invalid: %s", exc)
        sys.exit(1)
    except TelegramError as exc:
        if exc.code == 401 or exc.code == 404:
            LOG.error("TELEGRAM_TOKEN_REJECTED: Check or regenerate your BotFather token.")
        elif exc.code == 409:
            LOG.error("TELEGRAM_CONFLICT: Stop the other bot instance and restart this server.")
        else:
            LOG.error("TELEGRAM_STARTUP_ERROR: Telegram API returned HTTP/API status %d.", exc.code)
        sys.exit(1)
    except OSError:
        LOG.error("HOST_STORAGE_OR_NETWORK_ERROR: Check writable storage and Telegram network connectivity.")
        sys.exit(1)
    except Exception as exc:
        # Never print arbitrary exception details: URLs and secrets can appear in them.
        LOG.error("Startup failed: %s. Check required env vars, token and network.", type(exc).__name__)
        sys.exit(1)
