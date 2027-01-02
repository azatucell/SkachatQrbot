"""Track bot-delivered private files by recipient. Never delete archive messages."""
import asyncio
import json
import logging
import sqlite3
import time
from contextlib import closing

LOG = logging.getLogger(__name__)
WINDOW = 48 * 3600
MEDIA = {"sendVideo":"video", "sendDocument":"document", "sendAudio":"audio",
         "sendVideoNote":"video_note", "sendPhoto":"photo", "sendVoice":"voice",
         "sendAnimation":"animation", "sendSticker":"sticker"}

class Files:
    def __init__(self, path):
        self.path = str(path)
        self.sql("""CREATE TABLE IF NOT EXISTS deliveries(
            id INTEGER PRIMARY KEY, uid INTEGER, mid INTEGER, sent INTEGER,
            method TEXT, payload TEXT, hidden INTEGER DEFAULT 0, UNIQUE(uid,mid))""")
        self.sql("CREATE TABLE IF NOT EXISTS notices(uid INTEGER PRIMARY KEY, joined INTEGER)")
        self.sql("CREATE INDEX IF NOT EXISTS expiry ON deliveries(hidden,sent)")

    def sql(self, statement, args=()):
        with closing(sqlite3.connect(self.path, timeout=5)) as db, db:
            return db.execute(statement,args).fetchall()

    def remember(self, method, params, message):
        if method not in MEDIA and method != "copyMessage":
            return
        if not isinstance(message,dict) or not message.get("message_id"):
            return
        chat = message.get("chat",{})
        if chat and chat.get("type") != "private":
            return
        data = params if isinstance(params,dict) else {}
        uid = str(chat.get("id") or data.get("chat_id",""))
        if not uid.isdigit() or int(uid)<1:
            return
        if method == "copyMessage":
            payload = {k:data[k] for k in ("from_chat_id","message_id","caption","reply_markup") if k in data}
        else:
            key = MEDIA[method]
            media = message.get(key)
            if isinstance(media,list):
                media = media[-1] if media else None
            if not media or not media.get("file_id"):
                return
            payload = {key:media["file_id"]}
            if message.get("caption"):
                payload["caption"] = message["caption"]
            if data.get("reply_markup"):
                payload["reply_markup"] = data["reply_markup"]
        now = int(time.time())
        self.sql("DELETE FROM deliveries WHERE hidden=0 AND sent<=?",(now-WINDOW,))
        self.sql("INSERT OR IGNORE INTO deliveries(uid,mid,sent,method,payload) VALUES(?,?,?,?,?)",
                 (int(uid),message["message_id"],message.get("date",now),method,json.dumps(payload)))

    def pending(self, uid, joined):
        return self.sql("""SELECT id,mid,method,payload FROM deliveries
            WHERE uid=? AND hidden=? AND (hidden=1 OR sent>?) ORDER BY id""",
            (uid,int(joined),int(time.time())-WINDOW))

    async def reconcile(self, uid, joined, request, link, valid, lang="uz"):
        self.sql("DELETE FROM notices WHERE uid=? AND joined<>?",(uid,int(joined)))
        failed = False
        for row,mid,method,raw in self.pending(uid,joined):
            if not valid():
                return
            try:
                if joined:
                    result = await request(method,dict(json.loads(raw),chat_id=uid))
                    self.sql("UPDATE deliveries SET hidden=0,mid=?,sent=? WHERE id=?",
                             (result["message_id"],int(time.time()),row))
                else:
                    if not await request("deleteMessage",dict(chat_id=uid,message_id=mid)):
                        failed = True
                        continue
                    self.sql("UPDATE deliveries SET hidden=1 WHERE id=?",(row,))
                self.sql("INSERT OR REPLACE INTO notices VALUES(?,?)",(uid,int(joined)))
                if joined:
                    await asyncio.sleep(1.05)
            except Exception as exc:
                failed = True
                LOG.warning("Subscription file operation: %s",type(exc).__name__)
        if valid() and self.sql("SELECT 1 FROM notices WHERE uid=? AND joined=?",(uid,int(joined))):
            text,button = notices(lang,joined)
            params = dict(chat_id=uid,text=text)
            if not joined:
                params["reply_markup"]={"inline_keyboard":[[{"text":button,"url":link}]]}
            await request("sendMessage",params)
            self.sql("DELETE FROM notices WHERE uid=? AND joined=?",(uid,int(joined)))
        return failed

import os
import hmac
import secrets
import urllib.request

URL = "https://j0m6k3le5h.apps.bot-hosting.cloud/bot-subscription"
NAMES = ("KinozoneQrbot","SkachatQr_bot")

def notices(lang,joined):
    labels={
        "uz":("Ikkinchi botni bloklaganingiz sababli ushbu chatdan fayllar olib tashlandi. Blokdan chiqarib, «Start»ni bossangiz, olib tashlangan fayllarni qayta yuboramiz.",
              "Obunangiz tiklandi. Fayllaringiz qayta yuborildi. Rahmat!", "Botni qayta ishga tushirish"),
        "kaa":("Ekinshi bottı bloklaǵanıńız sebepli bul chattan fayllar óshirildi. Bloktan shıǵarıp, «Start»tı bassańız, óshirilgen fayllardı qayta jiberemiz.",
               "Fayllarıńız qayta jiberildi. Raxmet!", "Bottı qayta iske túsiriw"),
        "ru":("Вы заблокировали второй бот, поэтому из этого чата удалены файлы. Разблокируйте бот и нажмите «Старт», чтобы получить удалённые файлы снова.",
              "Подписка восстановлена. Файлы отправлены повторно. Спасибо!", "Запустить бот снова")}
    values=labels.get(lang,labels["uz"])
    return values[int(joined)],values[2]

class Pair(Files):
    def __init__(self,path,side,admin,request,language=lambda uid:"uz"):
        super().__init__(path)
        self.side,self.admin,self.request,self.language=side,admin,request,language
        self.key=os.getenv("PAIR_SYNC_SECRET","").encode()
        self.link="https://t.me/"+NAMES[1-side]+"?start=pair"
        self.sql("""CREATE TABLE IF NOT EXISTS users(
            uid INTEGER PRIMARY KEY, local INTEGER DEFAULT 0, remote INTEGER DEFAULT 0,
            rev INTEGER DEFAULT 0, seen INTEGER DEFAULT 0, due INTEGER DEFAULT 0,
            retries INTEGER DEFAULT 0)""")
        self.sql("CREATE INDEX IF NOT EXISTS jobs ON users(due)")
        self.sql("CREATE INDEX IF NOT EXISTS revisions ON users(rev)")
        self.sql("CREATE INDEX IF NOT EXISTS received ON users(seen)")
        self.sql("CREATE TABLE IF NOT EXISTS sync(id INTEGER PRIMARY KEY, ack INTEGER)")
        self.sql("INSERT OR IGNORE INTO sync VALUES(1,0)")
        self.nonces={}
        self.online=False

    def state(self,uid):
        rows=self.sql("SELECT local,remote FROM users WHERE uid=?",(uid,))
        return rows[0] if rows else (0,0)

    def local(self,uid,value):
        if uid<=0 or self.state(uid)[0]==value:
            return
        self.sql("""INSERT INTO users(uid,local,rev,due)
            VALUES(?,?,(SELECT COALESCE(MAX(rev),0)+1 FROM users),1)
            ON CONFLICT(uid) DO UPDATE SET local=excluded.local,rev=excluded.rev,due=1,retries=0""",
            (uid,value))

    def block(self,event):
        chat=event["chat"]
        if chat.get("type")=="private" and event["new_chat_member"]["status"] in ("kicked","left"):
            self.local(chat["id"],-1)

    def gate(self,uid,start=False):
        if self.admin(uid):
            return
        if start:
            self.local(uid,1)
        local,peer=self.state(uid)
        if local==1 and peer==1:
            return
        lang=self.language(uid)
        if local!=1:
            return {"chat_id":uid,"text":{"ru":"Нажмите /start","kaa":"/start buyrıǵın basıń"}.get(lang,"Avval /start ni bosing.")}
        name=NAMES[1-self.side]
        text={"ru":f"Запустите @{name} кнопкой «Старт». Затем вернитесь сюда.",
              "kaa":f"@{name} botında «Start»tı basıń. Soń bul jerge qaytıń."}.get(lang,
              f"Davom etish uchun @{name} botiga o‘ting va «Start»ni bosing. So‘ng shu chatga qayting.")
        return {"chat_id":uid,"text":text,"reply_markup":{"inline_keyboard":[
            [{"text":"▶️ @"+name,"url":self.link}],[{"text":"✅ "+{"ru":"Проверить","kaa":"Tekseriw"}.get(lang,"Tekshirish"),"callback_data":"pair_check"}]]}}

    async def checked_gate(self,uid,start,wait):
        required=self.gate(uid,start)
        if required and wait and self.state(uid)[0]==1:
            # The partner may still be waiting for the next two-second exchange.
            for _ in range(12):
                await asyncio.sleep(.25)
                required=self.gate(uid)
                if not required:
                    break
        return required

    def delivered(self,method,data,result):
        if method not in MEDIA and method!="copyMessage":return
        try:
            uid=str((result.get("chat") or {}).get("id") or (data.get("chat_id") if isinstance(data,dict) else ""))
            if not uid.isdigit() or self.admin(int(uid)):return
            self.remember(method,data,result)
            if self.state(int(uid))[1]==-1:
                self.sql("UPDATE users SET due=1,retries=0 WHERE uid=?",(int(uid),))
        except Exception as exc:
            LOG.warning("File record failed: %s",type(exc).__name__)

    def packet(self):
        ack=self.sql("SELECT ack FROM sync")[0][0]
        rows=self.sql("SELECT uid,local,rev FROM users WHERE rev>? ORDER BY rev LIMIT 50",(ack,))
        return {"rows":rows,"seen":self.sql("SELECT COALESCE(MAX(seen),0) FROM users")[0][0]}

    def accept(self,packet):
        with closing(sqlite3.connect(self.path)) as db,db:
            for uid,value,rev in packet["rows"]:
                if value not in (1,-1) or type(uid)!=int or uid<=0:raise ValueError()
                db.execute("""INSERT INTO users(uid,remote,seen,due) VALUES(?,?,?,1)
                    ON CONFLICT(uid) DO UPDATE SET remote=excluded.remote,seen=excluded.seen,
                    due=1,retries=0 WHERE excluded.seen>users.seen""",(uid,value,rev))
            db.execute("UPDATE sync SET ack=?",(packet["seen"],))
        if not self.online:
            LOG.info("Bot pair synchronization online")
            self.online=True

    def sign(self,body):
        return hmac.digest(self.key,body,"sha256").hex()

    async def endpoint(self,request):
        from aiohttp import web
        raw=await request.read()
        if len(self.key)<32 or not hmac.compare_digest(self.sign(raw),request.headers.get("X-Pair","")):
            raise web.HTTPForbidden()
        packet=json.loads(raw)
        now=time.time()
        self.nonces={k:v for k,v in self.nonces.items() if v>now}
        nonce=packet["nonce"]
        if abs(now-packet["ts"])>60 or nonce in self.nonces:raise web.HTTPForbidden()
        self.nonces[nonce]=now+125
        self.accept(packet)
        response=json.dumps(dict(self.packet(),nonce=nonce)).encode()
        return web.Response(body=response,headers={"X-Pair":self.sign(response)})

    def exchange(self):
        nonce=secrets.token_hex(16)
        raw=json.dumps(dict(self.packet(),nonce=nonce,ts=int(time.time()))).encode()
        req=urllib.request.Request(URL,raw,{"X-Pair":self.sign(raw),"Content-Type":"application/json"})
        with urllib.request.urlopen(req,timeout=8) as response:
            body=response.read(8192)
            if not hmac.compare_digest(self.sign(body),response.headers.get("X-Pair","")):
                raise ValueError()
            packet=json.loads(body)
            if packet["nonce"]!=nonce:raise ValueError()
            self.accept(packet)

    async def sync_loop(self):
        while True:
            try:await asyncio.to_thread(self.exchange)
            except Exception as exc:
                if self.online:LOG.warning("Pair sync delayed: %s",type(exc).__name__)
                self.online=False
            await asyncio.sleep(2 if self.online else 10)

    async def work(self):
        if len(self.key)<32:raise RuntimeError("Pair secret missing")
        sync=asyncio.create_task(self.sync_loop()) if not self.side else None
        while True:
            await asyncio.sleep(.5)
            try:
                await self.process_due()
            except sqlite3.Error as exc:
                LOG.warning("Pair storage retry: %s",type(exc).__name__)
                await asyncio.sleep(2)

    async def process_due(self):
        rows=self.sql("SELECT uid,remote,retries,rev,seen FROM users WHERE due BETWEEN 1 AND ? LIMIT 25",(int(time.time()),))
        for uid,remote,retries,rev,seen in rows:
            # Reserve this version. A concurrent delivery sets due=1 again.
            claimed=self.sql("UPDATE users SET due=? WHERE uid=? AND rev=? AND seen=? AND due BETWEEN 1 AND ? RETURNING uid",
                             (int(time.time())+60,uid,rev,seen,int(time.time())))
            if not claimed:continue
            failed=False
            try:
                if remote and not self.admin(uid) and self.state(uid)==(1,remote):
                    failed=await self.reconcile(uid,remote==1,self.request,self.link,
                        lambda:self.state(uid)==(1,remote),self.language(uid))
            except Exception as exc:
                LOG.warning("Pair processing delayed: %s",type(exc).__name__)
                failed=True
            due=int(time.time())+30*(retries+1) if failed and retries<4 else 0
            self.sql("UPDATE users SET due=?,retries=retries+1 WHERE uid=? AND rev=? AND seen=? AND due>1",
                     (due,uid,rev,seen))
