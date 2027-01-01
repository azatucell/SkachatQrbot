import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch
from qaravul import Monitor
from qaravul_repair import RepairQueue, classify, read, write

class RepairTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.monitor=Monitor("SkachatQr",self.root/"qaravul-live.json")
        with patch("qaravul_repair.current_commit",return_value="a"*40):
            self.worker=RepairQueue(self.monitor,self.root/"main.py")

    def test_safe_classification(self):
        self.assertEqual(classify({"code":"BOT_VERIFICATION_REQUIRED"}),"blocked_external")
        self.assertEqual(classify({"code":"HTTP 429"}),"blocked_external")
        self.assertEqual(classify({"code":"FORWARD_RESTRICTED"}),"blocked_external")
        self.assertEqual(classify({"code":"NETWORK","service":"Download retry"}),"local_retry")
        self.assertEqual(classify({"code":"TypeError","service":"download"}),"queued")
        self.monitor.release_started=10
        self.monitor.release_check(now=200)
        self.assertEqual(self.monitor.release["state"],"startup_check_failed")
        self.assertTrue(any(r["service"]=="Release guard" for r in self.monitor.active.values()))

    def test_durable_queue_and_recovery(self):
        self.monitor.fail("download","TypeError","tiktok.com",stage="platform_download",error_code="TypeError")
        self.worker.ingest();self.worker.ingest()
        self.assertEqual(len(self.worker.items),1)
        row=next(iter(self.worker.items.values()))
        self.assertEqual(row["state"],"queued");self.assertEqual(row["stage"],"platform_download")
        self.assertEqual(len(read(self.worker.path)["items"]),1)
        self.monitor.recover("download","tiktok.com","Keyingi sorov muvaffaqiyatli")
        self.worker.ingest()
        self.assertEqual(row["state"],"queued")
        self.monitor.fail("download","NETWORK","tiktok.com")
        self.worker.ingest()
        self.monitor.recover("download","tiktok.com","Keyingi sorov muvaffaqiyatli")
        self.worker.ingest()
        self.assertEqual(row["state"],"queued")
        self.assertTrue(any(x["state"]=="recovered" and x["code"]=="NETWORK" for x in self.worker.items.values()))

    def test_blocked_does_not_enter_ai_queue(self):
        self.monitor.fail("download","BOT_VERIFICATION_REQUIRED","tiktok.com",error_code="platform_auth")
        self.worker.ingest()
        self.assertEqual(next(iter(self.worker.items.values()))["state"],"blocked_external")
        with patch.dict("os.environ",{"GROQ_API_KEY":"fake"}),patch("qaravul_repair.propose_with_groq") as ai,patch("qaravul_repair.urllib.request.urlopen",side_effect=OSError):
            self.worker.ai_tick();ai.assert_not_called()

    def test_receipt_requires_verified_commit_poll_and_tests(self):
        self.monitor.fail("download","TypeError","tiktok.com");self.worker.ingest()
        row=next(iter(self.worker.items.values()))
        receipt={"id":row["id"],"state":"deployed_verified","commit":"b"*40,"tests":3,"deployed_at":10,"functional_verified":False}
        write(self.worker.results,{"results":[receipt]})
        with patch("qaravul_repair.current_commit",return_value="b"*40):
            self.worker.apply_results({"state":"running","last_poll_at":5},100)
            self.assertEqual(row["state"],"queued")
            self.worker.apply_results({"state":"running","last_poll_at":15},106)
            self.assertEqual(row["state"],"deployed_verified")
        self.assertTrue(any("Haqiqiy media so‘rovi hali tekshirilmagan" in x["text"] for x in self.monitor.outbox))
        self.assertFalse(self.monitor.active)

    def test_tiktok_real_retry_path_with_mock_network(self):
        try:import media
        except ImportError:self.skipTest("SkachatQr media module not present")
        async def run():
            calls=[]
            async def downloader(args,work,*a,**k):
                calls.append(work)
                if len(calls)==1:raise media.MediaError("temporary network problem","network",stage="platform_download",reason="NETWORK")
                (work/"media.mp4").write_bytes(b"fake-test-fixture"*100)
            with patch.object(media,"validate_web_url",new=AsyncMock()),patch.object(media,"node_runtime",return_value=None),patch.object(media,"ffmpeg_merge_args",return_value=[]),patch.object(media,"run_bounded",side_effect=downloader),patch.object(media.asyncio,"sleep",new=AsyncMock()),patch("qaravul.fail") as fail,patch("qaravul.recovered") as recovered:
                result=await media.download_web("https://www.tiktok.com/@test/video/12345678",self.root,max_bytes=100000,height=720,seconds=60,timeout=100,allowed=("tiktok.com",))
                self.assertTrue(result.is_file())
                self.assertEqual(len(calls),2)
                self.assertEqual(fail.call_args.args[0],"Download retry")
                self.assertEqual(recovered.call_args.args[1],fail.call_args.args[2])
        asyncio.run(run())

if __name__=="__main__":unittest.main()
