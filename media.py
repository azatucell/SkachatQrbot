"""Small, bounded media subprocesses. No Docker or local Bot API required."""
from __future__ import annotations

import asyncio
import contextvars
from contextlib import nullcontext
import json
import ipaddress
import importlib.metadata
import logging
import os
import re
import shutil
import signal
import socket
import sys
from pathlib import Path
from urllib.parse import urlsplit, urljoin, parse_qs

import aiohttp

MIB = 1024 * 1024
DEFAULT_DOMAINS = (
    "youtube.com", "youtu.be", "instagram.com", "tiktok.com",
    "facebook.com", "fb.watch", "vimeo.com", "dailymotion.com", "dai.ly",
    "reddit.com", "redd.it", "x.com", "twitter.com", "soundcloud.com",
    "streamable.com", "twitch.tv", "clips.twitch.tv", "rumble.com", "bilibili.com",
    "b23.tv", "vk.com", "vkvideo.ru", "ok.ru", "archive.org", "bandcamp.com",
)
VIDEO_EXT = {".mp4", ".mov", ".mkv", ".webm", ".m4v", ".avi"}
AUDIO_EXT = {".mp3", ".m4a", ".ogg", ".opus", ".aac", ".wav", ".flac"}


LOG = logging.getLogger("skachatqr.media")
PROGRESS = contextvars.ContextVar("media_progress", default=None)


async def report_progress(stage: str, percent: int | None = None) -> None:
    callback = PROGRESS.get()
    if callback:
        await callback(stage, percent)


def progress_percent(line: str) -> int | None:
    match = re.search(r"SKACHAT_PROGRESS\s*([\d.]+)%", line)
    return max(0, min(100, int(float(match.group(1))))) if match else None


async def probe_media(path: Path, timeout: int = 20) -> dict:
    binary = shutil.which("ffprobe")
    if not binary:
        custom = os.getenv("FFPROBE_PATH", "")
        binary = custom if custom and Path(custom).is_file() else None
    if not binary:
        raise MediaError("FFprobe topilmadi.", "runtime")
    proc = await asyncio.create_subprocess_exec(binary, "-v", "error", "-show_entries",
        "stream=codec_type,codec_name,pix_fmt,width,height,codec_tag_string,r_frame_rate:stream_disposition=attached_pic:format=duration,format_name",
        "-of", "json", str(path), stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL, start_new_session=(os.name == "posix"))
    try:
        output, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        if proc.returncode or len(output) > 131072:
            raise ValueError("probe failure")
        result = json.loads(output)
        streams = result.get("streams", [])
        if not any(s.get("codec_type") in {"video", "audio"} for s in streams):
            raise ValueError("no media")
        return result
    except (ValueError, asyncio.TimeoutError) as exc:
        raise MediaError("Yaroqli audio yoki video topilmadi.", "invalid_media") from exc
    finally:
        if proc.returncode is None:
            await stop_process(proc)


def duration_of(info: dict) -> float:
    try:
        return max(0., float(info.get("format", {}).get("duration") or 0))
    except (TypeError, ValueError):
        return 0.


async def ensure_iphone_video(source: Path, work: Path, max_bytes: int, timeout: int) -> Path:
    info = await probe_media(source)
    video = next((s for s in info["streams"] if s.get("codec_type") == "video"), None)
    if not video:
        return source
    audio = next((s for s in info["streams"] if s.get("codec_type") == "audio"), None)
    compatible_video = (video.get("codec_name") == "h264" and video.get("pix_fmt") == "yuv420p")
    compatible_audio = not audio or audio.get("codec_name") == "aac"
    target = work / "iphone.mp4"
    await report_progress("convert", 0)
    for crf in ([18] if compatible_video else [18, 23, 28]):
        cmd = [ffmpeg_path(), "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
               "-threads", "1", "-filter_threads", "1", "-filter_complex_threads", "1",
               "-i", str(source), "-map", "0:v:0", "-map", "0:a:0?"]
        if compatible_video:
            cmd += ["-c:v", "copy"]
        else:
            cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", str(crf),
                    "-pix_fmt", "yuv420p", "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2"]
        cmd += ["-tag:v", "avc1", "-c:a", "copy" if compatible_audio else "aac",
                "-movflags", "+faststart", "-threads", "1", "-progress", "pipe:1", "-nostats", str(target)]
        try:
            await run_bounded(cmd, work, max_bytes * 3 + 16 * MIB, timeout,
                              duration=duration_of(info))
            checked_file(target, max_bytes)
            out = await probe_media(target)
            v = next(s for s in out["streams"] if s.get("codec_type") == "video")
            a = [s for s in out["streams"] if s.get("codec_type") == "audio"]
            if v.get("codec_name") != "h264" or v.get("pix_fmt") != "yuv420p" or (audio and not a) or any(s.get("codec_name") != "aac" for s in a):
                raise MediaError("iPhone formatini tekshirishdan o‘tmadi.", "conversion")
            await report_progress("convert", 100)
            return target
        except MediaError as exc:
            target.unlink(missing_ok=True)
            if exc.code != "size" or compatible_video or crf == 28:
                raise
    raise MediaError("Video hajmi limitdan oshdi.", "size")


class MediaError(Exception):
    def __init__(self, message: str, code: str = "media_error", *, stage: str = "", reason: str = "", exit_code: int | None = None):
        super().__init__(message)
        self.code = code
        self.stage = stage
        self.reason = reason
        self.exit_code = exit_code
        self.public_ref = ""


def _classify_worker_error(stderr: str, downloader: bool = False) -> MediaError:
    # Classify only; never expose arbitrary subprocess text, URLs, or credentials.
    value = stderr.lower()
    if not downloader:
        return MediaError("Media faylini qayta ishlab bo‘lmadi. Fayl formati yoki audio/video yo‘lakchasini tekshiring.", "conversion")
    # An empty public response is not evidence that the post is definitely private:
    # yt-dlp appends a generic login hint to this particular error.
    if "instagram sent an empty media response" in value:
        return MediaError("Instagram ochiq media ma’lumotini qaytarmadi.", "empty_response")
    if "only available for registered users who follow this account" in value:
        return MediaError("Video faqat ushbu akkaunt obunachilari uchun.", "protected")
    # Anonymous Instagram access throttling is not a missing Python dependency.
    # Do not immediately re-request a platform that is explicitly rate limiting.
    if any(x in value for x in ("exceeded the rate-limit", "rate-limit for accessing", "too many requests", "http error 429")):
        return MediaError("Sayt ochiq havolalarga vaqtincha so‘rov limitini qo‘ydi.", "platform_rate")
    if any(x in value for x in ("sign in to confirm", "not a bot", "login required", "log in", "login to", "authentication required", "cookies are required", "requires authentication", "redirected to the login page", "locked behind the login page")):
        return MediaError("Sayt ushbu serverdan kirishni cheklayapti yoki hisobga kirishni talab qilmoqda. Ruxsatli faylni bevosita botga yuboring.", "platform_auth")
    if any(x in value for x in ("http error 429", "too many requests", "rate limit", "http error 403", "access denied", "forbidden")):
        return MediaError("Sayt serverga vaqtincha ruxsat bermadi. Keyinroq urinib ko‘ring yoki ruxsatli media faylini yuboring.", "platform_block")
    if any(x in value for x in ("po token required","po token is required","requires a po token","please provide a po token","confirm your age","age-restricted")):
        return MediaError("Sayt kirish talabini qo‘ydi.", "platform_auth")
    if any(x in value for x in ("requested format is not available", "no video formats", "no suitable format")):
        return MediaError("Bu sifat mavjud emas. Pastroq sifat sinab ko‘riladi.", "format")
    if any(x in value for x in ("private video", "video is unavailable", "has been removed", "unsupported url", "not found", "copyright", "protected content")):
        return MediaError("Media mavjud emas, yopiq yoki yuklashga ruxsat berilmagan. Ochiq ruxsatli havolani tekshiring.", "unavailable")
    if any(x in value for x in ("max-filesize", "file is larger", "larger than", "file too large")):
        return MediaError("Fayl yuklash limitidan katta.", "size")
    if any(x in value for x in ("timed out", "timeout", "temporary failure", "unable to download", "network is unreachable", "connection reset", "connection refused")):
        return MediaError("Sayt bilan aloqa uzildi. Birozdan keyin qayta urinib ko‘ring.", "network")
    if any(x in value for x in ("javascript runtime", "js runtime", "challenge solving")):
        return MediaError("Sayt media formatini aniqlash uchun JavaScript talab qildi.", "runtime")
    return MediaError("Media tayyorlanmadi. Havola ochiq, ruxsatli va ishlaydigan ekanini tekshiring.", "extractor")


def classify_worker_error(stderr: str, downloader: bool = False) -> MediaError:
    """Keep stable reason identifiers, not arbitrary stdout/stderr with secrets."""
    error = _classify_worker_error(stderr, downloader)
    lower = stderr.lower()
    if downloader and error.code == "empty_response" and "no csrf token set by instagram api" in lower:
        error.reason = "INSTAGRAM_NO_PUBLIC_METADATA"
        return error
    rules = [
        ("INSTAGRAM_EMPTY_RESPONSE", ("instagram sent an empty media response",)),
        ("PRIVATE_FOLLOWERS_ONLY", ("only available for registered users who follow this account",)),
        ("ANONYMOUS_RATE_LIMIT", ("exceeded the rate-limit", "rate-limit for accessing", "rate limit for accessing")),
        ("LOGIN_REDIRECT", ("redirected to the login page", "locked behind the login page")),
        ("BOT_VERIFICATION_REQUIRED", ("sign in to confirm", "not a bot")),
        ("RESTRICTED_VIDEO", ("restricted video", "private video", "confirm your age", "age-restricted")),
        ("PO_TOKEN_REQUIRED", ("po token required","po token is required","requires a po token","please provide a po token")),
        ("LOGIN_REQUIRED", ("login required", "log in", "login to", "requires authentication", "authentication required", "cookies are required")),
        ("HTTP_429", ("http error 429", "too many requests")),
        ("HTTP_403", ("http error 403", "access denied", "forbidden")),
        ("HTTP_404", ("http error 404", "not found")),
        ("FORMAT_UNAVAILABLE", ("requested format is not available", "no video formats", "no suitable format")),
        ("FILE_TOO_LARGE", ("max-filesize", "file is larger", "file too large")),
        ("CONNECTION_RESET", ("connection reset", "connection refused", "network is unreachable")),
        ("TIMEOUT", ("timed out", "timeout")),
        ("UNAVAILABLE", ("video is unavailable", "has been removed", "unsupported url")),
        ("JS_RUNTIME_REQUIRED", ("javascript runtime", "js runtime", "challenge solving")),
        ("INVALID_MEDIA", ("invalid data found", "invalid argument", "moov atom not found")),
        ("NO_AUDIO_STREAM", ("matches no streams", "does not contain any stream")),
        ("DISK_FULL", ("no space left on device",)),
        ("HTTP_500", ("http error 500",)),
        ("YOUTUBE_PLAYER_RESPONSE", ("unable to extract player response", "failed to extract player response", "no player response", "unable to extract initial player response")),
        ("HTTP_400", ("http error 400", "bad request")),
    ]
    error.reason = next((name for name, phrases in rules if any(s in lower for s in phrases)), error.code.upper())
    return error


def node_runtime() -> str | None:
    node = shutil.which("node")
    if node:
        return node
    # The Python hosting image does not ship Node. The binary-only wheel does.
    try:
        dist = importlib.metadata.distribution("nodejs-wheel-binaries")
        for entry in dist.files or ():
            if entry.name in {"node", "node.exe"}:
                candidate = Path(dist.locate_file(entry)).resolve()
                if candidate.is_file() and os.access(candidate, os.X_OK):
                    return str(candidate)
    except importlib.metadata.PackageNotFoundError:
        pass
    return None


def env_int(name: str, default: int, minimum: int, maximum: int) -> int:
    try:
        value = int(os.environ.get(name, str(default)))
    except ValueError:
        raise MediaError(f"{name}: butun son kiriting.") from None
    if not minimum <= value <= maximum:
        raise MediaError(f"{name}: {minimum}–{maximum} oralig‘ida bo‘lishi kerak.")
    return value


def extract_url(text: str) -> str | None:
    match = re.search(r"(?:https?|tg)://[^\s<>\u200b\u200c\u200d\uFEFF]+", text or "", re.I)
    if match:
        return match.group().rstrip(".,);]")
    bare = re.search(r"(?<![\w.@/])(?:(?:www\.)?(?:t\.me|telegram\.me|youtube\.com)|m\.youtube\.com|youtu\.be)/[^\s<>]+",text or "",re.I)
    return "https://"+bare.group().rstrip(".,);]") if bare else None


def parse_shazam_track(url: str) -> int | None:
    """Only public Shazam track identifiers; never follow arbitrary redirects."""
    try:
        p=urlsplit(url)
        if p.scheme!="https" or p.hostname not in {"shazam.com","www.shazam.com"} or p.username or p.password or p.port not in (None,443):
            return None
        match=re.fullmatch(r"/(?:[a-z]{2}(?:-[a-z]{2})?/)?(?:track|song)/([0-9]{1,18})(?:/[^/]+)?/?",p.path,re.I)
        if match and int(match[1])>0:return int(match[1])
    except ValueError:pass
    return None

def public_youtube_ref(url: str) -> str:
    """A public video ID is safe for diagnostics; never retain raw query strings."""
    try:
        parts=urlsplit(url)
        host=(parts.hostname or "").lower().rstrip(".")
        if parts.scheme not in {"http","https"} or parts.username or parts.password or parts.port not in (None,80,443):return ""
        path=[p for p in parts.path.split("/") if p]
        if host=="youtu.be" and len(path)==1:ref=path[0]
        elif host=="youtube.com" or host.endswith(".youtube.com"):
            ref=parse_qs(parts.query).get("v",[""])[0] if parts.path=="/watch" else path[1] if len(path)==2 and path[0] in {"shorts","live","embed"} else ""
        else:return ""
        return ref if re.fullmatch(r"[A-Za-z0-9_-]{11}",ref) else ""
    except ValueError:return ""

def normalize_platform_url(url: str) -> str:
    """Remove only known social share/tracking query strings, not access credentials."""
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower().rstrip(".")
        if parts.scheme not in {"http", "https"} or parts.username or parts.password or parts.port not in (None, 80, 443):
            return url
        youtube_ref=public_youtube_ref(url)
        if youtube_ref:return "https://www.youtube.com/watch?v="+youtube_ref
        if host in {"instagram.com", "www.instagram.com", "m.instagram.com"}:
            match = re.fullmatch(r"/(reel|reels|p|tv)/([A-Za-z0-9_-]+)/?", parts.path)
            if match:
                section = "reel" if match.group(1) == "reels" else match.group(1)
                return f"https://www.instagram.com/{section}/{match.group(2)}/"
        if host in {"www.tiktok.com", "tiktok.com", "m.tiktok.com"}:
            match = re.fullmatch(r"/(@[A-Za-z0-9_.-]+/video/\d+)/?", parts.path)
            if match:
                return "https://www.tiktok.com/" + match.group(1)
        if host in {"vm.tiktok.com", "vt.tiktok.com"} and re.fullmatch(r"/[A-Za-z0-9]+/?", parts.path):
            return f"https://{host}{parts.path}"
    except ValueError:
        pass
    return url


def parse_telegram(url: str) -> tuple[str | int, int] | None:
    try:
        parts = urlsplit(url)
        if parts.username or parts.password:
            return None
        if parts.scheme == "tg":
            params = parse_qs(parts.query)
            post = params.get("post", [""])[0]
            if not post.isdigit() or not 0 < int(post) <= 2147483647:
                return None
            if parts.hostname == "privatepost":
                channel = params.get("channel", [""])[0]
                if re.fullmatch(r"[0-9]{1,13}", channel):
                    return int("-100" + channel), int(post)
            elif parts.hostname == "resolve":
                domain = params.get("domain", [""])[0]
                if re.fullmatch(r"[A-Za-z0-9_]{1,64}", domain):
                    return "@" + domain, int(post)
            return None
        if parts.scheme not in {"http", "https"} or parts.hostname not in {"t.me", "telegram.me", "www.t.me", "www.telegram.me"} or parts.port not in (None, 80, 443):
            return None
        segments = [s for s in parts.path.split("/") if s]
        if segments and segments[0] == "s":
            segments.pop(0)
        if not segments or not segments[-1].isdigit() or not 0 < int(segments[-1]) <= 2147483647:
            return None
        if len(segments) in (3, 4) and segments[0] == "c" and re.fullmatch(r"[0-9]{1,13}", segments[1]) and all(x.isdigit() for x in segments[2:]):
            return int("-100" + segments[1]), int(segments[-1])
        if len(segments) in (2, 3) and segments[0] != "c" and re.fullmatch(r"[A-Za-z0-9_]{1,64}", segments[0]) and all(x.isdigit() for x in segments[1:]):
            return "@" + segments[0], int(segments[-1])
    except (ValueError, OverflowError):
        pass
    return None


async def validate_web_url(url: str, allowed: tuple[str, ...] = DEFAULT_DOMAINS) -> str:
    """Accept public URLs on supported domains; reject local network and credential URLs."""
    try:
        p = urlsplit(url)
        host = (p.hostname or "").rstrip(".").lower()
        port = p.port
    except ValueError:
        raise MediaError("Silteme / havola noto‘g‘ri.") from None
    if p.scheme not in {"http", "https"} or not host or p.username or p.password or port not in (None, 80, 443):
        raise MediaError("Faqat oddiy ochiq HTTP/HTTPS siltemeler.")
    if not any(host == d or host.endswith("." + d) for d in allowed):
        raise MediaError("Bul sayt qollap-quwatlanbaydı / Bu saytga hozircha ruxsat yo‘q.")
    try:
        records = await asyncio.wait_for(
            asyncio.get_running_loop().getaddrinfo(host, port or 443, type=socket.SOCK_STREAM),
            timeout=8,
        )
        if not records or any(not ipaddress.ip_address(item[4][0].split("%")[0]).is_global for item in records):
            raise MediaError("Jeke tarmaq siltemelerine ruqsat joq.")
    except (OSError, asyncio.TimeoutError) as exc:
        raise MediaError("Saytqa ulanıp bolmadı / Saytga ulanib bo‘lmadi.") from exc
    return url


def directory_size(root: Path) -> int:
    total = 0
    for path in root.rglob("*"):
        try:
            if path.is_file() and not path.is_symlink():
                total += path.stat().st_size
        except OSError:
            pass
    return total


def ffmpeg_path() -> str:
    custom = os.getenv("FFMPEG_PATH", "").strip()
    if custom:
        return custom
    system = shutil.which("ffmpeg")
    if system:
        return system
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except (ImportError, RuntimeError) as exc:
        raise MediaError("FFmpeg tabılmadı. requirements.txt ornatiń.") from exc


async def stop_process(process: asyncio.subprocess.Process) -> None:
    if process.returncode is not None:
        return
    try:
        if os.name == "posix":
            os.killpg(process.pid, signal.SIGKILL)
        else:
            process.kill()
    except ProcessLookupError:
        pass
    await process.wait()


async def run_bounded(args: list[str], work: Path, limit: int, timeout: int, *, duration: float = 0,
                      stdout_path: Path | None = None, stage: str = "worker") -> None:
    """Kill the complete child process group on timeout, cancellation, or disk overflow."""
    error_log = work / "worker.stderr"
    if stage == "worker":
        stage = "platform_download" if "yt_dlp" in args[:4] else ("recognition" if any("recognizer.py" in a for a in args[:3]) else "convert")
    with error_log.open("wb") as log, (stdout_path.open("wb") if stdout_path else nullcontext(None)) as captured:
        if stdout_path:
            stdout_path.chmod(0o600)
        proc = await asyncio.create_subprocess_exec(
            *args, cwd=str(work), stdin=asyncio.subprocess.DEVNULL,
            stdout=captured if captured else asyncio.subprocess.PIPE, stderr=log,
            start_new_session=(os.name == "posix"),
        )
        async def read_progress():
            while True:
                line = await proc.stdout.readline()
                if not line:
                    break
                value = line.decode("utf-8", errors="ignore").strip()
                percent = progress_percent(value)
                if percent is not None:
                    await report_progress("download", percent)
                elif duration > 0 and value.startswith("out_time_us="):
                    try:
                        await report_progress("convert", min(99, int(int(value.split("=", 1)[1]) / (duration * 1000000) * 100)))
                    except ValueError:
                        pass
        reader = asyncio.create_task(read_progress()) if proc.stdout else None
        waiter = asyncio.create_task(proc.wait())
        began = asyncio.get_running_loop().time()
        try:
            while not waiter.done():
                try:
                    await asyncio.wait_for(asyncio.shield(waiter), timeout=0.5)
                except asyncio.TimeoutError:
                    pass
                if directory_size(work) > limit:
                    raise MediaError("Fayl juda katta / Fayl júdá úlken.", "size")
                if asyncio.get_running_loop().time() - began > timeout:
                    raise MediaError("Yuklash vaqti tugadi / Waqıt tamamlandı.", "timeout")
            if proc.returncode:
                log.flush()
                with error_log.open("rb") as recorded:
                    recorded.seek(max(0, error_log.stat().st_size - 16384))
                    stderr = recorded.read().decode("utf-8", errors="replace")
                # yt-dlp warnings may mention a login even when the actual fatal
                # failure is a separate merge/network issue. Classify fatal lines first.
                fatal = "\n".join(line for line in stderr.splitlines() if "ERROR:" in line.upper())
                error = classify_worker_error(fatal or stderr, "yt_dlp" in args[:4])
                error.stage, error.exit_code = stage, proc.returncode
                LOG.warning("%s failed: %s / %s (exit %s)", stage, error.code, error.reason, proc.returncode)
                raise error
        except MediaError as exc:
            if not exc.stage:
                exc.stage = stage
            raise
        finally:
            if not waiter.done():
                await stop_process(proc)
                await waiter
            if reader:
                reader.cancel()
                await asyncio.gather(reader, return_exceptions=True)
    error_log.unlink(missing_ok=True)


def checked_file(path: Path, max_bytes: int) -> Path:
    if not path.is_file() or path.is_symlink() or not 0 < path.stat().st_size <= max_bytes:
        if path.is_file() and not path.is_symlink() and path.stat().st_size > max_bytes:
            raise MediaError("Fayl juda katta / Fayl júdá úlken.", "size")
        raise MediaError("Fayl tabılmadı / Fayl topilmadi.", "missing")
    return path


def direct_format(height: int, max_bytes: int | None = None) -> str:
    # Prefer compatible progressive streams with both audio and video; never
    # accidentally return only audio for a video request.
    cap = f"[filesize<=?{max_bytes}][filesize_approx<=?{max_bytes}]" if max_bytes else ""
    restriction = f"[height<={height}]{cap}"
    return (
        f"bestvideo{restriction}[ext=mp4][vcodec^=avc1]+bestaudio[ext=m4a]{cap}/"
        f"best{restriction}[ext=mp4][vcodec^=avc1][acodec!=none]/"
        f"best{restriction}/bestvideo{restriction}+bestaudio{cap}/"
        f"best[height<=?{height}]{cap}[vcodec!=?none][acodec!=?none]/bestvideo{restriction}[acodec=none]"
    )


def ffmpeg_merge_args(work: Path) -> list[str]:
    binary = Path(shutil.which(ffmpeg_path()) or ffmpeg_path()).resolve()
    # Bundled imageio-ffmpeg has a versioned filename. Give yt-dlp a canonical binary name.
    if binary.name not in {"ffmpeg", "ffmpeg.exe"} and os.name == "posix":
        link = work / "ffmpeg"
        if not link.exists():
            link.symlink_to(binary)
        binary = link
    return ["--ffmpeg-location", str(binary), "--postprocessor-args", "Merger+ffmpeg_o:-threads 1"]


def direct_target(url: str) -> str:
    try:
        p = urlsplit(url)
        host = p.hostname or ""
        if p.scheme not in {"http", "https"} or not host or p.username or p.password or p.port not in (None, 80, 443):
            raise ValueError
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            address = None
        if address is not None and not address.is_global:
            raise ValueError
        if host.lower().rstrip(".") in {"localhost", "localhost.localdomain"} or host.lower().endswith(".local"):
            raise ValueError
        return host
    except ValueError as exc:
        raise MediaError("Ochiq HTTP/HTTPS media havolasi kerak.", "invalid_url") from exc


class PublicResolver(aiohttp.abc.AbstractResolver):
    """Resolve at connection time and refuse any local, private, or special IP."""
    async def resolve(self, host, port=0, family=socket.AF_UNSPEC):
        rows = await asyncio.wait_for(asyncio.get_running_loop().getaddrinfo(
            host, port, family=family, type=socket.SOCK_STREAM), 8)
        resolved = []
        for af, _type, proto, _name, sockaddr in rows:
            ip = sockaddr[0].split("%")[0]
            if not ipaddress.ip_address(ip).is_global:
                raise OSError("Private network address denied")
            resolved.append({"hostname":host,"host":ip,"port":sockaddr[1],
                             "family":af,"proto":proto,"flags":socket.AI_NUMERICHOST})
        return resolved

    async def close(self):
        pass


async def download_direct(url: str, work: Path, *, max_bytes: int, seconds: int, timeout: int) -> Path:
    """Super Download: public direct video/audio files, with checked redirects and streaming."""
    connector = aiohttp.TCPConnector(resolver=PublicResolver(), limit=1, use_dns_cache=False)
    try:
        async with aiohttp.ClientSession(connector=connector, trust_env=False,
                timeout=aiohttp.ClientTimeout(total=timeout, sock_connect=12, sock_read=30),
                auto_decompress=False) as session:
            for _ in range(5):
                direct_target(url)
                async with session.get(url, allow_redirects=False, headers={"Accept-Encoding":"identity"}) as response:
                    if response.status in {301, 302, 303, 307, 308}:
                        location = response.headers.get("Location")
                        if not location:
                            break
                        url = urljoin(url, location)
                        continue
                    if response.status != 200:
                        raise MediaError("Media server ruxsat bermadi.", "platform_block")
                    mime = response.headers.get("Content-Type", "").split(";")[0].lower()
                    suffix = Path(urlsplit(url).path).suffix.lower()
                    if not (mime.startswith(("video/", "audio/")) or (mime == "application/octet-stream" and suffix in VIDEO_EXT | AUDIO_EXT)):
                        raise MediaError("Bu sahifa to‘g‘ridan-to‘g‘ri media fayli emas.", "unsupported")
                    if suffix not in VIDEO_EXT | AUDIO_EXT:
                        suffix = ".mp4" if mime.startswith("video/") else ".mp3" if mime == "audio/mpeg" else ".bin"
                    expected = response.content_length or 0
                    if expected > max_bytes:
                        raise MediaError("Fayl juda katta.", "size")
                    target = work / ("direct" + suffix)
                    total = 0
                    await report_progress("download", 0)
                    with target.open("wb") as out:
                        async for chunk in response.content.iter_chunked(65536):
                            total += len(chunk)
                            if total > max_bytes:
                                raise MediaError("Fayl juda katta.", "size")
                            out.write(chunk)
                            if expected:
                                await report_progress("download", min(99, int(total/expected*100)))
                    if expected and expected != total:
                        raise MediaError("Fayl to‘liq kelmadi.", "invalid_media")
                    checked_file(target, max_bytes)
                    info = await probe_media(target)
                    if duration_of(info) > seconds:
                        raise MediaError("Media davomiyligi limitdan katta.", "size")
                    await report_progress("download", 100)
                    return target
    except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as exc:
        raise MediaError("Media serveriga xavfsiz ulanib bo‘lmadi.", "network") from exc
    raise MediaError("Media yo‘naltirish limiti oshdi.", "invalid_url")


def public_instagram_ref(url: str) -> str:
    # A short public post code identifies the failed request without query strings,
    # signed URLs, account credentials or long private access identifiers.
    try:
        p=urlsplit(url)
        if (p.hostname or "").lower().rstrip(".") in {"instagram.com","www.instagram.com","m.instagram.com"}:
            match=re.fullmatch(r"/(?:reel|p|tv)/([A-Za-z0-9_-]{1,28})/?",p.path)
            return match.group(1) if match else ""
    except ValueError:
        pass
    return ""


def is_instagram_post(url: str) -> bool:
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower().rstrip(".")
        # Include shared/redirected public post URLs, not just canonical reels.
        # The metadata validator still rejects non-video/private/DRM results.
        return host in {"instagram.com", "www.instagram.com", "m.instagram.com"} and bool(parts.path.strip("/")) and not parts.path.startswith(("/accounts/", "/direct/"))
    except ValueError:
        return False


def validate_public_instagram_info(info: dict) -> None:
    """Accept only a single publicly accessible Instagram media result.
    Never authenticate or use this path for gated, private, paid or DRM media."""
    if info.get("extractor_key") != "Instagram" or info.get("_type") not in (None, "video"):
        raise MediaError("Bu havolada bitta Instagram videosi topilmadi.", "unsupported")
    if info.get("availability") not in (None, "public", "unlisted") or info.get("has_drm") or info.get("is_live"):
        raise MediaError("Media yopiq, himoyalangan yoki jonli.", "protected")
    streams = info.get("requested_formats") or [info]
    if not streams or len(streams) > 2:
        raise MediaError("Instagram formati aniqlanmadi.", "format")
    for stream in streams:
        if stream.get("has_drm"):
            raise MediaError("Media himoyalangan.", "protected")
        try:
            u = urlsplit(stream.get("url") or "")
            host = (u.hostname or "").lower()
            if u.scheme != "https" or u.username or u.password or u.port not in (None, 443) or not (
                host.endswith(".cdninstagram.com") or host.endswith(".fbcdn.net")
            ):
                raise ValueError
        except ValueError as exc:
            raise MediaError("Instagram ochiq CDN formati aniqlanmadi.", "format") from exc


async def extract_instagram_info(url: str, attempt: Path, selector: str, seconds: int, timeout: int) -> Path:
    """Fetch public metadata exactly once, then pass it to yt-dlp's supported
    --load-info-json mode. This avoids performing the extractor twice.
    No cookies, account sessions, private media, or external provider."""
    path = attempt / "public-info.json"
    cmd = [sys.executable, "-m", "yt_dlp", "--ignore-config", "--simulate", "--dump-single-json",
           "--no-playlist", "--no-cache-dir", "--socket-timeout", "20", "--retries", "1",
           "--extractor-retries", "1", "--match-filter", f"!is_live & duration <=? {seconds}",
           "--format", selector, "--output", str(attempt / "media.%(ext)s"), "--", url]
    await report_progress("instagram_metadata", None)
    await run_bounded(cmd, attempt, 4 * MIB, min(70, timeout), stdout_path=path, stage="instagram_metadata")
    try:
        info = json.loads(path.read_text(encoding="utf-8"))
        validate_public_instagram_info(info)
    except (OSError, ValueError, TypeError) as exc:
        raise MediaError("Instagram media ma’lumotlarini tekshirib bo‘lmadi.", "format") from exc
    LOG.info("Instagram public metadata selected; starting media transfer")
    await report_progress("instagram_transfer", 0)
    return path


async def download_web(url: str, work: Path, *, max_bytes: int, height: int, seconds: int,
                       timeout: int, allowed: tuple[str, ...], audio: bool = False) -> Path:
    direct_target(url)
    url = normalize_platform_url(url)
    host = direct_target(url).lower().rstrip(".")
    if not any(host == d or host.endswith("." + d) for d in allowed):
        return await download_direct(url, work, max_bytes=max_bytes, seconds=seconds, timeout=timeout)
    await validate_web_url(url, allowed)
    audio_only = any(host == domain or host.endswith("." + domain) for domain in ("soundcloud.com", "bandcamp.com"))
    audio = audio or audio_only or Path(urlsplit(url).path).suffix.lower() in AUDIO_EXT
    heights = [height] if audio else list(dict.fromkeys([height, min(height, 720), min(height, 480), min(height, 360), min(height, 240), min(height, 144)]))
    deadline = asyncio.get_running_loop().time() + timeout
    node = node_runtime()
    last_error = None
    network_retries = 0
    for index, quality in enumerate(heights):
        remaining = deadline - asyncio.get_running_loop().time()
        if remaining <= 1:
            raise MediaError("Yuklash vaqti tugadi.", "timeout")
        attempt = work / f"download-{index}"
        attempt.mkdir()
        selector = ("bestaudio[ext=m4a]/bestaudio/best" if audio else direct_format(quality, max_bytes))
        cmd = [
            sys.executable, "-m", "yt_dlp", "--ignore-config", "--no-playlist",
            "--no-cache-dir", "--progress", "--newline", "--progress-template", "download:SKACHAT_PROGRESS %(progress._percent_str)s", "--quiet",
            "--socket-timeout", "25", "--retries", "2", "--fragment-retries", "2",
            "--extractor-retries", "2", "--concurrent-fragments", "1",
            "--max-filesize", str(max_bytes),
            "--match-filter", f"!is_live & duration <=? {seconds}",
            "--format", selector, "--output", str(attempt / "media.%(ext)s"),
            "--merge-output-format", "mp4", *ffmpeg_merge_args(attempt),
        ]
        if node:
            cmd += ["--js-runtimes", f"node:{node}"]
        host = (urlsplit(url).hostname or "").lower()
        if host == "youtu.be" or host == "youtube.com" or host.endswith(".youtube.com"):
            cmd += ["--force-ipv4"]
            cookies = os.getenv("YOUTUBE_COOKIES_FILE","").strip()
            if cookies and public_youtube_ref(url) and Path(cookies).is_absolute() and Path(cookies).is_file():
                # Give yt-dlp a private disposable copy so it cannot overwrite the original.
                jar = attempt / "youtube.cookies"
                with jar.open("xb") as out, open(cookies,"rb") as src:
                    jar.chmod(0o600)
                    shutil.copyfileobj(src,out)
                cmd += ["--cookies",str(jar)]
        await report_progress("download", 0)
        try:
            public_info = None
            if is_instagram_post(url):
                public_info = await extract_instagram_info(url, attempt, selector, seconds, max(1,int(remaining)))
                cmd += ["--load-info-json", str(public_info)]
            else:
                cmd += ["--", url]
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 1:
                raise MediaError("Yuklash vaqti tugadi.", "timeout")
            if public_info:
                await run_bounded(cmd, attempt, max_bytes * 3 + 8 * MIB, max(1, int(remaining)), stage="instagram_transfer")
            else:
                await run_bounded(cmd, attempt, max_bytes * 3 + 8 * MIB, max(1, int(remaining)))
            if public_info:
                public_info.unlink(missing_ok=True)
            candidates = [
                p for p in attempt.glob("media.*") if p.suffix.lower() not in {".part", ".ytdl", ".json"}
                and not p.name.endswith(".temp.mp4") and p.is_file()
            ]
            if len(candidates) != 1:
                raise MediaError("Media topilmadi: fayl hajmi, davomiyligi yoki sifat limiti oshgan bo‘lishi mumkin.", "size")
            result = checked_file(candidates[0], max_bytes)
            await report_progress("download", 100)
            return result
        except MediaError as exc:
            exc.public_ref = public_instagram_ref(url) or public_youtube_ref(url)
            last_error = exc
            shutil.rmtree(attempt, ignore_errors=True)
            # One bounded retry for a network interruption or a non-gated empty
            # public response. Authentication and explicit access blocks are not retried.
            if (exc.code == "network" or (exc.code == "empty_response" and exc.reason != "INSTAGRAM_NO_PUBLIC_METADATA") or (public_youtube_ref(url) and exc.code=="extractor" and exc.reason in {"EXTRACTOR","YOUTUBE_PLAYER_RESPONSE","HTTP_400"})) and network_retries == 0 and deadline - asyncio.get_running_loop().time() > 25:
                network_retries += 1
                heights.insert(index + 1, quality)
                LOG.info("Retrying once after transient %s", exc.code)
                await asyncio.sleep(2)
                continue
            # Reduce quality only for size/format failures.
            if exc.code not in {"size", "format"} or index == len(heights) - 1:
                raise
            LOG.info("Retrying media at lower quality after %s", exc.code)
    if last_error:
        raise last_error
    raise MediaError("Media topilmadi.", "missing")


async def convert_media(source: Path, work: Path, kind: str, max_bytes: int, timeout: int, *, sample_start: float = 0, sample_index: int = 0) -> Path:
    # Both decoder and encoder plus filter chains are single-threaded.
    info = await probe_media(source)
    streams = info["streams"]
    if kind in {"audio", "recognize", "song_sample"} and not any(s.get("codec_type") == "audio" for s in streams):
        raise MediaError("Audio yo‘li mavjud emas.", "no_audio")
    if kind == "note" and not any(s.get("codec_type") == "video" for s in streams):
        raise MediaError("Video yo‘li mavjud emas.", "no_video")
    await report_progress("convert", 0)
    command = [ffmpeg_path(), "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
               "-threads", "1", "-filter_threads", "1", "-filter_complex_threads", "1",
               "-i", str(source)]
    if kind in {"recognize","song_sample"} and sample_start > 0:
        command[-2:-2] = ["-ss", str(sample_start)]
    if kind == "audio":
        target = work / "audio.mp3"
        args = ["-vn", "-c:a", "libmp3lame", "-q:a", "2"]
    elif kind == "song_sample":
        target = work / "song_sample.mp3"
        args = ["-t", "12", "-vn", "-c:a", "libmp3lame", "-q:a", "2"]
    elif kind == "note":
        target = work / "note.mp4"
        args = ["-t", "60", "-vf", "crop=min(iw\\,ih):min(iw\\,ih),scale=480:480,setsar=1,fps=30",
                "-map", "0:v:0", "-map", "0:a:0?", "-c:v", "libx264", "-preset", "ultrafast",
                "-crf", "25", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart"]
    elif kind == "recognize":
        target = work / f"sample-{sample_index}.wav"
        args = ["-t", "12", "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le"]
    else:
        raise ValueError("unknown conversion")
    duration = duration_of(info)
    if kind == "note": duration = min(60, duration)
    if kind in {"recognize","song_sample"}: duration = min(12, max(0, duration - sample_start))
    await run_bounded(command + args + ["-threads", "1", "-progress", "pipe:1", "-nostats", str(target)], work, max_bytes * 3 + 8 * MIB, timeout, duration=duration)
    result = checked_file(target, max_bytes)
    await probe_media(result)
    await report_progress("convert", 100)
    return result


