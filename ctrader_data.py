"""IC Markets cTrader Open API, demo/read-only market data only."""
from __future__ import annotations
import asyncio, json, logging, os, re, time, secrets
from datetime import datetime, timezone, timedelta
from pathlib import Path
import aiohttp
from trading_engine import Bar, validate

DEMO_URL = "wss://demo.ctraderapi.com:5036"
TOKEN_URL = "https://openapi.ctrader.com/apps/token"
SYMBOLS = ("XAUUSD", "EURUSD", "GBPUSD")
# Explicit allowlist prevents accidental use of trading/order payloads.
REQUESTS = {2100:2101, 2149:2150, 2102:2103, 2114:2115, 2137:2138}

class BrokerError(Exception):
    pass

def private_json(path: Path, value: dict):
    tmp=path.with_name(path.name+"."+secrets.token_hex(6)+".tmp")
    fd=os.open(tmp,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    try:
        with os.fdopen(fd,"w",encoding="utf-8") as out: json.dump(value,out,ensure_ascii=False)
        os.replace(tmp,path)
    finally:
        if tmp.exists(): tmp.unlink()

def read_dict(path):
    try:
        val=json.loads(path.read_text(encoding="utf-8"));return val if isinstance(val,dict) else {}
    except (OSError,ValueError): return {}

def normalized(value):
    return re.sub(r"[^a-z0-9]","",str(value).lower())

def decode_bars(raw, now):
    result={}
    for x in raw:
        try:
            stamp=datetime.fromtimestamp(int(x["utcTimestampInMinutes"])*60,timezone.utc)
            if stamp+timedelta(minutes=15)>now: continue
            low=int(x["low"]); vals=[(low+int(x.get(k,0)))/100000 for k in ("deltaOpen","deltaHigh","deltaClose")]
            bar=Bar(stamp,vals[0],vals[1],low/100000,vals[2]);result[stamp]=bar
        except (KeyError,TypeError,ValueError,OverflowError): raise BrokerError("Broker sham ma’lumoti noto‘g‘ri") from None
    return validate(sorted(result.values(),key=lambda b:b.time))

class CTraderData:
    def __init__(self,session,data):
        self.session=session;self.path=Path(data)/"trading_token.json"
        self.client_id=os.getenv("CTRADER_CLIENT_ID","").strip();self.secret=os.getenv("CTRADER_CLIENT_SECRET","").strip()
        self.initial_access=os.getenv("CTRADER_ACCESS_TOKEN","").strip();self.initial_refresh=os.getenv("CTRADER_REFRESH_TOKEN","").strip()
        self.account_id=os.getenv("CTRADER_ACCOUNT_ID","").strip()
        self.lock=asyncio.Lock();self.last_ok=0.0;self.last_error="";self.cache={}
        # Persist rotated tokens. An explicit changed access token overrides cached tokens.
        import hashlib
        self.fingerprint=hashlib.sha256((self.client_id+"\0"+self.initial_access+"\0"+self.initial_refresh).encode()).hexdigest()
        saved=read_dict(self.path)
        self.token=saved if saved.get("fingerprint")==self.fingerprint else {"accessToken":self.initial_access,"refreshToken":self.initial_refresh,"expiresAt":0}

    @property
    def configured(self):
        return bool(self.client_id and self.secret and (self.token.get("accessToken") or self.token.get("refreshToken")))

    def status(self):
        if not self.configured: return "not_configured"
        if self.last_error: return "error"
        if self.last_ok and time.time()-self.last_ok<3600: return "connected"
        return "configured"

    async def refresh(self):
        if not self.token.get("refreshToken"): raise BrokerError("Access token yangilash kerak")
        try:
            async with self.session.get(TOKEN_URL,params={"grant_type":"refresh_token","refresh_token":self.token["refreshToken"],"client_id":self.client_id,"client_secret":self.secret},timeout=aiohttp.ClientTimeout(total=15),allow_redirects=False) as response:
                if response.status!=200: raise BrokerError("cTrader token yangilanmadi")
                data=await response.json(content_type=None)
            if data.get("errorCode") or not data.get("accessToken") or not data.get("refreshToken"): raise BrokerError("cTrader token yangilanmadi")
            self.token={"accessToken":data["accessToken"],"refreshToken":data["refreshToken"],"expiresAt":time.time()+int(data.get("expiresIn",3600)),"fingerprint":self.fingerprint}
            private_json(self.path,self.token)
        except (aiohttp.ClientError,asyncio.TimeoutError,ValueError,TypeError): raise BrokerError("cTrader token aloqasi ishlamadi") from None

    async def request(self,ws,kind,payload):
        if kind not in REQUESTS: raise BrokerError("Faqat o‘qish so‘rovlari ruxsat etilgan")
        msg_id=secrets.token_hex(8)
        await ws.send_json({"clientMsgId":msg_id,"payloadType":kind,"payload":payload})
        async with asyncio.timeout(15):
            while True:
                msg=await ws.receive()
                if msg.type!=aiohttp.WSMsgType.TEXT:
                    if msg.type in (aiohttp.WSMsgType.CLOSE,aiohttp.WSMsgType.CLOSED,aiohttp.WSMsgType.ERROR): raise BrokerError("cTrader ulanishi uzildi")
                    continue
                data=json.loads(msg.data);t=int(data.get("payloadType",0));body=data.get("payload") or {}
                if t in (50,2142) and data.get("clientMsgId") in (None,msg_id):
                    code=str(body.get("errorCode",""))
                    if code in {"CH_ACCESS_TOKEN_INVALID","ACCESS_TOKEN_INVALID","INVALID_ACCESS_TOKEN","TOKEN_INVALID","INVALID_TOKEN"}: raise BrokerError("TOKEN_EXPIRED")
                    raise BrokerError("cTrader API so‘rovni rad etdi")
                if data.get("clientMsgId")==msg_id and t==REQUESTS[kind]: return body

    async def _load(self,symbols,count):
        async with self.session.ws_connect(DEMO_URL,timeout=15,max_msg_size=8*1024*1024,heartbeat=10) as ws:
            await self.request(ws,2100,{"clientId":self.client_id,"clientSecret":self.secret})
            accounts=await self.request(ws,2149,{"accessToken":self.token["accessToken"]})
            if str(accounts.get("permissionScope",0)) not in {"0","SCOPE_VIEW"}: raise BrokerError("Faqat accounts/view ruxsati qabul qilinadi")
            eligible=[a for a in accounts.get("ctidTraderAccount",[]) if a.get("isLive",False) in (False,0,"false") and "icmarkets" in normalized(a.get("brokerTitleShort",""))]
            if self.account_id: eligible=[a for a in eligible if str(a.get("ctidTraderAccountId"))==self.account_id]
            if len(eligible)!=1: raise BrokerError("IC Markets demo hisobini tanlang; bir nechta bo‘lsa CTRADER_ACCOUNT_ID kerak")
            account=int(eligible[0]["ctidTraderAccountId"])
            await self.request(ws,2102,{"ctidTraderAccountId":account,"accessToken":self.token["accessToken"]})
            listing=await self.request(ws,2114,{"ctidTraderAccountId":account,"includeArchivedSymbols":False})
            by_name={normalized(x.get("symbolName")):int(x["symbolId"]) for x in listing.get("symbol",[]) if x.get("enabled",True) is not False and x.get("symbolId") is not None}
            now=datetime.now(timezone.utc);out={}
            for symbol in symbols:
                ident=by_name.get(normalized(symbol))
                if ident is None: raise BrokerError(f"{symbol} demo hisobda topilmadi")
                response=await self.request(ws,2137,{"ctidTraderAccountId":account,"symbolId":ident,"period":7,"count":count+1,"fromTimestamp":int((now-timedelta(days=28)).timestamp()*1000),"toTimestamp":int(now.timestamp()*1000)})
                out[symbol]=decode_bars(response.get("trendbar",[]),now)[-count:]
            return out

    async def fetch(self,symbols,count=500):
        symbols=tuple(symbols)
        if not symbols or any(s not in SYMBOLS for s in symbols) or count not in (500,1500): raise BrokerError("Noto‘g‘ri instrument yoki hajm")
        if not self.configured: raise BrokerError("IC Markets demo API hali ulanmagan")
        async with self.lock:
            key=(symbols,count);entry=self.cache.get(key)
            if entry and time.monotonic()-entry[0]<45: return entry[1]
            try:
                if not self.token.get("accessToken") or (self.token.get("expiresAt") and self.token["expiresAt"]<time.time()+60): await self.refresh()
                try: result=await self._load(symbols,count)
                except BrokerError as exc:
                    if str(exc)!="TOKEN_EXPIRED" or not self.token.get("refreshToken"): raise
                    await self.refresh();result=await self._load(symbols,count)
                self.last_ok=time.time();self.last_error="";self.cache[key]=(time.monotonic(),result);return result
            except (aiohttp.ClientError,asyncio.TimeoutError,ValueError,KeyError,TypeError,OverflowError,OSError):
                self.last_error="Broker aloqasi yoki ma’lumoti tekshirilishi kerak";raise BrokerError(self.last_error) from None
            except BrokerError as e:
                self.last_error="Access token yangilash kerak" if str(e)=="TOKEN_EXPIRED" else str(e);raise BrokerError(self.last_error) from None
