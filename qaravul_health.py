"""Bounded on-host checks; never download or publish user media."""
from __future__ import annotations

import importlib.util
import os
import shutil
import sqlite3
import subprocess
import tempfile
import time
from pathlib import Path

INTERVAL = 900
MODULES = {"SkachatQr": ("yt_dlp", "pyrogram", "imageio_ffmpeg"),
           "KinoZoneQR": ("sqlite3",)}
def ffmpeg_binary(name):
    binary = shutil.which("ffmpeg")
    if binary or name == "KinoZoneQR":
        return binary
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except (ImportError, RuntimeError):
        return None

def media_smoke(name, data):
    """Encode and decode a synthetic silent half-second clip, one worker."""
    ffmpeg = ffmpeg_binary(name)
    if not ffmpeg:
        return "FFMPEG_MISSING"
    with tempfile.TemporaryDirectory(prefix="qaravul-health-", dir=data) as folder:
        file = Path(folder)/"synthetic.mp4"
        subprocess.run([ffmpeg,"-nostdin","-v","error","-f","lavfi","-i",
                        "color=c=blue:s=64x64:r=8:d=0.5","-an","-c:v","libx264",
                        "-threads","1","-pix_fmt","yuv420p","-y",str(file)],
                       stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=12,check=True)
        if file.stat().st_size < 100:
            return "EMPTY_OUTPUT"
        subprocess.run([ffmpeg,"-nostdin","-v","error","-threads","1","-i",str(file),
                        "-frames:v","1","-f","null","-"],stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL,timeout=12,check=True)
        if name == "KinoZoneQR":
            probe = shutil.which("ffprobe")
            if not probe:
                return "FFPROBE_MISSING"
            value = subprocess.check_output([probe,"-v","error","-select_streams","v:0",
                "-show_entries","stream=codec_name","-of","default=nw=1:nk=1",str(file)],
                timeout=8,stderr=subprocess.DEVNULL,text=True).strip()
            if value != "h264":
                return "CODEC_MISMATCH"
    return "ok"

def busy(name, data):
    if name == "SkachatQr":
        return any((data/"lite_work").glob("job-*"))
    try:
        db=Path(os.getenv("DB_PATH") or str(data/"kinozoneqr.sqlite3")).resolve()
        with sqlite3.connect(db.as_uri()+"?mode=ro",uri=True,timeout=1) as conn:
            active=conn.execute("SELECT 1 FROM trailer_jobs WHERE state IN ('queued','rendering','posting','retry_wait','approved') LIMIT 1").fetchone()
        return active is not None
    except sqlite3.Error:
        return True

def checks(monitor, script):
    from qaravul import config, telegram
    data, token, archive = config(script,monitor.name)
    data = Path(data)
    results={}
    def test(key, callback):
        try:
            result=callback()
            results[key]=result if result is not None else "ok"
        except subprocess.TimeoutExpired:results[key]="TEST_TIMEOUT"
        except subprocess.CalledProcessError:results[key]="TEST_FAILED"
        except sqlite3.Error:results[key]="DATABASE_UNAVAILABLE"
        except Exception as exc:results[key]=type(exc).__name__
    test("data_write",lambda: _data_write(data))
    test("telegram_api",lambda: "ok" if token and telegram(token,"getMe",{}).get("is_bot") else "BOT_ACCESS")
    def archive_check():
        import re
        if not token or not re.fullmatch(r"-100\d+",str(archive)):return "ARCHIVE_UNAVAILABLE"
        chat=telegram(token,"getChat",{"chat_id":archive})
        if chat.get("type")!="channel" or chat.get("username") or chat.get("active_usernames"):return "ARCHIVE_NOT_PRIVATE"
        member=telegram(token,"getChatMember",{"chat_id":archive,"user_id":int(token.split(":",1)[0])})
        return "ok" if member.get("status")=="creator" or (member.get("status")=="administrator" and member.get("can_post_messages")) else "ARCHIVE_POST_PERMISSION"
    test("archive_access",archive_check)
    for module in MODULES[monitor.name]:
        test("dependency_"+module,lambda m=module: "ok" if importlib.util.find_spec(m) is not None else "MISSING_DEPENDENCY")
    if monitor.name=="KinoZoneQR":
        def db_check():
            db=Path(os.getenv("DB_PATH") or str(data/"kinozoneqr.sqlite3")).resolve()
            with sqlite3.connect(db.as_uri()+"?mode=ro",uri=True,timeout=2) as conn:
                conn.execute("SELECT 1 FROM settings LIMIT 1").fetchone()
                conn.execute("SELECT 1 FROM trailer_jobs LIMIT 1").fetchone()
            return "ok"
        test("database_read",db_check)
    # Avoid adding FFmpeg memory/CPU pressure while a real job is active.
    if busy(monitor.name,data) or monitor.resources.get("ram_mb",0) >= monitor.resources.get("ram_limit_mb",99999)*.65:
        results["media_encode_decode"]="deferred_busy"
    else:
        test("media_encode_decode",lambda:media_smoke(monitor.name,data))
    return results

def _data_write(data):
    with tempfile.TemporaryFile(dir=data) as file:
        file.write(b"qaravul"); file.flush(); file.seek(0)
        return "ok" if file.read()==b"qaravul" else "WRITE_READ_MISMATCH"

def loop(monitor,script,stop):
    from qaravul import atomic_json, read_json
    path=monitor.path.parent/"qaravul-health.json"
    while not stop.is_set():
        if not monitor.last_pulse or monitor.state!="running":
            stop.wait(3);continue
        results={}
        try:
            results=checks(monitor,script)
            previous=read_json(path).get("checks",{})
            now=int(time.time())
            with monitor.lock:
                for key, result in results.items():
                    if result=="deferred_busy":
                        continue
                    if result=="ok":
                        monitor.recover("Self-test",key,"Mustaqil amaliy test muvaffaqiyatli")
                    elif previous.get(key)!=result or not any(i.get("service")=="Self-test" and i.get("scope")==key for i in monitor.active.values()):
                        monitor.fail("Self-test",result,key,"15 daqiqalik amaliy nazorat",stage=key)
            atomic_json(path,{"checked_at":now,"checks":results,"bot":monitor.name,
                              "scope":"local_dependencies_and_permissions_only",
                              "real_platform_requests":"recorded_separately"})
        except Exception:
            # Never bring down the bot over a health test.
            monitor.fail("Self-test","HEALTH_CHECK_FAILED","health_worker")
        stop.wait(60 if results.get("media_encode_decode")=="deferred_busy" else INTERVAL)
