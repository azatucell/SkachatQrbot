"""Private bank-analysis screen for SkachatQr's native Telegram Bot API."""
from __future__ import annotations
import asyncio
import logging
import os
import time
from urllib.parse import quote

import aiohttp
from bank_analysis import (BankError, BoundedBuffer, MAX_BYTES, MAX_PAGES,
                           analyze, from_bytes, from_text, split_report)

LOG = logging.getLogger("skachatqr.bank")

MENU = {
    "uz": {
        "extra": "➕ Qo‘shimcha xizmatlar", "bank": "🏦 Bank tahlili (AI)", "back": "↩️ Qo‘shimcha xizmatlarga",
        "prompt": "🏦 Bank tahlili\n\nBank shartnomasi/ofertasini PDF, rasm (JPEG/PNG/WEBP) yoki matn shaklida yuboring.\n"
                  f"Chegara: {MAX_BYTES // 1024 // 1024} MB, PDF {MAX_PAGES} betgacha.\n\n"
                  "Tahlil uchun fayl Groq AI xizmatiga yuboriladi. Pasport, karta raqami, PIN, SMS kod va boshqa shaxsiy ma’lumotlarni oldindan yashiring. "
                  "Katta PDF bepul tarifda uzoqroq tahlil qilinishi mumkin. Fayl yuborish orqali tahlilga rozilik bildirasiz.",
        "working": "⏳ Hujjat tahlil qilinmoqda…", "choose": "Qo‘shimcha xizmatni tanlang:",
        "not_configured": "Bank tahlili hozircha sozlanmagan. Keyinroq urinib ko‘ring.",
        "size": "Fayl 10 MB dan yoki matn belgilangan chegaradan katta. Kichikroq qilib yuboring.",
        "pages": "PDF 30 betdan oshmasligi kerak. Qismlarga ajratib yuboring.",
        "encrypted": "PDF parol bilan himoyalangan. Parolsiz nusxani yuboring.",
        "format": "PDF, JPEG, PNG, WEBP yoki matn yuboring.",
        "unreadable": "Faylni o‘qib bo‘lmadi. Aniqroq nusxa yuboring.",
        "rate": "Groq bepul so‘rovlar limiti tugagan. Birozdan keyin qayta urinib ko‘ring.",
        "api": "Tahlilni yakunlab bo‘lmadi. Keyinroq qayta urinib ko‘ring.",
        "busy": "⏳ Boshqa tahlil bajarilmoqda. Birozdan keyin qayta yuboring.",
        "private": "Bank hujjatlari faqat bot bilan shaxsiy chatda tahlil qilinadi.",
        "cooldown": "Iltimos, keyingi tahlil uchun biroz kuting.",
    },
    "kaa": {
        "extra": "➕ Qosımsha xızmetler", "bank": "🏦 Bank analizi (AI)", "back": "↩️ Qosımsha xızmetlerge",
        "prompt": "🏦 Bank analizi\n\nBank shártnaması/ofertasın PDF, JPEG/PNG/WEBP súwret yamasa tekst túrinde jiberiń.\n"
                  f"Shegi: {MAX_BYTES // 1024 // 1024} MB, PDF {MAX_PAGES} betke shekem.\n\n"
                  "Analiz ushın fayl Groq AI xızmetine jiberiledi. Pasport, karta nomeri, PIN, SMS kod hám jeke maǵlıwmatlardı jasırıń. "
                  "Úlken PDF biypul tarifte uzaǵıraq analizlenedi. Fayl jiberiw arqalı analizge razılıq bildiresiz.",
        "working": "⏳ Hújjet analizlenip atır…", "choose": "Qosımsha xızmetti tańlań:",
        "not_configured": "Bank analizi ele sazlanbaǵan. Keyinirek qayta urınıp kóriń.",
        "size": "Fayl yamasa tekst júdá úlken. Kishirek nusqa jiberiń.",
        "pages": "PDF 30 betten aspawı kerek. Bólimlerge bólip jiberiń.",
        "encrypted": "PDF parol menen qorǵalǵan. Parolsız nusqanı jiberiń.",
        "format": "PDF, JPEG, PNG, WEBP yamasa tekst jiberiń.",
        "unreadable": "Fayldı oqıp bolmadı. Anıǵıraq nusqa jiberiń.",
        "rate": "Groq biypul sorawlar limiti tawısılǵan. Keyin urınıp kóriń.",
        "api": "Analiz tamamlanbadı. Keyinirek urınıp kóriń.",
        "busy": "⏳ Basqa analiz orınlanıp atır. Keyinirek qayta jiberiń.",
        "private": "Bank hújjetleri tek bot penen jeke chatta analizlenedi.",
        "cooldown": "Keyingi analiz ushın biraz kútiń.",
    },
    "ru": {
        "extra": "➕ Дополнительные услуги", "bank": "🏦 Анализ банка (ИИ)", "back": "↩️ К дополнительным услугам",
        "prompt": "🏦 Анализ банка\n\nПришлите банковский договор/оферту в PDF, фото (JPEG/PNG/WEBP) или текст.\n"
                  f"Лимит: {MAX_BYTES // 1024 // 1024} МБ, PDF до {MAX_PAGES} страниц.\n\n"
                  "Для анализа документ передаётся в Groq AI. Скройте паспортные данные, номер карты, PIN, SMS-коды и прочие персональные данные. "
                  "Большой PDF может обрабатываться дольше на бесплатном тарифе. Отправляя документ, вы соглашаетесь на анализ.",
        "working": "⏳ Анализирую документ…", "choose": "Выберите дополнительную услугу:",
        "not_configured": "Анализ банка пока не настроен. Попробуйте позже.",
        "size": "Файл или текст слишком большой. Пришлите меньший документ.",
        "pages": "PDF должен содержать до 30 страниц. Разделите документ.",
        "encrypted": "PDF защищён паролем. Пришлите незашифрованную копию.",
        "format": "Пришлите PDF, JPEG, PNG, WEBP или текст.",
        "unreadable": "Не удалось прочитать файл. Пришлите более чёткую копию.",
        "rate": "Бесплатный лимит Groq исчерпан. Попробуйте позже.",
        "api": "Не удалось завершить анализ. Попробуйте позже.",
        "busy": "⏳ Выполняется другой анализ. Отправьте документ немного позже.",
        "private": "Банковские документы анализируются только в личном чате с ботом.",
        "cooldown": "Подождите немного перед следующим анализом.",
    },
}


def bank_buttons():
    return {labels["bank"] for labels in MENU.values()}


class BankOfficeMixin:
    def init_bank(self, read_json, atomic_json):
        self.bank_tasks = {}
        self.bank_last = {}
        # Persist only selected bank screen IDs, never document content, so a
        # restart while a bank prompt is open won't route a PDF to media archive.
        self.bank_state_path = self.data / "bank_screen.json"
        raw = read_json(self.bank_state_path)
        # Old True markers belonged to the former OpenAI prompt. Re-display
        # the new provider notice before transmitting another bank document.
        self.bank_state = {str(uid): active for uid, active in raw.items()
                           if str(uid).isdigit() and (active is True or active == "groq")} if isinstance(raw, dict) else {}
        self.bank_reconsent = {int(uid) for uid, active in self.bank_state.items() if active is True}
        self._bank_save = atomic_json
        for uid in self.bank_state:
            self.office_screens[int(uid)] = "bank"

    def bank_label(self, user, key):
        labels = MENU.get(self.language(user), MENU["uz"])
        return labels.get(key, labels["api"])

    def bank_screen_changed(self, user, screen):
        uid = str(user)
        if screen == "bank":
            changed = self.bank_state.get(uid) != "groq"
            self.bank_state[uid] = "groq"
            self.bank_reconsent.discard(user)
        else:
            changed = self.bank_state.pop(uid, None) is not None
            self.bank_reconsent.discard(user)
            task = self.bank_tasks.get(user)
            if task and not task.done() and task is not asyncio.current_task():
                task.cancel()
        if changed:
            try:
                self._bank_save(self.bank_state_path, self.bank_state)
            except OSError:
                LOG.warning("Could not persist bank screen state")

    async def open_bank(self, user):
        if user in self.active_downloads:
            await self.tell(user, self.bank_label(user, "busy"))
            return
        if not await self.subscription_allowed(user):
            return
        if not os.getenv("GROQ_API_KEY", "").strip():
            await self.show_screen(user, "extra", self.bank_label(user, "not_configured"))
            return
        await self.show_screen(user, "bank", self.bank_label(user, "prompt"))

    async def queue_bank(self, user, message):
        if not await self.subscription_allowed(user):
            return
        if not os.getenv("GROQ_API_KEY", "").strip():
            await self.tell(user, self.bank_label(user, "not_configured"))
            return
        if user in self.bank_reconsent:
            await self.show_screen(user, "bank", self.bank_label(user, "prompt"))
            return
        if self.bank_tasks or user in self.active_downloads:
            await self.tell(user, self.bank_label(user, "busy"))
            return
        if not (message.get("text") or message.get("photo") or message.get("document")):
            await self.tell(user, self.bank_label(user, "format"))
            return
        media = message.get("document") or ((message.get("photo") or [{}])[-1])
        if (message.get("has_protected_content") or message.get("paid_media")
                or message.get("is_paid_post") or message.get("ttl_seconds") or media.get("ttl_seconds")):
            await self.tell(user, self.office_label(user, "protected_help"))
            return
        if int(media.get("file_size") or 0) > MAX_BYTES:
            await self.tell(user, self.bank_label(user, "size"))
            return
        now = time.monotonic()
        self.bank_last = {uid: t for uid, t in self.bank_last.items() if now-t < 1800}
        if now-self.bank_last.get(user, -1e9) < 10:
            await self.tell(user, self.bank_label(user, "cooldown"))
            return
        self.bank_last[user] = now
        task = asyncio.create_task(self.bank_worker(user, message), name="bank-analysis")
        self.bank_tasks[user] = task
        def done(finished):
            if self.bank_tasks.get(user) is finished:
                self.bank_tasks.pop(user, None)
            if not finished.cancelled():
                try:
                    finished.result()
                except Exception as exc:
                    LOG.warning("Bank worker failed: %s", type(exc).__name__)
        task.add_done_callback(done)

    async def bank_input(self, message):
        if message.get("text"):
            return from_text(message["text"])
        media = message.get("document") or (message.get("photo") or [{}])[-1]
        file_id = media.get("file_id")
        if not file_id:
            raise BankError("format")
        info = await self.api("getFile", {"file_id": file_id}, timeout=20)
        expected = int(info.get("file_size") or media.get("file_size") or 0)
        if expected > MAX_BYTES:
            raise BankError("size")
        remote = info.get("file_path") or ""
        if not isinstance(remote, str) or not remote or remote.startswith("/") or ".." in remote.split("/"):
            raise BankError("unreadable")
        url = "https://api.telegram.org/file/bot" + self.token + "/" + quote(remote, safe="/")
        with BoundedBuffer() as buffer:
            async with self.session.get(url, allow_redirects=False,
                                        timeout=aiohttp.ClientTimeout(total=60, connect=15)) as response:
                if response.status != 200:
                    raise BankError("unreadable")
                if response.content_length and response.content_length > MAX_BYTES:
                    raise BankError("size")
                async for chunk in response.content.iter_chunked(65536):
                    buffer.write(chunk)
            if expected and expected != buffer.tell():
                raise BankError("unreadable")
            return await asyncio.to_thread(from_bytes, buffer.getvalue())

    async def bank_worker(self, user, message):
        status = await self.tell(user, self.bank_label(user, "working"))
        try:
            source = await self.bank_input(message)
            async def progress(done, total):
                if not isinstance(status, dict) or not status.get("message_id") or total < 2:
                    return
                try:
                    await self.api("editMessageText", {"chat_id":user, "message_id":status["message_id"],
                        "text":f"{self.bank_label(user, 'working')} {done}/{total} ({int(done*100/total)}%)"}, timeout=8)
                except Exception:
                    pass
            result = await analyze(source, self.language(user), progress=progress)
            if self.office_screens.get(user) != "bank" or self.maintenance_active(user):
                return
            for part in split_report(result):
                await self.tell(user, part)
        except BankError as exc:
            if self.office_screens.get(user) == "bank":
                await self.tell(user, self.bank_label(user, exc.code))
            LOG.warning("Bank analysis rejected: %s", exc.code)
        except Exception as exc:
            # Never report confidential input to the regular media archive or
            # log HTTP bodies/URLs which can contain Telegram token or user data.
            LOG.warning("Bank analysis failed: %s", type(exc).__name__)
            if self.office_screens.get(user) == "bank":
                await self.tell(user, self.bank_label(user, "api"))
        finally:
            if isinstance(status, dict):
                await self.delete_ui_message(user, status.get("message_id"))
