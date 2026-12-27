import asyncio
import io
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from PIL import Image
from main import Bot
from studios import (
    STUDIO_BUTTONS, SOLVED, caption_image, conceal_image, create_static_sticker,
    gif_range, move_board, neighbors, parse_captions, privacy_regions, puzzle_image,
    random_board, render_puzzle, studio_video,
)


class StudioImageTests(unittest.TestCase):
    def test_privacy_and_sticker(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            src=p/"source.jpg"
            Image.new("RGB",(300,300),"red").save(src)
            mask,cells=privacy_regions("mask 1,5")
            conceal_image(src,p/"masked.png",mask,cells)
            with Image.open(p/"masked.png") as image:
                self.assertEqual(image.getpixel((50,50)),(0,0,0))
                self.assertEqual(image.getpixel((150,150)),(0,0,0))
                self.assertGreater(image.getpixel((250,250))[0],200)
                self.assertFalse(image.getexif())
            create_static_sticker(src,p/"sticker.webp")
            with Image.open(p/"sticker.webp") as image:
                self.assertEqual(image.size,(512,512))
                self.assertEqual(image.format,"WEBP")
            self.assertLessEqual((p/"sticker.webp").stat().st_size,512*1024)
    def test_ranges(self):
        self.assertEqual(gif_range("2 5"),(2,5))
        self.assertEqual(parse_captions("0-2 | Test\n2-4 | Salom"),[(0,2,"Test"),(2,4,"Salom")])
        for inp in ("-1 5","2 99","hello"):
            with self.assertRaises(ValueError):gif_range(inp)
        with self.assertRaises(ValueError):privacy_regions("10")
        with self.assertRaises(ValueError):parse_captions("0-4 | A\n3-5 | B")
    def test_puzzle_is_valid(self):
        for _ in range(20):
            board=random_board()
            self.assertEqual(sorted(board),list(range(9)))
            self.assertNotEqual(board,SOLVED)
            vals=[x for x in board if x]
            self.assertEqual(sum(a>b for i,a in enumerate(vals) for b in vals[i+1:])%2,0)
            self.assertNotEqual(move_board(board,neighbors(board.index(0))[0]),board)
        almost=(1,2,3,4,5,6,7,0,8)
        self.assertEqual(move_board(almost,8),SOLVED)
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"photo.png"
            Image.new("RGB",(300,500),"blue").save(p)
            with Image.open(io.BytesIO(render_puzzle(puzzle_image(p),random_board()))) as image:
                self.assertEqual(image.size,(450,450))


class StudioFlowTests(unittest.IsolatedAsyncioTestCase):
    async def test_private_menu_and_media_routing(self):
        with tempfile.TemporaryDirectory() as folder,patch.dict(os.environ,{"BOT_TOKEN":"12345:fake","SKACHATQR_DATA_DIR":folder},clear=True):
            bot=Bot(None)
            bot.languages["7"]="uz"
            bot.api=AsyncMock(return_value={"message_id":1})
            bot.start_job=AsyncMock(side_effect=lambda *a,**kw:None)
            user=7
            bot.office_screens[user]="extra"
            async def send(text=None,**extra):
                msg={"chat":{"id":user,"type":"private"},"from":{"id":user},"message_id":2,**extra}
                if text is not None:msg["text"]=text
                await bot.handle({"message":msg})
            await send(STUDIO_BUTTONS["privacy"])
            self.assertEqual(bot.office_screens[user],"studio_privacy")
            await send(photo=[{"file_id":"fake","file_size":100}])
            self.assertIn("source",bot.studio_pending[user])
            await send("mask 2")
            self.assertEqual(bot.start_job.call_args.args[2],"studio_privacy")
            self.assertFalse(any(call.args[0]=="copyMessage" for call in bot.api.call_args_list))
            await send(bot.t(user,"menu"))
            self.assertEqual(bot.office_screens[user],"main")
            self.assertNotIn(user,bot.studio_pending)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),"FFmpeg unavailable")
    async def test_all_video_outputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp);src=p/"source.mp4"
            subprocess.run(["ffmpeg","-v","error","-y","-f","lavfi","-i","testsrc2=size=320x240:rate=12","-t","2","-c:v","libx264","-pix_fmt","yuv420p","-threads","1",str(src)],check=True)
            for kind,params in [("gif",(0,1)),("sticker",None),("caption",[(0,1,"Salom!"),(1,2,"Test")])]:
                with self.subTest(kind=kind):
                    work=p/kind;work.mkdir()
                    out=await studio_video(src,work,kind,params,20*1024*1024,90)
                    self.assertTrue(out.stat().st_size>0)
                    if kind=="sticker":self.assertLessEqual(out.stat().st_size,256*1024)
                    if kind=="gif":
                        with Image.open(out) as gif:self.assertTrue(gif.is_animated)
