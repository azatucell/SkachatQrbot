"""Telegram native menus, admin controls, subscription and local counters.
No media, credentials or user message contents are retained by this module.
"""
from __future__ import annotations
import html
import asyncio
import logging
import shutil
import time
import re
from pathlib import Path
from urllib.parse import urlsplit

LOG = logging.getLogger("skachatqr.office")
SUB_REQUEST_ID = 73422
GREETING = "Assalamu aleykum va rahmatulahu baraktu"
# Keys stay stable across three languages.
LABELS = {
 "kaa": {
  "save":"📥 Save","extra":"🧩 Qosımsha xızmetler","help":"✉️ Járdem","admin":"⚙️ Admin ofis","archive":"📦 Arxiv kanalı","sub":"🔔 Májbúriy aǵzalıq","stats":"📊 Statistika","services":"➕ Xızmet qosıw","choose_sub":"Kanal tańlaw","toggle":"Qosıw / óshiriw","check_sub":"✅ Tekseriw","new":"➕ Jańa xızmet","remove":"➖ Xızmetti alıp taslaw","status":"Bot jaǵdayı","errors":"Qátelikler","link":"Silteme jiberiń.","intro":"Instagram, TikTok, YouTube, Telegram hám basqa saytlardan media júklew. Audio alıw, domalaq video hám qosıq tanıw.","pick":"Xızmetti tańlań.","support":"Adminǵa xabarıńızdı jazıń. Xabar adminǵa jiberiledi.","sent":"Xabar adminǵa jiberildi.","support_unavailable":"Admin menen baylanıs házir múmkin emes.","need_sub":"Bot xızmetlerinen paydalanıw ushın kanalǵa aǵza bolıń, keyin tekseriń.","sub_bad":"Bot hám siz kanal admini bolıwıńız kerek. Arxiv kanalın tańlamań. Jeke kanal ushın botqa shaqırıw ruqsatı kerek.","sub_ready":"Aǵzalıq sazlandı.","sub_missing":"Aldın kanal tańlań.","sub_off":"Óshirilgen","sub_on":"Qosılǵan","add_prompt":"Xızmet atı | túri\nTúrleri: save, audio, note, recognize yamasa https://...\nMısal: MP3 | audio","add_bad":"Format nadurıs yamasa atı bánt. Qayta jazıń.","added":"Xızmet qosıldı.","remove_prompt":"Alıp taslaw ushın xızmet atın tańlań.","removed":"Xızmet alıp taslandı.","empty":"Xızmetler joq.","apology":"Keshirim soraymız. Mashqalanı tekserip, bartarap etiwge tırısamız.","users":"Paydalanıwshılar","jobs":"Tabıslı xızmetler","downloads":"Júklewler","top":"Eń aktiv paydalanıwshı","ram":"RAM","disk":"Disk","since":"Esap baslanǵan","super":"Super Download","no_source":"Aldın video yamasa audio jiberiń.","archive_state":"Arxiv","selected":"Tańlanǵan","not_selected":"Tańlanbaǵan"},
 "uz": {
  "save":"📥 Save","extra":"🧩 Qo‘shimcha xizmatlar","help":"✉️ Yordam","admin":"⚙️ Admin ofis","archive":"📦 Arxiv kanali","sub":"🔔 Majburiy obuna","stats":"📊 Statistika","services":"➕ Xizmat qo‘shish","choose_sub":"Kanal tanlash","toggle":"Yoqish / o‘chirish","check_sub":"✅ Tekshirish","new":"➕ Yangi xizmat","remove":"➖ Xizmatni olib tashlash","status":"Bot holati","errors":"Xatoliklar","link":"Havola yuboring.","intro":"Instagram, TikTok, YouTube, Telegram va boshqa saytlardan media yuklash. Audio ajratish, dumaloq video va qo‘shiqni tanish.","pick":"Xizmatni tanlang.","support":"Adminga xabaringizni yozing. Xabar adminga yuboriladi.","sent":"Xabar adminga yuborildi.","support_unavailable":"Admin bilan bog‘lanish hozir mavjud emas.","need_sub":"Bot xizmatlaridan foydalanish uchun kanalga obuna bo‘ling, keyin tekshiring.","sub_bad":"Siz va bot kanal administratori bo‘lishingiz kerak. Arxiv kanalini tanlamang. Yopiq kanal uchun botga taklif qilish huquqi kerak.","sub_ready":"Obuna sozlandi.","sub_missing":"Avval kanalni tanlang.","sub_off":"O‘chirilgan","sub_on":"Yoqilgan","add_prompt":"Xizmat nomi | turi\nTurlari: save, audio, note, recognize yoki https://...\nMasalan: MP3 | audio","add_bad":"Format noto‘g‘ri yoki nom band. Qayta yozing.","added":"Xizmat qo‘shildi.","remove_prompt":"Olib tashlash uchun xizmat nomini tanlang.","removed":"Xizmat olib tashlandi.","empty":"Xizmatlar yo‘q.","apology":"Kechirim so‘raymiz. Muammoni tekshirib, bartaraf etishga harakat qilamiz.","users":"Foydalanuvchilar","jobs":"Muvaffaqiyatli xizmatlar","downloads":"Yuklashlar","top":"Eng faol foydalanuvchi","ram":"RAM","disk":"Disk","since":"Hisob boshlangan","super":"Super Download","no_source":"Avval video yoki audio yuboring.","archive_state":"Arxiv","selected":"Tanlangan","not_selected":"Tanlanmagan"},
 "ru": {
  "save":"📥 Save","extra":"🧩 Доп. услуги","help":"✉️ Помощь","admin":"⚙️ Админ-офис","archive":"📦 Архивный канал","sub":"🔔 Обязательная подписка","stats":"📊 Статистика","services":"➕ Добавить услугу","choose_sub":"Выбрать канал","toggle":"Вкл. / выкл.","check_sub":"✅ Проверить","new":"➕ Новая услуга","remove":"➖ Удалить услугу","status":"Статус бота","errors":"Ошибки","link":"Отправьте ссылку.","intro":"Загрузка медиа из Instagram, TikTok, YouTube, Telegram и других сайтов. Извлечение аудио, видеосообщения и распознавание музыки.","pick":"Выберите услугу.","support":"Напишите сообщение администратору. Оно будет отправлено администратору.","sent":"Сообщение отправлено администратору.","support_unavailable":"Связь с администратором сейчас недоступна.","need_sub":"Для использования бота подпишитесь на канал, затем проверьте подписку.","sub_bad":"Вы и бот должны быть администраторами канала. Не выбирайте архив. Для закрытого канала боту нужно право приглашать.","sub_ready":"Подписка настроена.","sub_missing":"Сначала выберите канал.","sub_off":"Выключена","sub_on":"Включена","add_prompt":"Название | тип\nТипы: save, audio, note, recognize или https://...\nПример: MP3 | audio","add_bad":"Неверный формат или название занято. Повторите.","added":"Услуга добавлена.","remove_prompt":"Выберите услугу для удаления.","removed":"Услуга удалена.","empty":"Нет услуг.","apology":"Приносим извинения. Проверим проблему и постараемся её устранить.","users":"Пользователи","jobs":"Успешные услуги","downloads":"Загрузки","top":"Самый активный пользователь","ram":"RAM","disk":"Диск","since":"Начало учёта","super":"Super Download","no_source":"Сначала отправьте видео или аудио.","archive_state":"Архив","selected":"Выбран","not_selected":"Не выбран"}
}
# Administrator-only setup diagnostics.
ARCHIVE_HINTS = {
 "kaa": {"ARCHIVE_NOT_SELECTED":"Arxiv kanalı tańlanbaǵan.","ARCHIVE_PUBLIC":"Arxiv ushın jeke (username joq) kanal kerek.","ARCHIVE_PROTECTED":"Ózińizdiń arxiv kanalıńızda saqlawdı sheklew óshirilgen bolıwı kerek.","ARCHIVE_TYPE":"Tek Telegram kanalın tańlań.","ARCHIVE_ACCESS":"Bot kanalǵa kire almadı. Bottı admin etip qosıń.","ARCHIVE_BOT_POST":"Botqa post jiberiw ruqsatın beriń.","ARCHIVE_ADMIN":"Siz bul kanal admini bolıwıńız kerek.","ARCHIVE_SUBSCRIPTION":"Arxiv hám májbúriy aǵzalıq kanalları bólek bolıwı kerek.","ARCHIVE_NETWORK":"Telegram menen baylanıs waqtınsha úzildi.","ARCHIVE_ID":"Kanal ID nadurıs."},
 "uz": {"ARCHIVE_NOT_SELECTED":"Arxiv kanali tanlanmagan.","ARCHIVE_PUBLIC":"Arxiv uchun yopiq, ochiq username bo‘lmagan kanal kerak.","ARCHIVE_PROTECTED":"O‘zingizning arxiv kanalingizda saqlashni cheklash sozlamasi o‘chirilgan bo‘lishi kerak.","ARCHIVE_TYPE":"Telegram kanalini tanlang.","ARCHIVE_ACCESS":"Bot kanalga kira olmadi. Botni kanalga admin qilib qo‘shing.","ARCHIVE_BOT_POST":"Botga post yuborish huquqini bering.","ARCHIVE_ADMIN":"Siz ushbu kanal administratori bo‘lishingiz kerak.","ARCHIVE_SUBSCRIPTION":"Arxiv va majburiy obuna kanallari alohida bo‘lishi kerak.","ARCHIVE_NETWORK":"Telegram bilan aloqa vaqtincha uzildi.","ARCHIVE_ID":"Kanal ID noto‘g‘ri."},
 "ru": {"ARCHIVE_NOT_SELECTED":"Архивный канал не выбран.","ARCHIVE_PUBLIC":"Нужен закрытый канал без публичного имени.","ARCHIVE_PROTECTED":"В собственном архивном канале отключите ограничение сохранения контента.","ARCHIVE_TYPE":"Выберите канал Telegram.","ARCHIVE_ACCESS":"У бота нет доступа к каналу. Добавьте бота администратором.","ARCHIVE_BOT_POST":"Дайте боту право публикации.","ARCHIVE_ADMIN":"Вы должны быть администратором этого канала.","ARCHIVE_SUBSCRIPTION":"Архив и обязательная подписка должны быть разными каналами.","ARCHIVE_NETWORK":"Временная ошибка связи с Telegram.","ARCHIVE_ID":"Неверный ID канала."}
}
for lang,extra in {
 "kaa":{"manual":"Kanal ID / post arqalı","manual_prompt":"Kanalıńızdan posttı forward etiń yamasa -100... ID jiberiń.","sub_check_error":"Aǵzalıqtı tekseriw waqtınsha múmkin emes. Keyinirek urınıń."},
 "uz":{"manual":"Kanal ID / post orqali","manual_prompt":"Kanalingizdan postni forward qiling yoki -100... ID yuboring.","sub_check_error":"Obunani hozir tekshirib bo‘lmadi. Birozdan keyin qayta urining."},
 "ru":{"manual":"Через ID / пост","manual_prompt":"Перешлите пост из своего канала или отправьте ID -100...","sub_check_error":"Не удалось проверить подписку. Повторите немного позже."}
}.items(): LABELS[lang].update(extra)

def channel_request(request_id,*,archive):
    rights={name:False for name in ("is_anonymous","can_delete_messages","can_manage_video_chats","can_restrict_members","can_promote_members","can_change_info","can_invite_users","can_post_stories","can_edit_stories","can_delete_stories","can_edit_messages","can_send_welcome_messages")}
    rights.update(can_manage_chat=True,can_post_messages=archive,can_invite_users=not archive)
    request={"request_id":request_id,"chat_is_channel":True,"user_administrator_rights":{**rights,"can_promote_members":True},"bot_administrator_rights":rights,"request_title":True}
    if archive:request["chat_has_username"]=False
    return request

def channel_from_message(message):
    origin=message.get("forward_origin") or {}
    if origin.get("type")=="channel":
        candidate=str((origin.get("chat") or {}).get("id",""))
    else:
        old=message.get("forward_from_chat") or {}
        candidate=str(old.get("id","")) if old.get("type")=="channel" else str(message.get("text","")).strip()
    return candidate if re.fullmatch(r"-100[0-9]{1,13}",candidate) else ""

LEGACY_MAIN = {v[k]: k for v in LABELS.values() for k in ("save","extra","help","admin")}
for lang, labels in {
 "kaa": {"save":"Save","extra":"Qosımsha xızmetler","help":"Járdem","admin":"Admin panel",
         "save_intro":"Save — media xızmetleri\n\nInstagram — Reels hám videolardı júklew.\nTikTok — videolardı júklew.\nYouTube — videolardı júklew.\nTelegram — ruqsatlı post hám fayllardı júklew.\nSuper Download — basqa saytlardan media júklew.\nAudio — videodan dawıstı ajıratıw.\nDomalaq video — Telegram video xabarı.\nShazam — videodaǵı qosıqtı tanıw.\n\nSilteme yamasa media jiberiń.",
         "song_title":"🎵 Tabılǵan qosıqlar","song_related":"Basqa variant","song_select":"Qosıqtı tańlań.","song_listen":"Rásmiy muzikada ashıw","song_no_link":"Rásmiy silteme tabılmadı.","song_expired":"Bul tańlaw eskirgen. Qosıqtı qayta tanıń."},
 "uz": {"save":"Save","extra":"Qo‘shimcha xizmatlar","help":"Yordam","admin":"Admin panel",
        "save_intro":"Save — media xizmatlari\n\nInstagram — Reels va videolarni yuklash.\nTikTok — videolarni yuklash.\nYouTube — videolarni yuklash.\nTelegram — ruxsatli post va fayllarni yuklash.\nSuper Download — boshqa saytlardan media yuklash.\nAudio — videodan audioni ajratish.\nDumaloq video — Telegram video xabari.\nShazam — videodagi qo‘shiqni aniqlash.\n\nHavola yoki media yuboring.",
        "song_title":"🎵 Topilgan qo‘shiqlar","song_related":"Boshqa variant","song_select":"Qo‘shiqni tanlang.","song_listen":"Rasmiy musiqa sahifasi","song_no_link":"Rasmiy havola topilmadi.","song_expired":"Bu tanlov eskirgan. Qo‘shiqni qayta aniqlang."},
 "ru": {"save":"Save","extra":"Доп. услуги","help":"Помощь","admin":"Админ-панель",
        "save_intro":"Save — медиауслуги\n\nInstagram — загрузка Reels и видео.\nTikTok — загрузка видео.\nYouTube — загрузка видео.\nTelegram — загрузка доступных постов и файлов.\nSuper Download — медиа с других сайтов.\nАудио — извлечение звука из видео.\nКруглое видео — видеосообщение Telegram.\nShazam — распознавание песни из видео.\n\nОтправьте ссылку или медиа.",
        "song_title":"🎵 Найденные песни","song_related":"Другой вариант","song_select":"Выберите песню.","song_listen":"Официальная страница музыки","song_no_link":"Официальная ссылка не найдена.","song_expired":"Этот выбор устарел. Распознайте песню снова."}
}.items(): LABELS[lang].update(labels)

for lang, labels in {
 "kaa": {"archive_command":"Arxiv kanalında /kanal dep jazıń. Bot sizge jeke chatta tastıyıqlaw túymesin jiberedi.",
         "archive_confirm":"Usı kanaldı arxiv etip tastıyıqlaysız ba?","archive_approve":"Tastıyıqlaw","archive_test":"Arxiv kanalı menen baylanıs tekserildi.","archive_connected":"✅ Arxiv kanalı botqa ulandı.","archive_confirm_sent":"Botqa jeke chattaǵı tastıyıqlaw xabarın tekseriń.","archive_confirm_expired":"Tańlaw eskirgen. Kanalda /kanal dep qayta jazıń.","archive_busy":"Júklew tamamlanǵannan keyin qayta tastıyıqlań."},
 "uz": {"archive_command":"Arxiv kanaliga /kanal deb yozing. Bot shaxsiy chatda tasdiqlash tugmasini yuboradi.",
        "archive_confirm":"Ushbu kanalni arxiv sifatida tasdiqlaysizmi?","archive_approve":"Tasdiqlash","archive_test":"Arxiv kanali bilan aloqa tekshirildi.","archive_connected":"✅ Arxiv kanali botga ulandi.","archive_confirm_sent":"Botning shaxsiy chatidagi tasdiqlash xabarini tekshiring.","archive_confirm_expired":"Tanlov eskirgan. Kanalda /kanal deb qayta yozing.","archive_busy":"Yuklash tugagach, qayta tasdiqlang."},
 "ru": {"archive_command":"Напишите /kanal в архивном канале. Бот пришлёт кнопку подтверждения в личный чат.",
        "archive_confirm":"Подтвердить этот канал как архив?","archive_approve":"Подтвердить","archive_test":"Связь с архивным каналом проверена.","archive_connected":"✅ Архивный канал подключён.","archive_confirm_sent":"Проверьте сообщение с подтверждением в личном чате бота.","archive_confirm_expired":"Запрос устарел. Напишите /kanal в канале снова.","archive_busy":"Дождитесь завершения загрузки и подтвердите снова."}
}.items(): LABELS[lang].update(labels)

# Keep all previously displayed labels working during migration.
MENU_KEYS=("save","extra","help","admin","archive","sub","stats","services","toggle","check_sub","new","remove","status","errors","manual")
LEGACY_MAIN.update({v[k]:k for v in LABELS.values() for k in MENU_KEYS})
for labels in LABELS.values():
    for key,icon in {"save":"📥","extra":"🧩","help":"💬","admin":"⚙️","choose_sub":"📢","toggle":"🔄","status":"📡","errors":"📋","manual":"🔗","archive_approve":"✅","song_listen":"🎵"}.items():
        labels[key]=icon+" "+labels[key]
    for word,icon in (("Instagram","📸"),("TikTok","🎬"),("YouTube","▶️"),("Telegram","✈️"),("Super Download","🌐"),
                      ("Audio","🎧"),("Аудио","🎧"),("Domalaq video","🎥"),("Dumaloq video","🎥"),("Круглое видео","🎥"),("Shazam","🎵")):
        labels["save_intro"]=labels["save_intro"].replace("\n"+word+" —","\n"+icon+" "+word+" —")
    labels["save_intro"]="📥 "+labels["save_intro"]
for lang, labels in {
 "kaa":{"song_audio":"🎧 Jiberilgen fayldıń audiosı","song_audio_help":"Bul siz jibergen medianıń audiosı, qosıqtıń tolıq studiya nusqası emes.","song_audio_stale":"Aldınǵı media joq. Fayldı qayta jiberiń.","song_link_help":"Qosıqtı rásmiy betinde ashıń."},
 "uz":{"song_audio":"🎧 Yuborgan faylingiz audiosi","song_audio_help":"Bu siz yuborgan medianing audiosi; qo‘shiqning to‘liq studiya nusxasi emas.","song_audio_stale":"Oldingi media mavjud emas. Faylni qayta yuboring.","song_link_help":"Qo‘shiqni rasmiy musiqa sahifasida oching."},
 "ru":{"song_audio":"🎧 Аудио из вашего файла","song_audio_help":"Это аудио из отправленного вами файла, а не полная студийная запись песни.","song_audio_stale":"Предыдущий файл недоступен. Отправьте его снова.","song_link_help":"Откройте песню на официальной музыкальной странице."}
}.items(): LABELS[lang].update(labels)

LANG_CHOICES = {"🇺🇿 O‘zbekcha":"uz", "🌐 Qaraqalpaqsha":"kaa", "🇷🇺 Русский":"ru"}
LANG_INPUT = {**LANG_CHOICES, "O‘zbekcha":"uz","Qaraqalpaqsha":"kaa","Русский":"ru"}
RETIRED_COMMANDS = {"/lang","/language","/kaa","/uz","/ru","/goal","/signalstats","/debug","/admin"}
PLATFORMS = ("Instagram","TikTok","YouTube","Telegram","Super Download")
ADMIN_SCREENS = {"admin","archive","subscription","stats","services","add_service","remove_service","admin_errors","archive_manual","subscription_manual"}

def platform_name(request, service):
    host = (request or "").lower().rstrip(".")
    if service == "telegram_file" or host in {"t.me","telegram.me","www.t.me","resolve","privatepost"}:
        return "Telegram"
    for platform, domains in (("Instagram",("instagram.com",)),("TikTok",("tiktok.com",)),("YouTube",("youtube.com","youtu.be"))):
        if any(host == d or host.endswith("."+d) for d in domains):
            return platform
    return "Super Download"

def membership_ok(member):
    return member.get("status") in {"member","administrator","creator"} or member.get("status") == "restricted" and member.get("is_member",False)

def resources(data):
    memory = None
    cap = None
    for current, limit in (("/sys/fs/cgroup/memory.current","/sys/fs/cgroup/memory.max"),("/sys/fs/cgroup/memory/memory.usage_in_bytes","/sys/fs/cgroup/memory/memory.limit_in_bytes")):
        try:
            memory=int(Path(current).read_text().strip())//1048576
            value=Path(limit).read_text().strip()
            cap=int(value)//1048576 if value.isdigit() and int(value)<2**50 else None
            break
        except (OSError,ValueError):
            continue
    if memory is None:
        try:
            import resource
            memory=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss//1024
        except Exception:
            pass
    disk=shutil.disk_usage(data)
    return (f"{memory} MB" + (f" / {cap} MB" if cap else "") if memory is not None else "—",
            f"{disk.used/1073741824:.2f} / {disk.total/1073741824:.2f} GB")

class OfficeMixin:
    def init_office(self, read_json, atomic_json, buttons, old_ui, archive_request):
        self._office_save = atomic_json
        self._office_buttons = buttons
        self._office_old_ui = old_ui
        self._archive_request = archive_request
        self.office_path = self.data/"office_settings.json"
        self.office_settings = read_json(self.office_path)
        sub=self.office_settings.get("subscription")
        if not isinstance(sub,dict):sub={}
        if not re.fullmatch(r"-100[0-9]{1,13}",str(sub.get("channel_id",""))) or not str(sub.get("join_url","")).startswith("https://t.me/"):
            sub={}
        self.office_settings["subscription"]=sub
        services=self.office_settings.get("services")
        self.office_settings["services"]={k:v for k,v in services.items() if isinstance(k,str) and isinstance(v,str)} if isinstance(services,dict) else {}
        self.stats_path = self.data/"office_stats.json"
        self.stats = read_json(self.stats_path)
        for key in ("users","platforms"):
            raw_stats=self.stats.get(key)
            self.stats[key]={str(k):v for k,v in raw_stats.items() if isinstance(v,int) and not isinstance(v,bool) and v>=0} if isinstance(raw_stats,dict) else {}
        for key,default in (("since",int(time.time())),("jobs",0)):
            if not isinstance(self.stats.get(key),int) or self.stats[key]<0:self.stats[key]=default
        for uid in list(self.languages)+list(self.last)+[e.get("user") for e in self.errors.values() if isinstance(e,dict)]:
            if str(uid).isdigit():
                self.stats["users"].setdefault(str(uid),0)
        self.office_screens = {}
        self.office_message_path=self.data/"office_ui.json"
        raw=read_json(self.office_message_path)
        self.office_messages={int(k):v for k,v in raw.items() if str(k).isdigit() and isinstance(v,int) and v>0}
        self.office_locks={}
        self.support_last = {}
        self.pending_tool = {}

    def archive_hint(self,user,reason=None):
        code=reason or getattr(self,"archive_issue","ARCHIVE_NOT_SELECTED")
        return ARCHIVE_HINTS[self.language(user)].get(code,ARCHIVE_HINTS[self.language(user)]["ARCHIVE_NETWORK"])

    def save_ui_messages(self):
        try:self._office_save(self.office_message_path,{str(k):v for k,v in self.office_messages.items()})
        except OSError:LOG.warning("Could not save menu message references")

    def office_label(self,user,key):
        return LABELS[self.language(user)].get(key,key)

    def is_admin(self,user):
        return bool(self.admin and user == self.admin)

    def save_office(self):
        self._office_save(self.office_path,self.office_settings)

    def track_user(self,user):
        if str(user) not in self.stats["users"]:
            self.stats["users"][str(user)]=0
            try:self._office_save(self.stats_path,self.stats)
            except OSError:LOG.warning("Could not save user counters")

    def track_success(self,user,service,request):
        self.track_user(user)
        self.stats["users"][str(user)]+=1
        self.stats["jobs"]+=1
        if service in {"download","telegram_file"} or service=="audio" and request:
            platform=platform_name(request,service)
            self.stats["platforms"][platform]=self.stats["platforms"].get(platform,0)+1
        try:self._office_save(self.stats_path,self.stats)
        except OSError:LOG.warning("Could not save usage counters")

    def stats_text(self,user):
        l=lambda k:self.office_label(user,k)
        users=self.stats["users"]
        top=max(users.items(),key=lambda item:item[1],default=("",0))
        ram,disk=resources(self.data)
        lines=[l("stats"),f'{l("users")}: {len(users)}',f'{l("jobs")}: {self.stats["jobs"]}',f'{l("downloads")}: {sum(self.stats["platforms"].values())}',
               f'{l("top")}: {top[0]} · {top[1]}' if top[1] else f'{l("top")}: —',f'{l("ram")}: {ram}',f'{l("disk")}: {disk}',"",
               *[f'{p}: {self.stats["platforms"].get(p,0)}' for p in PLATFORMS],
               "",f'{l("since")}: {time.strftime("%Y-%m-%d",time.gmtime(self.stats["since"]))}']
        return "\n".join(lines)

    @staticmethod
    def custom_label(name,kind):
        icon={"save":"📥","audio":"🎧","note":"🎥","recognize":"🎵"}.get(kind,"🔗")
        return icon+" "+name if not name.startswith(icon+" ") else name

    @staticmethod
    def rows_of_three(items):
        return [items[i:i+3] for i in range(0,len(items),3)]

    def office_keyboard(self,user,screen="main"):
        l=lambda k:self.office_label(user,k)
        a,b,c,d,_=self._office_buttons[self.language(user)]
        back=self.t(user,"menu")
        source=self.last.get(user)
        if screen in ADMIN_SCREENS and not self.is_admin(user):
            screen="main"
        if screen=="main":
            rows=[[l("save"),l("extra"),l("help")]]
            if self.is_admin(user):rows.append([l("admin")])
        elif screen=="save":
            rows=[]  # Save is a service overview; media actions appear after delivery.
        elif screen=="extra":
            rows=self.rows_of_three([self.custom_label(name,kind) for name,kind in self.office_settings["services"].items()])
        elif screen=="result":
            rows=[[c,b,a]] if source and source.kind=="video" else [[c,a]] if source and source.kind=="audio" else []
        elif screen=="language":
            rows=self.rows_of_three(list(LANG_CHOICES))
        elif screen=="admin":
            rows=[[l("archive"),l("sub"),l("stats")],[l("services")]]
        elif screen=="archive":
            rows=[[{"text":self._office_old_ui[self.language(user)]["archive"],"request_chat":channel_request(self._archive_request,archive=True)}],[l("manual"),l("status"),l("errors")]]
        elif screen=="subscription":
            rows=[[{"text":l("choose_sub"),"request_chat":channel_request(SUB_REQUEST_ID,archive=False)}],[l("manual"),l("toggle")]]
        elif screen=="services":
            rows=[[l("new"),l("remove")]]
        elif screen=="remove_service":
            rows=self.rows_of_three([self.custom_label(name,kind) for name,kind in self.office_settings["services"].items()])
        elif screen=="subscribe":
            rows=[[l("check_sub")]]
        else:
            rows=[]
        if screen not in {"main","language"}:rows.append([back])
        return {"keyboard":[[{"text":x} if isinstance(x,str) else x for x in row] for row in rows],"resize_keyboard":True,"is_persistent":True}

    async def delete_ui_message(self,user,mid):
        if isinstance(mid,int) and mid>0:
            try:await self.api("deleteMessage",{"chat_id":user,"message_id":mid},timeout=8)
            except Exception:pass

    async def clear_screen(self,user):
        async with self.office_locks.setdefault(user,asyncio.Lock()):
            mid=self.office_messages.pop(user,None)
            if mid:self.save_ui_messages()
            await self.delete_ui_message(user,mid)

    async def show_screen(self,user,screen,text=None,*,greet=False):
        if screen in ADMIN_SCREENS and not self.is_admin(user):screen="main"
        l=lambda k:self.office_label(user,k)
        if text is None:
            text={"main":l("intro"),"save":l("save_intro"),"extra":l("extra"),"result":self.t(user,"done"),
                  "language":"Tilni tanlang / Til tańlań / Выберите язык","admin":l("admin"),"support":l("support"),"waiting":l("link"),
                  "services":l("services"),"add_service":l("add_prompt"),"remove_service":l("remove_prompt"),
                  "stats":self.stats_text(user) if screen=="stats" and self.is_admin(user) else "",
                  "archive":f'{l("archive_state")}: '+(l("selected") if self.archive_ready else self.archive_hint(user))+"\n\n"+l("archive_command"),
                  "archive_manual":l("manual_prompt"),"subscription_manual":l("manual_prompt"),
                  "subscription":f'{l("sub")}: '+(l("sub_on") if self.office_settings["subscription"].get("enabled") else l("sub_off"))
                  }.get(screen,l("pick"))
        if greet:
            text="🤝 <b>"+GREETING+"</b>\n\n"+html.escape(text)
        async with self.office_locks.setdefault(user,asyncio.Lock()):
            previous=self.office_messages.get(user)
            msg=await self.tell(user,text,markup=self.office_keyboard(user,screen),parse_mode="HTML" if greet else None)
            if msg is None:return
            self.office_screens[user]=screen
            if screen!="waiting":self.pending_tool.pop(user,None)
            if isinstance(msg,dict) and isinstance(msg.get("message_id"),int):
                self.office_messages[user]=msg["message_id"]
                self.save_ui_messages()
                if previous!=msg["message_id"]:await self.delete_ui_message(user,previous)

    async def subscription_allowed(self,user,*,show=True):
        sub=self.office_settings["subscription"]
        if self.is_admin(user) or not sub.get("enabled"):return True
        try:
            member=await self.api("getChatMember",{"chat_id":sub["channel_id"],"user_id":user},timeout=12)
            if membership_ok(member):return True
        except Exception:
            LOG.warning("Mandatory subscription membership check failed")
            if show:await self.show_screen(user,"subscribe",self.office_label(user,"sub_check_error")+"\n\n"+str(sub.get("join_url","")))
            return False
        if show:
            await self.show_screen(user,"subscribe",self.office_label(user,"need_sub")+"\n\n"+str(sub.get("join_url","")))
        return False

    async def select_subscription(self,user,shared):
        if not self.is_admin(user) or shared.get("request_id")!=SUB_REQUEST_ID:return
        candidate=str(shared.get("chat_id",""))
        if not candidate.startswith("-100") or not candidate[1:].isdigit() or candidate==str(self.archive):
            await self.show_screen(user,"subscription",self.office_label(user,"sub_bad"));return
        try:
            identity=await self.api("getMe")
            chat=await self.api("getChat",{"chat_id":candidate})
            bot=await self.api("getChatMember",{"chat_id":candidate,"user_id":identity["id"]})
            owner=await self.api("getChatMember",{"chat_id":candidate,"user_id":user})
            if chat.get("type")!="channel" or bot.get("status") not in {"administrator","creator"} or owner.get("status") not in {"administrator","creator"}:
                raise ValueError("Channel admin rights required")
            username=chat.get("username")
            if username:
                join="https://t.me/"+username
            else:
                if not bot.get("can_invite_users") and bot.get("status")!="creator":raise ValueError("Invite rights required")
                invite=await self.api("createChatInviteLink",{"chat_id":candidate,"name":"SkachatQr subscription"})
                join=invite["invite_link"]
            self.office_settings["subscription"]={"channel_id":candidate,"join_url":join,"enabled":True}
            self.save_office()
            await self.show_screen(user,"subscription",self.office_label(user,"sub_ready"))
        except Exception:
            await self.show_screen(user,"subscription",self.office_label(user,"sub_bad"))

    async def office_handle(self,user,message,text,command):
        """Only handles menu presses or a screen-specific text input."""
        screen=self.office_screens.get(user,"main")
        l=lambda k:self.office_label(user,k)
        shared=message.get("chat_shared")
        if shared and shared.get("request_id")==SUB_REQUEST_ID:
            await self.delete_ui_message(user,message.get("message_id"))
            await self.select_subscription(user,shared)
            return True
        if message.get("chat_shared"):return False
        selected=LANG_INPUT.get(text)
        if str(user) not in self.languages:
            if selected:
                self.languages[str(user)]=selected
                self._office_save(self.languages_path,self.languages)
                await self.delete_ui_message(user,message.get("message_id"))
                await self.show_screen(user,"main",greet=True)
            else:
                await self.show_screen(user,"language",greet=True)
            return True
        if message.get("text") and (command in RETIRED_COMMANDS or selected or text in {b[3] for b in self._office_buttons.values()}):
            await self.delete_ui_message(user,message.get("message_id"))
            await self.show_screen(user,"main")
            return True
        if screen in {"archive_manual","subscription_manual"} and self.is_admin(user) and text!=self.t(user,"menu") and command not in {"/start","/menu"}:
            candidate=channel_from_message(message)
            if not candidate:
                await self.show_screen(user,screen,self.office_label(user,"manual_prompt"));return True
            if message.get("text"):await self.delete_ui_message(user,message.get("message_id"))
            if screen=="archive_manual":await self.select_archive(user,{"request_id":self._archive_request,"chat_id":candidate})
            else:await self.select_subscription(user,{"request_id":SUB_REQUEST_ID,"chat_id":candidate})
            return True
        if not message.get("text"):return False
        if command=="/start" or command=="/menu" or text==self.t(user,"menu"):
            if text and message.get("text"):await self.delete_ui_message(user,message.get("message_id"))
            if str(user) not in self.languages:await self.show_screen(user,"language",greet=True)
            else:await self.show_screen(user,"main",greet=command=="/start")
            return True
        # Only textual messages may be menu presses; never delete user media.
        if not message.get("text"):
            return False
        keys={v[k]:k for v in LABELS.values() for k in MENU_KEYS}
        keys={**LEGACY_MAIN,**keys}
        action=keys.get(text)
        if command in {"/status","/errors","/help"}:
            action={"/status":"status","/errors":"errors","/help":"help"}[command]
        if action or text in PLATFORMS:
            await self.delete_ui_message(user,message.get("message_id"))
            if action in {"admin","archive","sub","stats","services","toggle","new","remove","status","errors","manual"} and not self.is_admin(user):
                await self.show_screen(user,"main")
                return True
            if action in {"save","extra"} or text in PLATFORMS:
                if not await self.subscription_allowed(user):return True
            if action=="save":await self.show_screen(user,"save")
            elif action=="extra":await self.show_screen(user,"extra")
            elif action=="help":await self.show_screen(user,"support")
            elif action=="admin":await self.show_screen(user,"admin")
            elif action=="archive":
                if self.bot_id:self.archive_ready=await self.check_archive(self.bot_id)
                await self.show_screen(user,"archive")
            elif action=="sub":await self.show_screen(user,"subscription")
            elif action=="manual":await self.show_screen(user,"subscription_manual" if screen=="subscription" else "archive_manual")
            elif action=="stats":await self.show_screen(user,"stats")
            elif action=="services":await self.show_screen(user,"services")
            elif action=="new":await self.show_screen(user,"add_service")
            elif action=="remove":await self.show_screen(user,"remove_service")
            elif action=="toggle":
                sub=self.office_settings["subscription"]
                if not sub.get("channel_id"):await self.show_screen(user,"subscription",l("sub_missing"))
                else:
                    sub["enabled"]=not sub.get("enabled",False);self.save_office()
                    await self.show_screen(user,"subscription")
            elif action=="check_sub":
                if await self.subscription_allowed(user):await self.show_screen(user,"main")
            elif action=="status":
                identity=await self.api("getMe");self.archive_ready=await self.check_archive(int(identity["id"]))
                ram,disk=resources(self.data)
                await self.show_screen(user,"archive",f'Telegram API: OK\n{l("archive_state")}: {l("selected") if self.archive_ready else self.archive_hint(user)}\nRAM: {ram}\nDisk: {disk}')
            elif action=="errors":
                items=sorted(self.errors.values(),key=lambda e:e.get("time",0),reverse=True)[:3]
                await self.show_screen(user,"admin_errors","\n\n".join(self.error_summary(x) for x in items)[:3600] or l("empty"))
            else:await self.show_screen(user,"waiting",text+"\n\n"+l("link"))
            return True
        if screen=="support":
            if not self.admin:
                await self.show_screen(user,"support",l("support_unavailable"));return True
            if time.monotonic()-self.support_last.get(user,-1000)<30:
                await self.show_screen(user,"support",self.t(user,"busy"));return True
            try:
                await self.api("sendMessage",{"chat_id":self.admin,"text":f'✉️ Support\nUser: {user}\n\n{text[:3000]}'})
                self.support_last[user]=time.monotonic()
                await self.delete_ui_message(user,message.get("message_id"))
                await self.show_screen(user,"main",l("sent"))
            except Exception:
                await self.show_screen(user,"support",l("support_unavailable"))
            return True
        if screen=="add_service" and self.is_admin(user):
            name,sep,kind=text.partition("|");name=name.strip();kind=kind.strip()
            reserved=set(keys)|set(PLATFORMS)|set(LANG_INPUT)|{s for b in self._office_buttons.values() for s in b}|{self.t(user,"menu")}
            valid=kind in {"save","audio","note","recognize"}
            if kind.startswith("https://"):
                try:
                    u=urlsplit(kind);valid=bool(u.hostname and not u.username and not u.password and len(kind)<=350 and u.port in (None,443))
                except ValueError:valid=False
            services=self.office_settings["services"]
            if not sep or not valid or not 1<=len(name)<=45 or name in reserved or name.startswith("/") or "\n" in name or name in services or len(services)>=20:
                await self.show_screen(user,"add_service",l("add_bad")+"\n\n"+l("add_prompt"));return True
            services[name]=kind;self.save_office()
            await self.delete_ui_message(user,message.get("message_id"))
            await self.show_screen(user,"services",l("added"))
            return True
        service_name=next((name for name,kind in self.office_settings["services"].items()
                           if text in {name,self.custom_label(name,kind)}),None)
        if screen=="remove_service" and self.is_admin(user) and service_name:
            self.office_settings["services"].pop(service_name);self.save_office()
            await self.delete_ui_message(user,message.get("message_id"))
            await self.show_screen(user,"services",l("removed"));return True
        custom=self.office_settings["services"].get(service_name)
        if custom and screen=="extra":
            await self.delete_ui_message(user,message.get("message_id"))
            if not await self.subscription_allowed(user):return True
            if custom=="save":await self.show_screen(user,"save")
            elif custom in {"audio","note","recognize"}:
                if not self.last.get(user) or self.last[user].kind not in {"audio","video"}:
                    self.pending_tool[user]=custom
                    await self.show_screen(user,"waiting",l("no_source"))
                else:
                    await self.clear_screen(user)
                    await self.start_job(user,lambda work:self.transform(user,work,custom),custom)
            else:await self.show_screen(user,"waiting",text+"\n\n"+custom)
            return True
        return False
