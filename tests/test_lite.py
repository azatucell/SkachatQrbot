import asyncio
import functools
import http.server
import importlib.util
import threading
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from main import Bot, Source, ConfigurationError, load_configuration
from media import (
    MIB, MediaError, checked_file, convert_media, direct_format, extract_url, download_web, DEFAULT_DOMAINS,
    parse_telegram, run_bounded, validate_web_url, classify_worker_error, node_runtime,
)


class ConfigurationTests(unittest.TestCase):
    def test_missing_token_message(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(ConfigurationError, "BOT_TOKEN_MISSING"):
                Bot(None)

    def test_invalid_token_message_does_not_expose_input(self):
        with patch.dict(os.environ, {"BOT_TOKEN": "my-private-invalid-value"}, clear=True):
            with self.assertRaises(ConfigurationError) as caught:
                Bot(None)
            self.assertIn("BOT_TOKEN_INVALID", str(caught.exception))
            self.assertNotIn("my-private-invalid-value", str(caught.exception))

    def test_empty_host_environment_falls_back_to_dotenv(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {"BOT_TOKEN": "", "ADMIN_ID": "42"}, clear=True):
            path = Path(folder) / ".env"
            path.write_text("BOT_TOKEN=12345:fake-token\nADMIN_ID=33\n")
            load_configuration(path)
            self.assertEqual(os.environ["BOT_TOKEN"], "12345:fake-token")
            self.assertEqual(os.environ["ADMIN_ID"], "42")


class URLTests(unittest.TestCase):
    def test_telegram(self):
        self.assertEqual(parse_telegram("https://t.me/s/channel/12?single"), ("@channel", 12))
        self.assertEqual(parse_telegram("https://t.me/c/1234567890/4"), (-1001234567890, 4))
        self.assertIsNone(parse_telegram("https://other.test/c/123/4"))
        self.assertIsNone(parse_telegram("https://t.me/+something"))
        self.assertEqual(extract_url("see https://youtu.be/example."), "https://youtu.be/example")

    def test_format_cap(self):
        self.assertIn("height<=480", direct_format(480))
        self.assertNotIn("height<=720", direct_format(480))

    def test_worker_error_classification(self):
        self.assertEqual(classify_worker_error("Sign in to confirm you’re not a bot", True).code, "platform_auth")
        self.assertEqual(classify_worker_error("HTTP Error 429: Too Many Requests", True).code, "platform_block")
        self.assertEqual(classify_worker_error("Requested format is not available", True).code, "format")
        err = classify_worker_error("private video https://example.test/secret", True)
        self.assertEqual(err.code, "unavailable")
        self.assertNotIn("secret", str(err))

    def test_format_size_cap(self):
        selector = direct_format(480, 12345)
        self.assertIn("filesize<=?12345", selector)
        self.assertIn("[vcodec!=?none][acodec!=?none]", selector)

    def test_size_limit(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "test"
            path.write_bytes(b"12345")
            self.assertEqual(checked_file(path, 5), path)
            with self.assertRaises(MediaError):
                checked_file(path, 4)


class AsyncTests(unittest.IsolatedAsyncioTestCase):
    async def test_bad_hosts(self):
        for url in ("http://127.0.0.1", "http://169.254.169.254/latest", "https://youtube.com.example.org/test", "https://name:pass@youtube.com/test"):
            with self.subTest(url=url), self.assertRaises(MediaError):
                await validate_web_url(url)

    async def test_job_lock_and_cancel(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {
            "BOT_TOKEN": "12345:fake", "SKACHATQR_DATA_DIR": folder,
            "ADMIN_ID": "1", "API_ID": "", "API_HASH": "", "SESSION_STRING": "",
            "ALLOWED_TELEGRAM_USERS": "",
        }, clear=False):
            bot = Bot(None)
            bot.tell = AsyncMock()
            async def slow(_work):
                await asyncio.sleep(30)
            await bot.start_job(1, slow)
            await asyncio.sleep(0.02)
            first = bot.task
            await bot.start_job(2, slow)
            self.assertIs(bot.task, first)
            self.assertEqual(bot.owner, 1)
            bot.task.cancel()
            await bot.task
            self.assertIsNone(bot.owner)

    async def test_private_link_denied(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {
            "BOT_TOKEN": "12345:fake", "SKACHATQR_DATA_DIR": folder, "ADMIN_ID": "1",
            "ALLOWED_TELEGRAM_USERS": "",
        }, clear=False):
            bot = Bot(None)
            bot.api = AsyncMock()
            with self.assertRaises(MediaError):
                await bot.telegram_link(2, -100123456789, 1, Path(folder))
            bot.api.assert_not_awaited()

    async def test_telegram_forward_keeps_source(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {
            "BOT_TOKEN": "12345:fake", "SKACHATQR_DATA_DIR": folder,
        }, clear=True):
            bot = Bot(None)
            bot.api = AsyncMock(return_value={"video": {"file_id": "example", "file_size": 123}})
            await bot.telegram_link(2, "@publictest", 1, Path(folder))
            bot.api.assert_awaited_once_with("forwardMessage", {"chat_id": 2, "from_chat_id": "@publictest", "message_id": 1})
            self.assertEqual(bot.last[2].file_id, "example")

    async def test_download_retry_lower_quality(self):
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder)
            calls = []
            async def worker(args, target, limit, timeout):
                calls.append(args)
                if len(calls) == 1:
                    raise MediaError("too big", "size")
                (target / "media.mp4").write_bytes(b"test-media")
            with patch("media.validate_web_url", new=AsyncMock()), patch("media.run_bounded", side_effect=worker), patch("media.ffmpeg_merge_args", return_value=[]):
                result = await download_web("https://youtube.com/test", work, max_bytes=MIB, height=480, seconds=60, timeout=30, allowed=DEFAULT_DOMAINS)
            self.assertEqual(len(calls), 2)
            self.assertIn("height<=360", calls[1][calls[1].index("--format") + 1])
            self.assertEqual(result.read_bytes(), b"test-media")

    async def test_platform_block_is_not_retried(self):
        with tempfile.TemporaryDirectory() as folder:
            with patch("media.validate_web_url", new=AsyncMock()), patch("media.run_bounded", new=AsyncMock(side_effect=MediaError("blocked", "platform_auth"))) as worker, patch("media.ffmpeg_merge_args", return_value=[]):
                with self.assertRaises(MediaError):
                    await download_web("https://youtube.com/test", Path(folder), max_bytes=MIB, height=480, seconds=60, timeout=30, allowed=DEFAULT_DOMAINS)
                self.assertEqual(worker.await_count, 1)

    async def test_process_limit(self):
        import sys
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder)
            with self.assertRaises(MediaError):
                await run_bounded([sys.executable, "-c", "from pathlib import Path; Path('big').write_bytes(b'x'*2048)"], work, 1024, 5)

    @unittest.skipUnless(shutil.which("ffmpeg") and importlib.util.find_spec("yt_dlp"),
                         "ffmpeg/yt-dlp not installed")
    async def test_downloader_local_original_media(self):
        class Quiet(http.server.SimpleHTTPRequestHandler):
            def log_message(self, *args):
                pass
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "source"
            source.mkdir()
            work = root / "work"
            work.mkdir()
            original = source / "test.mp4"
            subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f",
                            "lavfi", "-i", "color=c=blue:s=160x120:d=1", "-f", "lavfi",
                            "-i", "anullsrc=r=44100:cl=mono", "-shortest", "-c:v", "libx264",
                            "-threads", "1", "-pix_fmt", "yuv420p", "-c:a", "aac", str(original)], check=True)
            server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(source)))
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            url = f"http://127.0.0.1:{server.server_port}/test.mp4"
            try:
                # Bypass URL validation ONLY in this test for its own synthetic silent clip.
                with patch("media.validate_web_url", new=AsyncMock(return_value=url)):
                    result = await download_web(url, work, max_bytes=5*MIB, height=480,
                                                seconds=60, timeout=30, allowed=DEFAULT_DOMAINS)
                self.assertEqual(result.read_bytes(), original.read_bytes())
            finally:
                await asyncio.to_thread(server.shutdown)
                server.server_close()

    @unittest.skipUnless(shutil.which("ffmpeg"), "system ffmpeg not installed")
    async def test_ffmpeg_media(self):
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder)
            source = work / "sample.mp4"
            # Silent original test pattern only.
            subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                            "-f", "lavfi", "-i", "color=c=blue:s=160x120:d=1",
                            "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono",
                            "-shortest", "-c:v", "libx264", "-threads", "1",
                            "-pix_fmt", "yuv420p", "-c:a", "aac", str(source)], check=True)
            self.assertTrue((await convert_media(source, work, "audio", 5*MIB, 30)).is_file())
            self.assertTrue((await convert_media(source, work, "note", 5*MIB, 30)).is_file())
            self.assertTrue((await convert_media(source, work, "recognize", 5*MIB, 30)).is_file())


if __name__ == "__main__":
    unittest.main()
