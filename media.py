"""Small, bounded media subprocesses. No Docker or local Bot API required."""
from __future__ import annotations

import asyncio
import ipaddress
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


class MediaError(Exception):
    pass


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
                    raise MediaError("Fayl juda katta / Fayl júdá úlken.")
                if asyncio.get_running_loop().time() - began > timeout:
                    raise MediaError("Yuklash vaqti tugadi / Waqıt tamamlandı.")
            if proc.returncode:
                # Do not expose URLs/tokens, subprocess output or internal host paths to users.
                raise MediaError("Media tayyorlanmadi. Havola ochiq va ishlaydigan ekanini tekshiring.")
        finally:
            if not waiter.done():
                await stop_process(proc)
                await waiter
    error_log.unlink(missing_ok=True)


def checked_file(path: Path, max_bytes: int) -> Path:
    if not path.is_file() or path.is_symlink() or not 0 < path.stat().st_size <= max_bytes:
        raise MediaError("Fayl tabılmadı yamasa shekten úlken / Fayl mavjud emas yoki katta.")
    return path


def direct_format(height: int) -> str:
    # Prefer one progressive H.264 MP4 stream; only merge if necessary.
    return (
        f"best[height<={height}][ext=mp4][vcodec^=avc1][acodec!=none]/"
        f"bestvideo[height<={height}][ext=mp4][vcodec^=avc1]+bestaudio[ext=m4a]/"
        f"best[height<={height}]/bestvideo[height<={height}]+bestaudio/best[height<=?{height}]/bestaudio"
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
    selector = "bestaudio[ext=m4a]/bestaudio/best" if audio else direct_format(height)
    cmd = [
        sys.executable, "-m", "yt_dlp", "--ignore-config", "--no-playlist",
        "--no-cache-dir", "--no-progress", "--no-warnings", "--quiet",
        "--socket-timeout", "20", "--retries", "1", "--fragment-retries", "1",
        "--extractor-retries", "1", "--concurrent-fragments", "1",
        "--max-filesize", str(max_bytes),
        "--match-filter", f"!is_live & duration <=? {seconds}",
        "--format", selector, "--output", str(work / "media.%(ext)s"),
        "--merge-output-format", "mp4", *ffmpeg_merge_args(work),
    ]
    if shutil.which("node"):
        cmd += ["--js-runtimes", "node"]
    cmd += ["--", url]
    await run_bounded(cmd, work, max_bytes * 3 + 8 * MIB, timeout)
    candidates = [
        p for p in work.glob("media.*") if p.suffix.lower() not in {".part", ".ytdl", ".json"}
        and not p.name.endswith(".temp.mp4") and p.is_file()
    ]
    if len(candidates) != 1:
        raise MediaError("To‘liq media fayli topilmadi. Boshqa havolani sinab ko‘ring.")
    return checked_file(candidates[0], max_bytes)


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

