"""Bot-only help decisions and a private administrator complaint form."""
from __future__ import annotations
import json
import logging
import re
import time
import unicodedata
from dataclasses import dataclass

from public_ui import has_hidden_name, public_text

LOG = logging.getLogger("skachatqr.support")
MAX_COMPLAINT = 1500

SUPPORT_LABELS = {
    "uz": {
        "support": "🤖 Yordam\n\nSkachatQr xizmatlari bo‘yicha savolingizni yozing. Maxfiy ma’lumot yubormang.",
        "support_scope": "Iltimos, faqat SkachatQr botining ishlashi yoki xizmatlari bo‘yicha savol bering.",
        "complaint": "📝 Adminga shikoyat", "complaint_back": "↩️ Yordamga qaytish",
        "complaint_prompt": "📝 Shikoyatingizni yozing.\n\nXabar va Telegram ID'ingiz adminga yuboriladi. Parol, karta raqami yoki tasdiqlash kodini yozmang.",
        "complaint_sent": "✅ Shikoyatingiz adminga yuborildi.",
        "complaint_unavailable": "Hozir shikoyatni yuborib bo‘lmadi. Keyinroq urinib ko‘ring.",
        "complaint_text": "Shikoyatingizni matn shaklida, 1500 belgigacha yozing.",
        "complaint_wait": "Biroz kuting, avvalgi xabaringiz yuborilgan.",
    },
    "kaa": {
        "support": "🤖 Járdem\n\nSkachatQr botınıń xızmetleri boyınsha sorawıńızdı jazıń. Qupıya maǵlıwmat jibermeń.",
        "support_scope": "Iltimas, tek SkachatQr botınıń islewi yamasa xızmetleri boyınsha soraw beriń.",
        "complaint": "📝 Adminǵa shaǵım", "complaint_back": "↩️ Járdemge qaytıw",
        "complaint_prompt": "📝 Shaǵımıńızdı jazıń.\n\nXabar hám Telegram ID adminǵa jiberiledi. Parol, karta nomeri yamasa tastıyıqlaw kodın jazbań.",
        "complaint_sent": "✅ Shaǵımıńız adminǵa jiberildi.",
        "complaint_unavailable": "Shaǵımdı házir jiberip bolmadı. Keyinirek urınıń.",
        "complaint_text": "Shaǵımıńızdı 1500 belgige shekem tekst túrinde jazıń.",
        "complaint_wait": "Biraz kútiń, aldınǵı xabar jiberildi.",
    },
    "ru": {
        "support": "🤖 Помощь\n\nЗадайте вопрос о работе или услугах SkachatQr. Не отправляйте конфиденциальные данные.",
        "support_scope": "Пожалуйста, задавайте вопросы только о работе и услугах бота SkachatQr.",
        "complaint": "📝 Жалоба администратору", "complaint_back": "↩️ Вернуться в помощь",
        "complaint_prompt": "📝 Напишите жалобу.\n\nТекст и ваш Telegram ID будут отправлены администратору. Не указывайте пароль, номер карты или код подтверждения.",
        "complaint_sent": "✅ Жалоба отправлена администратору.",
        "complaint_unavailable": "Не удалось отправить жалобу. Попробуйте позже.",
        "complaint_text": "Напишите жалобу текстом, до 1500 символов.",
        "complaint_wait": "Немного подождите, предыдущее сообщение уже отправлено.",
    },
}


def fold(text):
    return "".join(c for c in unicodedata.normalize("NFKD", text.casefold())
                   if not unicodedata.combining(c)).replace("ʻ", "'").replace("‘", "'").replace("’", "'")


def complaint_intent(text):
    value = fold(text)
    if re.search(r"\b(?:shikoyat\w*|shag[iı]m\w*|жалоб\w*|complaint\w*)\b", value):
        return True
    return bool(re.search(r"(?:admin\w*|админ\w*|administrator\w*)", value)
                and re.search(r"(?:yoz|bog'lan|boglan|murojaat|jiber|jaz|baylan|напис|связ|обращ|contact|message)", value))


def likely_bot_question(text, has_history=False):
    if has_hidden_name(text):
        return False
    if has_history:
        return True  # the AI must still check whether the follow-up is in scope
    value = fold(text)
    return bool(re.search(
        r"skachatqr|\bbot\w*|instagram|tiktok|telegram|youtube|shazam|super\s*download|privacy\s*studio|caption\s*studio|sticker\s*studio|photo\s*puzzle|gif\s*maker|"
        r"video|audio|media|mp3|pdf|bank|kredit|save|yukla|skachat|siltem|havola|ss[iy]lka|"
        r"menyu|menu|xizmat|xizmet|yordam|jardem|obuna|agzaliq|xato|qate|ishla|isle|"
        r"qila ol|qilaol|qalay|qanday foydalan|qanday qil|jo'nat|jiber|admin|"
        r"бот|скача|загруз|видео|аудио|музык|ссылк|банков|кредит|услуг|помощ|"
        r"ошиб|работа|работает|меню|подпис|админ|что уме|как польз",
        value))


@dataclass(frozen=True)
class HelpDecision:
    action: str
    answer: str = ""


def parse_help_decision(raw):
    """Fail closed: only validated, in-scope answers can reach the chat."""
    try:
        data = json.loads(raw)
        action = data.get("action")
        if action not in {"answer", "offtopic", "complaint"}:
            raise ValueError
        answer = data.get("answer", "")
        if action == "answer":
            if not isinstance(answer, str) or not answer.strip():
                raise ValueError
            if has_hidden_name(answer):
                return HelpDecision("offtopic")
            return HelpDecision(action, answer.strip()[:1600])
        return HelpDecision(action)
    except (ValueError, TypeError, AttributeError):
        return HelpDecision("offtopic")


class SupportUXMixin:
    def init_support_ux(self, read_json, atomic_json):
        self.complaint_state_path = self.data / "complaint_screen.json"
        raw = read_json(self.complaint_state_path)
        self.complaint_screens = {int(uid) for uid, active in raw.items()
                                  if str(uid).isdigit() and active is True} if isinstance(raw, dict) else set()
        self.complaint_last = {}
        self._complaint_save = atomic_json
        for uid in self.complaint_screens:
            self.office_screens[uid] = "complaint_input"

    def complaint_screen_changed(self, user, screen):
        active = screen == "complaint_input"
        changed = active != (user in self.complaint_screens)
        if active:
            self.complaint_screens.add(user)
        else:
            self.complaint_screens.discard(user)
        if changed:
            try:
                self._complaint_save(self.complaint_state_path, {str(uid):True for uid in self.complaint_screens})
            except OSError:
                LOG.warning("Could not persist complaint menu state")

    async def open_complaint(self, user):
        if not self.admin:
            await self.show_screen(user, "support", self.office_label(user, "complaint_unavailable"))
            return
        await self.show_screen(user, "complaint_input")

    async def submit_complaint(self, user, text):
        if not self.admin:
            await self.tell(user, self.office_label(user,"complaint_unavailable"))
            return
        text = str(text or "").strip()
        if not text or len(text) > MAX_COMPLAINT:
            await self.tell(user, self.office_label(user,"complaint_text"))
            return
        now = time.monotonic()
        self.complaint_last = {uid:t for uid,t in self.complaint_last.items() if now-t < 300}
        if now-self.complaint_last.get(user,-1e9) < 30:
            await self.tell(user, self.office_label(user,"complaint_wait"))
            return
        # Never send the text to AI or the media archive. Only the configured
        # administrator receives this explicit form submission.
        labels = {"uz":"📝 Shikoyat", "kaa":"📝 Shaǵım", "ru":"📝 Жалоба"}
        lang = self.language(self.admin)
        body = f"{labels.get(lang, labels['uz'])}\nTelegram ID: {user}\n\n{public_text(text,lang)}"
        sent = await self.tell(self.admin, body)
        if sent is None:
            await self.tell(user, self.office_label(user,"complaint_unavailable"))
            return
        self.complaint_last[user] = now
        await self.show_screen(user, "support", self.office_label(user,"complaint_sent"))
