import asyncio
import time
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

from main import Bot, Source, ConfigurationError, load_configuration, TelegramError, ARCHIVE_REQUEST_ID
from media import (
    MIB, MediaError, checked_file, convert_media, direct_format, extract_url, download_web, DEFAULT_DOMAINS,
    parse_telegram, run_bounded, validate_web_url, classify_worker_error, node_runtime,
    probe_media, ensure_iphone_video, progress_percent, direct_target, PublicResolver, normalize_platform_url,
    validate_public_instagram_info, is_instagram_post, public_instagram_ref,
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
        self.assertEqual(parse_telegram("https://t.me/c/1234567890/99/4"),(-1001234567890,4))
        self.assertEqual(parse_telegram("tg://resolve?domain=channel&post=12"),("@channel",12))
        self.assertEqual(parse_telegram("tg://privatepost?channel=1234567890&post=4"),(-1001234567890,4))
        self.assertEqual(extract_url("see https://youtu.be/example."), "https://youtu.be/example")

    def test_format_cap(self):
        self.assertIn("height<=480", direct_format(480))
        self.assertNotIn("height<=720", direct_format(480))

    def test_worker_error_classification(self):
        self.assertEqual(classify_worker_error("Sign in to confirm you’re not a bot", True).code, "platform_auth")
        self.assertEqual(classify_worker_error("HTTP Error 429: Too Many Requests", True).code, "platform_rate")
        self.assertEqual(classify_worker_error("You have exceeded the rate-limit for accessing posts anonymously", True).code, "platform_rate")
        self.assertEqual(classify_worker_error("Requested format is not available", True).code, "format")
        empty=classify_worker_error("Instagram sent an empty media response. If not accessible then log in.",True)
        self.assertEqual(empty.code, "empty_response")
        self.assertEqual(empty.reason,"INSTAGRAM_EMPTY_RESPONSE")
        private=classify_worker_error("This content is only available for registered users who follow this account",True)
        self.assertEqual(private.code,"protected")
        self.assertEqual(private.reason,"PRIVATE_FOLLOWERS_ONLY")
        err = classify_worker_error("private video https://example.test/secret", True)
        self.assertEqual(err.code, "unavailable")
        self.assertNotIn("secret", str(err))

    def test_format_size_cap(self):
        selector = direct_format(480, 12345)
        self.assertIn("filesize<=?12345", selector)
        self.assertIn("[vcodec!=?none][acodec!=?none]", selector)

    def test_instagram_public_info_validation(self):
        public={"extractor_key":"Instagram","requested_formats":[{"url":"https://scontent.example.cdninstagram.com/example.mp4"}]}
        validate_public_instagram_info(public)
        for info in ({**public,"availability":"private"}, {**public,"has_drm":True},
                     {"extractor_key":"Instagram","url":"https://127.0.0.1/private"},
                     {"extractor_key":"Youtube","url":"https://scontent.example.cdninstagram.com/example.mp4"}):
            with self.assertRaises(MediaError):
                validate_public_instagram_info(info)

    def test_platform_share_url_cleanup(self):
        self.assertEqual(normalize_platform_url("https://www.instagram.com/reel/Ab_C12/?igsh=tracking"),"https://www.instagram.com/reel/Ab_C12/")
        self.assertTrue(is_instagram_post("https://www.instagram.com/reel/Ab_C12/"))
        self.assertTrue(is_instagram_post("https://www.instagram.com/share/reel/ABC123/"))
        self.assertEqual(public_instagram_ref("https://www.instagram.com/reel/Ab_C12/?private=secret"),"Ab_C12")
        self.assertEqual(public_instagram_ref("https://www.instagram.com/reel/"+"A"*29+"/"),"")
        self.assertFalse(is_instagram_post("https://www.instagram.com/accounts/login/"))
        self.assertEqual(normalize_platform_url("https://www.tiktok.com/@example/video/12345?share_token=x"),"https://www.tiktok.com/@example/video/12345")
        self.assertEqual(normalize_platform_url("https://youtube.com/watch?v=abc&list=xyz"),"https://youtube.com/watch?v=abc&list=xyz")
        self.assertEqual(normalize_platform_url("https://instagram.com.example.org/reel/abc/?igsh=x"),"https://instagram.com.example.org/reel/abc/?igsh=x")

    def test_direct_target_rejects_local(self):
        for url in ["http://127.0.0.1/a.mp4","http://[::1]/video","http://169.254.169.254/a","https://user:password@example.org/a","http://localhost/test","http://example.org:8080/a"]:
            with self.assertRaises(MediaError):
                direct_target(url)
        self.assertEqual(direct_target("https://example.org/a.mp4"),"example.org")

    def test_progress_percent(self):
        self.assertEqual(progress_percent("SKACHAT_PROGRESS  47.5%"),47)
        self.assertIsNone(progress_percent("private message"))

    def test_instagram_no_public_metadata_classification(self):
        err=classify_worker_error("WARNING: No CSRF token set by Instagram API\nERROR: Instagram sent an empty media response",True)
        self.assertEqual(err.code,"empty_response")
        self.assertEqual(err.reason,"INSTAGRAM_NO_PUBLIC_METADATA")

    def test_precise_localized_diagnostic(self):
        from bot_extras import format_job_error
        error=classify_worker_error("ERROR: request redirected to the login page. https://example.org/secret",True)
        self.assertEqual(error.reason,"LOGIN_REDIRECT")
        message=format_job_error("uz","download","www.instagram.com","instagram_metadata",error.code,error.reason,1)
        self.assertIn("Instagram",message)
        self.assertIn("LOGIN_REDIRECT",message)
        self.assertIn("post maʼlumotlarini",message)
        self.assertNotIn("secret",message)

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
            first = bot.active_downloads[1]
            await bot.start_job(2, slow)
            second = bot.active_downloads[2]
            self.assertIsNot(first, second)
            await bot.start_job(1, slow)
            self.assertIs(bot.active_downloads[1], first)
            first.cancel()
            await first
            self.assertFalse(second.cancelled())
            second.cancel()
            await asyncio.gather(second, return_exceptions=True)
            await asyncio.sleep(0)
            self.assertEqual(bot.active_downloads, {})

    async def test_private_link_denied(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {
            "BOT_TOKEN": "12345:fake", "SKACHATQR_DATA_DIR": folder, "ADMIN_ID": "1",
            "ALLOWED_TELEGRAM_USERS": "",
        }, clear=False):
            bot = Bot(None)
            bot.api = AsyncMock(side_effect=[{"type":"channel"}, {"status":"left"}])
            with self.assertRaises(MediaError):
                await bot.telegram_link(2, -100123456789, 1, Path(folder))
            self.assertEqual([c.args[0] for c in bot.api.await_args_list], ["getChat", "getChatMember"])

    async def test_save_youtube_choices(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {
            "BOT_TOKEN":"12345:fake", "SKACHATQR_DATA_DIR":folder},clear=True):
            bot=Bot(None)
            bot.languages["2"]="uz"
            bot.tell=AsyncMock()
            bot.api=AsyncMock()
            bot.run_job=AsyncMock()
            chat={"type":"private","id":2}
            for idx,mode in enumerate(("720","mp3")):
                await bot.handle({"message":{"chat":chat,"message_id":10,"text":"youtu.be/jNQXAC9IVRw?t=8"}})
                await bot.active_downloads[2]
                await asyncio.sleep(0)
                bot.handle_link=AsyncMock()
                await bot.run_job.await_args.args[1](Path(folder))
                bot.handle_link.assert_awaited_once_with(2,"https://www.youtube.com/watch?v=jNQXAC9IVRw",Path(folder))
                rows=bot.tell.await_args.kwargs["markup"]["inline_keyboard"]
                self.assertEqual(rows[0][0]["url"],"https://vidssave.com/hot-topic?videoType=watch&v=jNQXAC9IVRw")
                data=next(b["callback_data"] for row in rows for b in row if b.get("callback_data","").endswith(":"+mode))
                await bot.youtube_pick(3,data,{"chat":chat})
                self.assertFalse(bot.active_downloads)
                await bot.handle_callback({"id":"1","from":{"id":2},"message":{"chat":chat,"message_id":11},"data":data})
                await bot.active_downloads[2]
                await asyncio.sleep(0)
                bot.handle_link=AsyncMock()
                await bot.run_job.await_args.args[1](Path(folder))
                bot.handle_link.assert_awaited_once_with(2,"https://www.youtube.com/watch?v=jNQXAC9IVRw",Path(folder),
                                                         audio=mode=="mp3",height=720 if idx==0 else 1080)
                self.assertNotIn(2,bot.youtube_choices)

    async def test_save_photo_and_archive_write_fallback(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {
            "BOT_TOKEN":"12345:fake","SKACHATQR_DATA_DIR":folder,"ARCHIVE_CHANNEL_ID":"-10077777"},clear=True):
            bot=Bot(None)
            bot.archive_ready=True
            bot.api=AsyncMock(side_effect=[{"type":"channel","username":"publictest"},
                TelegramError(403,"not enough rights to send photos"),
                {"message_id":3,"photo":[{"file_id":"small"},{"file_id":"full"}]}])
            await bot.handle_link(2,extract_url("t.me/s/publictest/100?single"),Path(folder))
            self.assertEqual(bot.last[2].file_id,"full")
            self.assertEqual(bot.last[2].kind,"photo")
            self.assertEqual(bot.api.await_args.args[1]["chat_id"],2)
            self.assertEqual(parse_telegram(extract_url("www.telegram.me/c/123456/11/52")) ,(-100123456,52))

    async def test_telegram_forward_keeps_source(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {
            "BOT_TOKEN": "12345:fake", "SKACHATQR_DATA_DIR": folder,
        }, clear=True):
            bot = Bot(None)
            bot.api = AsyncMock(side_effect=[{"type":"channel","username":"publictest"}, {"message_id":10,"video":{"file_id":"example","file_size":123}}])
            await bot.telegram_link(2, "@publictest", 1, Path(folder))
            bot.api.assert_awaited_with("forwardMessage", {"chat_id": 2, "from_chat_id": "@publictest", "message_id": 1})
            self.assertEqual(bot.last[2].file_id, "example")

    async def test_native_two_gib_archive_no_disk_or_reupload(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {
            "BOT_TOKEN":"12345:fake", "SKACHATQR_DATA_DIR":folder, "ARCHIVE_CHANNEL_ID":"-10099999999",
        }, clear=True):
            bot=Bot(None)
            bot.archive_ready=True
            bot.api=AsyncMock(side_effect=[{"type":"channel"}, {"status":"member"},
                {"message_id":99,"document":{"file_id":"giant","file_size":2048*MIB,"file_name":"original.mkv","mime_type":"video/x-matroska"}},
                {"message_id":100}])
            bot.get_bot_file=AsyncMock()
            bot.send_file=AsyncMock()
            await bot.telegram_link(22,-100123456789,7,Path(folder))
            self.assertEqual([x.args[0] for x in bot.api.await_args_list],["getChat","getChatMember","forwardMessage","copyMessage"])
            self.assertEqual(bot.last[22].file_size,2048*MIB)
            self.assertEqual(bot.last[22].archive_message,99)
            self.assertEqual(bot.last[22].kind,"video")
            self.assertIsNone(bot.last[22].path)
            self.assertEqual(list(bot.cache.iterdir()),[])
            bot.get_bot_file.assert_not_awaited()
            bot.send_file.assert_not_awaited()

    async def test_protected_post_never_forwarded(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {
            "BOT_TOKEN":"12345:fake","SKACHATQR_DATA_DIR":folder,
        }, clear=True):
            bot=Bot(None)
            bot.api=AsyncMock(return_value={"type":"channel","has_protected_content":True})
            with self.assertRaises(MediaError) as err:
                await bot.telegram_link(2,-10012345,9,Path(folder))
            self.assertEqual(err.exception.code,"protected")
            bot.api.assert_awaited_once()

    async def test_native_archive_selector_admin_and_restart(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {
            "BOT_TOKEN":"12345:fake","SKACHATQR_DATA_DIR":folder,"ADMIN_ID":"9",
        }, clear=True):
            bot=Bot(None)
            bot.api=AsyncMock(side_effect=[{"id":33},{"type":"channel"},
                {"status":"administrator","can_post_messages":True},{"status":"creator"},{}])
            await bot.select_archive(8,{"request_id":ARCHIVE_REQUEST_ID,"chat_id":-10012345})
            bot.api.assert_not_awaited()
            await bot.select_archive(9,{"request_id":ARCHIVE_REQUEST_ID,"chat_id":-10012345})
            self.assertTrue(bot.archive_ready)
            self.assertEqual(Bot(None).archive,"-10012345")
            self.assertFalse(any("request_chat" in b for row in bot.keyboard(8)["keyboard"] for b in row))
            self.assertFalse(any("request_chat" in b for row in bot.keyboard(9)["keyboard"] for b in row))
            self.assertFalse(any("request_chat" in b for row in bot.office_keyboard(9,"archive")["keyboard"] for b in row))
            self.assertEqual(len(bot.keyboard(9)["keyboard"]),1)
            self.assertEqual(len(bot.keyboard(8)["keyboard"]),1)

    async def test_attachment_two_gib_uses_only_native_copy(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {
            "BOT_TOKEN":"12345:fake","SKACHATQR_DATA_DIR":folder,"ARCHIVE_CHANNEL_ID":"-10012345",
        }, clear=True):
            bot=Bot(None)
            bot.archive_ready=True
            bot.api=AsyncMock(side_effect=[{"message_id":20},{"message_id":21}])
            msg={"message_id":10,"document":{"file_id":"large","file_size":2048*MIB,"file_name":"a.zip"}}
            source=bot.source_from_message(msg)
            await bot.accept_attachment(2,msg,source,Path(folder))
            self.assertEqual([x.args[0] for x in bot.api.await_args_list],["copyMessage","copyMessage"])
            self.assertEqual(bot.last[2].archive_message,20)
            self.assertEqual(bot.last[2].kind,"document")
            self.assertIsNone(bot.last[2].path)

    async def test_no_persistent_media_cache(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {
            "BOT_TOKEN":"12345:fake","SKACHATQR_DATA_DIR":folder,
        }, clear=True):
            bot=Bot(None)
            path=bot.work/"media.mp4"
            path.write_bytes(b"test")
            bot.remember_path(1,path,Source(1,file_id="same"))
            self.assertTrue(path.exists())
            self.assertEqual(list(bot.cache.iterdir()),[])
            self.assertIsNone(Bot(None).last[1].path)

    async def test_instagram_replay_own_delivery_only(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {
            "BOT_TOKEN":"12345:fake","SKACHATQR_DATA_DIR":folder,
        }, clear=True):
            bot=Bot(None)
            url="https://www.instagram.com/reel/sample/?igsh=abc"
            key=bot.instagram_delivery_key(1,url,False)
            bot.remember_instagram_delivery(key,Source(time.time(),file_id="video-id",file_type="video"))
            restored=Bot(None)
            restored.api=AsyncMock(return_value={"message_id":21,"video":{"file_id":"video-id","file_size":123}})
            with patch("main.download_web",new=AsyncMock()) as download:
                await restored.handle_link(1,url,Path(folder))
                download.assert_not_awaited()
            restored.api.assert_awaited_once_with("sendVideo",{"chat_id":1,"video":"video-id"})
            self.assertFalse(await restored.replay_instagram_delivery(2,key))
            self.assertFalse(await restored.replay_instagram_delivery(1,bot.instagram_delivery_key(1,url,True)))
            self.assertIsNone(restored.last[1].path)
            self.assertEqual(list(restored.cache.iterdir()),[])

    async def test_instagram_archive_replay_only_native_copy(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {
            "BOT_TOKEN":"12345:fake","SKACHATQR_DATA_DIR":folder,"ARCHIVE_CHANNEL_ID":"-10012345",
        }, clear=True):
            bot=Bot(None)
            bot.archive_ready=True
            key=bot.instagram_delivery_key(1,"https://www.instagram.com/reel/sample/",False)
            bot.remember_instagram_delivery(key,Source(time.time(),file_id="id",file_type="video",peer=bot.archive,archive_message=12,message_id=12))
            bot.api=AsyncMock(return_value={"message_id":20})
            self.assertTrue(await bot.replay_instagram_delivery(1,key))
            bot.api.assert_awaited_once_with("copyMessage",{"chat_id":1,"from_chat_id":bot.archive,"message_id":12})

    async def test_source_persist_and_users_isolated(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {
            "BOT_TOKEN": "12345:fake", "SKACHATQR_DATA_DIR": folder,
        }, clear=True):
            bot = Bot(None)
            bot.remember(1, Source(1, file_id="first", archive_message=12))
            bot.remember(2, Source(1, file_id="second", archive_message=13))
            restored = Bot(None)
            self.assertEqual(restored.last[1].file_id, "first")
            self.assertEqual(restored.last[2].archive_message, 13)

    async def test_language_callback_and_persistence(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {
            "BOT_TOKEN": "12345:fake", "SKACHATQR_DATA_DIR": folder,
        }, clear=True):
            bot = Bot(None)
            bot.api = AsyncMock(return_value={})
            await bot.handle({"message":{"chat":{"id":3,"type":"private"},"text":"/start","from":{"first_name":"Test"}}})
            self.assertIn("keyboard",bot.api.await_args.args[1]["reply_markup"])
            self.assertEqual(bot.api.await_args.args[1]["parse_mode"],"HTML")
            self.assertIn("<b>Assalomu alaykum va rahmatullohi va barokatuh!</b>",bot.api.await_args.args[1]["text"])
            await bot.handle({"callback_query":{"id":"x","from":{"id":3,"first_name":"Test"},"data":"lang:ru"}})
            self.assertEqual(Bot(None).language(3),"ru")

    async def test_channel_command_requires_admin_confirmation_and_persists(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ,{
            "BOT_TOKEN":"12345:fake","SKACHATQR_DATA_DIR":folder,"ADMIN_ID":"9",
        },clear=True):
            bot=Bot(None);bot.bot_id=33;bot.languages["9"]="uz"
            channel=-10012345
            async def mock_api(method,payload=None,**kwargs):
                payload=payload or {}
                if method=="getMe":return {"id":33}
                if method=="getChat":return {"type":"channel"}
                if method=="getChatMember":
                    return {"status":"creator"} if payload["user_id"]==9 else {"status":"administrator","can_post_messages":True}
                if method=="sendMessage":return {"message_id":50}
                return True
            bot.api=AsyncMock(side_effect=mock_api)
            post={"chat":{"id":channel,"type":"channel","title":"Private archive"},"message_id":1,"text":"/kanal"}
            await bot.handle({"channel_post":post})
            self.assertFalse(bot.archive_ready)
            token=next(iter(bot.archive_pending))
            messages=[call.args[1] for call in bot.api.await_args_list if call.args[0]=="sendMessage"]
            self.assertTrue(any(x["chat_id"]==9 and x.get("reply_markup",{}).get("inline_keyboard") for x in messages))
            await bot.handle_callback({"id":"x","from":{"id":8},"data":"archive_confirm:"+token,"message":{"chat":{"id":8,"type":"private"}}})
            self.assertFalse(bot.archive_ready)
            await bot.handle_callback({"id":"x","from":{"id":9},"data":"archive_confirm:"+token,"message":{"chat":{"id":9,"type":"private"}}})
            self.assertTrue(bot.archive_ready)
            self.assertEqual(bot.archive,str(channel))
            self.assertEqual(Bot(None).archive,str(channel))
            self.assertFalse(bot.archive_pending)
            self.assertTrue(any(call.args[0]=="editMessageText" and call.args[1]["chat_id"]==str(channel) for call in bot.api.await_args_list))

    async def test_channel_command_unrelated_and_protected_do_not_bind(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ,{
            "BOT_TOKEN":"12345:fake","SKACHATQR_DATA_DIR":folder,"ADMIN_ID":"9",
        },clear=True):
            bot=Bot(None);bot.bot_id=33
            post={"chat":{"id":-10012345,"type":"channel","title":"Test"},"text":"/kanal"}
            bot.api=AsyncMock(return_value={"status":"member"})
            await bot.handle({"channel_post":post})
            self.assertFalse(bot.archive_pending);self.assertFalse(bot.archive_ready)
            bot.api.assert_awaited_once()
            bot.api=AsyncMock(side_effect=[{"status":"administrator"},{"type":"channel","has_protected_content":True},{"message_id":50}])
            await bot.handle({"channel_post":post})
            self.assertFalse(bot.archive_pending);self.assertFalse(bot.archive_ready)
            self.assertEqual(bot.api.await_args.args[1]["chat_id"],9)

    async def test_channel_confirmation_requires_real_post(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ,{
            "BOT_TOKEN":"12345:fake","SKACHATQR_DATA_DIR":folder,"ADMIN_ID":"9",
        },clear=True):
            bot=Bot(None);bot.bot_id=33
            bot.api=AsyncMock(side_effect=[{"id":33},{"type":"channel"},{"status":"administrator","can_post_messages":True},{"status":"creator"},TelegramError(403,"Forbidden"),{"message_id":5}])
            result=await bot.select_archive(9,{"request_id":ARCHIVE_REQUEST_ID,"chat_id":-10012345},verify_post=True)
            self.assertFalse(result);self.assertFalse(bot.archive_ready)
            self.assertFalse(bot.archive_path.exists())

    async def test_only_start_command_is_registered(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ,{
            "BOT_TOKEN":"12345:fake","SKACHATQR_DATA_DIR":folder,"ADMIN_ID":"9",
        },clear=True):
            bot=Bot(None);bot.api=AsyncMock(return_value=True)
            await bot.clear_bot_commands()
            registrations=[call.args[1] for call in bot.api.await_args_list if call.args[0]=="setMyCommands"]
            self.assertTrue(registrations)
            for payload in registrations:
                self.assertEqual([c["command"] for c in payload["commands"]],["start"])

    async def test_save_admin_single_row(self):
        from office import LANG_CHOICES
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {
            "BOT_TOKEN":"12345:fake","SKACHATQR_DATA_DIR":folder,"ADMIN_ID":"9",
        }, clear=True):
            bot=Bot(None);bot.api=AsyncMock(return_value={"message_id":35})
            async def press(text):
                await bot.handle({"message":{"chat":{"id":9,"type":"private"},"message_id":12,"text":text}})
            await press("/start")
            self.assertEqual(bot.office_screens[9],"language")
            self.assertEqual(len(bot.office_keyboard(9,"language")["keyboard"][0]),3)
            await press("O‘zbekcha")
            self.assertEqual(Bot(None).language(9),"uz")
            for cmd in ("/language","/goal","/signalstats","/debug","/admin","Русский","🌐 Til"):
                await press(cmd)
                self.assertEqual(bot.office_screens[9],"main")
                self.assertEqual(bot.language(9),"uz")
            await bot.handle_callback({"id":"x","from":{"id":9},"data":"lang:ru"})
            self.assertEqual(Bot(None).language(9),"uz")
            self.assertEqual([[b["text"] for b in row] for row in bot.office_keyboard(9,"main")["keyboard"]],
              [["📥 Save","⚙️ Admin panel"]])
            await press("Save")
            self.assertEqual(bot.office_screens[9],"save")
            keys=[b["text"] for row in bot.office_keyboard(9,"save")["keyboard"] for b in row]
            self.assertEqual(keys,[bot.t(9,"menu")])
            intro=bot.office_label(9,"save_intro")
            for service in ("Instagram","TikTok","YouTube","Telegram","Super Download","Audio","Dumaloq video","Shazam"):
                self.assertIn(service,intro)
            bot.last[9]=Source(time.time(),file_id="sample",kind="video")
            result_keys=[b["text"] for row in bot.office_keyboard(9,"result")["keyboard"] for b in row]
            for service in ("🎵 Qo‘shiqni tanish","🎥 Dumaloq video","🎧 Audio ajratish"):
                self.assertIn(service,result_keys)

            await press("📈 Trading")
            self.assertEqual(bot.office_screens[9],"main")
            await press(bot.t(9,"menu"))
            bot.languages["8"]="uz"
            self.assertEqual(bot.office_keyboard(8,"main")["keyboard"],[[{"text":"📥 Save"}]])
            for retired in ("/trading","📈 Trading","⚙️ Admin panel","/bank","/help","Qo‘shimcha xizmatlar","🎨 Sticker Studio"):
                await bot.handle({"message":{"chat":{"id":8,"type":"private"},"message_id":14,"text":retired}})
                self.assertEqual(bot.office_screens[8],"main")
            await press("⚙️ Admin panel")
            self.assertEqual(bot.office_screens[9],"admin")
            self.assertNotIn("🛡 QARAVUL 24/7",[b["text"] for row in bot.office_keyboard(9,"admin")["keyboard"] for b in row])

    async def test_admin_new_panel_and_maintenance_persist(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ,{
            "BOT_TOKEN":"12345:fake","SKACHATQR_DATA_DIR":folder,"ADMIN_ID":"9","ARCHIVE_CHANNEL_ID":"-10012345",
        },clear=True):
            bot=Bot(None);bot.languages.update({"9":"uz","8":"ru"});bot.api=AsyncMock(return_value={"message_id":30})
            keys=[b["text"] for row in bot.office_keyboard(9,"admin")["keyboard"] for b in row]
            self.assertNotIn(bot.office_label(9,"archive"),keys)
            for key in ("sub","stats","broadcast","maintenance"):self.assertIn(bot.office_label(9,key),keys)
            async def press(user,text):
                await bot.handle({"message":{"chat":{"id":user,"type":"private"},"from":{"id":user,"first_name":"Name"},"text":text}})
            await press(9,bot.office_label(9,"maintenance_on"))
            self.assertTrue(Bot(None).office_settings["maintenance"])
            self.assertEqual(Bot(None).archive,"-10012345")
            await press(8,"/start")
            self.assertEqual(bot.office_screens[8],"maintenance_notice")
            self.assertIn("404",bot.api.await_args.args[1]["text"])
            self.assertIn("технические",bot.api.await_args.args[1]["text"])
            bot.start_job=AsyncMock()
            await press(8,bot.office_label(8,"maintenance_off"))
            self.assertTrue(bot.office_settings["maintenance"])
            await press(9,bot.office_label(9,"maintenance_off"))
            self.assertFalse(Bot(None).office_settings["maintenance"])
            self.assertEqual(bot.office_screens[9],"maintenance")

    async def test_top_three_names_and_links(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ,{
            "BOT_TOKEN":"12345:fake","SKACHATQR_DATA_DIR":folder,"ADMIN_ID":"9",
        },clear=True):
            bot=Bot(None);bot.languages["9"]="uz"
            for uid,count,name in [(1,10,"A <B>"),(2,8,"Second"),(3,7,"Third"),(4,1,"Fourth")]:
                bot.track_user(uid,{"first_name":name})
                for _ in range(count):bot.track_success(uid,"download","instagram.com")
            restored=Bot(None);restored.languages["9"]="uz"
            stats=restored.stats_text(9)
            self.assertIn('href="tg://user?id=1">A &lt;B&gt;</a> — 10',stats)
            self.assertIn("Second",stats);self.assertIn("Third",stats);self.assertNotIn("Fourth",stats)
            self.assertEqual(restored.stats_text(8),"")
            restored.api=AsyncMock(return_value={"message_id":30})
            await restored.show_screen(9,"stats")
            self.assertEqual(restored.api.await_args.args[1]["parse_mode"],"HTML")

    async def test_broadcast_requires_admin_and_single_confirmation(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ,{
            "BOT_TOKEN":"12345:fake","SKACHATQR_DATA_DIR":folder,"ADMIN_ID":"9",
        },clear=True):
            bot=Bot(None);bot.languages["9"]="uz";bot.api=AsyncMock(return_value={"message_id":30})
            bot.track_user(7);bot.track_user(8);bot.track_user(9)
            await bot.broadcast_preview(8,"Unauthorised")
            self.assertIsNone(bot.broadcast_pending)
            await bot.broadcast_preview(9,"Hello users")
            token=bot.broadcast_pending[0]
            await bot.broadcast_confirm(8,token,True)
            self.assertIsNotNone(bot.broadcast_pending)
            await bot.broadcast_confirm(9,token,True)
            await bot.broadcast_task
            deliveries=[call.args[1]["chat_id"] for call in bot.api.await_args_list if call.args[0]=="sendMessage" and call.args[1].get("text")=="Hello users"]
            self.assertEqual(deliveries,[7,8,9])
            await bot.broadcast_confirm(9,token,True)
            self.assertIsNone(bot.broadcast_pending)
            deliveries=[call.args[1]["chat_id"] for call in bot.api.await_args_list if call.args[0]=="sendMessage" and call.args[1].get("text")=="Hello users"]
            self.assertEqual(deliveries,[7,8,9])

    async def test_youtube_auth_failure_no_retry_and_public_ref(self):
        from media import public_youtube_ref, normalize_platform_url
        self.assertEqual(public_youtube_ref("https://youtu.be/jNQXAC9IVRw?si=hidden"),"jNQXAC9IVRw")
        self.assertEqual(normalize_platform_url("https://youtu.be/jNQXAC9IVRw?si=hidden"),"https://www.youtube.com/watch?v=jNQXAC9IVRw")
        self.assertEqual(public_youtube_ref("https://youtube.com.evil.test/watch?v=jNQXAC9IVRw"),"")
        err=classify_worker_error("ERROR: Sign in to confirm you’re not a bot",True)
        self.assertEqual(err.code,"platform_auth")
        self.assertEqual(err.reason,"BOT_VERIFICATION_REQUIRED")
        with tempfile.TemporaryDirectory() as folder:
            worker=AsyncMock(side_effect=err)
            with patch("media.validate_web_url",new=AsyncMock()),patch("media.run_bounded",worker),patch("media.ffmpeg_merge_args",return_value=[]):
                with self.assertRaises(MediaError) as exc:
                    await download_web("https://youtu.be/jNQXAC9IVRw",Path(folder),max_bytes=45*MIB,height=1080,seconds=900,timeout=60,allowed=("youtu.be","youtube.com"))
            self.assertEqual(exc.exception.public_ref,"jNQXAC9IVRw")
            worker.assert_awaited_once()

    async def test_user_uploaded_mp3_exact_match_never_cross_user(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ,{
            "BOT_TOKEN":"12345:fake","SKACHATQR_DATA_DIR":folder,"ARCHIVE_CHANNEL_ID":"-10012345",
        },clear=True):
            bot=Bot(None);bot.archive_ready=True
            bot.api=AsyncMock(side_effect=[{"message_id":31},{"message_id":32}])
            msg={"message_id":20,"audio":{"file_id":"user-mp3","file_name":"original.mp3","mime_type":"audio/mpeg","title":"Yoring Bölay","performer":"G'aybulla Tursunov"}}
            await bot.accept_attachment(9,msg,bot.source_from_message(msg),Path(folder))
            restored=Bot(None);restored.archive_ready=True;restored.api=AsyncMock(return_value={"message_id":50})
            self.assertFalse(await restored.deliver_uploaded_mp3(8,"Yoring Bölay","G‘aybulla Tursunov"))
            restored.api.assert_not_awaited()
            self.assertTrue(await restored.deliver_uploaded_mp3(9,"Yoring Bölay","G‘aybulla Tursunov"))
            restored.api.assert_awaited_once_with("copyMessage",{"chat_id":9,"from_chat_id":restored.archive,"message_id":31})
            restored.api.reset_mock()
            source=Source(time.time(),file_id="external",file_type="audio",kind="audio",is_mp3=True)
            restored.index_uploaded_mp3(9,source,"Another","Artist")
            self.assertFalse(await restored.deliver_uploaded_mp3(9,"Another","Artist"))
            restored.api.assert_not_awaited()

    async def test_failed_menu_transition_preserves_input(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ,{
            "BOT_TOKEN":"12345:fake","SKACHATQR_DATA_DIR":folder,
        },clear=True):
            bot=Bot(None);bot.languages["9"]="uz"
            bot.api=AsyncMock(return_value={"message_id":35})
            await bot.show_screen(9,"main")
            bot.api=AsyncMock(side_effect=TelegramError(400,"failed"))
            await bot.handle({"message":{"chat":{"id":9,"type":"private"},"message_id":12,"text":bot.office_label(9,"save")}})
            self.assertEqual(bot.office_screens[9],"main")
            self.assertFalse(any(call.args[0]=="deleteMessage" for call in bot.api.await_args_list))
            self.assertIn(12,bot.pending_ui_presses[9])
            bot.api=AsyncMock(return_value={"message_id":36})
            await bot.show_screen(9,"save")
            self.assertTrue(any(call.args[0]=="deleteMessage" and call.args[1]["message_id"]==12 for call in bot.api.await_args_list))

    async def test_authorized_mtproto_native_archive_fallback(self):
        from types import SimpleNamespace as S
        from unittest.mock import MagicMock
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ,{
            "BOT_TOKEN":"12345:fake","SKACHATQR_DATA_DIR":folder,"ADMIN_ID":"9",
            "ARCHIVE_CHANNEL_ID":"-10099999999","API_ID":"123","API_HASH":"fake","SESSION_STRING":"fake",
        },clear=True):
            bot=Bot(None);bot.archive_ready=True
            client=MagicMock()
            chat=S(type="channel",username=None,has_protected_content=False)
            media=S(file_size=1536*MIB,file_name="example.mp4",mime_type="video/mp4")
            msg=S(chat=chat,video=media,has_protected_content=False)
            client.get_chat=AsyncMock(return_value=chat)
            client.get_chat_member=AsyncMock(return_value=S(status="member"))
            client.get_messages=AsyncMock(return_value=msg)
            client.forward_messages=AsyncMock(return_value=S(id=81))
            client.download_media=AsyncMock()
            context=MagicMock();context.__aenter__=AsyncMock(return_value=client);context.__aexit__=AsyncMock(return_value=False)
            bot.user_client=MagicMock(return_value=context)
            bot.api=AsyncMock(side_effect=[TelegramError(400,"chat not found"),{"message_id":82}])
            await bot.telegram_link(9,-100123456789,7,Path(folder))
            self.assertEqual(bot.last[9].file_size,1536*MIB)
            self.assertEqual(bot.last[9].archive_message,81)
            client.get_chat_member.assert_awaited_once_with(-100123456789,9)
            client.forward_messages.assert_awaited_once_with(-10099999999,-100123456789,7)
            client.download_media.assert_not_awaited()
            self.assertEqual(bot.api.await_args.args[1]["from_chat_id"],bot.archive)
            self.assertFalse(await bot.permitted_mtproto_archive(8,-100123456789,7))
            chat.has_protected_content=True
            client.forward_messages.reset_mock()
            with self.assertRaises(MediaError) as err:
                await bot.permitted_mtproto_archive(9,-100123456789,7)
            self.assertEqual(err.exception.code,"protected")
            client.forward_messages.assert_not_awaited()

    async def test_shazam_link_metadata_and_no_external_audio(self):
        from media import parse_shazam_track
        url="https://www.shazam.com/track/914164882/yoring-b%C3%B6lay"
        self.assertEqual(parse_shazam_track(url),914164882)
        self.assertIsNone(parse_shazam_track("https://www.shazam.com.evil.test/track/123/a"))
        self.assertIsNone(parse_shazam_track("https://www.shazam.com@evil.test/track/123/a"))
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ,{
            "BOT_TOKEN":"12345:fake","SKACHATQR_DATA_DIR":folder,
        },clear=True):
            bot=Bot(None);bot.languages["9"]="uz";bot.api=AsyncMock(return_value={"message_id":35})
            async def worker(args,work,*other,**kwargs):
                import json
                Path(args[-1]).write_text(json.dumps({"title":"Test track","artist":"Test artist"}))
            with patch("main.run_bounded",side_effect=worker) as run,patch("main.download_web",new=AsyncMock()) as download:
                await bot.lookup_shazam_track(9,914164882,Path(folder))
                self.assertIn("--track-info",run.await_args.args[0])
                self.assertIn("Test track",bot.api.await_args.args[1]["text"])
                download.assert_not_awaited()
            bot.start_job=AsyncMock()
            await bot.handle({"message":{"chat":{"type":"private","id":9},"from":{"id":9},"text":url}})
            self.assertEqual(bot.start_job.await_args.args[2],"shazam_lookup")
            bot.pending_shazam_upload.add(9)
            await bot.handle({"message":{"chat":{"type":"private","id":9},"from":{"id":9},"message_id":20,
                                           "video":{"file_id":"user-owned","file_size":10}}})
            self.assertNotIn(9,bot.pending_shazam_upload)
            self.assertEqual(bot.start_job.await_args.args[2],"telegram_file")

    async def test_native_large_video_archive_transfer_and_progress(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ,{
            "BOT_TOKEN":"12345:fake","SKACHATQR_DATA_DIR":folder,"ARCHIVE_CHANNEL_ID":"-10099999999",
        },clear=True):
            bot=Bot(None);bot.archive_ready=True
            original=1536*MIB
            bot.api=AsyncMock(side_effect=[{"type":"channel"},{"status":"member"},
                {"message_id":81,"video":{"file_id":"giant","file_size":original}},{"message_id":82}])
            bot.get_bot_file=AsyncMock();bot.send_file=AsyncMock()
            with patch("main.report_progress",new=AsyncMock()) as progress:
                await bot.telegram_link(22,-100123456789,7,Path(folder))
                progress.assert_any_await("upload",50)
            self.assertEqual(bot.last[22].file_size,original)
            self.assertEqual(bot.last[22].archive_message,81)
            self.assertIsNone(bot.last[22].path)
            bot.get_bot_file.assert_not_awaited();bot.send_file.assert_not_awaited()
            self.assertEqual(list(bot.cache.iterdir()),[])
            self.assertEqual(bot.api.await_args.args[1],{"chat_id":22,"from_chat_id":bot.archive,"message_id":81})

    async def test_song_selection_only_extracts_user_supplied_media(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ,{
            "BOT_TOKEN":"12345:fake","SKACHATQR_DATA_DIR":folder,
        },clear=True):
            bot=Bot(None);bot.api=AsyncMock(return_value={"message_id":35});bot.start_job=AsyncMock()
            matches=[{"title":"Example","artist":"Test","url":"https://www.shazam.com/song/1"}]
            bot.last[9]=Source(time.time(),file_id="user-file",user_supplied=True)
            await bot.show_song_choices(9,matches)
            token=bot.song_choices[9][0]
            await bot.select_song(9,"song:"+token+":0")
            bot.start_job.assert_awaited_once()
            self.assertEqual(bot.start_job.await_args.args[2],"audio")
            self.assertEqual(bot.start_job.await_count,1)
            bot.start_job.reset_mock()
            bot.last[9]=Source(time.time()+1,file_id="different",user_supplied=True)
            await bot.select_uploaded_song_audio(9,token)
            bot.start_job.assert_not_awaited()
            bot.last[9]=Source(time.time(),file_id="external")
            await bot.show_song_choices(9,matches)
            await bot.select_song(9,"song:"+bot.song_choices[9][0]+":0")
            bot.start_job.assert_not_awaited()

    async def test_multiple_recognitions_select_correct_uploaded_sample(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ,{
            "BOT_TOKEN":"12345:fake","SKACHATQR_DATA_DIR":folder,
        },clear=True):
            bot=Bot(None);bot.api=AsyncMock(return_value={"message_id":35});bot.start_job=AsyncMock()
            bot.last[9]=Source(time.time(),file_id="my-upload",user_supplied=True)
            await bot.show_song_choices(9,[{"title":"First","artist":"One","sample_offsets":[0]},
                                        {"title":"Second","artist":"Two","sample_offsets":[18]},
                                        {"title":"Related","artist":"Two","origin":"related"}])
            token=bot.song_choices[9][0]
            await bot.select_song(9,"song:"+token+":1")
            bot.start_job.assert_awaited_once()
            bot.resolve_source=AsyncMock(return_value=Path(folder)/"input.mp4")
            bot.send_file=AsyncMock()
            with patch("main.convert_media",new=AsyncMock(return_value=Path(folder)/"song_sample.mp3")) as convert:
                await bot.start_job.await_args.args[1](Path(folder))
                self.assertEqual(convert.await_args.args[2],"song_sample")
                self.assertEqual(convert.await_args.kwargs["sample_start"],18)
                self.assertEqual(bot.send_file.await_args.kwargs["title"],"Second")
            bot.start_job.reset_mock()
            await bot.select_song(9,"song:"+token+":2")
            bot.start_job.assert_not_awaited()
            self.assertIn(9,bot.pending_shazam_upload)

    async def test_all_keyboards_emoji_and_three_columns(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ,{
            "BOT_TOKEN":"12345:fake","SKACHATQR_DATA_DIR":folder,"ADMIN_ID":"9",
        },clear=True):
            bot=Bot(None);bot.languages["9"]="uz"
            bot.last[9]=Source(time.time(),file_id="sample")
            for screen in ("main","save","result","language","admin","archive","subscription","subscribe"):
                rows=bot.office_keyboard(9,screen)["keyboard"]
                self.assertTrue(all(1<=len(row)<=3 for row in rows),screen)
                self.assertTrue(all(not button["text"][0].isalnum() for row in rows for button in row),screen)
            self.assertEqual([len(row) for row in bot.office_keyboard(9,"result")["keyboard"]],[3,1])

    async def test_numbered_song_selection_is_private(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {
            "BOT_TOKEN":"12345:fake","SKACHATQR_DATA_DIR":folder,
        }, clear=True):
            bot=Bot(None);bot.api=AsyncMock(return_value={"message_id":35})
            matches=[{"title":f"Test {i}","artist":"Test Artist","url":f"https://www.shazam.com/song/{i}"} for i in range(6)]
            await bot.show_song_choices(9,matches)
            markup=bot.api.await_args.args[1]["reply_markup"]["inline_keyboard"]
            self.assertEqual([x["text"] for row in markup for x in row],list("12345"))
            self.assertEqual([len(row) for row in markup],[3,2])
            data=markup[1][1]["callback_data"]
            bot.api.reset_mock()
            await bot.handle_callback({"id":"x","from":{"id":8},"data":data})
            self.assertEqual(bot.api.await_count,1)
            await bot.handle_callback({"id":"x","from":{"id":9},"data":data})
            self.assertIn("Test 4",bot.api.await_args.args[1]["text"])
            self.assertEqual(bot.api.await_args.args[1]["reply_markup"]["inline_keyboard"][0][0]["url"],"https://www.shazam.com/song/4")
            await bot.show_song_choices(9,[matches[0]])
            self.assertEqual(len(bot.api.await_args.args[1]["reply_markup"]["inline_keyboard"][0]),1)
            self.assertEqual(bot.official_song_url("https://www.shazam.com.evil.test/song/x"),"")
            self.assertEqual(bot.official_song_url("https://evil.test/song/x"),"")

    async def test_recognizer_ranks_real_metadata(self):
        from recognizer import recognize_matches
        from types import SimpleNamespace
        first={"track":{"title":"Example","subtitle":"Test Artist","url":"https://www.shazam.com/song/1"}}
        other={"track":{"title":"Other","subtitle":"Test Artist"}}
        related=[{"title":"Example (Live)","subtitle":"Test Artist","key":"123","sections":[{"metadata":[{"title":"Album","text":"Live"}]}],"url":"https://www.shazam.com/song/123"},
                 {"trackName":"Unrelated","artistName":"Other Artist"}]
        shazam=SimpleNamespace(recognize=AsyncMock(side_effect=[other,first,first]),search_tracks_via_itunes=AsyncMock(return_value=related))
        found=await recognize_matches(shazam,["x","y","z"])
        self.assertEqual([m["title"] for m in found],["Example","Other","Example (Live)"])
        self.assertEqual(found[-1]["origin"],"related")
        self.assertEqual(found[0]["sample_indices"],[1,2])
        self.assertEqual(found[1]["sample_indices"],[0])

    async def test_office_main_admin_only_and_back(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {
            "BOT_TOKEN":"12345:fake","SKACHATQR_DATA_DIR":folder,"ADMIN_ID":"9",
        }, clear=True):
            bot=Bot(None)
            ordinary=[b["text"] for row in bot.office_keyboard(8,"main")["keyboard"] for b in row]
            admin=[b["text"] for row in bot.office_keyboard(9,"main")["keyboard"] for b in row]
            self.assertEqual(ordinary,["📥 Save"])
            self.assertEqual(len(bot.office_keyboard(9,"main")["keyboard"]),1)
            self.assertNotIn(bot.office_label(8,"admin"),ordinary)
            self.assertIn(bot.office_label(9,"admin"),admin)
            for screen in ("save","waiting","admin","archive","subscription","stats","result"):
                labels=[b["text"] for row in bot.office_keyboard(9,screen)["keyboard"] for b in row]
                self.assertEqual(labels.count(bot.t(9,"menu")),1,screen)
            bot.languages["8"]="kaa"
            bot.api=AsyncMock(return_value={"message_id":35})
            await bot.handle({"message":{"chat":{"id":8,"type":"private"},"from":{"id":8},"message_id":12,"text":bot.office_label(8,"admin")}})
            self.assertEqual(bot.office_screens[8],"main")

    async def test_subscription_channel_and_gate(self):
        from office import SUB_REQUEST_ID
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {
            "BOT_TOKEN":"12345:fake","SKACHATQR_DATA_DIR":folder,"ADMIN_ID":"9",
            "ARCHIVE_CHANNEL_ID":"-10012345",
        }, clear=True):
            bot=Bot(None)
            bot.api=AsyncMock(side_effect=[{"id":33},{"type":"channel","username":"publictest"},
                {"status":"administrator"},{"status":"creator"},{"message_id":20}])
            await bot.select_subscription(8,{"request_id":SUB_REQUEST_ID,"chat_id":-1006789})
            bot.api.assert_not_awaited()
            await bot.select_subscription(9,{"request_id":SUB_REQUEST_ID,"chat_id":-1006789})
            self.assertEqual(Bot(None).office_settings["subscription"]["channel_id"],"-1006789")
            self.assertFalse(bot.office_settings["subscription"].get("enabled"))
            bot.office_settings["subscription"]["enabled"]=True
            bot.api=AsyncMock(side_effect=[{"status":"left"},{"message_id":21}])
            work=AsyncMock()
            await bot.start_job(8,work,"download","instagram.com")
            self.assertNotIn(8,bot.active_downloads)
            work.assert_not_awaited()
            self.assertEqual(bot.office_screens[8],"subscribe")
            bot.api=AsyncMock(return_value={"status":"member"})
            self.assertTrue(await bot.subscription_allowed(8,show=False))
            self.assertTrue(await bot.subscription_allowed(9,show=False))

    async def test_admin_stats_persist(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {
            "BOT_TOKEN":"12345:fake","SKACHATQR_DATA_DIR":folder,"ADMIN_ID":"9",
        }, clear=True):
            bot=Bot(None);bot.api=AsyncMock(return_value={})
            bot.track_success(8,"download","instagram.com")
            bot.track_success(8,"download","vm.tiktok.com")
            bot.track_success(7,"telegram_file","")
            restored=Bot(None)
            self.assertEqual(restored.stats["users"]["8"],2)
            self.assertEqual(restored.stats["platforms"],{"Instagram":1,"TikTok":1,"Telegram":1})
            self.assertIn("Instagram: 1",restored.stats_text(9))

    async def test_progress_numeric_and_complete(self):
        from bot_extras import Progress
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {
            "BOT_TOKEN":"12345:fake","SKACHATQR_DATA_DIR":folder,
        }, clear=True):
            bot=Bot(None);bot.api=AsyncMock(return_value={"message_id":1})
            progress=Progress(bot,8,"download")
            await progress.open()
            await progress.update("download",43,force=True)
            self.assertEqual(bot.api.await_args.args[1]["text"],"Júklenip atır — 43%")
            await progress.update("convert",2,force=True)
            self.assertEqual(bot.api.await_args.args[1]["text"],"Júklenip atır — 43%")
            await progress.update("download",100,force=True)
            self.assertEqual(bot.api.await_args.args[1]["text"],"Júklenip atır — 99%")
            await progress.update("complete",100,force=True)
            self.assertEqual(bot.api.await_args.args[1]["text"],"Júklenip atır — 100%")
            await progress.close()
            self.assertIsNone(progress.message_id)

    async def test_user_error_apology_and_archive_diagnostic(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ,{
            "BOT_TOKEN":"12345:fake","SKACHATQR_DATA_DIR":folder,"ARCHIVE_CHANNEL_ID":"-10012345",
        },clear=True):
            bot=Bot(None);bot.archive_ready=True;bot.api=AsyncMock(return_value={"message_id":88})
            async def bad(work):
                raise MediaError("test failure", "network",reason="TEST_ERROR")
            await bot.run_job(7,bad,"download","instagram.com")
            notifications=[c.args[1] for c in bot.api.await_args_list if c.args[0]=="sendMessage"]
            self.assertTrue(any(x["chat_id"]==bot.archive and "TEST_ERROR" in x["text"] for x in notifications))
            self.assertTrue(any(x["chat_id"]==7 and x["text"]==bot.office_label(7,"apology") for x in notifications))
            self.assertFalse(any(x["chat_id"]==7 and "TEST_ERROR" in x["text"] for x in notifications))

    async def test_archive_specific_error_and_manual_selection(self):
        from office import channel_request,channel_from_message
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ,{
            "BOT_TOKEN":"12345:fake","SKACHATQR_DATA_DIR":folder,"ADMIN_ID":"9",
        },clear=True):
            bot=Bot(None)
            bot.api=AsyncMock(return_value={"type":"channel","has_protected_content":True})
            self.assertFalse(await bot.check_archive(33,"-10012345"))
            self.assertEqual(bot.archive_issue,"ARCHIVE_PROTECTED")
            bot.api=AsyncMock(side_effect=TelegramError(400,"Bad Request: chat not found"))
            self.assertFalse(await bot.check_archive(33,"-10012345"))
            self.assertEqual(bot.archive_issue,"ARCHIVE_ACCESS")
            req=channel_request(ARCHIVE_REQUEST_ID,archive=True)
            self.assertTrue(req["bot_administrator_rights"]["can_post_messages"])
            self.assertFalse(req["bot_administrator_rights"]["can_delete_messages"])
            self.assertEqual(channel_from_message({"forward_origin":{"type":"channel","chat":{"id":-10012345}}}),"-10012345")
            self.assertEqual(channel_from_message({"text":"-10012345"}),"-10012345")
            bot.languages["9"]="kaa"
            bot.office_screens[9]="archive_manual"
            bot.select_archive=AsyncMock()
            bot.api=AsyncMock()
            await bot.handle({"message":{"chat":{"type":"private","id":9},"text":"-10012345","message_id":7}})
            bot.select_archive.assert_awaited_once_with(9,{"request_id":ARCHIVE_REQUEST_ID,"chat_id":"-10012345"})

    async def test_menu_preserved_on_failed_send_and_restart(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ,{
            "BOT_TOKEN":"12345:fake","SKACHATQR_DATA_DIR":folder,
        },clear=True):
            bot=Bot(None);bot.api=AsyncMock(return_value={"message_id":40})
            await bot.show_screen(8,"main")
            restored=Bot(None)
            self.assertEqual(restored.office_messages[8],40)
            bot.api=AsyncMock(side_effect=TelegramError(400,"invalid keyboard"))
            await bot.show_screen(8,"save")
            self.assertEqual(bot.office_screens[8],"main")
            self.assertEqual(bot.office_messages[8],40)
            bot.api.assert_awaited_once()

    async def test_stale_progress_cancel_isolated(self):
        from bot_extras import Progress
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ,{
            "BOT_TOKEN":"12345:fake","SKACHATQR_DATA_DIR":folder,
        },clear=True):
            bot=Bot(None);bot.api=AsyncMock(return_value={"message_id":1})
            p=Progress(bot,8,"download");await p.open()
            task=AsyncMock()
            class Active:
                cancelled=False
                def done(self):return False
                def cancel(self):self.cancelled=True
            active=Active();bot.active_downloads[8]=active
            await bot.handle_callback({"from":{"id":8},"id":"x","data":"cancel:stale"})
            self.assertFalse(active.cancelled)
            await bot.handle_callback({"from":{"id":8},"id":"x","data":"cancel:"+p.token})
            self.assertTrue(active.cancelled)
            await p.close()
            self.assertNotIn(8,bot.progress_tokens)

    async def test_private_archive_delivery(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {
            "BOT_TOKEN":"12345:fake", "SKACHATQR_DATA_DIR":folder, "ARCHIVE_CHANNEL_ID":"-100123456789",
        }, clear=True):
            bot=Bot(None)
            bot.archive_ready=True
            bot.api=AsyncMock(return_value={"message_id":8})
            bot.send_file=AsyncMock(return_value={"message_id":7,"video":{"file_id":"abc","file_size":12}})
            path=Path(folder)/"sample.mp4"
            path.write_bytes(b"test-media")
            with patch("main.probe_media", new=AsyncMock(return_value={"streams":[{"codec_type":"video"}]})), patch("main.ensure_iphone_video", new=AsyncMock(return_value=path)):
                await bot.publish_media(4,path,Path(folder))
            self.assertEqual(bot.last[4].archive_message,7)
            bot.api.assert_awaited_once_with("copyMessage", {"chat_id":4,"from_chat_id":"-100123456789","message_id":7})

    async def test_archive_public_rejected(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {
            "BOT_TOKEN":"12345:fake", "SKACHATQR_DATA_DIR":folder,"ARCHIVE_CHANNEL_ID":"-100123456789",
        }, clear=True):
            bot=Bot(None)
            bot.api=AsyncMock(return_value={"type":"channel","username":"public"})
            self.assertFalse(await bot.check_archive(1))

    async def test_admin_diagnostics_redaction(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {
            "BOT_TOKEN":"12345:fake", "SKACHATQR_DATA_DIR":folder, "ADMIN_ID":"1",
        }, clear=True):
            bot=Bot(None)
            bot.api=AsyncMock(return_value={})
            await bot.record_error(2,"download",ValueError("secret-token"))
            self.assertNotIn("secret-token",str(bot.errors))
            item=next(iter(bot.errors.values()))
            await bot.handle_callback({"id":"x","data":"err:"+item["id"],"from":{"id":2}})
            self.assertEqual(bot.api.await_count,1)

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

    async def test_transient_network_retry(self):
        with tempfile.TemporaryDirectory() as folder:
            calls = []
            async def worker(args, target, limit, timeout):
                calls.append(args)
                if len(calls)==1:
                    raise MediaError("connection reset","network")
                (target/"media.mp4").write_bytes(b"test")
            with patch("media.validate_web_url", new=AsyncMock()), patch("media.run_bounded", side_effect=worker), patch("media.ffmpeg_merge_args", return_value=[]), patch("media.asyncio.sleep",new=AsyncMock()):
                result=await download_web("https://www.tiktok.com/@example/video/12345?share_token=x",Path(folder),max_bytes=MIB,height=480,seconds=60,timeout=60,allowed=DEFAULT_DOMAINS)
            self.assertEqual(len(calls),2)
            self.assertEqual(calls[0][-1],"https://www.tiktok.com/@example/video/12345")
            self.assertEqual(calls[0][calls[0].index("--format")+1],calls[1][calls[1].index("--format")+1])
            self.assertEqual(result.read_bytes(),b"test")

    async def test_instagram_missing_public_token_not_retried(self):
        with tempfile.TemporaryDirectory() as folder:
            worker=AsyncMock(side_effect=MediaError("No public metadata","empty_response",reason="INSTAGRAM_NO_PUBLIC_METADATA"))
            with patch("media.validate_web_url",new=AsyncMock()),patch("media.run_bounded",worker),patch("media.ffmpeg_merge_args",return_value=[]):
                with self.assertRaises(MediaError) as caught:
                    await download_web("https://www.instagram.com/reel/Ab_C12/",Path(folder),max_bytes=MIB,height=480,seconds=60,timeout=60,allowed=DEFAULT_DOMAINS)
            self.assertEqual(caught.exception.reason,"INSTAGRAM_NO_PUBLIC_METADATA")
            worker.assert_awaited_once()

    async def test_instagram_uses_single_public_info(self):
        with tempfile.TemporaryDirectory() as folder:
            calls=[]
            async def worker(args,target,limit,timeout,**kwargs):
                calls.append(args)
                if kwargs.get("stdout_path"):
                    kwargs["stdout_path"].write_text('{"extractor_key":"Instagram","url":"https://scontent.example.cdninstagram.com/original.mp4"}')
                else:
                    (target/"media.mp4").write_bytes(b"original")
            with patch("media.validate_web_url",new=AsyncMock()),patch("media.run_bounded",side_effect=worker),patch("media.ffmpeg_merge_args",return_value=[]):
                result=await download_web("https://www.instagram.com/reel/Ab_C12/?igsh=tracking",Path(folder),max_bytes=MIB,height=480,seconds=60,timeout=60,allowed=DEFAULT_DOMAINS)
            self.assertEqual(len(calls),2)
            self.assertIn("--simulate",calls[0])
            self.assertIn("--load-info-json",calls[1])
            self.assertNotIn("https://www.instagram.com/reel/Ab_C12/",calls[1])
            self.assertEqual(result.read_bytes(),b"original")

    async def test_platform_block_is_not_retried(self):
        with tempfile.TemporaryDirectory() as folder:
            with patch("media.validate_web_url", new=AsyncMock()), patch("media.run_bounded", new=AsyncMock(side_effect=MediaError("blocked", "platform_auth"))) as worker, patch("media.ffmpeg_merge_args", return_value=[]):
                with self.assertRaises(MediaError):
                    await download_web("https://youtube.com/test", Path(folder), max_bytes=MIB, height=480, seconds=60, timeout=30, allowed=DEFAULT_DOMAINS)
                self.assertEqual(worker.await_count, 1)

    async def test_process_cancel_cleanup(self):
        import sys
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder)
            job = asyncio.create_task(run_bounded([sys.executable,"-c","import time; from pathlib import Path; time.sleep(1); Path('unexpected').write_text('bad')"],target,MIB,10))
            await asyncio.sleep(0.1)
            job.cancel()
            await asyncio.gather(job,return_exceptions=True)
            await asyncio.sleep(1.1)
            self.assertFalse((target/"unexpected").exists())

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
                with patch("media.validate_web_url", new=AsyncMock(return_value=url)), patch("media.direct_target", return_value="127.0.0.1"):
                    result = await download_web(url, work, max_bytes=5*MIB, height=480,
                                                seconds=60, timeout=30, allowed=("127.0.0.1",))
                self.assertEqual(result.read_bytes(), original.read_bytes())
                # Same two-step protocol as Instagram, with our own synthetic local clip.
                info_dir = root / "info-test"
                info_dir.mkdir()
                info_path = info_dir / "original.json"
                import sys
                await run_bounded([sys.executable,"-m","yt_dlp","--ignore-config","--simulate","--dump-single-json","--no-playlist","--",url],info_dir,4*MIB,30,stdout_path=info_path,stage="test_info")
                self.assertTrue(info_path.is_file())
                await run_bounded([sys.executable,"-m","yt_dlp","--ignore-config","--no-playlist","--output",str(info_dir/"restored.%(ext)s"),"--load-info-json",str(info_path)],info_dir,8*MIB,30)
                self.assertEqual((info_dir/"restored.mp4").read_bytes(),original.read_bytes())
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
            note = await convert_media(source, work, "note", 5*MIB, 30)
            ni = await probe_media(note)
            stream = next(s for s in ni["streams"] if s["codec_type"]=="video")
            self.assertEqual((stream["width"], stream["height"]), (480,480))
            self.assertEqual(stream["r_frame_rate"], "30/1")
            iphone = await ensure_iphone_video(source, work, 5*MIB, 30)
            demux = await probe_media(iphone)
            video = next(s for s in demux["streams"] if s["codec_type"]=="video")
            self.assertEqual((video["width"],video["height"]),(160,120))
            self.assertEqual(video["codec_name"], "h264")
            self.assertEqual(video["pix_fmt"], "yuv420p")
            self.assertTrue((await convert_media(source, work, "recognize", 5*MIB, 30)).is_file())
            silent = work / "silent.avi"
            subprocess.run(["ffmpeg","-hide_banner","-loglevel","error","-y","-f","lavfi","-i","color=red:s=120x160:d=1","-c:v","mpeg4","-threads","1",str(silent)],check=True)
            converted = await ensure_iphone_video(silent, work, 5*MIB, 30)
            data = await probe_media(converted)
            video = next(s for s in data["streams"] if s["codec_type"]=="video")
            self.assertEqual((video["width"],video["height"]),(120,160))
            self.assertEqual(video["codec_name"],"h264")
            self.assertFalse(any(s["codec_type"]=="audio" for s in data["streams"]))
            # Instagram can return VP9 video together with AAC. Use our own
            # silent test pattern to verify the same codec combination locally.
            vp9 = work / "vp9.mp4"
            subprocess.run(["ffmpeg","-hide_banner","-loglevel","error","-y","-f","lavfi","-i","color=green:s=160x240:d=1","-f","lavfi","-i","anullsrc=r=44100:cl=mono","-shortest","-c:v","libvpx-vp9","-threads","1","-c:a","aac",str(vp9)],check=True)
            result = await ensure_iphone_video(vp9,work,5*MIB,30)
            data = await probe_media(result)
            video=next(s for s in data["streams"] if s["codec_type"]=="video")
            audio=next(s for s in data["streams"] if s["codec_type"]=="audio")
            self.assertEqual((video["width"],video["height"],video["codec_name"]),(160,240,"h264"))
            self.assertEqual(audio["codec_name"],"aac")


if __name__ == "__main__":
    unittest.main()
