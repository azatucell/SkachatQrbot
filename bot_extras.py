"""Localized progress, privacy-safe diagnostics and error messages."""
from __future__ import annotations
import time
import uuid
import traceback
from pathlib import Path

EXTRA = {
 "kaa": {"hello":"Assalawma aleykum, {name}!","menu":"🏠 Bas menyu","cancel_button":"❌ Biykar etiw","queued":"⏳ Náwbette","queue_full":"⏳ Náwbet tolǵan. Keyinirek urınıń.","working":"Tayarlanıp atır","download":"Júklenip atır","convert":"Qayta islenip atır","upload":"Jiberilip atır","recognize":"Qosıq anıqlanıp atır","large_original":"Fayl 20 MB dan úlken. Original saqlandı, qayta islew sheklengen."},
 "uz": {"hello":"Assalomu alaykum, {name}!","menu":"🏠 Bosh menyu","cancel_button":"❌ Bekor qilish","queued":"⏳ Navbatda","queue_full":"⏳ Navbat to‘lgan. Keyinroq urinib ko‘ring.","working":"Tayyorlanmoqda","download":"Yuklanmoqda","convert":"Qayta ishlanmoqda","upload":"Yuborilmoqda","recognize":"Qo‘shiq aniqlanmoqda","large_original":"Fayl 20 MB dan katta. Original saqlandi, qayta ishlash cheklangan."},
 "ru": {"hello":"Здравствуйте, {name}!","menu":"🏠 Главное меню","cancel_button":"❌ Отмена","queued":"⏳ В очереди","queue_full":"⏳ Очередь заполнена. Попробуйте позже.","working":"Подготовка","download":"Загрузка","convert":"Обработка","upload":"Отправка","recognize":"Распознавание песни","large_original":"Файл больше 20 МБ. Оригинал сохранён, обработка ограничена."},
}
ERRORS = {
 "size": ("Fayl shekten úlken.", "Fayl hajmi limitdan katta.", "Файл превышает допустимый размер."),
 "protected": ("Bul media qorǵalǵan.", "Bu media himoyalangan. Yuklashga ruxsat yo‘q.", "Материал защищён от пересылки."),
 "telegram_access": ("Kanalǵa kirıw ruqsatı joq. Fayldı jiberiń.", "Bot kanalga kira olmadi. Ruxsatli faylni yuboring.", "Нет доступа к каналу. Отправьте разрешённый файл."),
 "platform_auth": ("Sayt bul serverge kirıwdi shekleydi.", "Sayt hostingdan kirishni cheklayapti yoki hisobga kirishni talab qilyapti.", "Сайт ограничил доступ с сервера или требует вход."),
 "empty_response": ("Instagram ashıq media maǵlıwmatın qaytarmadı.", "Instagram ochiq media ma’lumotini qaytarmadi.", "Instagram вернул пустые данные о медиа."),
 "platform_rate": ("Sayt ashıq siltemelerge waqtınsha shek qoydı. Keyinirek urınıń.", "Sayt ochiq havolalarga vaqtincha so‘rov limitini qo‘ydi. Keyinroq urinib ko‘ring.", "Сайт временно ограничил запросы к публичным ссылкам. Попробуйте позже."),
 "platform_block": ("Sayt waqtınsha ruqsat bermedi.", "Sayt vaqtincha ruxsat bermadi. Keyinroq urinib ko‘ring.", "Сайт временно ограничил доступ. Попробуйте позже."),
 "unavailable": ("Media tabılmadı yamasa jabıq.", "Media topilmadi, yopiq yoki o‘chirilgan.", "Материал недоступен, закрыт или удалён."),
 "timeout": ("Waqıt tamamlandı.", "Yuklash vaqti tugadi.", "Время обработки истекло."),
 "network": ("Sayt penen baylanıs úzildi.", "Sayt bilan aloqa uzildi.", "Соединение с сайтом прервано."),
 "no_source": ("Aldın video yamasa audio jiberiń.", "Avval video yoki audio yuboring.", "Сначала отправьте видео или аудио."),
 "no_audio": ("Audio joq.", "Videoda audio yo‘li yo‘q.", "В видео нет аудиодорожки."),
 "no_video": ("Video joq.", "Faylda video yo‘li yo‘q.", "В файле нет видеодорожки."),
 "conversion": ("Media qayta islenbedi.", "Media formatini qayta ishlab bo‘lmadi.", "Не удалось преобразовать формат."),
 "original_only": ("Original saqlandı. 20 MB dan úlken fayl qayta islenbeydi.", "Original fayl saqlandi. 20 MB dan kattaroq mediani qayta ishlash cheklangan.", "Оригинал сохранён. Обработка файлов больше 20 МБ ограничена."),
 "unsupported": ("Bul bette media fayl tabılmadı.", "Bu saytda bevosita yuklanadigan media topilmadi.", "Прямая ссылка на медиа не найдена."),
 "invalid_url": ("Nadurıs yamasa ruqsat joq silteme.", "Havola noto‘g‘ri yoki ruxsat berilmagan.", "Некорректная или запрещённая ссылка."),
 "invalid_media": ("Media tolıq emes yamasa nadurıs.", "Fayl to‘liq emas yoki yaroqsiz.", "Файл неполный или повреждён."),
 "disk": ("Serverde bos orın jetispeydi.", "Serverda disk joyi yetarli emas.", "На сервере недостаточно места."),
 "runtime": ("Media xızmeti házir tayar emes.", "Media xizmati hozir mavjud emas.", "Сервис обработки пока недоступен."),
 "telegram": ("Telegram media faylǵa ruqsat bermedi.", "Telegram faylni olish yoki yuborishga ruxsat bermadi.", "Telegram не разрешил получить или отправить файл."),
 "media_error": ("Media tayarlanbadı. Siltemeni tekseriń.", "Media tayyorlanmadi. Havola yoki faylni tekshiring.", "Не удалось обработать медиа. Проверьте ссылку или файл."),
}

def error_text(lang, code):
    item = ERRORS.get(code, ERRORS["media_error"])
    return item[{"kaa":0,"uz":1,"ru":2}.get(lang,1)]

STAGES = {
 "working": ("Tayarlaw", "Tayyorlash", "Подготовка"),
 "instagram_metadata": ("Instagram jazbası maǵlıwmatın alıw", "Instagram post maʼlumotlarini olish", "Получение данных поста Instagram"),
 "instagram_transfer": ("Instagram video/audio faylın júklew", "Instagram video/audio faylini yuklash", "Загрузка видео/аудио Instagram"),
 "platform_download": ("Sayttan media alıw", "Saytdan media olish", "Получение медиа с сайта"),
 "download": ("Fayldı júklew", "Faylni yuklash", "Загрузка файла"),
 "inspect": ("Fayldı tekseriw", "Faylni tekshirish", "Проверка файла"),
 "convert": ("FFmpeg formatlaw", "FFmpeg orqali formatlash", "Преобразование FFmpeg"),
 "upload": ("Telegramǵa jiberiw", "Telegramga yuborish", "Отправка в Telegram"),
 "telegram_fetch": ("Telegram faylın alıw", "Telegram faylini olish", "Получение файла Telegram"),
 "recognition": ("Shazam qosıqtı tanıw", "Shazam orqali qo‘shiqni tanish", "Распознавание Shazam"),
 "recognize": ("Qosıqtı tanıw", "Qo‘shiqni tanish", "Распознавание песни"),
 "queued": ("Náwbet", "Navbat", "Очередь"),
}
REASONS = {
 "INSTAGRAM_NO_PUBLIC_METADATA": ("Instagram ashıq sessiyaǵa token hám video maǵlıwmatın bermedi. Ruqsatlı fayldı jiberiń.", "Instagram ochiq sessiya uchun token va video ma’lumotini bermadi. Ruxsatli faylni yuboring.", "Instagram не предоставил токен и данные видео для открытой сессии. Отправьте разрешённый файл."),
 "CHANNEL_ACCESS_REQUIRED": ("Jeke kanalǵa bot hám paydalanıwshı ruqsatı kerek, yamasa jazba tabılmadı.", "Bot va foydalanuvchi kanalga kirish huquqiga ega bo‘lishi kerak yoki post topilmadi.", "Боту и пользователю нужен доступ к каналу, либо пост не найден."),
 "FORWARD_RESTRICTED": ("Jazba kóshiriwden qorǵalǵan.", "Post nusxalashdan himoyalangan.", "Публикация защищена от пересылки."),
 "TELEGRAM_PROCESS_LIMIT": ("Original Telegramda saqlanadı; bul API menen 20 MB dan úlken fayldı qayta islew múmkin emes.", "Original Telegramda saqlanadi; joriy API bilan 20 MB dan katta faylni qayta ishlash mumkin emas.", "Оригинал сохранён в Telegram; текущий API ограничивает обработку файлов свыше 20 МБ."),
 "INSTAGRAM_EMPTY_RESPONSE": ("Instagram media maǵlıwmatın bos qaytardı; akkaunt talap etiliwi tastıyıqlanbadı.", "Instagram media ma’lumotini bo‘sh qaytardi; login talab qilinishi tasdiqlanmadi.", "Instagram вернул пустые данные; обязательный вход не подтверждён."),
 "PRIVATE_FOLLOWERS_ONLY": ("Post tek usı akkauntqa jazılǵanlar ushın.", "Post faqat ushbu akkaunt obunachilari uchun.", "Пост доступен только подписчикам этого аккаунта."),
 "ANONYMOUS_RATE_LIMIT":("Sayt esapsız kiriw ushın soraw shegin qoydı.", "Sayt akkauntsiz so‘rovlarga vaqtincha limit qo‘ydi.", "Сайт ограничил количество анонимных запросов."),
 "LOGIN_REDIRECT":("Sayt sorawdı login betine baǵdarladı.", "Sayt so‘rovni login sahifasiga yo‘naltirdi.", "Сайт перенаправил запрос на страницу входа."),
 "LOGIN_REQUIRED":("Sayt akkauntqa kiriwdi talap etedi.", "Sayt akkauntga kirishni talab qildi.", "Сайт потребовал вход в аккаунт."),
 "BOT_VERIFICATION_REQUIRED":("Sayt bot emesligińizdi tastıyıqlawdı talap etti.", "Sayt bot emasligingizni tasdiqlashni talab qildi.", "Сайт потребовал подтверждение, что запрос не от бота."),
 "RESTRICTED_VIDEO":("Videoǵa kiriw sheklengen.", "Video uchun kirish huquqi cheklangan.", "Доступ к видео ограничен."),
 "HTTP_403":("HTTP 403 Forbidden: server ruqsat bermedi.", "HTTP 403 Forbidden: server ruxsat bermadi.", "HTTP 403 Forbidden: сервер отказал в доступе."),
 "HTTP_429":("HTTP 429: sorawlar júdá kóp.", "HTTP 429: juda ko‘p so‘rov yuborilgan.", "HTTP 429: слишком много запросов."),
 "HTTP_404":("HTTP 404: tabılmadı.", "HTTP 404: topilmadi.", "HTTP 404: не найдено."),
 "CONNECTION_RESET":("Server menen baylanıs úzildi.", "Server bilan aloqa uzildi.", "Соединение с сервером прервано."),
 "FORMAT_UNAVAILABLE":("Soraw etilgen media formatı joq.", "So‘ralgan media formati mavjud emas.", "Запрошенный формат недоступен."),
 "FILE_TOO_LARGE":("Fayl hajmi shekten úlken.", "Fayl hajmi limitdan katta.", "Файл превышает лимит."),
 "INVALID_MEDIA":("Nadurıs yamasa tolıq emes media.", "Media fayli yaroqsiz yoki to‘liq emas.", "Медиафайл повреждён или неполный."),
 "DISK_FULL":("Diskte bos orın joq.", "Diskda bo‘sh joy yo‘q.", "Нет свободного места на диске."),
}
def stage_text(lang, stage):
    return STAGES.get(stage, STAGES["working"])[{"kaa":0,"uz":1,"ru":2}.get(lang,1)]

def format_job_error(lang, service, request, stage, code, reason, exit_code=None, public_ref=""):
    i={"kaa":0,"uz":1,"ru":2}.get(lang,1)
    label = next((name for domain,name in (("instagram.com","Instagram"),("tiktok.com","TikTok"),("youtube.com","YouTube"),("youtu.be","YouTube"),("t.me","Telegram")) if request==domain or request.endswith("."+domain)), {"audio":"MP3 Audio","note":"Video Note","recognize":"Shazam","telegram_file":"Telegram","archive":"Archive"}.get(service,"SkachatQr"))
    detail=REASONS.get(reason)
    specific=detail[i] if detail else error_text(lang,code)
    headings=(("Basqısh","Sebep","Kod"),("Bosqich","Sabab","Kod"),("Этап","Причина","Код"))[i]
    tech=f"{code.upper()} / {reason}" + (f" / exit={exit_code}" if exit_code is not None else "")
    ref = f"\nPost: {public_ref}" if public_ref else ""
    return f"⚠️ {label}{ref}\n{headings[0]}: {stage_text(lang,stage)}\n{headings[1]}: {specific}\n{headings[2]}: {tech}"

def progress_bar(percent):
    n = min(10, max(0, int(percent)//10))
    return "█"*n + "░"*(10-n)

def safe_traceback(exc):
    # Stack locations without exception strings, arguments or source lines.
    frames = traceback.extract_tb(exc.__traceback__)
    return "\n".join(f"{Path(f.filename).name}:{f.lineno} in {f.name}" for f in frames[-24:]) or type(exc).__name__

class Progress:
    def __init__(self, bot, user, service):
        self.bot, self.user, self.service = bot, user, service
        self.message_id = None
        self.token=uuid.uuid4().hex[:16]
        self.stage, self.percent, self.last = None, 0, 0.
        self.shown = 0
        self.current_stage = "working"

    def render(self, stage, percent):
        lang=self.bot.language(self.user)
        labels=EXTRA[lang]
        if stage=="complete":
            label={"kaa":"✅ Tayar","uz":"✅ Tayyor","ru":"✅ Готово"}[lang]
        elif stage in {"download","telegram_fetch","instagram_transfer","platform_download"} or stage=="working" and self.service in {"download","telegram_file"}:
            label="⬇️ "+labels["download"]
        elif stage=="upload":
            label="📤 "+labels["upload"]
        elif stage=="convert":
            label="⚙️ "+labels["convert"]
        elif stage in {"recognize","recognition"}:
            label="🎵 "+labels["recognize"]
        elif stage=="queued":
            label=labels["queued"]
        else:
            label="⏳ "+labels["working"]
        return f"{label} — {max(0,min(100,int(percent or 0)))}%"

    def markup(self):
        return {"inline_keyboard": [[{"text": self.bot.t(self.user,"cancel_button"), "callback_data":"cancel:"+self.token}]]}

    async def open(self, queued=False):
        self.current_stage = "queued" if queued else "working"
        self.bot.progress_tokens[self.user]=self.token
        result = await self.bot.tell(self.user, self.render(self.current_stage, 0), markup=self.markup())
        if isinstance(result, dict):
            self.message_id = result.get("message_id")
        self.stage,self.last=self.current_stage,time.monotonic()

    async def update(self, stage, percent=None, force=False):
        self.current_stage = stage
        if not self.message_id:
            return
        # Keep real reported progress monotonic. Unknown-length transfers hold
        # the last measured value. Never claim 100 until media is delivered.
        if stage=="complete":
            self.percent=100
            if self.bot.progress_tokens.get(self.user)==self.token:self.bot.progress_tokens.pop(self.user,None)
        elif percent is not None:
            self.percent=max(self.percent,min(99,max(0,int(percent))))
        now=time.monotonic()
        if not force and self.render(stage,self.percent)==self.render(self.stage,self.shown):return
        if not force and stage==self.stage and now-self.last<1.4:return
        self.stage,self.shown,self.last=stage,self.percent,now
        try:
            await self.bot.api("editMessageText", {"chat_id":self.user,"message_id":self.message_id,
                "text":self.render(stage,self.percent),"reply_markup":{"inline_keyboard":[]} if stage=="complete" else self.markup()},timeout=8)
        except Exception:
            pass

    async def close(self):
        if self.bot.progress_tokens.get(self.user)==self.token:self.bot.progress_tokens.pop(self.user,None)
        if self.message_id:
            mid,self.message_id=self.message_id,None
            try:
                await self.bot.api("deleteMessage", {"chat_id":self.user,"message_id":mid},timeout=8)
            except Exception:
                pass
