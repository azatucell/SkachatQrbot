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
import unicodedata
import re
from urllib.parse import urlsplit
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Awaitable, Callable

import aiohttp
from dotenv import dotenv_values

from media import (
    AUDIO_EXT, DEFAULT_DOMAINS, MIB, MediaError, VIDEO_EXT, checked_file, convert_media,
    download_web, env_int, extract_url, parse_telegram, run_bounded, PROGRESS, report_progress,
    ensure_iphone_video, probe_media, duration_of, public_instagram_ref, normalize_platform_url, parse_shazam_track,
)

from bot_extras import EXTRA, Progress, error_text, safe_traceback, progress_bar, format_job_error
from office import OfficeMixin, platform_name, resources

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
    "kaa": ("🎧 Audio ajıratıw", "🎥 Domalaq video", "🎵 Qosıqtı tanıw", "🌐 Til", "❌ Biykar etiw"),
    "uz": ("🎧 Audio ajratish", "🎥 Dumaloq video", "🎵 Qo‘shiqni tanish", "🌐 Til", "❌ Bekor qilish"),
    "ru": ("🎧 Извлечь аудио", "🎥 Круглое видео", "🎵 Найти песню", "🌐 Язык", "❌ Отмена"),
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
        "language": "Til tańlań.",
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
        "language": "Tilni tanlang.",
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
        "language": "Выберите язык.",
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
    user_supplied: bool = False
    is_mp3: bool = False


class Bot(OfficeMixin):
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
        self.health_path = self.data / "service_health.json"
        self.service_health = read_json(self.health_path)
        self.history_path = self.data / "instagram_deliveries.json"
        self.history = read_json(self.history_path)
        self.last: dict[int, Source] = {}
        self.active_downloads: dict[int, asyncio.Task] = {}
        self.progress_tokens = {}
        self.song_choices = {}
        self.audio_index_path=self.data/"uploaded_mp3_index.json"
        self.audio_index=read_json(self.audio_index_path)
        self.shazam_audio_delivered=set()
        self.archive_pending = {}
        self.bot_username = "SkachatQr_bot"
        self.archive_issue = "ARCHIVE_NOT_SELECTED"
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
        self.init_office(read_json, atomic_json, BUTTONS, UI, ARCHIVE_REQUEST_ID)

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
        return self.office_keyboard(user, "admin" if admin_menu else "result" if post else "main")

    async def tell(self, user: int, text: str, *, keyboard: bool = False, post: bool = False,
                   markup: dict | None = None, admin_menu: bool = False, parse_mode: str | None = None) -> dict | None:
        payload = {"chat_id": user, "text": text[:4000], "link_preview_options": {"is_disabled": True}}
        if parse_mode:
            payload["parse_mode"] = parse_mode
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
        await self.show_screen(user, "language", greet=str(user) not in self.languages)

    async def welcome(self, user: int, name: str = "") -> None:
        await self.show_screen(user, "main", greet=True)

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
        def fail(code):
            self.archive_issue=code
            LOG.warning("Archive check: %s",code)
            return False
        if not channel:return fail("ARCHIVE_NOT_SELECTED")
        if str(channel)==str(self.office_settings["subscription"].get("channel_id","")):
            return fail("ARCHIVE_SUBSCRIPTION")
        try:
            chat=await self.api("getChat",{"chat_id":channel},timeout=12)
            if chat.get("type")!="channel":return fail("ARCHIVE_TYPE")
            if chat.get("username") or chat.get("active_usernames"):return fail("ARCHIVE_PUBLIC")
            if chat.get("has_protected_content"):return fail("ARCHIVE_PROTECTED")
            member=await self.api("getChatMember",{"chat_id":channel,"user_id":bot_id},timeout=12)
            if member.get("status") not in {"creator","administrator"} or member.get("status")=="administrator" and not member.get("can_post_messages"):
                return fail("ARCHIVE_BOT_POST")
            if verify_admin:
                owner=await self.api("getChatMember",{"chat_id":channel,"user_id":self.admin},timeout=12)
                if owner.get("status") not in {"administrator","creator"}:return fail("ARCHIVE_ADMIN")
            self.archive_issue=""
            return True
        except TelegramError as exc:
            return fail("ARCHIVE_ACCESS" if exc.code in {400,403} else "ARCHIVE_NETWORK")
        except Exception:
            return fail("ARCHIVE_NETWORK")

    async def select_archive(self, user: int, shared: dict, *, verify_post=False) -> bool:
        if not self.admin or user!=self.admin or shared.get("request_id")!=ARCHIVE_REQUEST_ID:return False
        ui=UI[self.language(user)]
        candidate=str(shared.get("chat_id",""))
        if candidate==str(self.office_settings["subscription"].get("channel_id","")):
            await self.show_screen(user,"archive",self.archive_hint(user,"ARCHIVE_SUBSCRIPTION"));return False
        if self.archive_env and self.archive_env!=candidate:
            await self.show_screen(user,"archive",ui["env_fixed"]);return False
        if not candidate.startswith("-100") or not candidate[1:].isdigit():
            await self.show_screen(user,"archive",self.archive_hint(user,"ARCHIVE_ID"));return False
        identity=await self.api("getMe")
        if not await self.check_archive(int(identity["id"]),candidate,verify_admin=True):
            reason=self.archive_issue
            await self.record_error(user,"archive_setup",MediaError("Archive setup failed","archive_config",reason=reason))
            await self.show_screen(user,"archive",self.archive_hint(user,reason));return False
        test_message=None
        if verify_post:
            try:
                test_message=await self.api("sendMessage",{"chat_id":candidate,"text":self.office_label(user,"archive_test")},timeout=12)
                if not isinstance(test_message,dict) or not test_message.get("message_id"):
                    raise TelegramError(400,"Archive post was not returned.")
            except Exception as exc:
                await self.record_error(user,"archive_setup",exc)
                await self.show_screen(user,"archive",self.archive_hint(user,"ARCHIVE_BOT_POST"))
                return False
        atomic_json(self.archive_path,{"channel_id":candidate})
        self.archive=candidate
        self.archive_ready=True
        self.archive_issue=""
        if test_message:
            try:
                await self.api("editMessageText",{"chat_id":candidate,"message_id":test_message["message_id"],
                    "text":self.office_label(user,"archive_connected")},timeout=12)
            except Exception:
                LOG.warning("Archive connected but confirmation edit unavailable")
        await self.show_screen(user,"archive",ui["pick_ok"])
        # Only previously unsent groups, bounded to avoid flooding a new archive.
        pending=[item for item in sorted(self.errors.values(),key=lambda e:e.get("time",0),reverse=True) if item.get("archived_count",0)<item.get("count",1)][:10]
        if pending:asyncio.create_task(self.flush_archive_errors(candidate,pending))
        return True

    async def handle_channel_post(self,post: dict) -> None:
        """Channel posts are anonymous; only the configured admin may authorize a binding."""
        chat=post.get("chat") or {}
        candidate=str(chat.get("id",""))
        command=str(post.get("text") or "").strip().lower()
        if (not self.admin or chat.get("type")!="channel" or
                command not in {"/kanal","/kanal@"+self.bot_username.lower()} or
                not candidate.startswith("-100") or not candidate[1:].isdigit() or
                post.get("forward_origin") or post.get("forward_date")):
            return
        # Do not send the administrator a request from an unrelated channel.
        try:
            owner=await self.api("getChatMember",{"chat_id":candidate,"user_id":self.admin},timeout=12)
            if owner.get("status") not in {"creator","administrator"}:return
        except Exception:
            LOG.warning("Archive channel command: administrator membership not verified")
            return
        if self.archive_env and self.archive_env!=candidate:
            await self.tell(self.admin,UI[self.language(self.admin)]["env_fixed"])
            return
        old_issue=self.archive_issue
        identity_id=self.bot_id or int((await self.api("getMe"))["id"])
        valid=await self.check_archive(identity_id,candidate)
        issue=self.archive_issue
        if self.archive_ready:self.archive_issue=old_issue
        if not valid:
            await self.tell(self.admin,self.archive_hint(self.admin,issue))
            return
        now=time.monotonic()
        self.archive_pending={token:entry for token,entry in self.archive_pending.items() if entry[1]>now}
        if any(entry[0]==candidate and entry[1]-now>570 for entry in self.archive_pending.values()):return
        if len(self.archive_pending)>=5:self.archive_pending.pop(next(iter(self.archive_pending)))
        token=uuid.uuid4().hex[:16]
        title=str(chat.get("title") or "Telegram")[:160]
        l=lambda key:self.office_label(self.admin,key)
        msg=await self.tell(self.admin,l("archive_confirm")+"\n\n"+title+"\n"+candidate,
            markup={"inline_keyboard":[[{"text":l("archive_approve"),"callback_data":"archive_confirm:"+token}]]})
        if not msg or not msg.get("message_id"):
            # Bot cannot start a private conversation: the admin must open it first.
            LOG.warning("Archive channel command: admin DM not available")
            return
        self.archive_pending[token]=(candidate,now+600)
        try:
            await self.api("sendMessage",{"chat_id":candidate,"text":l("archive_confirm_sent")},timeout=12)
        except Exception:
            LOG.warning("Archive channel command: acknowledgement unavailable")

    async def confirm_archive_channel(self,user:int,token:str) -> None:
        if not self.admin or user!=self.admin:return
        entry=self.archive_pending.get(token)
        if not entry or entry[1]<=time.monotonic():
            self.archive_pending.pop(token,None)
            await self.tell(user,self.office_label(user,"archive_confirm_expired"))
            return
        if any(not task.done() for task in self.active_downloads.values()):
            await self.tell(user,self.office_label(user,"archive_busy"))
            return
        # Revalidate membership and actual posting rights before persisting.
        self.archive_pending.pop(token,None)
        # A selection cannot silently change an existing channel while another is pending.
        if await self.select_archive(user,{"request_id":ARCHIVE_REQUEST_ID,"chat_id":entry[0]},verify_post=True):
            self.archive_pending.clear()
            LOG.info("Archive channel confirmed via channel command")

    async def flush_archive_errors(self,channel,items):
        try:
            if self.bot_id and not await self.check_archive(self.bot_id,channel):return
            for item in items:
                if str(self.archive)!=str(channel) or not self.archive_ready:return
                await self.send_archive_error(item)
            atomic_json(self.errors_path,self.errors)
        except Exception:
            LOG.warning("Deferred archive diagnostics could not be saved")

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

    async def send_file(self, user: int, path: Path, kind: str = "", *, title="", performer="", caption="") -> dict:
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
                if caption:form.add_field("caption",caption[:1024])
                if m == "sendAudio":
                    if title:form.add_field("title",title[:64])
                    if performer:form.add_field("performer",performer[:64])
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

    def mtproto_archive_available(self,user,peer=None):
        allowed=user in self.private_users or isinstance(peer,str) and peer.startswith("@")
        return bool(allowed and self.archive_ready and self.archive
                    and self.api_id and self.api_hash and self.session_string)

    async def permitted_mtproto_archive(self,user:int,peer:str|int,msg_id:int)->bool:
        """Use an authorized session only for normal, transferable Telegram posts."""
        if not self.mtproto_archive_available(user,peer):return False
        if str(peer)==str(self.archive) and user!=self.admin:
            raise MediaError("Private archive access denied.","telegram_access")
        try:
            async with self.user_client() as client:
                chat=await client.get_chat(peer)
                chat_kind=getattr(getattr(chat,"type",None),"value",getattr(chat,"type",None))
                if chat_kind not in {"channel","supergroup"}:
                    raise MediaError("Only channel posts are supported.","telegram_access")
                if getattr(chat,"has_protected_content",False):
                    raise MediaError("Protected post.","protected",reason="FORWARD_RESTRICTED")
                # A session's own membership does not authorize another
                # requester's access to private channels.
                if not getattr(chat,"username",None):
                    if user not in self.private_users:raise MediaError("Private access not authorized.","telegram_access",reason="CHANNEL_ACCESS_REQUIRED")
                    member=await client.get_chat_member(peer,user)
                    status=getattr(getattr(member,"status",None),"value",getattr(member,"status",None))
                    if status not in {"creator","owner","administrator","member"} and not (status=="restricted" and getattr(member,"is_member",False)):
                        raise MediaError("Private channel membership required.","telegram_access",reason="CHANNEL_ACCESS_REQUIRED")
                message=await client.get_messages(peer,msg_id)
                if not message or getattr(message,"empty",False):
                    raise MediaError("Telegram post not found.","telegram_access")
                if (getattr(message,"has_protected_content",False) or getattr(getattr(message,"chat",None),"has_protected_content",False)
                    or getattr(message,"ttl_seconds",None) or getattr(message,"paid_media",None) or getattr(message,"is_paid_post",False)):
                    raise MediaError("Protected post.","protected",reason="FORWARD_RESTRICTED")
                attachment=self.tg_attachment(message)
                if not attachment:raise MediaError("No transferable media.","invalid_media")
                file_type=next((name for name in ("video","audio","document","animation","voice","video_note","photo","sticker")
                    if getattr(message,name,None)),"document")
                filename=str(getattr(attachment,"file_name",None) or "source.bin")
                mime=str(getattr(attachment,"mime_type",None) or "")
                suffix=Path(filename).suffix.lower()
                kind="video" if file_type in {"video","animation","video_note"} or mime.startswith("video/") or suffix in VIDEO_EXT else (
                    "audio" if file_type in {"audio","voice"} or mime.startswith("audio/") or suffix in AUDIO_EXT else file_type)
                archive_id=int(self.archive) if str(self.archive).lstrip("-").isdigit() else self.archive
                # Native forwarding enforces Telegram's content permissions and
                # transfers large files without a local download or re-upload.
                archived=await client.forward_messages(archive_id,peer,msg_id)
                if isinstance(archived,list):archived=archived[0] if archived else None
                mid=int(getattr(archived,"id",0) or 0)
                if not mid:raise MediaError("Archive transfer failed.","telegram_access")
                await report_progress("upload",50)
                await self.api("copyMessage",{"chat_id":user,"from_chat_id":self.archive,"message_id":mid})
                self.remember(user,Source(time.time(),file_size=int(getattr(attachment,"file_size",0) or 0),
                    filename=filename,peer=self.archive,message_id=mid,archive_message=mid,kind=kind,file_type=file_type))
                return True
        except MediaError:raise
        except Exception as exc:
            # Do not expose session credentials or attempt download-and-upload
            # when Telegram rejects native forwarding.
            if type(exc).__name__ in {"ChatForwardsRestricted","ProtectedContent"}:
                raise MediaError("Protected post.","protected",reason="FORWARD_RESTRICTED") from None
            raise MediaError("Authorized Telegram session cannot transfer this post.","telegram_access",reason="TG_SESSION_ACCESS") from None

    async def telegram_link(self, user: int, peer: str | int, msg_id: int, work: Path) -> None:
        # Telegram itself enforces message protection. The optional authorized
        # session is used only for ordinary posts the bot cannot access.
        await report_progress("telegram_fetch", None)
        if str(peer) == str(self.archive) and user != self.admin:
            raise MediaError("Private archive access denied.", "telegram_access")
        try:
            chat = await self.api("getChat", {"chat_id": peer})
        except TelegramError:
            if isinstance(peer, int):
                if await self.permitted_mtproto_archive(user,peer,msg_id):return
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
                if await self.permitted_mtproto_archive(user,peer,msg_id):return
                raise MediaError("Private channel membership could not be verified.", "telegram_access", reason="CHANNEL_ACCESS_REQUIRED") from None
        archive = self.archive if self.archive_ready else None
        target = archive or user
        try:
            forwarded = await self.api("forwardMessage", {"chat_id": target, "from_chat_id": peer, "message_id": msg_id})
        except TelegramError as exc:
            detail = exc.detail.lower()
            if "forwards restricted" in detail or "forwards_restricted" in detail or "protected" in detail:
                raise MediaError("Protected post.", "protected", reason="FORWARD_RESTRICTED") from None
            if "can't be forwarded" in detail or "cannot be forwarded" in detail:
                raise MediaError("Telegram cannot forward this post.", "telegram_access", reason="FORWARD_NOT_AVAILABLE") from None
            if exc.code in {400, 403}:
                if any(reason in detail for reason in ("chat not found","message to forward not found","bot is not a member","bot was kicked","channel_private","not enough rights")):
                    if await self.permitted_mtproto_archive(user,peer,msg_id):return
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
            # One of two native Telegram operations completed; not a byte estimate.
            await report_progress("upload", 50)
            await self.api("copyMessage", {"chat_id": user, "from_chat_id": archive, "message_id": mid})
        if not archive and user == self.admin:
            await self.tell(user, UI[self.language(user)]["archive_missing"])
        # No getFile or FFmpeg: native Telegram forwarding keeps the original,
        # including very large documents, without a host upload/download.
        self.remember(user, source)
        if source.is_mp3:
            self.index_uploaded_mp3(user,source,original_audio.get("title"),original_audio.get("performer"))

    @staticmethod
    def song_key(title,artist):
        def normalized(value):
            s=unicodedata.normalize("NFKC",str(value or "")).casefold()
            s=re.sub(r"['’‘ʻʼ]", "", s)
            return " ".join(re.findall(r"\w+",s))
        name,performer=normalized(title),normalized(artist)
        return name+"|"+performer if name and performer else ""

    def index_uploaded_mp3(self,user,source,title,artist):
        key=self.song_key(title,artist)
        if not (key and source.user_supplied and source.is_mp3 and source.kind=="audio" and source.file_type=="audio" and source.file_id):return
        uid=str(user)
        bucket=self.audio_index.get(uid)
        if not isinstance(bucket,dict):bucket={}
        bucket[key]={"file_id":source.file_id,"archive_message":int(source.archive_message or 0),
                     "peer":str(source.peer or ""),"saved":time.time()}
        if len(bucket)>100:
            bucket=dict(sorted(bucket.items(),key=lambda x:x[1].get("saved",0) if isinstance(x[1],dict) else 0,reverse=True)[:100])
        self.audio_index[uid]=bucket
        if len(self.audio_index)>200:self.audio_index.pop(next(iter(self.audio_index)))
        try:atomic_json(self.audio_index_path,self.audio_index)
        except OSError:LOG.warning("Could not save user MP3 index")

    async def deliver_uploaded_mp3(self,user,title,artist):
        bucket=self.audio_index.get(str(user)) or {}
        entry=bucket.get(self.song_key(title,artist)) if isinstance(bucket,dict) else None
        if not isinstance(entry,dict) or not entry.get("file_id"):return False
        if self.archive_ready and str(entry.get("peer"))==str(self.archive) and int(entry.get("archive_message") or 0)>0:
            try:
                await self.api("copyMessage",{"chat_id":user,"from_chat_id":self.archive,"message_id":int(entry["archive_message"])})
                return True
            except Exception:pass
        try:
            await self.api("sendAudio",{"chat_id":user,"audio":entry["file_id"]})
            return True
        except Exception:return False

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

    async def lookup_shazam_track(self,user:int,track_id:int,work:Path)->None:
        result=work/"shazam-track.json"
        await report_progress("recognize",None)
        await run_bounded([sys.executable,str(ROOT/"recognizer.py"),"--track-info",str(track_id),str(result)],
                          work,1024*1024,min(self.timeout,35),stage="recognition")
        info=read_json(result)
        title=str(info.get("title") or "").strip()[:160]
        artist=str(info.get("artist") or "").strip()[:160]
        if not title:
            raise MediaError("Shazam metadata not available.","extractor",reason="SHAZAM_METADATA")
        if await self.deliver_uploaded_mp3(user,title,artist):
            self.shazam_audio_delivered.add(user)
            return
        if not await self.tell(user,"🎵 "+title+("\n"+artist if artist else "")):
            raise MediaError("Track metadata could not be delivered.","telegram")
        # The next uploaded media file can be converted to MP3; never obtain
        # audio from the external song catalog.

    async def handle_link(self, user: int, url: str, work: Path, audio: bool = False) -> None:
        track_id=parse_shazam_track(url)
        if track_id:
            await self.lookup_shazam_track(user,track_id,work)
            return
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
        for match in matches:
            if isinstance(match,dict):
                match["sample_offsets"]=[offsets[i] for i in match.get("sample_indices",[]) if type(i) is int and 0<=i<len(offsets)]
        await self.show_song_choices(user,matches)

    @staticmethod
    def official_song_url(value):
        try:
            url=urlsplit(str(value or ""))
            if (url.scheme=="https" and url.hostname in {"www.shazam.com","shazam.com","music.apple.com","itunes.apple.com"}
                    and not url.username and not url.password and url.port in (None,443) and url.path not in ("","/")):
                return url.geturl()[:1000]
        except ValueError:
            pass
        return ""

    async def show_song_choices(self,user,matches):
        # Expire old tokens and cap memory. Choices are bound to their sender.
        now=time.monotonic()
        self.song_choices={uid:entry for uid,entry in self.song_choices.items() if entry[1]>now}
        self.song_choices.pop(user,None)
        items=[]
        for raw in matches:
            if not isinstance(raw,dict) or not str(raw.get("title") or "").strip():
                continue
            item={"title":str(raw["title"]).strip()[:160],"artist":str(raw.get("artist") or "").strip()[:160],
                  "album":str(raw.get("album") or "").strip()[:100],"url":self.official_song_url(raw.get("url")),
                  "origin":"related" if raw.get("origin")=="related" else "recognized",
                  "sample_offsets":[float(x) for x in raw.get("sample_offsets",[]) if type(x) in (int,float) and 0<=x<=self.duration][:5]}
            if item not in items:items.append(item)
            if len(items)==5:break
        if not items:
            await self.tell(user,self.t(user,"notfound"))
            return
        token=uuid.uuid4().hex[:12]
        if len(self.song_choices)>=1000:self.song_choices.pop(next(iter(self.song_choices)))
        source=self.last.get(user)
        recognized=[item for item in items if item["origin"]=="recognized"]
        if source and len(recognized)==1:
            self.index_uploaded_mp3(user,source,recognized[0]["title"],recognized[0]["artist"])
        self.song_choices[user]=(token,now+900,items,source.stamp if source and source.user_supplied else None)
        l=lambda key:self.office_label(user,key)
        lines=[l("song_title")]
        for i,item in enumerate(items,1):
            line=f'{i}. {item["title"]} — {item["artist"]}'
            if item["origin"]=="related":
                line+=f' ({l("song_related")}'+(f' · {item["album"]}' if item["album"] else "")+")"
            lines.append(line)
        lines.append(l("song_select"))
        await self.tell(user,"\n\n".join(lines),markup={"inline_keyboard":self.rows_of_three([
            {"text":str(i+1),"callback_data":f"song:{token}:{i}"} for i in range(len(items))])})

    def uploaded_song_source(self,user,entry):
        source=self.last.get(user)
        return bool(source and source.user_supplied and len(entry)>3 and entry[3]==source.stamp and source.kind in {"video","audio"})

    async def send_recognized_audio(self,user,work,entry,item,*,sample_only=False):
        if not self.uploaded_song_source(user,entry):
            raise MediaError("Original uploaded media unavailable.","no_source")
        source=await self.resolve_source(user,work)
        offset=item["sample_offsets"][0] if sample_only else 0
        output=await convert_media(source,work,"song_sample" if sample_only else "audio",
                                   self.max_bytes,self.timeout,sample_start=offset)
        await report_progress("upload",None)
        await self.send_file(user,output,"audio",title=item["title"],performer=item["artist"],
                             caption=self.office_label(user,"song_sample_caption" if sample_only else "song_source_caption"))

    async def select_song(self,user,data):
        parts=data.split(":")
        entry=self.song_choices.get(user)
        if len(parts)!=3 or not entry or entry[0]!=parts[1] or entry[1]<=time.monotonic() or not parts[2].isdigit():
            return
        index=int(parts[2])
        if not 0<=index<len(entry[2]):return
        if not await self.subscription_allowed(user):return
        item=entry[2][index]
        # Album-only alternatives cannot be distinguished by our title/artist index.
        same_recording_key=any(x["origin"]=="recognized" and self.song_key(x["title"],x["artist"])==self.song_key(item["title"],item["artist"]) for x in entry[2])
        if (item["origin"]=="recognized" or not same_recording_key) and await self.deliver_uploaded_mp3(user,item["title"],item["artist"]):return
        recognized=sum(x["origin"]=="recognized" for x in entry[2])
        uploaded=self.uploaded_song_source(user,entry)
        if uploaded and item["origin"]=="recognized" and (recognized==1 or item["sample_offsets"]):
            await self.start_job(user,lambda work:self.send_recognized_audio(user,work,entry,item,sample_only=recognized>1),"audio")
            return
        text=f'🎵 {item["title"]}\n{item["artist"]}'
        if item["album"]:text+="\n"+item["album"]
        l=lambda k:self.office_label(user,k)
        url=item["url"]
        rows=[]
        if url:rows.append([{"text":l("song_listen"),"url":url}])
        text+="\n\n"+l("song_library_missing")+"\n"+l("shazam_upload")
        self.pending_shazam_upload.add(user)
        await self.tell(user,text,markup={"inline_keyboard":rows} if rows else None)

    async def select_uploaded_song_audio(self,user,token):
        entry=self.song_choices.get(user)
        if not entry or entry[0]!=token or entry[1]<=time.monotonic() or not self.uploaded_song_source(user,entry):
            await self.tell(user,self.office_label(user,"song_audio_stale"))
            return
        await self.start_job(user,lambda work:self.transform(user,work,"audio"),"audio")

    @staticmethod
    def health_keys(service, request, *, success=False):
        """A fixed set of service names; never persist arbitrary URLs."""
        if service == "telegram_file":
            return ("Telegram fayl",)
        if service == "shazam_lookup":
            return ("Shazam havola",)
        if service == "recognize":
            return ("Shazam tanish",)
        if service == "note":
            return ("Dumaloq video",)
        if service == "audio" and not request:
            return ("MP3 ajratish",)
        if service in {"download", "audio"} and request:
            platform = platform_name(request, service)
            key = "Telegram havola" if platform == "Telegram" else platform
            # An audio link job includes two steps. A failed job alone does
            # not prove which step failed or whether MP3 conversion works.
            return (key, "MP3 ajratish") if service == "audio" and success else (key,)
        return ()

    @staticmethod
    def health_event(code, reason, *, success=False, timestamp=None):
        code = re.sub(r"[^a-zA-Z0-9_-]", "", str(code or ""))[:60]
        reason = re.sub(r"[^a-zA-Z0-9_-]", "", str(reason or ""))[:80]
        blocked = code.lower() in {"protected", "telegram_access", "platform_auth",
                                  "invalid_media", "too_large", "duration", "domain"}
        return {"state": "ok" if success else "blocked" if blocked else "error",
                "code": reason or code or "UNKNOWN",
                "time": int(time.time() if timestamp is None else timestamp)}

    def record_service_health(self, service, request, *, success=False, code="", reason=""):
        keys = self.health_keys(service, request, success=success)
        if not keys:
            return
        event = self.health_event(code, reason, success=success)
        for key in keys:
            self.service_health[key] = event
        try:
            atomic_json(self.health_path, self.service_health)
        except OSError:
            LOG.warning("Could not save service health")

    def service_health_lines(self):
        keys = ("Telegram havola", "Telegram fayl", "Instagram", "TikTok",
                "YouTube", "Super Download", "Shazam tanish", "Shazam havola",
                "MP3 ajratish", "Dumaloq video")
        historical_errors = {}
        for error in self.errors.values():
            if not isinstance(error, dict):
                continue
            stamp = error.get("time", 0)
            if not isinstance(stamp, (int, float)):
                continue
            for key in self.health_keys(error.get("service"), error.get("request", "")):
                if stamp >= historical_errors.get(key, {}).get("time", -1):
                    historical_errors[key] = self.health_event(
                        error.get("code"), error.get("reason"), timestamp=stamp)
        lines = []
        for key in keys:
            event = self.service_health.get(key)
            if not isinstance(event, dict) or event.get("state") not in {"ok", "blocked", "error"}:
                previous = historical_errors.get(key)
                platform = "Telegram" if key.startswith("Telegram ") else key
                count = self.stats.get("platforms", {}).get(platform, 0) if platform in {
                    "Telegram", "Instagram", "TikTok", "YouTube", "Super Download"} else 0
                if previous:
                    detail = "oldingi xatolik: " + previous["code"]
                    if count:
                        detail += f"; avvalgi platforma ishlari: {count}"
                    lines.append(f"🟡 {key}: {detail}; joriy natija noma’lum")
                elif count:
                    lines.append(f"🟡 {key}: avvalgi platforma ishlari: {count}; joriy sinov yo‘q")
                else:
                    lines.append(f"⚪ {key}: hali tekshirilmagan")
                continue
            state = event["state"]
            code = re.sub(r"[^A-Za-z0-9_-]", "", str(event.get("code", "")))[:80]
            try:
                stamp = time.strftime("%d.%m %H:%M", time.gmtime(int(event["time"]) + 5 * 3600))
            except (KeyError, TypeError, ValueError, OSError, OverflowError):
                stamp = "vaqt noma’lum"
            if state == "ok":
                lines.append(f"🟢 {key}: ish xatosiz tugagan ({stamp})")
            elif state == "blocked":
                lines.append(f"🟡 {key}: so‘rov rad etilgan — {code} ({stamp})")
            else:
                lines.append(f"🔴 {key}: oxirgi ish xato — {code} ({stamp})")
        return lines

    async def debug_status(self, user: int):
        if not self.admin or user != self.admin:
            await self.tell(user, "Bu buyruq faqat admin uchun.")
            return
        import importlib.util
        from media import ffmpeg_path, node_runtime

        def installed(name):
            try:
                return importlib.util.find_spec(name) is not None
            except (ImportError, ValueError):
                return False

        async def executable_ok(path):
            if not path:
                return False
            proc = None
            try:
                proc = await asyncio.create_subprocess_exec(
                    str(path), "--version" if str(path).lower().find("node") >= 0 else "-version",
                    stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
                return await asyncio.wait_for(proc.wait(), 4) == 0
            except Exception:
                if proc and proc.returncode is None:
                    proc.kill()
                    await proc.wait()
                return False

        lines = ["🔎 SkachatQr /debug", "", "Jonli infratuzilma:"]
        lines.append("🟢 Bot jarayoni: ishlayapti")
        try:
            identity = await self.api("getMe", timeout=8)
            lines.append("🟢 Telegram Bot API: getMe OK")
        except Exception as exc:
            identity = None
            lines.append(f"🔴 Telegram Bot API: {type(exc).__name__}")
        if identity and self.archive:
            try:
                self.archive_ready = await asyncio.wait_for(
                    self.check_archive(int(identity["id"])), timeout=12)
                lines.append("🟢 Arxiv kanali: yuborish ruxsati OK" if self.archive_ready
                             else "🔴 Arxiv kanali: " + (self.archive_issue or "ACCESS"))
            except asyncio.TimeoutError:
                lines.append("🟡 Arxiv kanali: tekshiruv vaqti tugadi")
            except Exception as exc:
                lines.append(f"🔴 Arxiv kanali: {type(exc).__name__}")
        else:
            lines.append("⚪ Arxiv kanali: sozlanmagan yoki API aloqasi yo‘q")

        configured = bool(self.api_id and self.api_hash and self.session_string)
        if not configured:
            lines.append("🔴 Telegram user-session: sozlanmagan")
        elif self.active_downloads:
            lines.append("🟡 Telegram user-session: sozlangan; faol ish sabab jonli sinov kutadi")
        else:
            async def check_session():
                async with self.user_client() as client:
                    account = await client.get_me()
                    return bool(account and account.id)
            try:
                ok = await asyncio.wait_for(check_session(), timeout=10)
                lines.append("🟢 Telegram user-session: login OK" if ok
                             else "🔴 Telegram user-session: login tasdiqlanmadi")
            except asyncio.TimeoutError:
                lines.append("🟡 Telegram user-session: tekshiruv vaqti tugadi")
            except Exception as exc:
                lines.append(f"🔴 Telegram user-session: {type(exc).__name__}")
        try:
            ffmpeg = ffmpeg_path()
        except Exception:
            ffmpeg = None
        ffmpeg_ok = await executable_ok(ffmpeg)
        lines.append("🟢 FFmpeg: ishga tushdi" if ffmpeg_ok else "🔴 FFmpeg: ishlamadi")
        lines.append("🟢 yt-dlp: modul mavjud" if installed("yt_dlp") else "🔴 yt-dlp: modul yo‘q")
        try:
            node = node_runtime()
        except Exception:
            node = None
        lines.append("🟢 JavaScript runtime: mavjud" if node else "🔴 JavaScript runtime: topilmadi")
        recognizer_ok = installed("shazamio") and (ROOT / "recognizer.py").is_file()
        lines.append("🟢 Shazam: modul va tanish skripti mavjud" if recognizer_ok
                     else "🔴 Shazam: modul yoki skript yo‘q")
        try:
            ram, disk = resources(self.data)
            lines.append(f"RAM: {ram} | Disk: {disk}")
        except Exception:
            lines.append("⚪ RAM / Disk: ma’lumot olinmadi")
        lines.append(f"Faol ishlar: {len(self.active_downloads)}")
        lines.extend(["", "Xizmatlarning qayd etilgan oxirgi natijasi (UZT):"])
        lines.extend(self.service_health_lines())
        lines.extend(["", "🟢 Bajarilgan · 🔴 Xato · 🟡 Rad etilgan yoki tekshiruv cheklangan · ⚪ Sinov yo‘q",
                      "Modul mavjudligi platformadan yuklash kafolati emas; natijalar haqiqiy ishlar bajarilganda yangilanadi."])
        await self.tell(user, "\n".join(lines))

    async def record_error(self, user: int, service: str, exc: BaseException, request: str = "") -> None:
        code = exc.code if isinstance(exc, MediaError) else (f"telegram_{exc.code}" if isinstance(exc, TelegramError) else type(exc).__name__)
        stage = getattr(exc, "stage", "") or ""
        reason = getattr(exc, "reason", "") or code.upper()
        self.record_service_health(service, request, code=code, reason=reason)
        public_ref = getattr(exc, "public_ref", "") or ""
        key = f"{user}:{service}:{code}:{stage}:{reason}:{public_ref}"
        previous = self.errors.get(key) or {}
        count = int(previous.get("count", 0)) + 1
        item = {"id": previous.get("id") or uuid.uuid4().hex[:12], "user": user, "service": service,
                "code": code, "stage": stage, "reason": reason, "exit_code": getattr(exc,"exit_code",None),
                "public_ref": public_ref,
                "request": request[:150], "trace": safe_traceback(exc),
                "count": count, "time": int(time.time())}
        item["archived_count"]=int(previous.get("archived_count",0))
        self.errors[key] = item
        if len(self.errors) > 200:
            for old, _ in sorted(self.errors.items(), key=lambda entry: entry[1].get("time", 0))[:-200]:
                self.errors.pop(old, None)
        try:
            atomic_json(self.errors_path, self.errors)
        except OSError:
            LOG.warning("Cannot write diagnostics")
        if self.archive_ready and (count == 1 or count & (count - 1) == 0 or not item["archived_count"]):
            if self.bot_id and not await self.check_archive(self.bot_id):
                self.archive_ready=False
                return
            await self.send_archive_error(item)
            try:atomic_json(self.errors_path,self.errors)
            except OSError:LOG.warning("Cannot save archive delivery state")

    async def send_archive_error(self,item):
        if not self.archive_ready:return
        try:
            import html
            summary=self.error_summary(item)
            await self.api("sendMessage",{"chat_id":self.archive,"text":"<pre>"+html.escape(summary[:3500])+"</pre>","parse_mode":"HTML",
                "reply_markup":{"inline_keyboard":[[{"text":"📋 Qátelikti kóshiriw / Copy error","callback_data":"err:"+item["id"]}]]}},timeout=10)
            item["archived_count"]=item.get("count",1)
        except Exception as exc:
            LOG.warning("Archive diagnostic unavailable: %s",type(exc).__name__)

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
            self.track_success(user,service,request)
            self.record_service_health(service, request, success=True)
            await progress.update("complete",100,force=True)
            await asyncio.sleep(0.3)
            await progress.close()
            if service=="shazam_lookup":
                if user in self.shazam_audio_delivered:
                    self.shazam_audio_delivered.discard(user)
                    await self.show_screen(user,"main",self.t(user,"menu"))
                else:
                    await self.show_screen(user,"waiting",self.office_label(user,"shazam_upload"))
                    self.pending_shazam_upload.add(user)
            elif self.last.get(user) and self.last[user].kind in {"video","audio"}:
                await self.show_screen(user,"result")
            else:
                await self.show_screen(user,"main",self.t(user,"menu"))
        except asyncio.CancelledError:
            await progress.close()
            await self.show_screen(user,"main",self.t(user,"cancel"))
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
            await progress.close()
            apology=self.office_label(user,"apology")
            if code=="protected":apology=self.office_label(user,"protected_help")
            elif request in {"youtube.com","www.youtube.com","m.youtube.com","youtu.be"} and code=="platform_auth":
                apology+="\n\n"+self.office_label(user,"youtube_help")
            elif service=="shazam_lookup":apology+="\n\n"+self.office_label(user,"shazam_lookup_error")
            elif code=="telegram_access":apology+="\n\n"+self.office_label(user,"telegram_session_help")
            elif code=="extractor":apology+="\n\n"+self.office_label(user,"extractor_help")
            await self.show_screen(user,"main",apology)
        finally:
            await progress.close()

    async def start_job(self, user: int, func: Callable[[Path], Awaitable[None]], service: str = "media", request: str = "") -> None:
        if self.maintenance_active(user):
            await self.show_screen(user,"maintenance_notice")
            return
        if user in self.active_downloads:
            await self.tell(user, self.t(user, "busy"))
            return
        if len(self.active_downloads) >= 12:
            await self.tell(user, self.t(user, "queue_full"))
            return
        if not await self.subscription_allowed(user):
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
        source.user_supplied=True
        original_audio=message.get("audio") or {}
        source.is_mp3=bool(original_audio and (str(original_audio.get("mime_type") or "").lower()=="audio/mpeg" or source.filename.lower().endswith(".mp3")))
        await report_progress("telegram_fetch",None)
        if self.archive_ready:
            archive = self.archive
            copied = await self.api("copyMessage", {"chat_id": archive, "from_chat_id": user,
                                     "message_id": message["message_id"]})
            source.archive_message = int(copied["message_id"])
            source.peer = archive
            source.message_id = source.archive_message
            await report_progress("upload",50)
            await self.api("copyMessage", {"chat_id": user, "from_chat_id": archive,
                                           "message_id": source.archive_message})
        else:
            source.peer = user
            source.message_id = int(message["message_id"])
            if user == self.admin:
                await self.tell(user, UI[self.language(user)]["archive_missing"])
        self.remember(user, source)
        self.index_uploaded_mp3(user,source,original_audio.get('title'),original_audio.get('performer'))

    async def handle_callback(self, callback: dict) -> None:
        user = int(callback["from"]["id"])
        data = str(callback.get("data") or "")
        self.track_user(user,callback.get("from"))
        try:
            await self.api("answerCallbackQuery", {"callback_query_id": callback["id"]})
        except Exception:
            pass
        if self.maintenance_active(user):
            await self.show_screen(user,"maintenance_notice")
            return
        if data.startswith(("broadcast_send:","broadcast_cancel:")):
            chat=(callback.get("message") or {}).get("chat") or {}
            if chat.get("type")=="private" and chat.get("id")==user:
                await self.broadcast_confirm(user,data.split(":",1)[1],data.startswith("broadcast_send:"))
        elif data in {"subcheck","subhome"}:
            chat=(callback.get("message") or {}).get("chat") or {}
            if chat.get("type")=="private" and chat.get("id")==user:
                if data=="subhome":await self.show_screen(user,"main")
                elif await self.subscription_allowed(user):await self.show_screen(user,"main",self.office_label(user,"subscription_ok"))
        elif data.startswith("lang:") and data[5:] in LANG and str(user) not in self.languages:
            self.languages[str(user)] = data[5:]
            atomic_json(self.languages_path, self.languages)
            await self.welcome(user, callback["from"].get("first_name", ""))
        elif data.startswith("archive_confirm:"):
            chat=(callback.get("message") or {}).get("chat") or {}
            if chat.get("type")=="private" and chat.get("id")==user:
                await self.confirm_archive_channel(user,data.split(":",1)[1])
        elif data.startswith("song_audio:"):
            chat=(callback.get("message") or {}).get("chat") or {}
            if chat.get("type")=="private" and chat.get("id")==user:
                await self.select_uploaded_song_audio(user,data.split(":",1)[1])
        elif data.startswith("song:"):
            chat=(callback.get("message") or {}).get("chat") or {}
            if chat and (chat.get("type") != "private" or chat.get("id") != user):
                return
            await self.select_song(user,data)
        elif data.startswith("cancel:"):
            # Old or other-chat progress buttons must never cancel a new job.
            task=self.active_downloads.get(user)
            if self.progress_tokens.get(user)==data[7:] and task and not task.done():
                task.cancel()
        elif data=="cancel":
            pass  # legacy stale progress button; /cancel remains available
        elif data.startswith("err:") and self.admin and user == self.admin:
            item = next((e for e in self.errors.values() if e.get("id") == data[4:]), None)
            if item:
                summary = self.error_summary(item)
                await self.tell(user, summary, markup={"inline_keyboard": [[{"text": "Copy error", "copy_text": {"text": summary[:256]}}]]})

    async def handle(self, update: dict) -> None:
        if update.get("channel_post"):
            await self.handle_channel_post(update["channel_post"])
            return
        if update.get("callback_query"):
            await self.handle_callback(update["callback_query"])
            return
        message = update.get("message") or {}
        chat = message.get("chat") or {}
        if chat.get("type") != "private":
            return
        user = int(chat["id"])
        self.track_user(user,message.get("from") or chat)
        if self.maintenance_active(user):
            await self.show_screen(user,"maintenance_notice")
            return
        text = str(message.get("text") or message.get("caption") or "")
        command, _, suffix = text.strip().partition(" ")
        command = command.split("@")[0].lower()
        self.purge_cache()
        if command in {"/debug", "/status"} and message.get("text"):
            await self.debug_status(user)
            return
        if await self.office_handle(user,message,text,command):
            return
        if message.get("chat_shared"):
            self.defer_ui_press(user,message.get("message_id"))
            await self.select_archive(user,message["chat_shared"])
            return
        if command == "/cancel" or any(text == labels[4] for labels in BUTTONS.values()):
            self.defer_ui_press(user,message.get("message_id"))
            task = self.active_downloads.get(user)
            if task and not task.done():
                task.cancel()
            else:
                await self.show_screen(user,"main",self.t(user,"none"))
            return
        if user in self.active_downloads:
            await self.tell(user, self.t(user, "busy"))
            return
        source = self.source_from_message(message)
        if source.file_id:
            attachment = next((message[field] for field in ("video", "audio", "video_note", "voice", "animation", "document", "sticker") if message.get(field)), {})
            if message.get("has_protected_content") or message.get("paid_media") or message.get("is_paid_post") or message.get("ttl_seconds") or attachment.get("ttl_seconds"):
                await self.record_error(user,"telegram_file",MediaError("Protected media","protected"))
                await self.show_screen(user,"main",self.office_label(user,"protected_help"))
                return
            pending=self.pending_tool.pop(user,None)
            if user in self.pending_shazam_upload and source.kind in {"video","audio"}:
                pending="audio"
            self.pending_shazam_upload.discard(user)
            async def file_job(work):
                await self.accept_attachment(user,message,source,work)
                if pending:await self.transform(user,work,pending)
            await self.start_job(user,file_job,"telegram_file")
            return
        track_url=extract_url(text)
        track_id=parse_shazam_track(track_url) if track_url else None
        if track_id:
            self.pending_shazam_upload.discard(user)
            await self.start_job(user,lambda work:self.lookup_shazam_track(user,track_id,work),"shazam_lookup","shazam.com")
            return
        old_labels={"audio":{"🎧 Audio alıw","🎧 Audio olish"},"note":{"🎥 Video xabar","🎥 Видеосообщение"},"recognize":set()}
        for kind, index in [("audio", 0), ("note", 1), ("recognize", 2)]:
            if command == "/" + kind or text in old_labels[kind] or any(text == labels[index] for labels in BUTTONS.values()):
                self.defer_ui_press(user,message.get("message_id"))
                url = extract_url(suffix) if kind == "audio" else None
                if url:
                    await self.start_job(user, lambda work: self.handle_link(user, url, work, audio=True), "audio", request_host(url))
                elif not self.last.get(user) or self.last[user].kind not in {"video","audio"}:
                    self.pending_tool[user]=kind
                    await self.show_screen(user,"waiting",self.office_label(user,"no_source"))
                else:
                    await self.start_job(user, lambda work, k=kind: self.transform(user, work, k), kind)
                return
        url = extract_url(text)
        if url:
            self.pending_shazam_upload.discard(user)
            pending=self.pending_tool.pop(user,None)
            async def link_job(work):
                await self.handle_link(user,url,work)
                if pending:await self.transform(user,work,pending)
            await self.start_job(user,link_job,"download",request_host(url))
        elif text:
            await self.show_screen(user,"main")

    async def clear_bot_commands(self):
        scopes=[{"type":kind} for kind in ("default","all_private_chats","all_group_chats","all_chat_administrators")]
        users={int(uid) for uid in list(self.languages)[:100] if str(uid).isdigit()}
        if self.admin:users.add(self.admin)
        scopes.extend({"type":"chat","chat_id":uid} for uid in sorted(users))
        async def clear(scope):
            for language in (None,"uz","ru","en","kk","kaa"):
                try:
                    payload={"scope":scope}
                    if language:payload["language_code"]=language
                    await self.api("deleteMyCommands",payload,timeout=8)
                except Exception:
                    pass
        # Keep startup inexpensive on larger deployments.
        for i in range(0,len(scopes),8):
            await asyncio.gather(*(clear(scope) for scope in scopes[i:i+8]))
        # Restore exactly /start globally and localized descriptions; no admin
        # or channel-only commands are advertised in private chats.
        for language,description in ((None,"Botni boshlash"),("uz","Botni boshlash"),("ru","Запустить бота"),("kk","Bottı baslaw"),("en","Start the bot")):
            payload={"scope":{"type":"default"},"commands":[{"command":"start","description":description}]}
            if language:payload["language_code"]=language
            try:await self.api("setMyCommands",payload,timeout=8)
            except Exception:LOG.warning("Telegram /start command registration unavailable")
        if self.admin:
            try:
                await self.api("setMyCommands", {
                    "scope": {"type": "chat", "chat_id": self.admin},
                    "commands": [
                        {"command": "start", "description": "Botni boshlash"},
                        {"command": "debug", "description": "Xizmatlar diagnostikasi"},
                    ],
                }, timeout=8)
            except Exception:
                LOG.warning("Admin /debug command registration unavailable")
        LOG.info("Telegram command lists updated: /start; admin /debug")

    async def poll(self) -> None:
        identity = await self.api("getMe")
        from media import node_runtime
        import importlib.util
        LOG.info("Bot started: @%s; one heavy job, %d MB / %dp; JS=%s; recognition=%s; Telegram session=%s", identity.get("username"),
                 self.max_bytes // MIB, self.height, bool(node_runtime()),
                 importlib.util.find_spec("shazamio") is not None, bool(self.api_id and self.api_hash and self.session_string))
        self.bot_id = int(identity["id"])
        self.bot_username = identity.get("username") or self.bot_username
        self.archive_ready = await self.check_archive(self.bot_id)
        LOG.info("Archive configured=%s, private channel posting ready=%s", bool(self.archive), self.archive_ready)
        await self.api("deleteWebhook", {"drop_pending_updates": False})
        await self.clear_bot_commands()
        offset = 0
        try:
            while True:
                try:
                    updates = await self.api("getUpdates", {"offset": offset, "timeout": 25,
                                                            "allowed_updates": ["message", "callback_query", "channel_post"]})
                    for update in updates:
                        offset = int(update["update_id"]) + 1
                        try:
                            await self.handle(update)
                        except Exception as exc:
                            LOG.warning("Update failed: %s", type(exc).__name__)
                            try:
                                message=update.get("message") or {}
                                chat=message.get("chat") or {}
                                if chat.get("type")=="private":
                                    user=int(chat["id"])
                                    await self.record_error(user,"handler",exc)
                                    await self.show_screen(user,"main",self.office_label(user,"apology"))
                            except Exception:
                                LOG.warning("Handler diagnostic unavailable")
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
            if self.broadcast_task and not self.broadcast_task.done():
                self.broadcast_task.cancel()
                tasks.append(self.broadcast_task)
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
