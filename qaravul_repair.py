"""Durable bridge from the live supervisor to a bounded, authorized AI repair worker.

No model-generated shell commands or Python are executed by this module. Code
changes are reviewed/tested by the connected repository automation. The local
downloader's pre-tested retries run immediately, independently of AI availability.
"""
from __future__ import annotations
import hashlib
import json
import os
import re
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

MAX_ITEMS = 100
MAX_BYTES = 256 * 1024
FILES = {"main.py","media.py","office.py","bot_extras.py","auto_trailer.py",
         "film_edit.py","smart_edit.py","instagram_comments.py","qaravul.py","qaravul_health.py","qaravul_repair.py"}
EXTERNAL = ("PLATFORM_AUTH","PLATFORM_BLOCK","PLATFORM_RATE","BOT_VERIFICATION_REQUIRED",
            "LOGIN_REDIRECT","PO_TOKEN_REQUIRED","AUTHENTICATION","PRIVATE_FOLLOWERS_ONLY",
            "FORWARD_RESTRICTED","RESTRICTED_VIDEO","TELEGRAM_ACCESS","PROTECTED",
            "UNSUPPORTED","INVALID_URL","HTTP 401","HTTP 403","HTTP 429",
            "TELEGRAM_401","TELEGRAM_403","TELEGRAM_429","RATE_LIMIT","COPYRIGHT")
TRANSIENT = ("NETWORK","TIMEOUT","CONNECTION","HTTP 502","HTTP 503","HTTP 504","TEMPORARY","EMPTY_RESPONSE")
INFRA = ("LOW_DISK","HIGH_MEMORY","POLLING_DELAY","DISK FULL","EXIT ")
SHA = re.compile(r"^[0-9a-f]{40}$")


def safe(value, limit=100):
    value=str(value or "")[:limit]
    if not re.fullmatch(r"[\w .:/?()\-]*",value) or re.search(r"https?://|\d{6,}:[A-Za-z0-9_-]{8,}|[A-Za-z0-9_-]{40,}",value):
        return ""
    return value


def current_commit(root):
    try:
        sha=subprocess.check_output(["git","rev-parse","HEAD"],cwd=root,timeout=3,
            stderr=subprocess.DEVNULL,text=True).strip()
        return sha if SHA.fullmatch(sha) else ""
    except (OSError,subprocess.SubprocessError):return ""


def read(path):
    try:
        if path.stat().st_size>MAX_BYTES:return {}
        obj=json.loads(path.read_text())
        return obj if isinstance(obj,dict) else {}
    except (OSError,ValueError):return {}


def write(path,obj):
    tmp=path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj,ensure_ascii=False,separators=(",",":")))
    tmp.chmod(0o600)
    os.replace(tmp,path)


def classify(row):
    value=" ".join(str(row.get(k,"")) for k in ("code","error_code","stage","evidence")).upper()
    if row.get("service")=="Release guard":return "queued"
    if any(x in value for x in EXTERNAL) or str(row.get("error_code","")).lower()=="unavailable":return "blocked_external"
    if any(x in value for x in INFRA):return "local_watch"
    if row.get("service")=="Download retry":return "local_retry"
    if row.get("service") in ("Telegram polling","Polling delay","Bot process","Startup"):return "local_watch"
    if any(x in value for x in TRANSIENT):return "transient_review"
    return "queued"


def fingerprint(bot,row,commit):
    obj=[bot,row.get("service"),row.get("code"),row.get("scope"),row.get("first_seen"),commit]
    return hashlib.sha256(json.dumps(obj,ensure_ascii=False).encode()).hexdigest()[:20]


def propose_with_groq(incident,key,chosen_model=""):
    # Only stable category metadata is sent; raw URLs/media/user IDs/secrets/code
    # are not sent. Model text never becomes executable instructions.
    headers={"Authorization":"Bearer "+key,"Content-Type":"application/json"}
    req=urllib.request.Request("https://api.groq.com/openai/v1/models",headers=headers)
    with urllib.request.urlopen(req,timeout=8) as r:info=json.load(r)
    available={x.get("id") for x in info.get("data",[]) if isinstance(x,dict)}
    preferences=[chosen_model,"llama-3.3-70b-versatile","openai/gpt-oss-20b","llama-3.1-8b-instant"]
    model=next((v for v in preferences if v and v in available),"")
    if not model:raise ValueError("No configured compatible model")
    prompt={"service":incident["service"],"code":incident["code"],"stage":incident.get("stage",""),
            "platform":incident.get("platform",""),"error_code":incident.get("error_code","")}
    body={"model":model,"temperature":0,"max_tokens":240,"response_format":{"type":"json_object"},
          "messages":[{"role":"system","content":"You classify sanitized bot failures. Return JSON with category (transient, external, code_review, infrastructure, unknown), files (only filenames from "+", ".join(sorted(FILES))+"), and check (one short safe diagnostic check). Never propose bypassing access controls, running commands, handling credentials, or automatic code execution. A single failure does not prove a code defect."},
                      {"role":"user","content":json.dumps(prompt)}]}
    req=urllib.request.Request("https://api.groq.com/openai/v1/chat/completions",
        data=json.dumps(body).encode(),headers=headers)
    with urllib.request.urlopen(req,timeout=15) as r:result=json.load(r)
    raw=json.loads(result["choices"][0]["message"]["content"])
    category=raw.get("category")
    if category not in ("transient","external","code_review","infrastructure","unknown"):category="unknown"
    files=[f for f in raw.get("files",[]) if isinstance(f,str) and f in FILES][:4] if isinstance(raw.get("files"),list) else []
    check=safe(raw.get("check"),180)
    return {"category":category,"files":files,"check":check,"model":safe(model)}


class RepairQueue:
    def __init__(self,monitor,script):
        self.monitor=monitor
        self.root=Path(script).resolve().parent
        self.path=monitor.path.parent/"qaravul-repair.json"
        self.results=monitor.path.parent/"qaravul-repair-results.json"
        self.commit=current_commit(self.root)
        old=read(self.path)
        self.items={r["id"]:r for r in old.get("items",[]) if isinstance(r,dict) and "id" in r}
        self.lock=threading.RLock()
        self.last_serialized=""
        self.provider_status=old.get("provider_status","not_checked")
        self.provider_retry_at=int(old.get("provider_retry_at",0) or 0)
        self.provider_probe_at=int(old.get("provider_probe_at",0) or 0)
        self.ai_calls=[int(x) for x in old.get("ai_calls",[]) if isinstance(x,int) and time.time()-x<3600]
        self.last_result_commit_check=0
        self.last_commit=self.commit

    def _save(self):
        data={"version":1,"bot":self.monitor.name,"commit":self.commit,"provider_status":self.provider_status,
              "provider_retry_at":self.provider_retry_at,"provider_probe_at":self.provider_probe_at,"ai_calls":self.ai_calls,"items":list(self.items.values())}
        serialized=json.dumps(data,ensure_ascii=False,separators=(",",":"))
        if serialized!=self.last_serialized:
            try:write(self.path,data);self.last_serialized=serialized
            except OSError:pass

    def ingest(self):
        snap=self.monitor.snapshot()
        now=int(time.time())
        with self.lock:
            for row in snap["incidents"]+snap["recent"]:
                identity=fingerprint(self.monitor.name,row,self.commit)
                # Match an existing incident across restarts/commits via original incident id and time.
                existing=next((x for x in self.items.values() if x.get("incident_key")==row.get("id") and x.get("first_seen")==row.get("first_seen")),None)
                if existing is None:
                    # If the original failure and recovery were both observed
                    # between two ticks, preserve it without an obsolete AI alert.
                    if len(self.items)>=MAX_ITEMS:
                        terminal=next((k for k,x in self.items.items() if x.get("state") in {"recovered","blocked_external","deployed_verified","blocked","not_reproducible"}),None)
                        if terminal:self.items.pop(terminal)
                        else:continue
                    state="recovered" if row.get("state")=="resolved" else classify(row)
                    host=safe(row.get("scope"))
                    # AI gets platform hostname only; job scope not sent.
                    platform=host.split(":",1)[0] if "." in host.split(":",1)[0] else ""
                    existing={"id":identity,"incident_key":safe(row.get("id"),200) or hashlib.sha256(str(row.get("id")).encode()).hexdigest()[:20],
                              "bot":self.monitor.name,"service":safe(row.get("service")),"code":safe(row.get("code")),
                              "stage":safe(row.get("stage")),"error_code":safe(row.get("error_code")),
                              "platform":platform,"scope":host,"first_seen":row.get("first_seen",now),
                              "location":row.get("location",{}),
                              "commit":self.commit,"state":state,"count":row.get("count",1)}
                    # Preserve exact trusted supervisor-generated incident key for matching only.
                    existing["incident_key"]=str(row.get("id",""))[:240]
                    self.items[identity]=existing
                    if state=="queued":
                        self.monitor._notify("🛡 QARAVUL AI AUTO REPAIR\n🔎 Kod tekshiruvi navbatga qo‘shildi\nBot: "+self.monitor.name+"\nXizmat: "+existing["service"]+"\nXato: "+existing["code"],
                                             "repair-queue|"+identity)
                    elif state=="blocked_external":
                        self.monitor._notify("🛡 QARAVUL AI AUTO REPAIR\n⚠️ Tashqi xizmat yoki kirish cheklovi. Himoyani chetlab o‘tish bajarilmaydi.\nBot: "+self.monitor.name+"\nXato: "+existing["code"],
                                             "repair-blocked|"+identity)
                existing["count"]=row.get("count",existing["count"])
                if row.get("state")=="resolved" and existing["state"] not in {"recovered","deployed_verified"}:
                    existing.update(state="recovered",resolved_at=row.get("resolved_at",now))
            self.apply_results(snap,now)
            self._save()

    def apply_results(self,snap,now):
        results=read(self.results)
        rows=results.get("results",[])
        if not isinstance(rows,list):return
        for item in rows[:MAX_ITEMS]:
            if not isinstance(item,dict):continue
            row=self.items.get(str(item.get("id","")))
            if not row or row["state"] in ("recovered","deployed_verified"):continue
            status=item.get("state")
            if status in {"blocked","not_reproducible","testing","repairing"}:
                row["state"]=status
                reason=safe(item.get("reason"),180)
                row["review_reason"]=reason
                if status in ("blocked","not_reproducible"):
                    self.monitor._notify("🛡 QARAVUL AI AUTO REPAIR\n⚠️ Kod avtomatik o‘zgartirilmadi\nBot: "+self.monitor.name+"\nXato: "+row["code"]+"\nIzoh: "+(reason or status),"review|"+row["id"]+"|"+status)
                continue
            if status!="deployed_verified":continue
            sha=str(item.get("commit",""));tests=item.get("tests",0)
            if sha==row.get("commit") or not SHA.fullmatch(sha) or type(tests) is not int or tests<1 or (self.monitor.name=="SkachatQr" and tests>5):continue
            if now-self.last_result_commit_check>=5:
                self.last_commit=current_commit(self.root)
                self.last_result_commit_check=now
            if self.last_commit!=sha or snap.get("state")!="running" or not snap.get("last_poll_at"):continue
            # A startup test must be from the deployed release, not an old instance.
            try:deployed_at=int(item.get("deployed_at",0))
            except (TypeError,ValueError):continue
            if not deployed_at or snap["last_poll_at"]<deployed_at:continue
            row.update(state="deployed_verified",repair_commit=sha,tests=tests)
            with self.monitor.lock:
                active=self.monitor.active.get(row.get("incident_key"))
                if active and active.get("first_seen")==row.get("first_seen"):
                    self.monitor.active.pop(row["incident_key"],None)
                    active.update(state="resolved",resolved_at=now,evidence="Verified repair commit "+sha[:8])
                    self.monitor.recent.append(active)
            functional=item.get("functional_verified") is True
            self.monitor._notify("🛡 QARAVUL AI AUTO REPAIR\n✅ Kod tuzatildi va yangi versiya ishlayapti\nBot: "+self.monitor.name+
                 "\nXato: "+row["code"]+"\nTestlar: "+str(tests)+"\nCommit: "+sha[:8]+
                 ("\nXizmat amaliy sinovdan o‘tdi." if functional else "\nHaqiqiy media so‘rovi hali tekshirilmagan."),
                 "deployed|"+row["id"]+"|"+sha)

    def ai_tick(self):
        # No paid Bot-Hosting AI fallback: use only an existing Groq credential.
        key=os.getenv("GROQ_API_KEY","").strip()
        now=int(time.time())
        with self.lock:
            if not key:
                self.provider_status="no_local_ai_key";self._save();return
            if now<self.provider_retry_at:return
            self.ai_calls=[x for x in self.ai_calls if now-x<3600]
            if len(self.ai_calls)>=3:return
            candidate=next((dict(r) for r in self.items.values() if r["state"] in ("queued","transient_review") and not r.get("ai_diagnosis")),None)
            if not candidate:
                if now-self.provider_probe_at<3600:return
                self.provider_probe_at=now;self._save()
            else:
                self.ai_calls.append(now);self._save()
        if not candidate:
            # Read-only key/model availability, without a paid inference request.
            try:
                req=urllib.request.Request("https://api.groq.com/openai/v1/models",
                                          headers={"Authorization":"Bearer "+key})
                with urllib.request.urlopen(req,timeout=8) as response:
                    result=json.load(response)
                status="models_available" if result.get("data") else "unavailable"
            except urllib.error.HTTPError as exc:
                status="HTTP_"+str(exc.code)
            except Exception:
                status="unavailable"
            with self.lock:
                if self.provider_status!="connected" or status!="models_available":
                    self.provider_status=status
                if status!="models_available":self.provider_retry_at=now+3600
                self._save()
            return
        try:
            result=propose_with_groq(candidate,key,os.getenv("GROQ_MODEL",""))
        except urllib.error.HTTPError as exc:
            with self.lock:
                self.provider_status=f"HTTP_{exc.code}";self.provider_retry_at=now+3600;self._save()
            return
        except Exception:
            with self.lock:
                self.provider_status="unavailable";self.provider_retry_at=now+900;self._save()
            return
        with self.lock:
            if candidate["id"] in self.items:self.items[candidate["id"]]["ai_diagnosis"]=result
            self.provider_status="connected";self._save()

    def loop(self,stop):
        while not stop.is_set():
            try:self.ai_tick()
            except Exception:pass
            stop.wait(3)
