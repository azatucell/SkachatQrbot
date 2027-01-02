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

def notices(lang,joined):
    labels={
        "uz":("Majburiy kanaldan chiqqaningiz sababli bot yuborgan fayllar chatdan olib tashlandi. Qayta a’zo bo‘lsangiz, olib tashlangan fayllarni yana yuboramiz.",
              "Obunangiz tiklandi. Fayllaringiz qayta yuborildi. Rahmat!", "Kanalga qayta a’zo bo‘lish"),
        "kaa":("Májbúriy kanaldan shıqqanıńız sebepli bot jibergen fayllar chattan óshirildi. Qayta aǵza bolsańız, olardı qayta jiberemiz.",
               "Fayllarıńız qayta jiberildi. Raxmet!", "Qayta aǵza bolıw"),
        "ru":("Вы вышли из обязательного канала. Мы удалили из чата файлы бота и пришлём их снова, когда вы подпишетесь.",
              "Подписка восстановлена. Файлы отправлены повторно. Спасибо!", "Подписаться снова")}
    values=labels.get(lang,labels["uz"])
    return values[int(joined)],values[2]


def active(sub):
    channel=str(sub.get("channel_id") or "")
    link=str(sub.get("join_url") or "")
    if (sub.get("enabled") is True and channel.startswith("-100") and
            channel[4:].isdigit() and link.startswith("https://t.me/") and sub.get("session")):
        return channel,link,str(sub["session"])


def member(data):
    return data.get("status") in ("member","administrator","creator") or (
        data.get("status")=="restricted" and data.get("is_member") is True)


class ChannelFiles:
    def __init__(self,path,config,admin,request,language=lambda uid:"uz"):
        self.path,self.config,self.admin,self.request,self.language=path,config,admin,request,language
        self.jobs={}

    def files(self,config):
        import hashlib
        suffix=hashlib.sha256(repr(config).encode()).hexdigest()[:32]
        return Files(str(self.path)+"."+suffix+".sqlite3")

    def delivered(self,method,params,result):
        if method not in MEDIA and method!="copyMessage":return
        try:
            config=self.config()
            if not config:return
            data=params if isinstance(params,dict) else {}
            uid=str((result.get("chat") or {}).get("id") or data.get("chat_id",""))
            if not uid.isdigit() or self.admin(int(uid)):return
            self.files(config).remember(method,params,result)
        except Exception as exc:
            LOG.warning("Subscription record failed: %s",type(exc).__name__)

    def event(self,event):
        config=self.config()
        if not config or str(event["chat"]["id"])!=config[0]:return
        after=event["new_chat_member"]
        user=after["user"]
        if user.get("is_bot") or self.admin(user["id"]):return
        if member(event["old_chat_member"])!=member(after):
            self.jobs[user["id"]]=(config,time.monotonic(),0)

    async def process(self,uid,config):
        if config!=self.config() or self.admin(uid):return
        files=self.files(config)
        if not files.sql("SELECT 1 FROM deliveries WHERE uid=? LIMIT 1",(uid,)):return
        state=await self.request("getChatMember",dict(chat_id=config[0],user_id=uid))
        if state.get("status") not in ("left","kicked","restricted","creator","administrator","member"):return
        valid=lambda: uid not in self.jobs and config==self.config()
        if valid():
            return await files.reconcile(uid,member(state),self.request,config[1],valid,self.language(uid))

    async def work(self):
        while True:
            await asyncio.sleep(.5)
            for uid in list(self.jobs):
                config,due,attempt=self.jobs[uid]
                if due>time.monotonic():continue
                del self.jobs[uid]
                try:
                    if not await self.process(uid,config):continue
                except Exception as exc:
                    LOG.warning("Subscription event failed: %s",type(exc).__name__)
                if attempt<4:
                    self.jobs.setdefault(uid,(config,time.monotonic()+15*(attempt+1),attempt+1))
