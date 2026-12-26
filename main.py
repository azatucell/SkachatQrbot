"""SkachatQr Lite: low-RAM Telegram media bot, using the official cloud Bot API."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable

import aiohttp
from dotenv import dotenv_values

from media import (
    AUDIO_EXT, DEFAULT_DOMAINS, MIB, MediaError, VIDEO_EXT, checked_file, convert_media,
    download_web, env_int, extract_url, parse_telegram, run_bounded,
)

ROOT = Path(__file__).resolve().parent
LOG = logging.getLogger("skachatqr-lite")
BUTTONS = {
    "kaa": ("🎧 Audio alıw", "🎥 Video xabar", "🎵 Qosıqtı tanıw", "🌐 Til", "❌ Biykar etiw"),
    "uz": ("🎧 Audio olish", "🎥 Video xabar", "🎵 Qo‘shiqni tanish", "🌐 Til", "❌ Bekor qilish"),
    "ru": ("🎧 Извлечь аудио", "🎥 Видеосообщение", "🎵 Найти песню", "🌐 Язык", "❌ Отмена"),
}
LANG = {
    "kaa": {
        "welcome": "Assalawma aleykum! 👋 SkachatQr Lite. YouTube, Instagram, TikTok hám Telegram siltemelerin jiberiń. Ruxsatıńız bar medianı júkleń. Audio, video xabar hám qosıq tanıw tómendegi menyuda.",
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
        "welcome": "Assalomu alaykum! 👋 SkachatQr Lite. YouTube, Instagram, TikTok yoki Telegram havolasini yuboring. Faqat foydalanishga ruxsatingiz bor mediani yuklang. Audio, video xabar va qo‘shiqni tanish menyuda.",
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
        "welcome": "Привет! 👋 SkachatQr Lite. Отправьте ссылку YouTube, Instagram, TikTok или Telegram. Загружайте только разрешённые материалы. Аудио, видеосообщения и распознавание музыки — в меню.",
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
        self.height = env_int("MAX_VIDEO_HEIGHT", 480, 144, 720)
        self.duration = env_int("MAX_DURATION_SECONDS", 900, 30, 3600)
        self.timeout = env_int("JOB_TIMEOUT_SECONDS", 420, 30, 1800)
        self.cache_bytes = env_int("CACHE_MB", 150, 50, 1000) * MIB
        self.cache_ttl = env_int("CACHE_TTL_SECONDS", 1800, 60, 86400)
        extra = tuple(x.strip().lower().rstrip(".") for x in os.getenv("EXTRA_ALLOWED_DOMAINS", "").split(",") if x.strip())
        self.allowed_domains = DEFAULT_DOMAINS + extra
        self.data = choose_data_dir()
        self.work = self.data / "lite_work"
        self.cache = self.data / "lite_cache"
        for folder in (self.work, self.cache):
            folder.mkdir(exist_ok=True)
            # Only this application's temporary media directories are cleared at startup.
            for child in folder.iterdir():
                if child.is_dir() and not child.is_symlink() and child.name.startswith("job-"):
                    shutil.rmtree(child, ignore_errors=True)
                elif child.is_file() and child.name.startswith("cached-"):
                    child.unlink(missing_ok=True)
        self.languages_path = self.data / "languages.json"
        self.languages = read_json(self.languages_path)
        self.last: dict[int, Source] = {}
        self.task: asyncio.Task | None = None
        self.owner: int | None = None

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
        return LANG[self.language(user)][key]

    def keyboard(self, user: int) -> dict:
        a, b, c, d, e = BUTTONS[self.language(user)]
        return {"keyboard": [[{"text": a}, {"text": b}], [{"text": c}, {"text": d}], [{"text": e}]],
                "resize_keyboard": True}

    async def tell(self, user: int, text: str, *, keyboard: bool = False) -> None:
        payload = {"chat_id": user, "text": text[:4000], "link_preview_options": {"is_disabled": True}}
        if keyboard:
            payload["reply_markup"] = self.keyboard(user)
        try:
            await self.api("sendMessage", payload)
        except Exception as exc:
            LOG.warning("Could not deliver message: %s", type(exc).__name__)

    def remove_source(self, user: int) -> None:
        source = self.last.pop(user, None)
        if source and source.path and source.path.parent == self.cache:
            source.path.unlink(missing_ok=True)

    def purge_cache(self) -> None:
        now = time.monotonic()
        for user, source in list(self.last.items()):
            if user == self.owner:
                continue
            if now - source.stamp > self.cache_ttl or (source.path and not source.path.is_file()):
                self.remove_source(user)
        files = [(user, source) for user, source in self.last.items() if source.path]
        total = sum(source.path.stat().st_size for _, source in files if source.path and source.path.is_file())
        for user, source in sorted(files, key=lambda item: item[1].stamp):
            if total <= self.cache_bytes:
                break
            if user == self.owner:
                continue
            if source.path and source.path.is_file():
                total -= source.path.stat().st_size
            self.remove_source(user)

    def remember(self, user: int, source: Source) -> None:
        self.remove_source(user)
        self.last[user] = source
        self.purge_cache()

    def remember_path(self, user: int, path: Path) -> None:
        self.remove_source(user)
        target = self.cache / f"cached-{user}-{time.time_ns()}{path.suffix.lower()}"
        os.replace(path, target)
        self.last[user] = Source(time.monotonic(), path=target)
        self.purge_cache()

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
                    form.add_field("length", "384")
                return await self.api(m, form, timeout=self.timeout)

        try:
            return await upload(method, field)
        except TelegramError as exc:
            if method in {"sendVideo", "sendAudio"} and exc.code == 400:
                return await upload("sendDocument", "document")
            raise

    async def get_bot_file(self, source: Source, work: Path) -> Path:
        # Official cloud Bot API downloads up to 20 MB. Do not read the whole stream into RAM.
        limit = min(self.max_bytes, 20 * MIB)
        if source.file_size > limit:
            raise MediaError("Telegram bul fayldı ózgertiw ushın júdá úlken. 20 MB-qa shekem fayl jiberiń.")
        info = await self.api("getFile", {"file_id": source.file_id})
        remote = str(info.get("file_path", ""))
        if not remote or int(info.get("file_size") or 0) > limit:
            raise MediaError("Telegram faylı 20 MB sheginnen úlken.")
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
                        raise MediaError("Telegram faylı 20 MB sheginnen úlken.")
                    out.write(chunk)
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
        if isinstance(peer, int) and user not in self.private_users:
            raise MediaError("Jeke Telegram kanal siltemesi tek ruxsatlı paydalanıwshılar ushın.")
        async with self.user_client() as client:
            message = await client.get_messages(peer, msg_id)
            if not message or getattr(message, "empty", False):
                raise MediaError("Telegram jazbası tabılmadı.")
            if getattr(message, "has_protected_content", False) or getattr(message.chat, "has_protected_content", False):
                raise MediaError("Bul jazba saqlawdan qorǵalǵan. Kóshiriwge ruqsat joq.")
            attachment = self.tg_attachment(message)
            if not attachment:
                raise MediaError("Jazbada media joq.")
            if copy_only and self.archive:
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
            downloaded = await client.download_media(message, file_name=str(work) + os.sep, progress=progress)
            if not downloaded:
                raise MediaError("Telegram media yuklanmadi.")
            return checked_file(Path(downloaded), self.max_bytes)

    async def telegram_link(self, user: int, peer: str | int, msg_id: int, work: Path) -> None:
        if isinstance(peer, int) and user not in self.private_users:
            raise MediaError("Jeke kanal siltemesi tek admin/ruxsatlı adamlar ushın.")
        try:
            # forwardMessage returns the media file_id (copyMessage returns only
            # a message ID). Keep attribution and enable subsequent conversion.
            forwarded = await self.api("forwardMessage", {"chat_id": user, "from_chat_id": peer, "message_id": msg_id})
            for field in ("video", "audio", "document", "animation", "voice", "video_note"):
                attachment = forwarded.get(field) or {}
                if attachment.get("file_id"):
                    self.remember(user, Source(time.monotonic(), file_id=attachment["file_id"],
                                               file_size=int(attachment.get("file_size") or 0),
                                               filename=attachment.get("file_name") or "input.bin",
                                               peer=peer, message_id=msg_id))
                    return
            self.remember(user, Source(time.monotonic(), peer=peer, message_id=msg_id))
            return
        except TelegramError as exc:
            if "protected" in exc.detail.lower() or "forwards restricted" in exc.detail.lower():
                raise MediaError("Telegram postini ko‘chirishga ruxsat yo‘q.") from None
            if exc.code not in {400, 403}:
                raise
        path = await self.read_tg(user, peer, msg_id, work, copy_only=True)
        if path:
            await self.send_file(user, path)
            self.remember_path(user, path)
        else:
            self.remember(user, Source(time.monotonic(), peer=peer, message_id=msg_id))

    async def resolve_source(self, user: int, work: Path) -> Path:
        self.purge_cache()
        source = self.last.get(user)
        if not source:
            raise MediaError(self.t(user, "last"))
        if source.path:
            return checked_file(source.path, self.max_bytes)
        if source.file_id:
            if source.file_size <= min(self.max_bytes, 20 * MIB) or source.peer is None:
                return await self.get_bot_file(source, work)
            if not (self.api_id and self.api_hash and self.session_string):
                raise MediaError("Telegram bu faylni qayta ishlash uchun 20 MB dan kichik fayl talab qiladi.", "size")
        if source.peer is not None:
            path = await self.read_tg(user, source.peer, source.message_id, work)
            if path:
                return path
        raise MediaError(self.t(user, "last"))

    async def handle_link(self, user: int, url: str, work: Path, audio: bool = False) -> None:
        tg = parse_telegram(url)
        if tg:
            await self.telegram_link(user, *tg, work)
            if audio:
                await self.transform(user, work, "audio")
            return
        path = await download_web(url, work, max_bytes=self.max_bytes, height=self.height,
                                  seconds=self.duration, timeout=self.timeout,
                                  allowed=self.allowed_domains, audio=audio)
        if audio:
            converted = await convert_media(path, work, "audio", self.max_bytes, self.timeout)
            await self.send_file(user, converted)
            self.remember_path(user, path)
        else:
            await self.send_file(user, path)
            self.remember_path(user, path)

    async def transform(self, user: int, work: Path, kind: str) -> None:
        source = await self.resolve_source(user, work)
        output = await convert_media(source, work, kind, self.max_bytes, self.timeout)
        if kind != "recognize":
            await self.send_file(user, output, kind)
            return
        import importlib.util
        if importlib.util.find_spec("shazamio") is None:
            raise MediaError("Qo‘shiqni tanish uchun requirements-recognition.txt paketlarini o‘rnating.")
        result = work / "song.json"
        await run_bounded([sys.executable, str(ROOT / "recognizer.py"), str(output), str(result)],
                          work, self.max_bytes * 2, min(self.timeout, 90))
        data = read_json(result)
        if not data.get("title"):
            await self.tell(user, self.t(user, "notfound"))
        else:
            await self.tell(user, self.t(user, "recognized").format(title=data["title"], artist=data.get("artist", "")))

    async def run_job(self, user: int, func: Callable[[Path], Awaitable[None]]) -> None:
        try:
            await self.tell(user, self.t(user, "working"))
            with tempfile.TemporaryDirectory(prefix="job-", dir=self.work) as name:
                await asyncio.wait_for(func(Path(name)), timeout=self.timeout + 15)
            await self.tell(user, self.t(user, "done"), keyboard=True)
        except asyncio.CancelledError:
            await self.tell(user, self.t(user, "cancel"), keyboard=True)
        except MediaError as exc:
            LOG.warning("Media job rejected: %s", exc.code)
            await self.tell(user, f"⚠️ {exc}", keyboard=True)
        except TelegramError as exc:
            LOG.warning("Media Telegram API failure: %d", exc.code)
            if exc.code == 413 or "file is too big" in exc.detail.lower():
                await self.tell(user, "⚠️ Telegram fayl hajmini qabul qilmadi. Kichikroq fayl yuboring.", keyboard=True)
            elif exc.code in {400, 403}:
                await self.tell(user, "⚠️ Telegram faylni yuborish yoki olishga ruxsat bermadi. Faylni bevosita yuborib ko‘ring.", keyboard=True)
            else:
                await self.tell(user, self.t(user, "error"), keyboard=True)
        except asyncio.TimeoutError:
            await self.tell(user, "⚠️ Waqıt tamamlandı / Vaqt tugadi.", keyboard=True)
        except Exception as exc:
            # An exception may contain the Telegram URL or session secrets. Log class only.
            LOG.warning("Media job failed: %s", type(exc).__name__)
            await self.tell(user, self.t(user, "error"), keyboard=True)
        finally:
            self.owner = None

    async def start_job(self, user: int, func: Callable[[Path], Awaitable[None]]) -> None:
        if self.task and not self.task.done():
            await self.tell(user, self.t(user, "busy"))
            return
        self.owner = user
        self.task = asyncio.create_task(self.run_job(user, func))

    async def handle(self, update: dict) -> None:
        message = update.get("message") or {}
        chat = message.get("chat") or {}
        if chat.get("type") != "private":
            return
        user = int(chat["id"])
        text = str(message.get("text") or message.get("caption") or "")
        command, _, suffix = text.strip().partition(" ")
        command = command.split("@")[0].lower()
        self.purge_cache()

        if command == "/start":
            await self.tell(user, self.t(user, "welcome"), keyboard=True)
            return
        if command in {"/kaa", "/uz", "/ru"}:
            self.languages[str(user)] = command[1:]
            atomic_json(self.languages_path, self.languages)
            await self.tell(user, self.t(user, "welcome"), keyboard=True)
            return
        if command in {"/language", "/lang"} or any(text == labels[3] for labels in BUTTONS.values()):
            await self.tell(user, self.t(user, "language"))
            return
        if command == "/cancel" or any(text == labels[4] for labels in BUTTONS.values()):
            if self.task and not self.task.done() and self.owner == user:
                self.task.cancel()
            else:
                await self.tell(user, self.t(user, "none"))
            return
        if command in {"/admin", "/status"}:
            if user == self.admin:
                busy = bool(self.task and not self.task.done())
                await self.tell(user, f"SkachatQr Lite\nActive media jobs: {int(busy)}/1\nMax: {self.max_bytes//MIB} MB\nResolution: {self.height}p\nCache: {self.cache_bytes//MIB} MB")
            return

        # Do not replace a source while the owner's conversion is reading from it.
        if self.task and not self.task.done() and self.owner == user:
            await self.tell(user, self.t(user, "busy"))
            return
        for field, extension in [("video", ".mp4"), ("audio", ".mp3"), ("video_note", ".mp4"),
                                 ("voice", ".ogg"), ("animation", ".mp4"), ("document", ".bin")]:
            attachment = message.get(field)
            if attachment and attachment.get("file_id"):
                self.remember(user, Source(time.monotonic(), file_id=attachment["file_id"],
                                           file_size=int(attachment.get("file_size") or 0),
                                           filename=attachment.get("file_name") or ("input" + extension)))
                await self.tell(user, self.t(user, "received"), keyboard=True)
                return
        for kind, index in [("audio", 0), ("note", 1), ("recognize", 2)]:
            if command == "/" + kind or any(text == labels[index] for labels in BUTTONS.values()):
                url = extract_url(suffix) if kind == "audio" else None
                if url:
                    await self.start_job(user, lambda work: self.handle_link(user, url, work, audio=True))
                else:
                    await self.start_job(user, lambda work, k=kind: self.transform(user, work, k))
                return
        url = extract_url(text)
        if url:
            await self.start_job(user, lambda work: self.handle_link(user, url, work))
        elif text:
            await self.tell(user, self.t(user, "welcome"), keyboard=True)

    async def poll(self) -> None:
        identity = await self.api("getMe")
        from media import node_runtime
        import importlib.util
        LOG.info("Bot started: @%s; one job, %d MB / %dp; JS=%s; recognition=%s; Telegram session=%s", identity.get("username"),
                 self.max_bytes // MIB, self.height, bool(node_runtime()),
                 importlib.util.find_spec("shazamio") is not None, bool(self.api_id and self.api_hash and self.session_string))
        await self.api("deleteWebhook", {"drop_pending_updates": False})
        await self.api("setMyCommands", {"commands": [
            {"command": "start", "description": "SkachatQr Lite"},
            {"command": "audio", "description": "Extract audio / Audio olish"},
            {"command": "note", "description": "Video message / Video xabar"},
            {"command": "recognize", "description": "Identify song / Qo‘shiqni tanish"},
            {"command": "language", "description": "Til / Язык"},
            {"command": "cancel", "description": "Cancel / Bekor qilish"},
        ]})
        offset = 0
        try:
            while True:
                try:
                    updates = await self.api("getUpdates", {"offset": offset, "timeout": 25,
                                                            "allowed_updates": ["message"]})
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
            if self.task and not self.task.done():
                self.task.cancel()
                await asyncio.gather(self.task, return_exceptions=True)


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
