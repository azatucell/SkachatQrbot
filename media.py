"""Small, bounded media subprocesses. No Docker or local Bot API required."""
from __future__ import annotations

import asyncio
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
from urllib.parse import urlsplit

MIB = 1024 * 1024
DEFAULT_DOMAINS = (
    "youtube.com", "youtu.be", "instagram.com", "tiktok.com",
    "facebook.com", "fb.watch", "vimeo.com", "dailymotion.com", "dai.ly",
    "reddit.com", "redd.it", "x.com", "twitter.com", "soundcloud.com",
)
VIDEO_EXT = {".mp4", ".mov", ".mkv", ".webm", ".m4v", ".avi"}
AUDIO_EXT = {".mp3", ".m4a", ".ogg", ".opus", ".aac", ".wav", ".flac"}


LOG = logging.getLogger("skachatqr.media")


class MediaError(Exception):
    def __init__(self, message: str, code: str = "media_error"):
        super().__init__(message)
        self.code = code


def classify_worker_error(stderr: str, downloader: bool = False) -> MediaError:
    # Classify only; never expose arbitrary subprocess text, URLs, or credentials.
    value = stderr.lower()
    if not downloader:
        return MediaError("Media faylini qayta ishlab bo‘lmadi. Fayl formati yoki audio/video yo‘lakchasini tekshiring.", "conversion")
    if any(x in value for x in ("sign in to confirm", "not a bot", "login required", "log in", "login to", "authentication required", "cookies are required", "requires authentication")):
        return MediaError("Sayt ushbu serverdan kirishni cheklayapti yoki hisobga kirishni talab qilmoqda. Ruxsatli faylni bevosita botga yuboring.", "platform_auth")
    if any(x in value for x in ("http error 429", "too many requests", "rate limit", "http error 403", "access denied", "forbidden")):
        return MediaError("Sayt serverga vaqtincha ruxsat bermadi. Keyinroq urinib ko‘ring yoki ruxsatli media faylini yuboring.", "platform_block")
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
    match = re.search(r"https?://[^\s<>]+", text or "", re.I)
    return match.group().rstrip(".,);]") if match else None


def parse_telegram(url: str) -> tuple[str | int, int] | None:
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    if parts.scheme not in {"http", "https"} or parts.hostname not in {"t.me", "telegram.me", "www.t.me"}:
        return None
    segments = [s for s in parts.path.split("/") if s]
    if segments and segments[0] == "s":
        segments.pop(0)
    if len(segments) == 3 and segments[0] == "c" and segments[1].isdigit() and segments[2].isdigit():
        return int("-100" + segments[1]), int(segments[2])
    if len(segments) == 2 and re.fullmatch(r"[A-Za-z0-9_]{1,64}", segments[0]) and segments[1].isdigit():
        return "@" + segments[0], int(segments[1])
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


async def run_bounded(args: list[str], work: Path, limit: int, timeout: int) -> None:
    """Kill the complete child process group on timeout, cancellation, or disk overflow."""
    error_log = work / "worker.stderr"
    with error_log.open("wb") as log:
        proc = await asyncio.create_subprocess_exec(
            *args, cwd=str(work), stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.DEVNULL, stderr=log,
            start_new_session=(os.name == "posix"),
        )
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
                error = classify_worker_error(stderr, "yt_dlp" in args[:4])
                LOG.warning("Worker failed: %s (exit %s)", error.code, proc.returncode)
                raise error
        finally:
            if not waiter.done():
                await stop_process(proc)
                await waiter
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
        f"best{restriction}[ext=mp4][vcodec^=avc1][acodec!=none]/"
        f"bestvideo{restriction}[ext=mp4][vcodec^=avc1]+bestaudio[ext=m4a]{cap}/"
        f"best{restriction}/bestvideo{restriction}+bestaudio{cap}/"
        f"best[height<=?{height}]{cap}[vcodec!=?none][acodec!=?none]"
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


async def download_web(url: str, work: Path, *, max_bytes: int, height: int, seconds: int,
                       timeout: int, allowed: tuple[str, ...], audio: bool = False) -> Path:
    await validate_web_url(url, allowed)
    heights = [height] if audio else list(dict.fromkeys([height, min(height, 360), min(height, 240), min(height, 144)]))
    deadline = asyncio.get_running_loop().time() + timeout
    node = node_runtime()
    last_error = None
    for index, quality in enumerate(heights):
        remaining = deadline - asyncio.get_running_loop().time()
        if remaining <= 1:
            raise MediaError("Yuklash vaqti tugadi.", "timeout")
        attempt = work / f"download-{index}"
        attempt.mkdir()
        selector = ("bestaudio[ext=m4a]/bestaudio/best" if audio else direct_format(quality, max_bytes))
        cmd = [
            sys.executable, "-m", "yt_dlp", "--ignore-config", "--no-playlist",
            "--no-cache-dir", "--no-progress", "--quiet",
            "--socket-timeout", "20", "--retries", "1", "--fragment-retries", "1",
            "--extractor-retries", "1", "--concurrent-fragments", "1",
            "--max-filesize", str(max_bytes),
            "--match-filter", f"!is_live & duration <=? {seconds}",
            "--format", selector, "--output", str(attempt / "media.%(ext)s"),
            "--merge-output-format", "mp4", *ffmpeg_merge_args(attempt),
        ]
        if node:
            cmd += ["--js-runtimes", f"node:{node}"]
        cmd += ["--", url]
        try:
            await run_bounded(cmd, attempt, max_bytes * 3 + 8 * MIB, max(1, int(remaining)))
            candidates = [
                p for p in attempt.glob("media.*") if p.suffix.lower() not in {".part", ".ytdl", ".json"}
                and not p.name.endswith(".temp.mp4") and p.is_file()
            ]
            if len(candidates) != 1:
                raise MediaError("Media topilmadi: fayl hajmi, davomiyligi yoki sifat limiti oshgan bo‘lishi mumkin.", "size")
            return checked_file(candidates[0], max_bytes)
        except MediaError as exc:
            last_error = exc
            shutil.rmtree(attempt, ignore_errors=True)
            # Reduce quality only for size/format failures. Never repeatedly hit
            # a site that expressly denies access or requires authentication.
            if exc.code not in {"size", "format"} or index == len(heights) - 1:
                raise
            LOG.info("Retrying media at lower quality after %s", exc.code)
    if last_error:
        raise last_error
    raise MediaError("Media topilmadi.", "missing")


async def convert_media(source: Path, work: Path, kind: str, max_bytes: int, timeout: int) -> Path:
    # Both decoder and encoder plus filter chains are single-threaded.
    command = [ffmpeg_path(), "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
               "-threads", "1", "-filter_threads", "1", "-filter_complex_threads", "1",
               "-i", str(source)]
    if kind == "audio":
        target = work / "audio.mp3"
        args = ["-vn", "-c:a", "libmp3lame", "-b:a", "128k"]
    elif kind == "note":
        target = work / "note.mp4"
        args = ["-t", "60", "-vf", "crop=min(iw\\,ih):min(iw\\,ih),scale=384:384,setsar=1",
                "-map", "0:v:0", "-map", "0:a:0?", "-c:v", "libx264", "-preset", "ultrafast",
                "-crf", "25", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart"]
    elif kind == "recognize":
        target = work / "sample.wav"
        args = ["-t", "15", "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le"]
    else:
        raise ValueError("unknown conversion")
    await run_bounded(command + args + ["-threads", "1", str(target)], work, max_bytes * 2 + 8 * MIB, timeout)
    return checked_file(target, max_bytes)

