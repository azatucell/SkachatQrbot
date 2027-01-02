"""Admin-only analysis in Telegram and a private HTTPS dashboard."""
from __future__ import annotations
import asyncio, hashlib, html, hmac, json, logging, os, secrets, time
from pathlib import Path
from datetime import datetime, timezone
from urllib.parse import urlsplit, urlencode
from aiohttp import web
from ctrader_data import CTraderData, BrokerError, SYMBOLS, private_json, read_dict
from trading_engine import scan, backtest

LOG=logging.getLogger("skachatqr.trading")
LABELS={"scan":"📡 Signal tahlili","backtest":"📊 Tarixiy sinov","history":"📋 Signal tarixi","broker":"🔗 Broker holati","web":"🌐 Trading sayt","auto":"🔔 Avto signal"}
SYMBOL_LABELS={"XAUUSD":"🥇 XAU/USD","EURUSD":"💶 EUR/USD","GBPUSD":"💷 GBP/USD"}
STATUS={"not_configured":"Ulanmagan","configured":"Sozlangan — hali tekshirilmagan","connected":"Demo API tekshirildi","error":"Ulanishda xato"}
DISCLAIMER="M15 tadqiqot signali; kafolatlangan foyda emas. Savdo buyruqlari yuborilmaydi."

class TradingService:
    def __init__(self, bot):
        self.bot=bot;self.data=bot.data;self.path=self.data/"trading_settings.json"
        saved=read_dict(self.path);self.auto=saved.get("auto") is True; self.history=[x for x in saved.get("history",[]) if isinstance(x,dict) and x.get("symbol") in SYMBOLS][-200:]
        self.broker=CTraderData(bot.session,self.data); self.public_url=os.getenv("TRADING_PUBLIC_URL","").rstrip("/")
        self.runner=None;self.loop_task=None;self.job=None;self.pending_action="scan";self.latest={};self.tests={};self.code_hash="";self.code_expiry=0;self.sessions={};self.oauth_pending={};self.login_attempts=[];self.scan_lock=asyncio.Lock()
        try:self.cost=max(0.0,min(1000.0,float(os.getenv("TRADING_COST_BPS","5"))))
        except ValueError:self.cost=5.0

    def save(self):
        private_json(self.path,{"auto":self.auto,"history":self.history[-200:]})

    def keyboard(self,screen):
        back=self.bot.t(self.bot.admin,"menu")
        if screen=="trading": rows=[[LABELS["scan"],LABELS["backtest"]],[LABELS["history"],LABELS["broker"]],[LABELS["web"],LABELS["auto"]+(" ✓" if self.auto else " ✕")],[back]]
        elif screen=="trading_symbols": rows=[[SYMBOL_LABELS[s] for s in SYMBOLS],["← Trading",back]]
        else: rows=[["← Trading",back]]
        return {"keyboard":[[{"text":x} for x in row] for row in rows],"resize_keyboard":True,"is_persistent":True}

    def status_text(self):
        text="IC Markets · cTrader DEMO\nHolat: "+STATUS[self.broker.status()]
        if self.broker.last_error:text+="\n"+self.broker.last_error
        if not self.broker.configured:text+="\nOpen API ilovasi tasdig‘i va DEMO hisob avtorizatsiyasi kutilmoqda."
        if self.broker.permission=="trade":text+="\nDEMO savdo ruxsati tasdiqlangan; ijro hali faollashtirilmagan."
        return text+"\n\nFaqat o‘qish; real pul va order yo‘q."

    @staticmethod
    def fmt(x): return f"{x:.6g}" if isinstance(x,(float,int)) else "—"

    def signal_text(self,s):
        out=f'{s["symbol"]} · M15\n{(s["side"])}\nSham: {s["time"]}\nNarx: {self.fmt(s["price"])}\nRSI: {self.fmt(s["rsi"])}\nEMA20: {self.fmt(s["ema20"])} | EMA50: {self.fmt(s["ema50"])}'
        if s["side"]!="WAIT":out+=f'\nModel SL: {self.fmt(s["stop"])}\nModel TP: {self.fmt(s["target"])}'
        if "Stale" in s.get("reason",""):out+="\nBozor ma’lumoti eskirgan/yopiq — signal yo‘q."
        return out+"\n\n"+DISCLAIMER

    def test_text(self,symbol,r):
        return f'{symbol} · M15 tarixiy sinov\nShamlar: {r["bars"]}\nSavdolar: {r["trades"]}\nYutuqli: {r["wins"]}\nWin rate: {self.fmt(r["win_rate_pct"])}%\nShartli sof natija: {r["net_pct"]}%\nYopilgan savdo drawdown: {r["closed_trade_drawdown_pct"]}%\nXarajat taxmini: {r["cost_bps_per_side"]} bps/har tomon\n\nBu gipotetik tarixiy natija, haqiqiy hisob foydasi emas.'

    async def analyze(self,symbols,mode="scan"):
        if mode not in {"scan","backtest"}: raise BrokerError("Noto‘g‘ri tahlil turi")
        async with self.scan_lock:
            bars=await self.broker.fetch(symbols,1500 if mode=="backtest" else 500);out={}
            for symbol,series in bars.items():
                if mode=="backtest":
                    r=backtest(series,self.cost);r["start"]=series[0].time.isoformat();r["end"]=series[-1].time.isoformat();self.tests[symbol]=r;out[symbol]=r;continue
                r=scan(series);r["symbol"]=symbol;r["checked_at"]=datetime.now(timezone.utc).isoformat();r["bars"]=[{"time":b.time.isoformat(),"open":b.open,"high":b.high,"low":b.low,"close":b.close} for b in series[-80:]]
                self.latest[symbol]=r;out[symbol]=r
                if r["side"] in {"BUY","SELL"} and not any(x.get("symbol")==symbol and x.get("time")==r["time"] for x in self.history):
                    self.history.append({key:r[key] for key in ("symbol","time","side","price","stop","target","rsi","checked_at")});self.history=self.history[-200:];self.save()
            return out

    async def notify_scan(self,user,symbol,mode):
        try:
            data=await self.analyze([symbol],mode);result=data[symbol]
            text=self.test_text(symbol,result) if mode=="backtest" else self.signal_text(result)
        except BrokerError as exc:text="⚠️ "+str(exc)+"\nHech qanday signal yaratilmagan."
        except Exception:LOG.warning("Trading analysis failed");text="Tahlilni bajarib bo‘lmadi."
        if self.bot.is_admin(user): await self.bot.tell(user,text,markup=self.keyboard("trading_symbols"))

    async def handle(self,user,screen,message,text,command):
        if not self.bot.is_admin(user):return False
        if screen not in {"trading","trading_symbols"}:return False
        if message.get("text") and (command in {"/start","/menu"} or text==self.bot.t(user,"menu")):return False
        if not message.get("text"):return True
        self.bot.defer_ui_press(user,message.get("message_id"))
        if text=="← Trading":await self.bot.show_screen(user,"trading");return True
        if text in (LABELS["scan"],LABELS["backtest"]):
            self.pending_action="scan" if text==LABELS["scan"] else "backtest"
            await self.bot.show_screen(user,"trading_symbols","Instrumentni tanlang.",markup=self.keyboard("trading_symbols"));return True
        if screen=="trading_symbols" and text in SYMBOL_LABELS.values():
            symbol=next(s for s,label in SYMBOL_LABELS.items() if label==text)
            if not self.broker.configured:await self.bot.show_screen(user,"trading_symbols",self.status_text(),markup=self.keyboard("trading_symbols"));return True
            if self.job and not self.job.done():await self.bot.tell(user,"Oldingi tahlil tugashini kuting.");return True
            await self.bot.tell(user,"Bozor ma’lumoti olinmoqda…")
            self.job=asyncio.create_task(self.notify_scan(user,symbol,self.pending_action));return True
        if text==LABELS["history"]:
            lines=[f'{s["symbol"]} · {s["side"]} · {self.fmt(s["price"])} · {s["time"]}' for s in reversed(self.history[-10:])]
            await self.bot.show_screen(user,"trading","📋 Signal tarixi\n"+("\n".join(lines) if lines else "Tasdiqlangan bozor ma’lumoti bilan signal hali yo‘q."));return True
        if text==LABELS["broker"]:await self.bot.show_screen(user,"trading",self.status_text());return True
        if text==LABELS["web"]:
            if not self.public_url:await self.bot.show_screen(user,"trading","Sayt manzili hali sozlanmagan.");return True
            code=self.issue_code()
            await self.bot.show_screen(user,"trading",f"🌐 {self.public_url}/trading/\n\nBir martalik kirish kodi (5 daqiqa):\n{code}\n\nKodni boshqa odamga bermang.")
            return True
        if text.startswith(LABELS["auto"]):
            if not self.broker.configured:await self.bot.show_screen(user,"trading",self.status_text());return True
            self.auto=not self.auto;self.save()
            await self.bot.show_screen(user,"trading","Avto signal "+("yoqildi: har 15 daqiqa." if self.auto else "o‘chirildi."));return True
        return True

    async def auto_loop(self):
        while True:
            await asyncio.sleep(15)
            if not self.auto or not self.broker.configured or not self.bot.admin:continue
            # 15-minute scan cadence, with persisted candle deduplication.
            now=time.time();slot=int(now//900)
            if now%900<30:continue
            if getattr(self,"last_slot",None)==slot:continue
            self.last_slot=slot
            known={(x["symbol"],x["time"]) for x in self.history}
            try:
                results=await self.analyze(SYMBOLS)
                for s in results.values():
                    if s["side"] in {"BUY","SELL"} and (s["symbol"],s["time"]) not in known:
                        await self.bot.tell(self.bot.admin,self.signal_text(s))
            except BrokerError:LOG.info("Trading auto scan unavailable")
            except Exception:LOG.warning("Trading auto scan failed")

    def issue_code(self):
        code=secrets.token_hex(8);self.code_hash=hashlib.sha256(code.encode()).hexdigest();self.code_expiry=time.monotonic()+300;self.login_attempts=[];return code

    def consume_code(self,code):
        now=time.monotonic();self.login_attempts=[x for x in self.login_attempts if now-x<60]
        if len(self.login_attempts)>=10:return None
        self.login_attempts.append(now)
        if not self.code_hash or now>=self.code_expiry or not hmac.compare_digest(self.code_hash,hashlib.sha256(str(code).encode()).hexdigest()):return None
        self.code_hash="";token=secrets.token_urlsafe(32);self.sessions={token:now+1800};return token

    def authorized(self,request):
        now=time.monotonic();self.sessions={k:v for k,v in self.sessions.items() if v>now};return request.cookies.get("trading_session","") in self.sessions

    def json_response(self,value,status=200):return web.json_response(value,status=status,headers={"Cache-Control":"no-store"})

    async def root(self,request):raise web.HTTPFound("/trading/")
    async def page(self,request):
        if self.authorized(request):
            return web.Response(text=(Path(__file__).parent/"trading_dashboard.html").read_text(encoding="utf-8"),content_type="text/html")
        return web.Response(text='''<!doctype html><html lang="uz"><meta name="viewport" content="width=device-width, initial-scale=1"><meta charset="utf-8"><title>Azatbey Trading</title><style>body{margin:0;background:#101725;color:#eef4ff;font:16px system-ui;display:grid;place-items:center;min-height:100dvh}main{width:min(360px,88vw);padding:26px;background:#1a2535;border:1px solid #34445a;border-radius:18px}input,button{box-sizing:border-box;width:100%;padding:14px;border-radius:9px;margin:8px 0;font-size:16px}input{background:#101725;color:white;border:1px solid #40506a}button{background:#63d7a7;border:0;color:#101725;font-weight:700}p{color:#aebbd0;line-height:1.5}</style><main><h1>Azatbey Trading</h1><p>SkachatQr botida Trading → Trading sayt tugmasidan bir martalik kod oling.</p><form method="post" action="/trading/login"><label for="code">Admin kirish kodi</label><input id="code" name="code" required maxlength="16" autocomplete="off" placeholder="Bir martalik kod"><button>Kirish</button></form></main></html>''',content_type="text/html")

    async def login(self,request):
        if request.headers.get("Origin")!=self.public_url:return web.Response(status=403,text="Forbidden")
        form=await request.post();token=self.consume_code(str(form.get("code","")))
        if not token:return web.Response(status=401,text="Kod noto‘g‘ri yoki eskirgan. Telegram botdan yangi kod oling.")
        response=web.HTTPSeeOther("/trading/");response.set_cookie("trading_session",token,secure=True,httponly=True,samesite="Lax",max_age=1800,path="/trading/");raise response

    def snapshot(self):
        latest={}
        now=datetime.now(timezone.utc)
        for symbol,r in self.latest.items():
            copy=dict(r)
            age=(now-datetime.fromisoformat(r["time"])).total_seconds()
            if age>2700 or age<900:
                copy.update(side="WAIT",stop=None,target=None,reason="Stale market data; no current signal.")
            latest[symbol]=copy
        return {"broker":self.broker.status(),"broker_text":self.status_text(),"auto":self.auto,"oauth_ready":self.broker.oauth_ready,"permission":self.broker.permission,"symbols":list(SYMBOLS),"latest":latest,"backtests":self.tests,"history":self.history[-50:],"notice":DISCLAIMER}

    async def status_api(self,request):
        if not self.authorized(request):return self.json_response({"error":"Kirish talab qilinadi"},401)
        return self.json_response(self.snapshot())

    async def analyze_api(self,request):
        if not self.authorized(request) or request.headers.get("Origin")!=self.public_url:return self.json_response({"error":"Kirish talab qilinadi"},403)
        try:
            data=await request.json();symbol=data.get("symbol");mode=data.get("mode")
            if symbol not in SYMBOLS or mode not in {"scan","backtest"}:raise ValueError()
            if self.scan_lock.locked():return self.json_response({"error":"Tahlil bajarilmoqda, kuting"},409)
            await self.analyze([symbol],mode);return self.json_response(self.snapshot())
        except BrokerError as exc:return self.json_response({"error":str(exc)},503)
        except (ValueError,TypeError,AttributeError):return self.json_response({"error":"Noto‘g‘ri so‘rov"},400)
        except Exception:LOG.warning("Trading dashboard analysis failed");return self.json_response({"error":"Tahlil bajarilmadi"},503)

    @property
    def oauth_redirect(self):
        return self.public_url+"/trading/ctrader/callback"

    async def connect_broker(self,request):
        if not self.authorized(request) or request.headers.get("Origin")!=self.public_url:
            return web.Response(status=403,text="Forbidden")
        if not self.broker.oauth_ready:
            return web.Response(status=503,text="Open API ilovasi tasdig‘i va server sozlamalari kutilmoqda.")
        session=request.cookies["trading_session"];state=secrets.token_urlsafe(32)
        # One pending flow per admin session, short-lived and one-use.
        self.oauth_pending={session:(state,time.monotonic()+300)}
        params={"client_id":self.broker.client_id,"redirect_uri":self.oauth_redirect,"scope":"trading","product":"web","state":state}
        raise web.HTTPSeeOther("https://id.ctrader.com/my/settings/openapi/grantingaccess/?"+urlencode(params))

    async def broker_callback(self,request):
        if not self.authorized(request):
            return web.Response(status=403,text="Avval Trading saytiga administrator sifatida kiring.")
        session=request.cookies["trading_session"];pending=self.oauth_pending.pop(session,None)
        if not pending or time.monotonic()>=pending[1]:
            return web.Response(status=403,text="Avtorizatsiya eskirgan. Trading saytidan qayta boshlang.")
        # If the provider echoes state, it must match. Some cTrader flows only
        # return code. In either case the pending admin session and the exact
        # single broker DEMO account are required before tokens may be saved.
        state=request.query.get("state")
        if state is not None and not hmac.compare_digest(state,pending[0]):
            return web.Response(status=403,text="Avtorizatsiya mos kelmadi.")
        if request.query.get("error") or not request.query.get("code"):
            return web.Response(status=400,text="Ruxsat berilmadi.")
        try:
            await self.broker.authorize_code(request.query["code"],self.oauth_redirect)
        except BrokerError as exc:
            return web.Response(status=400,text=str(exc))
        except Exception:
            return web.Response(status=503,text="Broker ulanishi bajarilmadi.")
        raise web.HTTPSeeOther("/trading/")

    async def logout(self,request):
        if request.headers.get("Origin")!=self.public_url:return web.Response(status=403)
        self.sessions.pop(request.cookies.get("trading_session",""),None);response=web.HTTPSeeOther("/trading/");response.del_cookie("trading_session",path="/trading/");raise response

    def web_app(self):
        @web.middleware
        async def security(request,handler):
            try:response=await handler(request)
            except web.HTTPException as exc:response=exc
            response.headers.update({"Cache-Control":"no-store","X-Content-Type-Options":"nosniff","X-Frame-Options":"DENY","Referrer-Policy":"no-referrer","Content-Security-Policy":"default-src 'none'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; connect-src 'self'; img-src 'self' data:; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"});return response
        app=web.Application(middlewares=[security],client_max_size=4096)
        app.add_routes([web.get("/",self.root),web.get("/trading/",self.page),web.post("/trading/login",self.login),web.post("/trading/logout",self.logout),web.get("/trading/api/status",self.status_api),web.post("/trading/api/analyze",self.analyze_api),web.post("/trading/ctrader/connect",self.connect_broker),web.get("/trading/ctrader/callback",self.broker_callback)])
        if getattr(self.bot,"pair",None):app.router.add_post("/bot-subscription",self.bot.pair.endpoint)
        return app

    async def start(self):
        self.loop_task=asyncio.create_task(self.auto_loop(),name="trading-auto")
        try:
            port=int(os.getenv("SERVER_PORT","0"));parsed=urlsplit(self.public_url)
            if not port or parsed.scheme!="https" or not parsed.hostname:return
            self.runner=web.AppRunner(self.web_app(),access_log=None);await self.runner.setup();await web.TCPSite(self.runner,"0.0.0.0",port).start();LOG.info("Private Trading dashboard listening on hosting port")
        except Exception:LOG.warning("Trading dashboard startup failed; Telegram bot continues")

    async def stop(self):
        tasks=[t for t in (self.loop_task,self.job) if t and not t.done()]
        for t in tasks:t.cancel()
        await asyncio.gather(*tasks,return_exceptions=True)
        if self.runner:await self.runner.cleanup()
