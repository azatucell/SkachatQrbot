"""Local, one-second bot supervisor; no third-party API calls every second.

Child events carry only bounded diagnostic labels, never request URLs, credentials
or user content. A separate notification thread retries private-archive delivery.
"""
from __future__ import annotations

import json
import os
import queue
import re
import shutil
import signal
import sqlite3
import subprocess
import sys
import threading
import time
import traceback
import urllib.request
from collections import deque
from pathlib import Path

PREFIX = "QARAVUL_EVENT "
CHILD = "QARAVUL_CHILD"
MIB = 1024 * 1024
ALLOWED_LABEL = re.compile(r"^[\w .:/?()\-]{1,100}$", re.UNICODE)
LOCK = threading.Lock()


def label(value, fallback="Unknown"):
    value = str(value or "").strip()
    return value if ALLOWED_LABEL.fullmatch(value) and not re.search(r"https?://|\d{6,}:[A-Za-z0-9_-]{8,}|@|[A-Za-z0-9_-]{40,}", value) else fallback


SOURCE_FILES = {"main.py","media.py","office.py","bot_extras.py","auto_trailer.py","film_edit.py",
                "smart_edit.py","instagram_comments.py","qaravul.py","qaravul_health.py","qaravul_repair.py"}

def source_location(exc):
    # File/function/line only. Do not include exception strings or source text.
    if not isinstance(exc, BaseException):
        return {}
    try:
        for item in reversed(traceback.extract_tb(exc.__traceback__)):
            filename = Path(item.filename).name
            if filename in SOURCE_FILES:
                return {"file":filename,"function":label(item.name,""),"line":item.lineno}
    except Exception:
        pass
    return {}

def clean_location(value):
    if not isinstance(value,dict) or value.get("file") not in SOURCE_FILES:
        return {}
    line=value.get("line")
    if not isinstance(line,int) or not 1<=line<=100000:
        return {}
    return {"file":value["file"],"function":label(value.get("function"),""),"line":line}

def event(kind, service, code="", scope="", evidence="", stage="", error_code="", location=None):
    if os.getenv(CHILD) != "1":
        return
    payload = {"kind": kind, "service": label(service), "code": label(code, ""),
               "scope": label(scope, ""), "evidence": label(evidence, ""),
               "stage": label(stage, ""), "error_code": label(error_code, ""), "location":clean_location(location)}
    with LOCK:
        print(PREFIX + json.dumps(payload, ensure_ascii=False), flush=True)


def fail(service, code, scope="", evidence="", stage="", error_code="", exc=None):
    event("fail", service, code, scope, evidence,stage,error_code,source_location(exc or sys.exc_info()[1]))


def recovered(service, scope="", evidence="Verified operation succeeded"):
    event("recover", service, scope=scope, evidence=evidence)


def pulse():
    event("pulse", "Telegram polling", evidence="getUpdates success")


def read_json(path):
    try:
        if Path(path).stat().st_size > 512 * 1024:
            return {}
        data = json.loads(Path(path).read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def atomic_json(path, data):
    path = Path(path)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")))
    tmp.chmod(0o600)
    os.replace(tmp, path)


class Monitor:
    def __init__(self, name, path):
        self.name = name
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        old = read_json(self.path)
        self.active = {i["id"]: i for i in old.get("incidents", [])
                       if isinstance(i, dict) and "id" in i and i.get("state") in ("detected", "repairing", "blocked")}
        self.outbox = deque(i for i in old.get("outbox", []) if isinstance(i, dict) and "text" in i)
        self.recent = deque((i for i in old.get("recent", []) if isinstance(i, dict)), maxlen=20)
        self.lock = threading.RLock()
        self.last_pulse = 0
        self.pid = 0
        self.restart_count = int(old.get("restart_count", 0))
        self.state = "starting"
        self.resources = {}
        self.service_results = old.get("service_results",{}) if isinstance(old.get("service_results"),dict) else {}
        self.release = {"commit":"","state":"waiting_for_poll","last_good_commit":old.get("release",{}).get("last_good_commit","") if isinstance(old.get("release"),dict) else ""}
        self.release_started = int(time.time())
        self.release_healthy_since = 0
        self.delivery_status = "pending" if self.outbox else "idle"

    def _notify(self, text, key):
        # Preserve a bounded durable outbox. Identical transitions are deduped.
        with self.lock:
            if any(item.get("key") == key for item in self.outbox):
                return
            if len(self.outbox) < 200:
                self.outbox.append({"key": key, "text": text[:1200]})
            else:
                self.delivery_status = "outbox_full"

    def fail(self, service, code, scope="", evidence="", now=None, stage="", error_code="", location=None):
        now = int(time.time() if now is None else now)
        service, code, scope = label(service), label(code), label(scope, "")
        evidence = label(evidence, "")
        key = service + "|" + scope + "|" + code
        with self.lock:
            self.record_service(service,scope,"error",now,code)
            row = self.active.get(key)
            if row:
                row.update(count=row["count"]+1, last_seen=now)
                if clean_location(location):row["location"]=clean_location(location)
                return
            if len(self.active) >= 100:
                # Do not allow user-generated failure groups to consume RAM.
                return
            state = "repairing" if evidence else "detected"
            row = {"id": key, "bot": self.name, "service": service, "code": code,
                   "scope": scope, "state": state, "first_seen": now, "last_seen": now,
                   "count": 1, "evidence": evidence, "stage":label(stage,""), "error_code":label(error_code,""),"location":clean_location(location)}
            self.active[key] = row
            text = f"🛡 QARAVUL 24/7\n⚠️ XATOLIK ANIQLANDI\nBot: {self.name}\nXizmat: {service}\nXato: {code}"
            if scope:
                text += f"\nJarayon: {scope}"
            if row["location"]:
                loc=row["location"]
                text += f"\nKod: {loc['file']}:{loc['line']} · {loc['function']}"
            if evidence:
                text += f"\nHolat: {evidence}"
            else:
                text += "\nHolat: Tekshirish talab qilinadi"
            self._notify(text, "error|" + key + "|" + str(now))

    def record_service(self,service,scope,status,now,code=""):
        # Aggregate actual observed outcomes; no job IDs or raw URLs.
        if service in {"Bot process","Telegram polling","Polling delay","Startup","Disk","RAM","Release guard","Self-test","Download retry"}:
            return
        platform=scope if re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,10}",scope or "") else ""
        key=service+(" · "+platform if platform else "")
        if key not in self.service_results and len(self.service_results)>=64:
            return
        row=self.service_results.setdefault(key,{"ok":0,"error":0})
        row[status]=int(row.get(status,0))+1
        row.update(last_status=status,last_at=now)
        if status=="error":row["last_error"]=code

    def recover(self, service, scope="", evidence="Verified operation succeeded", now=None):
        now = int(time.time() if now is None else now)
        service, scope, evidence = label(service), label(scope, ""), label(evidence)
        with self.lock:
            for key, row in list(self.active.items()):
                if row["service"] != service or row.get("scope", "") != scope:
                    continue
                if evidence.startswith("Keyingi"):
                    # Subsequent independent requests do not prove a code repair.
                    from qaravul_repair import classify
                    if classify(row) not in {"transient_review","local_retry","local_watch"}:
                        continue
                self.active.pop(key, None)
                row.update(state="resolved", resolved_at=now, evidence=evidence)
                self.recent.append(row)
                title = "✅ XIZMAT QAYTA ISHLADI" if evidence.startswith("Keyingi") else "✅ XATO BARTARAF ETILDI"
                text = (f"🛡 QARAVUL 24/7\n{title}\nBot: {self.name}\nXizmat: {service}\n"
                        f"Xato: {row['code']}\nTasdiq: {evidence}")
                if scope:
                    text += f"\nJarayon: {scope}"
                self._notify(text, "fixed|" + key + "|" + str(row["first_seen"]))

    def handle(self, payload):
        kind = payload.get("kind")
        if kind == "pulse":
            self.last_pulse = int(time.time())
            self.state = "running"
            if not self.release_healthy_since:self.release_healthy_since=self.last_pulse
            if self.last_pulse-self.release_healthy_since>=120 and self.release.get("commit"):
                self.release.update(state="healthy",last_good_commit=self.release["commit"])
                self.recover("Release guard",evidence="Yangi versiya polling barqarorligi tasdiqlandi")
            self.recover("Telegram polling", evidence="Telegram getUpdates muvaffaqiyatli")
            self.recover("Bot process", evidence="Bot qayta ishga tushdi va polling ishladi")
            self.recover("Startup", evidence="Bot ishga tushdi va polling ishladi")
            self.recover("Polling delay", evidence="Telegram polling qayta javob berdi")
        elif kind == "fail":
            self.fail(payload.get("service"), payload.get("code"), payload.get("scope"), payload.get("evidence"),
                      stage=payload.get("stage",""), error_code=payload.get("error_code",""), location=payload.get("location"))
        elif kind == "recover":
            with self.lock:
                self.record_service(label(payload.get("service")),label(payload.get("scope"),""),"ok",int(time.time()))
            self.recover(payload.get("service"), payload.get("scope"), payload.get("evidence"))

    def release_check(self, now=None):
        now=int(time.time() if now is None else now)
        if self.release.get("state")=="healthy" or self.last_pulse:
            return
        if now-self.release_started>=180 and self.release.get("state")!="startup_check_failed":
            self.release["state"]="startup_check_failed"
            self.fail("Release guard","NO_INITIAL_POLL",stage="release_start",evidence="Tashqi kod tekshiruvi kerak")

    def resource_check(self):
        try:
            disk = shutil.disk_usage(self.path.parent)
            self.resources["disk_free_mb"] = disk.free // MIB
            if disk.free < 256*MIB:
                self.fail("Disk", "LOW_DISK")
            elif disk.free >= 384*MIB:
                self.recover("Disk", evidence="Diskda xavfsiz bosh joy mavjud")
        except OSError:
            pass
        try:
            cur = int(Path("/sys/fs/cgroup/memory.current").read_text())
            cap = int(Path("/sys/fs/cgroup/memory.max").read_text())
            self.resources.update(ram_mb=cur//MIB, ram_limit_mb=cap//MIB)
            if cap > 0 and cur >= cap*.93:
                self.fail("RAM", "HIGH_MEMORY")
            elif cap > 0 and cur <= cap*.78:
                self.recover("RAM", evidence="RAM sarfi xavfsiz darajaga qaytdi")
        except (OSError, ValueError):
            pass

    def snapshot(self):
        with self.lock:
            return {"checked_at": int(time.time()), "mode": "local_second", "bot": self.name,
                    "state": self.state, "pid": self.pid, "last_poll_at": self.last_pulse,
                    "restart_count": self.restart_count, "resources": dict(self.resources),
                    "incidents": list(self.active.values()), "recent": list(self.recent),
                    "outbox": list(self.outbox), "pending_alerts": len(self.outbox),
                    "delivery_status": self.delivery_status,"service_results":dict(self.service_results),"release":dict(self.release)}

    def save(self):
        with self.lock:
            try:
                atomic_json(self.path, self.snapshot())
            except OSError:
                pass


def config(script, name):
    root = Path(script).resolve().parent
    # dotenv is already a dependency of SkachatQr. Do not persist secrets.
    values = {}
    if name == "SkachatQr":
        try:
            from dotenv import dotenv_values
            values = dotenv_values(root / ".env")
        except (ImportError, OSError):
            pass
    def get(key):
        return (os.getenv(key) or values.get(key) or "").strip()
    token = next((get(k) for k in ("BOT_TOKEN", "TELEGRAM_BOT_TOKEN", "TOKEN") if get(k)), "")
    if name == "KinoZoneQR":
        db = Path(get("DB_PATH") or str(root / "data" / "kinozoneqr.sqlite3")).resolve()
        data = db.parent
        archive = ""
        try:
            with sqlite3.connect(db.as_uri()+"?mode=ro", uri=True, timeout=1) as conn:
                row = conn.execute("SELECT value FROM settings WHERE key='archive_channel'").fetchone()
                archive = str(row[0]) if row else ""
        except sqlite3.Error:
            pass
    else:
        custom = get("SKACHATQR_DATA_DIR")
        data = Path(custom) if custom else (Path("/data") if Path("/data").is_dir() and os.access("/data", os.W_OK) else root/"data")
        archive = get("ARCHIVE_CHANNEL_ID") or str(read_json(data/"archive_config.json").get("channel_id",""))
    return data, token, archive


def telegram(token, method, payload):
    req = urllib.request.Request("https://api.telegram.org/bot"+token+"/"+method,
        data=json.dumps(payload).encode(), headers={"Content-Type":"application/json"})
    with urllib.request.urlopen(req, timeout=8) as response:
        result = json.load(response)
    if not result.get("ok"):
        raise RuntimeError("Telegram API error")
    return result["result"]


def send_private_archive(token, archive, message):
    if not token or not re.fullmatch(r"-100\d+", str(archive)):
        raise ValueError("Private archive unavailable")
    chat = telegram(token, "getChat", {"chat_id": archive})
    if chat.get("type") != "channel" or chat.get("username") or chat.get("active_usernames"):
        raise ValueError("Archive is not private")
    bot_id = int(token.split(":", 1)[0])
    member = telegram(token, "getChatMember", {"chat_id": archive, "user_id": bot_id})
    if member.get("status") != "creator" and not (member.get("status") == "administrator" and member.get("can_post_messages")):
        raise ValueError("Archive posting unavailable")
    return telegram(token, "sendMessage", {"chat_id": archive, "text": message, "disable_web_page_preview": True})


def delivery_loop(monitor, script, stop):
    delay = 1
    while not stop.is_set():
        with monitor.lock:
            item = monitor.outbox[0] if monitor.outbox else None
        if not item:
            stop.wait(1)
            continue
        try:
            _, token, archive = config(script, monitor.name)
            send_private_archive(token, archive, item["text"])
        except Exception:
            monitor.delivery_status = "retry_pending"
            stop.wait(delay)
            delay = min(60, delay*2)
            continue
        with monitor.lock:
            if monitor.outbox and monitor.outbox[0]["key"] == item["key"]:
                monitor.outbox.popleft()
            monitor.delivery_status = "delivered"
        delay = 1
        monitor.save()
        stop.wait(1)


def supervise(script, name):
    data, _, _ = config(script, name)
    path = Path(os.getenv("QARAVUL_LIVE_PATH") or str(data/"qaravul-live.json"))
    monitor = Monitor(name, path)
    stop = threading.Event()
    events = queue.Queue(maxsize=1000)
    writes = threading.Lock()
    def log(text):
        with writes:
            print(text, flush=True)
    def handle_signal(*_):
        stop.set()
    signal.signal(signal.SIGTERM, handle_signal)
    signal.signal(signal.SIGINT, handle_signal)
    notifier = threading.Thread(target=delivery_loop, args=(monitor, script, stop), daemon=True)
    notifier.start()
    # The same one-second supervisor maintains a durable repair ledger.
    # Model calls are in a separate worker and never block heartbeat/alerts.
    from qaravul_repair import RepairQueue
    repair = RepairQueue(monitor,script)
    monitor.release["commit"]=repair.commit
    from qaravul_health import loop as health_loop
    threading.Thread(target=health_loop,args=(monitor,script,stop),daemon=True).start()
    threading.Thread(target=repair.loop,args=(stop,),daemon=True).start()
    proc = None
    next_start = 0.
    rapid = 0
    born = 0.
    last_resource = 0.
    def reader(child):
        for line in child.stdout:
            line = line.rstrip("\r\n")
            if line.startswith(PREFIX):
                try:
                    payload = json.loads(line[len(PREFIX):])
                    if isinstance(payload, dict):
                        events.put_nowait(payload)
                except (ValueError, queue.Full):
                    pass
            else:
                log(line)
                # Last-resort signal for uninstrumented errors; never relay raw
                # log content, URLs, traceback arguments, or private IDs.
                if re.search(r"\b(?:ERROR|CRITICAL)\b", line):
                    match=re.search(r"\b[A-Za-z][A-Za-z0-9_]{1,50}(?:Error|Exception)\b",line)
                    try:events.put_nowait({"kind":"fail","service":"Bot log","code":match.group(0) if match else "LOG_ERROR"})
                    except queue.Full:pass
        child.stdout.close()
    log(f"Qaravul 24/7 {name}: 1-second local supervisor started")
    try:
        while not stop.is_set():
            now = time.monotonic()
            if proc is None and now >= next_start:
                try:
                    env = dict(os.environ, **{CHILD:"1"})
                    proc = subprocess.Popen([sys.executable, "-u", str(Path(script).resolve())], env=env,
                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace",
                        bufsize=1, start_new_session=True)
                    born = now
                    monitor.pid = proc.pid
                    monitor.state = "starting"
                    threading.Thread(target=reader,args=(proc,),daemon=True).start()
                except OSError as exc:
                    monitor.fail("Bot process", type(exc).__name__, evidence="Qayta ishga tushirish kutilmoqda")
                    next_start = now+15
            # Process only bounded event batches so the heartbeat remains responsive.
            for _ in range(1000):
                try:monitor.handle(events.get_nowait())
                except queue.Empty:break
            if proc is not None and proc.poll() is not None:
                code = proc.returncode
                # A clean exit is also unexpected outside a requested shutdown.
                monitor.state = "restarting"
                monitor.pid = 0
                monitor.last_pulse = 0
                monitor.release_healthy_since=0
                monitor.release_started=int(time.time()) if monitor.release.get("state")=="healthy" else monitor.release_started
                if monitor.release.get("state")=="healthy":monitor.release["state"]="waiting_for_poll"
                quick = now-born < 120
                rapid = rapid+1 if quick else 0
                delay = min(60, max(2, 2**min(rapid,6)))
                monitor.fail("Bot process", f"EXIT {code}", evidence="Avtomatik restart rejalashtirildi")
                monitor.restart_count += 1
                next_start = now+delay
                proc = None
            if proc is not None and monitor.last_pulse and time.time()-monitor.last_pulse>120:
                # Slow legitimate handlers are possible; do not kill living jobs.
                monitor.fail("Polling delay","POLLING_DELAY")
            if now-last_resource>=1:
                monitor.release_check()
                monitor.resource_check()
                last_resource=now
            try:repair.ingest()
            except Exception:pass
            monitor.save()
            stop.wait(1)
    finally:
        if proc is not None and proc.poll() is None:
            try:os.killpg(proc.pid,signal.SIGTERM)
            except ProcessLookupError:pass
            try:proc.wait(timeout=12)
            except subprocess.TimeoutExpired:
                try:os.killpg(proc.pid,signal.SIGKILL)
                except ProcessLookupError:pass
                proc.wait()
        monitor.state="stopped"
        monitor.pid=0
        monitor.save()
        stop.set()
    return 0
