import asyncio, os, tempfile, unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from aiohttp.test_utils import TestClient, TestServer
from ctrader_data import CTraderData, BrokerError, decode_bars
from trading import TradingService

class TradingTest(unittest.IsolatedAsyncioTestCase):
    async def test_demo_only_and_private_dashboard(self):
        with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,{'TRADING_PUBLIC_URL':'https://example.test'},clear=True):
            bot=SimpleNamespace(data=Path(tmp),session=None,admin=9,t=lambda *a:'Back')
            svc=TradingService(bot)
            self.assertEqual(svc.broker.status(),'not_configured')
            self.assertEqual(svc.snapshot()['history'],[])
            with self.assertRaises(BrokerError):await svc.analyze(['XAUUSD'])
            code=svc.issue_code();self.assertIsNone(svc.consume_code('bad'))
            token=svc.consume_code(code);self.assertTrue(token);self.assertIsNone(svc.consume_code(code))
            async with TestClient(TestServer(svc.web_app())) as c:
                unauth=await c.get('/trading/api/status');self.assertEqual(unauth.status,401)
                auth=await c.get('/trading/api/status',headers={'Cookie':'trading_session='+token});self.assertEqual(auth.status,200);self.assertEqual((await auth.json())['broker'],'not_configured')
                missing=await c.post('/trading/api/analyze',json={'symbol':'XAUUSD','mode':'scan'},headers={'Cookie':'trading_session='+token,'Origin':'https://example.test'});self.assertEqual(missing.status,503)
            now=datetime.now(timezone.utc);minute=int(now.timestamp()//900)*15
            raw=[{'utcTimestampInMinutes':minute-15*i,'low':190000000,'deltaOpen':50000,'deltaHigh':100000,'deltaClose':80000} for i in range(70)]
            bars=decode_bars(raw,now);self.assertEqual(len(bars),69);self.assertAlmostEqual(bars[-1].close,1900.8)
            with self.assertRaises(BrokerError):await svc.broker.request(None,2106,{})

if __name__=='__main__':unittest.main()
