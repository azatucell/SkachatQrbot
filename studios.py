"""Five private, lightweight creative studios. No extra API or paid service."""
from __future__ import annotations

import io
import json
import random
import re
import secrets
import time
from dataclasses import dataclass
from pathlib import Path

import aiohttp
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps, UnidentifiedImageError

from media import MIB, MediaError, checked_file, duration_of, ffmpeg_path, probe_media, report_progress, run_bounded

STUDIO_BUTTONS = {
    "privacy": "🕵️ Privacy Studio",
    "caption": "💬 Caption Studio",
    "sticker": "🎨 Sticker Studio",
    "puzzle": "🧩 Photo Puzzle",
    "gif": "🎞 GIF Maker",
}
STUDIO_TEXT = {
    "uz": {
        "photo": "Rasm yuboring (20 MB gacha).",
        "video": "Video yuboring (20 MB gacha).",
        "sticker": "Rasm yoki video yuboring. Video stikeri dastlabki 3 soniyadan tayyorlanadi.",
        "privacy": "Qaysi joylarini yopamiz? Kataklar:\n1  2  3\n4  5  6\n7  8  9\n\nMasalan: 2 5 — xiralashtirish; mask 2 5 — qora rang bilan to‘liq yopish. Maxfiy yozuvlar uchun mask xavfsizroq.",
        "caption": "Yozuvni yuboring (180 belgigacha). Butun video davomida ko‘rinadi.\nVaqtli subtitr uchun har qatorda: 0-3 | Salom\n3-6 | Qanday?\nVideo 60 soniyagacha.",
        "gif": "Boshlanish va davomiylikni soniyada yozing. Masalan: 2 5 (2-soniyadan 5 soniya); 0 5. Davomiylik 1–10 soniya.",
        "invalid": "Noto‘g‘ri fayl yoki qiymat. Ko‘rsatmaga amal qiling.",
        "expired": "Bu seans tugagan. Xizmatni qayta tanlang.",
        "puzzle": "Bo‘sh katakka yonma-yon turgan bo‘lakni bosing. Tartib: 1–8, bo‘sh katak oxirida. Harakatlar: {moves}",
        "solved": "🎉 Pazl yechildi! Harakatlar: {moves}",
        "busy": "Oldingi ish tugashini kuting.",
    },
    "kaa": {
        "photo": "Súwret jiberiń (20 MB ǵa shekem).",
        "video": "Video jiberiń (20 MB ǵa shekem).",
        "sticker": "Súwret yamasa video jiberiń. Video stiker birinshi 3 sekundtan tayarlanadı.",
        "privacy": "Qaysı jerin jasırayıq? Kózler:\n1  2  3\n4  5  6\n7  8  9\n\nMısal: 2 5 — bulanıqlastırıw; mask 2 5 — qara reń menen tolıq jabıw.",
        "caption": "180 belgige shekem jazıw jiberiń. Yamasa waqıtlı subtitr: 0-3 | Salem\n3-6 | Qalaysız?\nVideo 60 sekundqa shekem.",
        "gif": "Baslanıw hám dawamlılıǵın sekundta jazıń. Mısal: 2 5. 1–10 sekund.",
        "invalid": "Fayl yamasa mánis nadurıs. Kórsetpege ámel etiń.",
        "expired": "Sessiya tamamlandı. Xızmetti qayta tańlań.",
        "puzzle": "Bos kózdiń qasındaǵı bólekti basıń. Tártibi 1–8, bos kóz aqırında. Háreketler: {moves}",
        "solved": "🎉 Pazl sheshildi! Háreketler: {moves}",
        "busy": "Aldıńǵı jumıs tamamlanıwın kútiń.",
    },
    "ru": {
        "photo": "Отправьте изображение (до 20 МБ).",
        "video": "Отправьте видео (до 20 МБ).",
        "sticker": "Отправьте фото или видео. Видеостикер создаётся из первых 3 секунд.",
        "privacy": "Какие области скрыть? Сетка:\n1  2  3\n4  5  6\n7  8  9\n\n2 5 — размытие; mask 2 5 — полностью закрыть чёрным. Для конфиденциальных данных лучше mask.",
        "caption": "Введите текст до 180 символов. Или субтитры по времени: 0-3 | Привет\n3-6 | Как дела?\nВидео до 60 секунд.",
        "gif": "Введите начало и длину в секундах, например 2 5. Длина 1–10 секунд.",
        "invalid": "Некорректный файл или значение. Следуйте инструкции.",
        "expired": "Сессия истекла. Выберите услугу заново.",
        "puzzle": "Нажмите фрагмент рядом с пустой клеткой. Порядок 1–8, пустая клетка в конце. Ходы: {moves}",
        "solved": "🎉 Пазл собран! Ходы: {moves}",
        "busy": "Дождитесь завершения предыдущей операции.",
    }
}
IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif"}
VIDEO_SUFFIXES = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v"}
SOLVED = tuple(range(1, 9)) + (0,)


def open_image(path: Path, limit: int = 1600) -> Image.Image:
    """Bound decoded pixels before reading image data; discard metadata."""
    try:
        with Image.open(path) as src:
            if src.width * src.height > 12_000_000:
                raise MediaError("Image exceeds 12 megapixels.", "size")
            src.seek(0)
            image = ImageOps.exif_transpose(src).convert("RGBA")
            image.thumbnail((limit, limit), Image.Resampling.LANCZOS)
            fresh = Image.new("RGBA", image.size)
            fresh.paste(image)
            return fresh
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise MediaError("Invalid image.", "invalid_media") from exc


def privacy_regions(text: str) -> tuple[bool, list[int]]:
    words = text.strip().lower().replace(",", " ").split()
    mask = bool(words and words[0] == "mask")
    if mask:
        words = words[1:]
    if not words or any(word not in "123456789" or len(word) != 1 for word in words):
        raise ValueError("Bad region")
    return mask, sorted(set(map(int, words)))


def conceal_image(source: Path, output: Path, mask: bool, cells: list[int]) -> None:
    image = open_image(source).convert("RGB")
    width, height = image.size
    for cell in cells:
        row, col = divmod(cell - 1, 3)
        box = (col * width // 3, row * height // 3,
               (col + 1) * width // 3, (row + 1) * height // 3)
        if box[0] == box[2] or box[1] == box[3]:
            continue
        if mask:
            image.paste((0, 0, 0), box)
        else:
            patch = image.crop(box)
            # Strong pixelation for visual privacy; a solid mask is safer.
            patch = patch.resize((max(1, patch.width // 28), max(1, patch.height // 28)),
                                 Image.Resampling.BOX).resize(patch.size, Image.Resampling.NEAREST)
            patch = patch.filter(ImageFilter.GaussianBlur(5))
            image.paste(patch, box[:2])
    image.save(output, "PNG")


def create_static_sticker(source: Path, output: Path) -> None:
    image = open_image(source, 512)
    image.thumbnail((512, 512), Image.Resampling.LANCZOS)
    canvas = Image.new("RGBA", (512, 512))
    canvas.alpha_composite(image, ((512-image.width)//2, (512-image.height)//2))
    for quality in (90, 75, 55, 35):
        canvas.save(output, "WEBP", quality=quality, method=4, exact=True)
        if output.stat().st_size <= 512 * 1024:
            return
    raise MediaError("Sticker too large.", "size")


def neighbors(index: int) -> list[int]:
    row, col = divmod(index, 3)
    return [i for i in range(9) if abs(i//3-row)+abs(i%3-col)==1]


def random_board() -> tuple[int, ...]:
    board = list(SOLVED)
    previous = -1
    # Only legal moves: every generated board is solvable.
    for _ in range(31):
        blank = board.index(0)
        options = [i for i in neighbors(blank) if i != previous] or neighbors(blank)
        move = random.choice(options)
        board[blank], board[move] = board[move], board[blank]
        previous = blank
    return tuple(board)


def move_board(board: tuple[int, ...], index: int) -> tuple[int, ...]:
    blank = board.index(0)
    if index not in neighbors(blank):
        return board
    result = list(board)
    result[blank], result[index] = result[index], result[blank]
    return tuple(result)


def puzzle_image(source: Path) -> bytes:
    original = open_image(source, 540).convert("RGB")
    image = ImageOps.fit(original, (450, 450), method=Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    image.save(buf, "JPEG", quality=86)
    return buf.getvalue()


def font_at(size: int):
    for name in ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
                 "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
                 "DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            pass
    return ImageFont.load_default(size=size)


def render_puzzle(original: bytes, board: tuple[int, ...]) -> bytes:
    with Image.open(io.BytesIO(original)) as src:
        src = src.convert("RGB")
        out = Image.new("RGB", (450, 450), "#171b26")
        draw = ImageDraw.Draw(out)
        font = font_at(20)
        for index, tile in enumerate(board):
            x, y = (index % 3) * 150, (index // 3) * 150
            if tile:
                sx, sy = ((tile - 1) % 3) * 150, ((tile - 1) // 3) * 150
                out.paste(src.crop((sx, sy, sx+150, sy+150)), (x, y))
                draw.rounded_rectangle((x+5, y+5, x+31, y+33), radius=6, fill="#151923")
                draw.text((x+18, y+19), str(tile), font=font, fill="white", anchor="mm")
            draw.rectangle((x, y, x+149, y+149), outline="#e7e9ef", width=2)
        buf = io.BytesIO()
        out.save(buf, "JPEG", quality=84)
        return buf.getvalue()


def parse_captions(text: str) -> list[tuple[float, float | None, str]]:
    text = text.strip()
    if not text or len(text) > 1200:
        raise ValueError("Bad text")
    lines = text.splitlines()
    if "|" not in text:
        if len(text) > 180:
            raise ValueError("Too long")
        return [(0., None, " ".join(text.split()))]
    if len(lines) > 8:
        raise ValueError("Too many subtitles")
    result = []
    for line in lines:
        match = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*-\s*(\d+(?:\.\d+)?)\s*\|\s*(.+?)\s*", line)
        if not match:
            raise ValueError("Bad time")
        start, end = map(float, match.group(1, 2))
        title = match.group(3)
        if not 0 <= start < end <= 60 or len(title) > 180 or (result and start < result[-1][1]):
            raise ValueError("Bad time range")
        result.append((start, end, title))
    return result


def gif_range(text: str) -> tuple[float, float]:
    words = text.strip().split()
    if len(words) != 2 or not all(re.fullmatch(r"\d+(?:\.\d+)?", w) for w in words):
        raise ValueError("Bad time")
    start, duration = map(float, words)
    if start > 3600 or not 1 <= duration <= 10:
        raise ValueError("Bad duration")
    return start, duration


def caption_image(text: str, width: int, output: Path) -> None:
    width = max(180, width)
    size = max(14, min(32, width // 16))
    font = font_at(size)
    # Break long words as well as ordinary words; no text passed to a shell/filter.
    draw = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    lines, line = [], ""
    for char in text:
        candidate = line + char
        if line and draw.textlength(candidate, font=font) > width-24:
            lines.append(line.strip())
            line = char.lstrip()
        else:
            line = candidate
    if line.strip():
        lines.append(line.strip())
    if len(lines) > 8:
        raise MediaError("Caption too long for this video.", "invalid_media")
    line_height = size + 7
    height = max(35, line_height * len(lines) + 16)
    image = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    pen = ImageDraw.Draw(image)
    pen.rounded_rectangle((0, 0, width-1, height-1), radius=12, fill=(0,0,0,205))
    for i, row in enumerate(lines):
        pen.text((width/2, 8+i*line_height), row, font=font, anchor="mt", fill="#ffffff")
    image.save(output, "PNG")


def ffmpeg_base() -> list[str]:
    return [ffmpeg_path(), "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
            "-threads", "1", "-filter_threads", "1", "-filter_complex_threads", "1"]


async def studio_video(source: Path, work: Path, kind: str, params, limit: int, timeout: int) -> Path:
    info = await probe_media(source)
    stream = next((s for s in info["streams"] if s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic")), None)
    duration = duration_of(info)
    if not stream or duration <= 0:
        raise MediaError("Invalid video.", "invalid_media")
    width, height = int(stream.get("width") or 0), int(stream.get("height") or 0)
    if not (0 < width <= 3840 and 0 < height <= 3840 and width*height <= 8_300_000):
        raise MediaError("Video resolution too large.", "size")
    await report_progress("convert", 0)
    base = ffmpeg_base()
    disk_limit = 3 * limit + 8 * MIB
    if kind == "gif":
        start, length = params
        if start >= duration:
            raise MediaError("GIF start is outside the video.", "invalid_media")
        length = min(length, duration-start)
        out = work / "SkachatQr.gif"
        filters = "fps=10,scale=320:320:force_original_aspect_ratio=decrease,split[a][b];[a]palettegen=max_colors=128[p];[b][p]paletteuse=dither=bayer"
        # Bound both input and output clip before the palette stage.
        cmd = base + ["-ss", str(start), "-t", str(length), "-i", str(source), "-filter_complex",filters,
                      "-an","-t",str(length),"-loop","0","-threads","1","-progress","pipe:1","-nostats",str(out)]
        await run_bounded(cmd, work, disk_limit, timeout, duration=length)
    elif kind == "sticker":
        out = work / "SkachatQr.webm"
        length = min(3., duration)
        for bitrate in ("160k", "100k"):
            cmd = base + ["-t",str(length),"-i",str(source),"-an","-t",str(length),
                          "-vf","fps=15,scale=512:512:force_original_aspect_ratio=decrease:force_divisible_by=2,setsar=1",
                          "-c:v","libvpx-vp9","-pix_fmt","yuv420p","-b:v",bitrate,
                          "-crf","38","-deadline","realtime","-cpu-used","5","-threads","1",
                          "-progress","pipe:1","-nostats",str(out)]
            await run_bounded(cmd, work, disk_limit, timeout, duration=length)
            if out.stat().st_size <= 256 * 1024:
                break
        checked_file(out, 256*1024)
    elif kind == "caption":
        if duration > 60.5:
            raise MediaError("Caption video exceeds 60 seconds.", "size")
        out = work / "SkachatQr_caption.mp4"
        # Match the shorter side to fit landscape and rotated portrait media.
        overlay_width = max(180,int(720*min(width,height)/max(width,height)*0.90))
        cmd = base + ["-i",str(source)]
        chain = ["[0:v]scale=720:720:force_original_aspect_ratio=decrease:force_divisible_by=2,setsar=1[v0]"]
        idx = 0
        for start,end,title in params:
            if start >= duration:
                continue
            idx += 1
            overlay = work / f"caption-{idx}.png"
            caption_image(title,overlay_width,overlay)
            cmd += ["-i",str(overlay)]
            end = min(end if end is not None else duration,duration)
            chain.append(f"[v{idx-1}][{idx}:v]overlay=x=(W-w)/2:y=H-h-12:enable='between(t,{start:.3f},{end:.3f})'[v{idx}]")
        if idx == 0:
            raise MediaError("Subtitle times are outside the video.", "invalid_media")
        cmd += ["-filter_complex",";".join(chain),"-map",f"[v{idx}]","-map","0:a:0?",
                "-t",str(duration),"-c:v","libx264","-preset","ultrafast","-crf","26",
                "-pix_fmt","yuv420p","-c:a","aac","-b:a","96k","-threads","1","-movflags","+faststart",
                "-progress","pipe:1","-nostats",str(out)]
        await run_bounded(cmd,work,disk_limit,timeout,duration=duration)
    else:
        raise ValueError("Unknown studio")
    await report_progress("convert",100)
    return checked_file(out, limit)


@dataclass
class Puzzle:
    original: bytes
    board: tuple[int, ...]
    token: str
    deadline: float
    message_id: int = 0
    moves: int = 0


class StudioMixin:
    def init_studios(self):
        self.studio_pending = {}
        self.studio_puzzles = {}

    def studio_text(self,user,key,**kwargs):
        return STUDIO_TEXT[self.language(user)].get(key, key).format(**kwargs)

    def studio_prune(self):
        now = time.monotonic()
        for user, entry in list(self.studio_pending.items()):
            if entry["deadline"] <= now:
                self.studio_pending.pop(user,None)
        for user, entry in list(self.studio_puzzles.items()):
            if entry.deadline <= now:
                self.studio_puzzles.pop(user,None)

    def studio_screen_changed(self,user,screen):
        if not screen.startswith("studio_"):
            self.studio_pending.pop(user,None)

    async def open_studio(self,user,kind):
        if not await self.subscription_allowed(user):
            return
        if user in self.active_downloads:
            await self.tell(user,self.studio_text(user,"busy"))
            return
        self.studio_prune()
        if len(self.studio_pending)>=128 and user not in self.studio_pending:
            self.studio_pending.pop(next(iter(self.studio_pending)),None)
        self.studio_pending[user]={"kind":kind,"deadline":time.monotonic()+600}
        hint = "sticker" if kind=="sticker" else "photo" if kind in {"privacy","puzzle"} else "video"
        await self.show_screen(user,"studio_"+kind,STUDIO_BUTTONS[kind]+"\n\n"+self.studio_text(user,hint))

    @staticmethod
    def studio_input_type(message):
        if message.get("has_protected_content") or message.get("paid_media") or message.get("is_paid_post") or message.get("ttl_seconds"):
            return None
        if message.get("photo"):
            return "image"
        if message.get("video") or message.get("animation"):
            media=message.get("video") or message.get("animation")
            return None if media.get("ttl_seconds") else "video"
        doc=message.get("document") or {}
        if doc and not doc.get("ttl_seconds"):
            mime=str(doc.get("mime_type") or "").lower()
            suffix=Path(doc.get("file_name") or "").suffix.lower()
            if mime.startswith("image/") or suffix in IMAGE_SUFFIXES:
                return "image"
            if mime.startswith("video/") or suffix in VIDEO_SUFFIXES:
                return "video"
        return None

    async def studio_handle(self,user,message,text,command):
        self.studio_prune()
        if command=="/cancel":
            task=self.active_downloads.get(user)
            if task and not task.done(): task.cancel()
            else: await self.show_screen(user,"extra")
            return True
        if user in self.active_downloads:
            await self.tell(user,self.studio_text(user,"busy"))
            return True
        state=self.studio_pending.get(user)
        if not state:
            await self.show_screen(user,"extra",self.studio_text(user,"expired"))
            return True
        kind=state["kind"]
        if "source" not in state:
            media_type=self.studio_input_type(message)
            allowed = {"image"} if kind in {"privacy","puzzle"} else {"image","video"} if kind=="sticker" else {"video"}
            if media_type not in allowed:
                await self.tell(user,self.studio_text(user,"invalid"))
                return True
            source=self.source_from_message(message)
            if not source.file_id or source.file_size > min(self.max_bytes,20*MIB):
                await self.tell(user,self.studio_text(user,"invalid"))
                return True
            state.update(source=source,media_type=media_type,deadline=time.monotonic()+600)
            if kind in {"privacy","caption","gif"}:
                await self.show_screen(user,"studio_"+kind,self.studio_text(user,kind))
                return True
            params=None
        else:
            if not message.get("text"):
                await self.tell(user,self.studio_text(user,"invalid"))
                return True
            try:
                params=privacy_regions(text) if kind=="privacy" else parse_captions(text) if kind=="caption" else gif_range(text)
            except ValueError:
                await self.tell(user,self.studio_text(user,"invalid")+"\n\n"+self.studio_text(user,kind))
                return True
        # Capture Telegram file_id only, never copy raw material to the archive.
        source, media_type=state["source"],state["media_type"]
        await self.start_job(user,lambda work:self.studio_job(user,work,kind,source,media_type,params),"studio_"+kind)
        if user in self.active_downloads:
            self.studio_pending.pop(user,None)
        return True

    async def studio_send(self,user,kind,data,filename,**fields):
        methods={"photo":("sendPhoto","photo"),"animation":("sendAnimation","animation"),"sticker":("sendSticker","sticker")}
        method,field=methods[kind]
        form=aiohttp.FormData()
        form.add_field("chat_id",str(user))
        form.add_field(field,data,filename=filename)
        for key,value in fields.items():
            form.add_field(key,json.dumps(value,ensure_ascii=False) if isinstance(value,dict) else str(value))
        return await self.api(method,form,timeout=self.timeout)

    async def studio_job(self,user,work,kind,source,media_type,params):
        inp=await self.get_bot_file(source,work)
        await report_progress("convert",0)
        if kind=="privacy":
            out=work/"SkachatQr_private.png"
            conceal_image(inp,out,*params)
            await report_progress("upload",None)
            # Document delivery preserves the exact mask and stripped metadata.
            await self.send_file(user,checked_file(out,self.max_bytes))
        elif kind=="puzzle":
            original=puzzle_image(inp)
            self.studio_prune()
            if len(self.studio_puzzles)>=32 and user not in self.studio_puzzles:
                self.studio_puzzles.pop(next(iter(self.studio_puzzles)),None)
            puzzle=Puzzle(original,random_board(),secrets.token_hex(6),time.monotonic()+900)
            result=await self.studio_send(user,"photo",render_puzzle(original,puzzle.board),"puzzle.jpg",
                                          caption=self.studio_text(user,"puzzle",moves=0),
                                          reply_markup=self.puzzle_keyboard(puzzle))
            puzzle.message_id=int(result["message_id"])
            self.studio_puzzles[user]=puzzle
        elif kind=="sticker" and media_type=="image":
            out=work/"SkachatQr.webp"
            create_static_sticker(inp,out)
            await report_progress("upload",None)
            with out.open("rb") as file:
                await self.studio_send(user,"sticker",file,out.name)
        else:
            out=await studio_video(inp,work,kind,params,self.max_bytes,self.timeout)
            await report_progress("upload",None)
            if kind=="caption":
                await self.send_file(user,out)
            else:
                with out.open("rb") as file:
                    await self.studio_send(user,"animation" if kind=="gif" else "sticker",file,out.name)
        await report_progress("complete",100)

    @staticmethod
    def puzzle_keyboard(puzzle):
        return {"inline_keyboard":[[{"text":str(tile) if tile else "⬜",
                                      "callback_data":f"puzzle:{puzzle.token}:{i+j}"}
                                      for j,tile in enumerate(puzzle.board[i:i+3])]
                                     for i in range(0,9,3)]}

    async def puzzle_callback(self,user,callback,data):
        self.studio_prune()
        msg=callback.get("message") or {}
        chat=msg.get("chat") or {}
        if chat.get("type")!="private" or chat.get("id")!=user:
            return
        puzzle=self.studio_puzzles.get(user)
        parts=data.split(":")
        if (not puzzle or len(parts)!=3 or parts[1]!=puzzle.token or
                msg.get("message_id")!=puzzle.message_id or parts[2] not in tuple(map(str,range(9)))):
            return
        if not await self.subscription_allowed(user): return
        board=move_board(puzzle.board,int(parts[2]))
        if board==puzzle.board: return
        moves=puzzle.moves+1
        solved=board==SOLVED
        preview=Puzzle(puzzle.original,board,puzzle.token,time.monotonic()+900,puzzle.message_id,moves)
        form=aiohttp.FormData()
        form.add_field("chat_id",str(user))
        form.add_field("message_id",str(puzzle.message_id))
        form.add_field("media",json.dumps({"type":"photo","media":"attach://puzzle_photo",
                                           "caption":self.studio_text(user,"solved" if solved else "puzzle",moves=moves)},ensure_ascii=False))
        form.add_field("puzzle_photo",render_puzzle(puzzle.original,board),filename="puzzle.jpg")
        form.add_field("reply_markup",json.dumps({"inline_keyboard":[]} if solved else self.puzzle_keyboard(preview),ensure_ascii=False))
        await self.api("editMessageMedia",form,timeout=20)
        if solved: self.studio_puzzles.pop(user,None)
        else: self.studio_puzzles[user]=preview
