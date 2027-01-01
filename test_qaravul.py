import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from qaravul import Monitor, read_json, send_private_archive, label

class QaravulTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/"qaravul-live.json"
        self.monitor=Monitor("TestBot",self.path)

    def test_detection_dedup(self):
        for _ in range(4):self.monitor.fail("Telegram polling","HTTP 502",evidence="Retry")
        self.assertEqual(len(self.monitor.active),1)
        self.assertEqual(len(self.monitor.outbox),1)
        self.assertEqual(next(iter(self.monitor.active.values()))["count"],4)
        self.assertIn("HTTP 502",self.monitor.outbox[0]["text"])

    def test_verified_recovery(self):
        self.monitor.fail("Telegram polling","HTTP 502")
        self.monitor.fail("Instagram","HTTP 403","12345")
        self.monitor.handle({"kind":"pulse"})
        self.assertEqual(len(self.monitor.active),1)
        self.assertEqual(len(self.monitor.recent),1)
        self.assertIn("BARTARAF ETILDI",self.monitor.outbox[-1]["text"])
        self.monitor.recover("Instagram","wrong")
        self.assertEqual(len(self.monitor.active),1)
        self.monitor.recover("Instagram","12345","Post confirmed")
        self.assertEqual(len(self.monitor.active),0)

    def test_persistence_and_secret_redaction(self):
        self.monitor.fail("Treyler","https://secret.example/token")
        self.monitor.save()
        second=Monitor("TestBot",self.path)
        self.assertEqual(len(second.active),1)
        self.assertEqual(len(second.outbox),1)
        self.assertNotIn("secret.example",self.path.read_text())
        self.assertEqual(label("123456789:ABCDEFGabcdef1234"),"Unknown")

    def test_archive_requires_private_channel(self):
        with patch("qaravul.telegram",return_value={"type":"channel","username":"public"}):
            with self.assertRaises(ValueError):send_private_archive("123:fake","-1001234","test")
        with patch("qaravul.telegram",side_effect=[{"type":"channel"},{"status":"administrator","can_post_messages":True},{"message_id":1}]) as api:
            result=send_private_archive("123:fake","-1001234","test")
            self.assertEqual(result["message_id"],1)
            self.assertEqual(api.call_args.args[1],"sendMessage")

    def test_real_supervisor_restart(self):
        script=Path(self.tmp.name)/"fake_bot.py"
        script.write_text("""import os,sys,time
from pathlib import Path
from qaravul import supervise,pulse
if os.getenv('QARAVUL_CHILD')!='1':
    raise SystemExit(supervise(__file__,'KinoZoneQR'))
flag=Path(__file__).with_suffix('.flag')
if not flag.exists():
    flag.touch()
    raise SystemExit(7)
pulse()
time.sleep(30)
""")
        env=dict(os.environ,QARAVUL_LIVE_PATH=str(self.path),PYTHONPATH=str(Path(__file__).resolve().parent))
        env.pop("QARAVUL_CHILD",None)
        env.pop("BOT_TOKEN",None)
        with subprocess.Popen([sys.executable,str(script)],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL) as proc:
            try:
                end=time.monotonic()+15
                while time.monotonic()<end:
                    data=read_json(self.path)
                    if data.get("restart_count",0)>=1 and data.get("state")=="running":break
                    time.sleep(.2)
                else:self.fail("Supervisor did not recover")
                self.assertTrue(any(i.get("code")=="EXIT 7" for i in data["recent"]))
                self.assertTrue(any("BARTARAF ETILDI" in i["text"] for i in data["outbox"]))
            finally:
                proc.terminate()
                proc.wait(timeout=15)

if __name__=="__main__":unittest.main()
