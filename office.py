"""Telegram native menus, admin controls, subscription and local counters.
No media, credentials or user message contents are retained by this module.
"""
from __future__ import annotations
import html
import json
import asyncio
import logging
import shutil
import time
import re
import uuid
import os
from pathlib import Path


# Qaravul admin view: read-only, never treats historical errors as a completed repair.
_Q_MENU = "🛡 QARAVUL 24/7"
_Q_DETAIL = "🛠 Tuzatish holati"
_Q_BACK = "⬅️ Admin ofis"
_Q_BOTS = {"SkachatQr": "317c4d06-5202-4df6-ba54-0b8c6db35d2a",
           "KinoZoneQR": "52f652c9-0d81-40ba-889f-28ee0add3f0f"}

def _q_text(value):
    return re.sub(r"[^A-Za-z0-9 _./:\-ʻ‘’]", "?", str(value))[:100]

def _q_view(local, records, details=False, data_path="."):
    import shutil
    from urllib.request import Request, urlopen
    now = time.time()
    rows = []
    for record in records:
        try:
            record = dict(record)
            if 0 <= now-float(record.get("updated", record.get("time", 0))) <= 86400:
                rows.append(record)
        except (TypeError, ValueError):
            continue
    rows.sort(key=lambda r:float(r.get("updated",r.get("time",0))), reverse=True)
    lines = [_Q_MENU]
    state_path=Path(os.getenv("QARAVUL_STATUS_PATH","data/qaravul-status.json"))
    snapshot={}
    try:
        if state_path.stat().st_size <= 131072:
            parsed=json.loads(state_path.read_text())
            if isinstance(parsed,dict) and 0<=now-float(parsed.get("checked_at",0))<=(4500 if parsed.get("mode")=="scheduled_hourly" else 120):
                snapshot=parsed
    except (OSError,ValueError,TypeError):
        pass
    local_snapshot={}
    try:
        live_path=Path(os.getenv("QARAVUL_LIVE_PATH") or str(Path(data_path)/"qaravul-live.json"))
        if live_path.stat().st_size <= 524288:
            live=json.loads(live_path.read_text())
            if isinstance(live,dict) and live.get("bot")==local and 0<=now-float(live.get("checked_at",0))<=10:
                local_snapshot=live
    except (OSError,ValueError,TypeError):pass
    bots=snapshot.get("bots",{})
    if not isinstance(bots,dict):bots={}
    key = os.getenv("QARAVUL_READ_KEY", "").strip()
    for name, ident in _Q_BOTS.items():
        state = "Online (joriy bot)" if name == local else "Tekshirilmagan"
        entry=bots.get(name,{})
        if isinstance(entry,dict) and name!=local:
            state={"running":"Online (oxirgi tekshiruv)","offline":"Offline","starting":"Ishga tushmoqda","installing":"O‘rnatilmoqda","stopping":"To‘xtamoqda"}.get(entry.get("state"),state)
        if key:
            try:
                req = Request("https://bot-hosting.net/api/v1/deployments/"+ident,
                              headers={"Authorization":"Bearer "+key})
                with urlopen(req,timeout=3) as response:
                    obj=json.load(response)
                obj=obj.get("deployment",obj)
                raw=obj.get("state","unknown")
                state={"running":"Online","offline":"Offline","starting":"Ishga tushmoqda",
                       "installing":"O‘rnatilmoqda","stopping":"To‘xtamoqda"}.get(raw,"Tekshirilmagan")
            except Exception:
                state += " (hosting API javob bermadi)"
        if name==local and local_snapshot:
            state={"running":"Online · jonli nazorat","starting":"Ishga tushmoqda","restarting":"Qayta ishga tushmoqda","stopped":"To‘xtagan"}.get(local_snapshot.get("state"),state)
        lines.append(name+": "+state)
    try:
        usage=shutil.disk_usage(data_path)
        lines.append("Disk: %.0f%% band"%(100*usage.used/usage.total))
    except (OSError,ZeroDivisionError):
        lines.append("Disk: tekshirilmagan")
    try:
        cur=Path("/sys/fs/cgroup/memory.current").read_text().strip()
        cap=Path("/sys/fs/cgroup/memory.max").read_text().strip()
        lines.append("RAM: %d / %s MB"%(int(cur)//1048576,str(int(cap)//1048576) if cap.isdigit() else "?"))
    except (OSError,ValueError):
        lines.append("RAM: tekshirilmagan")
    incidents=snapshot.get("incidents",[])
    incidents=[x for x in incidents if isinstance(x,dict) and x.get("state") in
               {"detected","testing","repairing","deploying","blocked"}] if isinstance(incidents,list) else []
    hourly=snapshot.get("mode")=="scheduled_hourly"
    if local_snapshot:
        own=local_snapshot.get("incidents",[])
        own=[x for x in own if isinstance(x,dict) and x.get("state") in {"detected","repairing","blocked"}] if isinstance(own,list) else []
        incidents=[x for x in incidents if x.get("bot")!=local]+own
        lines.append("Qaravul agenti: 24/7 · har 1 soniya")
        lines.append("Oxirgi jonli tekshiruv: %d soniya oldin"%int(now-float(local_snapshot["checked_at"])))
        lines.append("Avtomatik restart: "+str(local_snapshot.get("restart_count",0)))
        lines.append("Arxivga yuborilishi kutilayotgan xabar: "+str(local_snapshot.get("pending_alerts",0)))
        try:
            repair_path=Path(os.getenv("QARAVUL_LIVE_PATH") or str(Path(data_path)/"qaravul-live.json")).parent/"qaravul-repair.json"
            if repair_path.stat().st_size<=262144:
                repair=json.loads(repair_path.read_text())
                waiting=sum(x.get("state") in ("queued","transient_review","testing","repairing") for x in repair.get("items",[]) if isinstance(x,dict))
                lines.append("AI Auto Repair navbati: "+str(waiting))
                provider=repair.get("provider_status","not_checked")
                if provider=="connected":lines.append("AI tahlil: ulangan")
                elif provider=="models_available":lines.append("AI modellari: mavjud · tahlil hali sinovdan o‘tmagan")
                elif provider=="not_checked":lines.append("AI: tekshiruv kutilmoqda")
                elif provider in ("HTTP_403","HTTP_401","no_local_ai_key","unavailable"):lines.append("Mahalliy AI: mavjud emas · ChatGPT tekshiruvi")
        except (OSError,ValueError,TypeError):pass
        try:
            health_path=live_path.parent/"qaravul-health.json"
            health=json.loads(health_path.read_text()) if health_path.stat().st_size<32768 else {}
            checks=health.get("checks",{})
            age=int(now-float(health.get("checked_at",0)))
            if 0<=age<=1100 and checks:
                passed=sum(v=="ok" for v in checks.values())
                failed=sum(v not in ("ok","deferred_busy") for v in checks.values())
                pending=sum(v=="deferred_busy" for v in checks.values())
                lines.append("Amaliy nazorat: %d/%d OK · %d xato · %d kutilmoqda"%(passed,len(checks),failed,pending))
                if details:
                    for k,v in checks.items():lines.append("  "+_q_text(k)+": "+_q_text(v))
            else:lines.append("Amaliy nazorat: navbatda yoki eskirgan")
        except (OSError,ValueError,TypeError):lines.append("Amaliy nazorat: navbatda")
        release=local_snapshot.get("release",{})
        lines.append("Versiya: "+({"healthy":"barqaror","waiting_for_poll":"sinovda","startup_check_failed":"tiklash tekshiruvi kerak"}.get(release.get("state"),"tekshirilmagan")))
        if details:
            for k,v in list(local_snapshot.get("service_results",{}).items())[-8:]:
                if isinstance(v,dict):lines.append("So‘rov: "+_q_text(k)+" · OK "+str(v.get("ok",0))+" · xato "+str(v.get("error",0)))
        if hourly:lines.append("Ikkinchi bot va AI kod tekshiruvi: soatlik.")
    else:
        lines.append("Qaravul agenti: "+("Soatlik AI nazorati" if hourly else "heartbeat faol" if snapshot else "jonli tekshiruv mavjud emas"))
        if snapshot:lines.append("Oxirgi tekshiruv: %d daqiqa oldin"%int((now-float(snapshot["checked_at"]))/60))
        if hourly:lines.append("Jonli nazorat tasdiqlanmagan; soatlik tekshiruv mavjud.")
    lines.append("Faol xatoliklar: "+(str(len(incidents)) if snapshot or local_snapshot else "tekshirilmagan"))
    lines.append("Oxirgi 24 soat ("+local+"): "+str(len(rows))+" xatolik guruhi")
    if details:
        for item in incidents[:5]:
            lines.append("\n"+_q_text(item.get("bot",""))+" · "+_q_text(item.get("service",""))+
                         "\nHolat: "+_q_text(item.get("state",""))+" · "+_q_text(item.get("code","")))
            loc=item.get("location",{})
            if loc:lines.append("Kod: "+_q_text(loc.get("file",""))+":"+_q_text(loc.get("line",""))+" "+_q_text(loc.get("function","")))
        for item in rows[:5]:
            lines.append("\nQayd etilgan: "+_q_text(item.get("service",""))+
                         " · "+_q_text(item.get("reason",item.get("kind",item.get("code",""))))+
                         "\nTakror: "+_q_text(item.get("count",1)))
        for item in (local_snapshot.get("recent",[]) or [])[-3:]:
            if isinstance(item,dict):
                lines.append("\n✅ Tiklanish: "+_q_text(item.get("service",""))+" · "+_q_text(item.get("code","")))
        if not incidents and not rows and not local_snapshot.get("recent"):
            lines.append("Yaqinda qayd etilgan xatolik yo‘q.")
    return "\n".join(lines), bool(incidents or rows)


LOG = logging.getLogger("skachatqr.office")
SUB_REQUEST_ID = 73422
GREETING = "Assalomu alaykum va rahmatullohi va barokatuh!"
# Keys stay stable across three languages.
LABELS = {
 "kaa": {
  "save":"📥 Save","extra":"🧩 Qosımsha xızmetler","help":"✉️ Járdem","admin":"⚙️ Admin ofis","archive":"📦 Arxiv kanalı","sub":"🔔 Májbúriy aǵzalıq","stats":"📊 Statistika","services":"➕ Xızmet qosıw","choose_sub":"Kanal tańlaw","toggle":"Qosıw / óshiriw","check_sub":"✅ Tekseriw","new":"➕ Jańa xızmet","remove":"➖ Xızmetti alıp taslaw","status":"Bot jaǵdayı","errors":"Qátelikler","link":"Silteme jiberiń.","intro":"Instagram, TikTok, YouTube, Telegram hám basqa saytlardan media júklew. Audio alıw, domalaq video hám qosıq tanıw.","pick":"Xızmetti tańlań.","support":"🤖 AI járdemshi\n\nSorawıńızdı jazıń. Járdemshi bot xızmetleri hám basqa sorawlar boyınsha juwap beredi. Sorawıńız AI xızmetinde qayta islenedi. Parol yamasa kod jibermeytuǵın bolıń.","sent":"Juwap tayar.","support_unavailable":"AI járdemshi házir juwap bere almaydı. Keyinirek urınıń.","need_sub":"Bot xızmetlerinen paydalanıw ushın kanalǵa aǵza bolıń, keyin tekseriń.","sub_bad":"Bot hám siz kanal admini bolıwıńız kerek. Arxiv kanalın tańlamań. Jeke kanal ushın botqa shaqırıw ruqsatı kerek.","sub_ready":"Kanal saqlandı. Májbúriy aǵzalıq óshirilgen.","sub_missing":"Aldın kanal tańlań.","sub_off":"Óshirilgen","sub_on":"Qosılǵan","add_prompt":"Xızmet atı | túri\nTúrleri: save, audio, note, recognize yamasa https://...\nMısal: MP3 | audio","add_bad":"Format nadurıs yamasa atı bánt. Qayta jazıń.","added":"Xızmet qosıldı.","remove_prompt":"Alıp taslaw ushın xızmet atın tańlań.","removed":"Xızmet alıp taslandı.","empty":"Xızmetler joq.","apology":"Keshirim soraymız. Mashqalanı tekserip, bartarap etiwge tırısamız.","users":"Paydalanıwshılar","jobs":"Tabıslı xızmetler","downloads":"Júklewler","top":"Eń aktiv paydalanıwshı","ram":"RAM","disk":"Disk","since":"Esap baslanǵan","super":"Super Download","no_source":"Aldın video yamasa audio jiberiń.","archive_state":"Arxiv","selected":"Tańlanǵan","not_selected":"Tańlanbaǵan"},
 "uz": {
  "save":"📥 Save","extra":"🧩 Qo‘shimcha xizmatlar","help":"✉️ Yordam","admin":"⚙️ Admin ofis","archive":"📦 Arxiv kanali","sub":"🔔 Majburiy obuna","stats":"📊 Statistika","services":"➕ Xizmat qo‘shish","choose_sub":"Kanal tanlash","toggle":"Yoqish / o‘chirish","check_sub":"✅ Tekshirish","new":"➕ Yangi xizmat","remove":"➖ Xizmatni olib tashlash","status":"Bot holati","errors":"Xatoliklar","link":"Havola yuboring.","intro":"Instagram, TikTok, YouTube, Telegram va boshqa saytlardan media yuklash. Audio ajratish, dumaloq video va qo‘shiqni tanish.","pick":"Xizmatni tanlang.","support":"🤖 AI yordamchi\n\nSavolingizni yozing. Bot xizmatlari va boshqa savollarga javob beraman. Savolingiz AI xizmatida qayta ishlanadi. Parol yoki tasdiqlash kodini yubormang.","sent":"Javob tayyor.","support_unavailable":"AI yordamchi hozir javob bera olmaydi. Birozdan keyin urinib ko‘ring.","need_sub":"Bot xizmatlaridan foydalanish uchun kanalga obuna bo‘ling, keyin tekshiring.","sub_bad":"Siz va bot kanal administratori bo‘lishingiz kerak. Arxiv kanalini tanlamang. Yopiq kanal uchun botga taklif qilish huquqi kerak.","sub_ready":"Kanal saqlandi. Majburiy obuna o‘chiq.","sub_missing":"Avval kanalni tanlang.","sub_off":"O‘chirilgan","sub_on":"Yoqilgan","add_prompt":"Xizmat nomi | turi\nTurlari: save, audio, note, recognize yoki https://...\nMasalan: MP3 | audio","add_bad":"Format noto‘g‘ri yoki nom band. Qayta yozing.","added":"Xizmat qo‘shildi.","remove_prompt":"Olib tashlash uchun xizmat nomini tanlang.","removed":"Xizmat olib tashlandi.","empty":"Xizmatlar yo‘q.","apology":"Kechirim so‘raymiz. Muammoni tekshirib, bartaraf etishga harakat qilamiz.","users":"Foydalanuvchilar","jobs":"Muvaffaqiyatli xizmatlar","downloads":"Yuklashlar","top":"Eng faol foydalanuvchi","ram":"RAM","disk":"Disk","since":"Hisob boshlangan","super":"Super Download","no_source":"Avval video yoki audio yuboring.","archive_state":"Arxiv","selected":"Tanlangan","not_selected":"Tanlanmagan"},
 "ru": {
  "save":"📥 Save","extra":"🧩 Доп. услуги","help":"✉️ Помощь","admin":"⚙️ Админ-офис","archive":"📦 Архивный канал","sub":"🔔 Обязательная подписка","stats":"📊 Статистика","services":"➕ Добавить услугу","choose_sub":"Выбрать канал","toggle":"Вкл. / выкл.","check_sub":"✅ Проверить","new":"➕ Новая услуга","remove":"➖ Удалить услугу","status":"Статус бота","errors":"Ошибки","link":"Отправьте ссылку.","intro":"Загрузка медиа из Instagram, TikTok, YouTube, Telegram и других сайтов. Извлечение аудио, видеосообщения и распознавание музыки.","pick":"Выберите услугу.","support":"🤖 AI-помощник\n\nНапишите вопрос. Я помогу с услугами бота и другими вопросами. Ваш вопрос обрабатывается сервисом AI. Не отправляйте пароли или коды подтверждения.","sent":"Ответ готов.","support_unavailable":"AI-помощник сейчас не может ответить. Попробуйте позднее.","need_sub":"Для использования бота подпишитесь на канал, затем проверьте подписку.","sub_bad":"Вы и бот должны быть администраторами канала. Не выбирайте архив. Для закрытого канала боту нужно право приглашать.","sub_ready":"Канал сохранён. Обязательная подписка выключена.","sub_missing":"Сначала выберите канал.","sub_off":"Выключена","sub_on":"Включена","add_prompt":"Название | тип\nТипы: save, audio, note, recognize или https://...\nПример: MP3 | audio","add_bad":"Неверный формат или название занято. Повторите.","added":"Услуга добавлена.","remove_prompt":"Выберите услугу для удаления.","removed":"Услуга удалена.","empty":"Нет услуг.","apology":"Приносим извинения. Проверим проблему и постараемся её устранить.","users":"Пользователи","jobs":"Успешные услуги","downloads":"Загрузки","top":"Самый активный пользователь","ram":"RAM","disk":"Диск","since":"Начало учёта","super":"Super Download","no_source":"Сначала отправьте видео или аудио.","archive_state":"Архив","selected":"Выбран","not_selected":"Не выбран"}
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
 "kaa":{"song_sample_caption":"Siz jibergen faylda anıqlanǵan 12 sekundlıq bólim.","song_source_caption":"Siz jibergen fayldıń audiosı.","song_audio":"🎧 Jiberilgen fayldıń audiosı","song_audio_help":"Bul siz jibergen medianıń audiosı, qosıqtıń tolıq studiya nusqası emes.","song_audio_stale":"Aldınǵı media joq. Fayldı qayta jiberiń.","song_link_help":"Qosıqtı rásmiy betinde ashıń."},
 "uz":{"song_sample_caption":"Yuborgan faylingizdan aniqlangan 12 soniyalik parcha.","song_source_caption":"Yuborgan faylingiz audiosi.","song_audio":"🎧 Yuborgan faylingiz audiosi","song_audio_help":"Bu siz yuborgan medianing audiosi; qo‘shiqning to‘liq studiya nusxasi emas.","song_audio_stale":"Oldingi media mavjud emas. Faylni qayta yuboring.","song_link_help":"Qo‘shiqni rasmiy musiqa sahifasida oching."},
 "ru":{"song_sample_caption":"Распознанный 12-секундный фрагмент из вашего файла.","song_source_caption":"Аудио из вашего файла.","song_audio":"🎧 Аудио из вашего файла","song_audio_help":"Это аудио из отправленного вами файла, а не полная студийная запись песни.","song_audio_stale":"Предыдущий файл недоступен. Отправьте его снова.","song_link_help":"Откройте песню на официальной музыкальной странице."}
}.items(): LABELS[lang].update(labels)

for lang,labels in {
 "kaa":{"top":"Eń belsendi 3 paydalanıwshı","profile_unknown":"Paydalanıwshı","broadcast":"📣 Xabar tarqatıw","broadcast_prompt":"Barlıq paydalanıwshılarǵa jiberiletuǵın xabardı jazıń.","broadcast_confirm":"Xabardı {count} paydalanıwshıǵa jiberiwdi tastıyıqlań.","broadcast_send":"✅ Jiberiw","broadcast_cancel":"❌ Biykar etiw","broadcast_started":"Xabar tarqatılıp atır.","broadcast_done":"Xabar tarqatıldı. Jetkerildi: {sent}. Jetkerilmedi: {failed}.","broadcast_busy":"Xabar tarqatıw házir dawam etip atır.","broadcast_expired":"Bul xabar eskirgen. Jańadan jazıń.","broadcast_limit":"Xabar 1–3900 belgiden turıwı kerek.","maintenance":"🛠 Texnikalıq jumıslar","maintenance_on":"🔴 Waqtınsha toqtatıw","maintenance_off":"🟢 Iske túsiriw","maintenance_running":"Bot islep tur.","maintenance_stopped":"Bot waqtınsha toqtatılǵan.","maintenance_notice":"🛠 404\n\nTexnikalıq jumıslar alıp barılmaqta. Keyinirek qayta urınıń. Túsingenińiz ushın raxmet.","join_now":"📢 Kanalǵa aǵza bolıw","sub_title":"Kanal","sub_unset":"Kanal ele tańlanbaǵan.","subscription_ok":"Aǵzalıǵıńız tastıyıqlandı.","protected_help":"⚠️ Telegram jazbanı jiberiwdi sheklegen (FORWARD_RESTRICTED). Bul server qáteligi emes. Kanal iyesi ruqsat bergen fayldı jiberiń.","youtube_help":"YouTube bul serverden kiriwdi tastıyıqlawdı talap etedi. Ruqsatlı videonı botqa jiberiń.","extractor_help":"Sayt media maǵlıwmatın qaytarmadı. Siltemeni tekseriń."},
 "uz":{"top":"Eng faol 3 foydalanuvchi","profile_unknown":"Foydalanuvchi","broadcast":"📣 Xabar yuborish","broadcast_prompt":"Barcha foydalanuvchilarga yuboriladigan xabarni yozing.","broadcast_confirm":"Xabarni {count} foydalanuvchiga yuborishni tasdiqlang.","broadcast_send":"✅ Yuborish","broadcast_cancel":"❌ Bekor qilish","broadcast_started":"Xabar yuborilmoqda.","broadcast_done":"Xabar yuborildi. Yetkazildi: {sent}. Yetkazilmadi: {failed}.","broadcast_busy":"Xabar yuborish jarayoni davom etmoqda.","broadcast_expired":"Bu xabar eskirgan. Yangidan yozing.","broadcast_limit":"Xabar 1–3900 belgidan iborat bo‘lishi kerak.","maintenance":"🛠 Texnik xizmat","maintenance_on":"🔴 Vaqtincha to‘xtatish","maintenance_off":"🟢 Ishga tushirish","maintenance_running":"Bot faol.","maintenance_stopped":"Bot vaqtincha to‘xtatilgan.","maintenance_notice":"🛠 404\n\nTexnik ishlar olib borilmoqda. Iltimos, keyinroq qayta urinib ko‘ring. Tushunganingiz uchun rahmat.","join_now":"📢 Kanalga obuna bo‘lish","sub_title":"Kanal","sub_unset":"Kanal hali tanlanmagan.","subscription_ok":"Obunangiz tasdiqlandi.","protected_help":"⚠️ Telegram postni uzatishni cheklagan (FORWARD_RESTRICTED). Bu server xatosi emas. Kanal egasi ruxsat bergan faylni yuboring.","youtube_help":"YouTube ushbu serverdan kirishni tasdiqlashni talab qilmoqda. Ruxsatli videoni botga yuboring.","extractor_help":"Sayt media ma’lumotini qaytarmadi. Iltimos, havolani tekshiring."},
 "ru":{"top":"3 самых активных пользователя","profile_unknown":"Пользователь","broadcast":"📣 Рассылка","broadcast_prompt":"Напишите сообщение для всех пользователей.","broadcast_confirm":"Подтвердите отправку сообщения {count} пользователям.","broadcast_send":"✅ Отправить","broadcast_cancel":"❌ Отменить","broadcast_started":"Рассылка выполняется.","broadcast_done":"Рассылка завершена. Доставлено: {sent}. Не доставлено: {failed}.","broadcast_busy":"Рассылка уже выполняется.","broadcast_expired":"Запрос устарел. Напишите сообщение заново.","broadcast_limit":"Сообщение должно содержать от 1 до 3900 символов.","maintenance":"🛠 Техобслуживание","maintenance_on":"🔴 Приостановить работу","maintenance_off":"🟢 Возобновить работу","maintenance_running":"Бот работает.","maintenance_stopped":"Работа бота временно приостановлена.","maintenance_notice":"🛠 404\n\nВедутся технические работы. Пожалуйста, попробуйте позже. Спасибо за понимание.","join_now":"📢 Подписаться на канал","sub_title":"Канал","sub_unset":"Канал ещё не выбран.","subscription_ok":"Подписка подтверждена.","protected_help":"⚠️ Telegram запретил пересылку публикации (FORWARD_RESTRICTED). Это не ошибка сервера. Отправьте файл с разрешения владельца.","youtube_help":"YouTube требует подтверждения доступа с этого сервера. Отправьте разрешённое видео боту.","extractor_help":"Сайт не предоставил данные медиа. Пожалуйста, проверьте ссылку."}
}.items():LABELS[lang].update(labels)
MENU_KEYS=(*MENU_KEYS,"broadcast","maintenance","maintenance_on","maintenance_off")

# Literary, localized UI copy. The traditional greeting remains unchanged across languages.
for lang,labels in {
 "kaa":{"intro":"Instagram, TikTok, YouTube, Telegram hám basqa saytlardan ruqsatlı media faylların júkleń. Videodan audio ajıratıw, domalaq video xabar tayarlaw hám qosıqtı anıqlaw xızmetleri bar. Silteme yamasa fayl jiberiń.",
         "welcome_name":"Xosh keldińiz, {name}!","shazam_link":"Shazam siltemesi — qosıq hám atqarıwshı haqqında maǵlıwmat.","shazam_upload":"MP3 tayarlaw ushın ózińizdegi audio yamasa video fayldı jiberiń.","shazam_lookup_error":"Qosıq haqqında maǵlıwmat alınbadı. Siltemeni tekseriń.","telegram_session_help":"Bot bul kanalǵa kire almadı. Ruqsatlı jazbanı yamasa fayldı jiberiń."},
 "uz":{"intro":"Instagram, TikTok, YouTube, Telegram va boshqa saytlardan ruxsatli media fayllarini yuklang. Videodan audio ajratish, dumaloq video xabar tayyorlash va qo‘shiqni aniqlash xizmatlari mavjud. Havola yoki fayl yuboring.",
        "welcome_name":"Xush kelibsiz, {name}!","shazam_link":"Shazam havolasi — qo‘shiq nomi va ijrochisini aniqlash.","shazam_upload":"MP3 tayyorlash uchun o‘zingizdagi audio yoki video faylni yuboring.","shazam_lookup_error":"Qo‘shiq haqida ma’lumot olinmadi. Havolani tekshiring.","telegram_session_help":"Bot bu kanalga kira olmadi. Ruxsatli post yoki faylni yuboring."},
 "ru":{"intro":"Загружайте доступные медиафайлы из Instagram, TikTok, YouTube, Telegram и других сайтов. Бот также извлекает аудио, создаёт круглые видеосообщения и распознаёт песни. Отправьте ссылку или файл.",
        "welcome_name":"Добро пожаловать, {name}!","shazam_link":"Ссылка Shazam — название песни и исполнитель.","shazam_upload":"Для создания MP3 отправьте свой аудио- или видеофайл.","shazam_lookup_error":"Не удалось получить сведения о песне. Проверьте ссылку.","telegram_session_help":"У бота нет доступа к каналу. Отправьте доступную публикацию или файл."}
}.items():
    LABELS[lang].update(labels)
    LABELS[lang]["save_intro"]+="\n\n🔎 "+labels["shazam_link"]+"\n🎧 "+labels["shazam_upload"]

for lang,copy in {
 "kaa":{"song_library_missing":"Siz jibergen MP3 fayllar arasında bul qosıq tabılmadı.","song_library_info":"Aldın jibergen MP3 fayllarıńızdı qosıq atı boyınsha qayta alıw."},
 "uz":{"song_library_missing":"Siz yuborgan MP3 fayllari orasida bu qo‘shiq topilmadi.","song_library_info":"Avval yuborgan MP3 fayllarni qo‘shiq nomi bo‘yicha qayta olish."},
 "ru":{"song_library_missing":"Эта песня не найдена среди отправленных вами MP3.","song_library_info":"Получение ранее отправленных вами MP3 по названию песни."}
}.items():
    LABELS[lang].update(copy)
    LABELS[lang]["save_intro"]+="\n🎵 "+copy["song_library_info"]

LANG_CHOICES = {"🇺🇿 O‘zbekcha":"uz", "🌐 Qaraqalpaqsha":"kaa", "🇷🇺 Русский":"ru"}
LANG_INPUT = {**LANG_CHOICES, "O‘zbekcha":"uz","Qaraqalpaqsha":"kaa","Русский":"ru"}
RETIRED_COMMANDS = {"/lang","/language","/kaa","/uz","/ru","/goal","/signalstats","/debug","/admin","/help","/bank","/extra","/studio","/support","/complaint"}
for labels in LABELS.values():
    labels["trading"]="📈 Trading"
MENU_KEYS=(*MENU_KEYS,"trading")
RETIRED_LABELS={v[k] for v in LABELS.values() for k in ("extra","help","services","new","remove")} | {k for k,v in LEGACY_MAIN.items() if v in {"extra","help","services","new","remove"}} | {"🏦 Bank tahlili (AI)","🏦 Bank analizi (AI)","🏦 Анализ банка (AI)","🕵️ Privacy Studio","💬 Caption Studio","🎨 Sticker Studio","🧩 Photo Puzzle","🎞 GIF Maker","📝 Adminga shikoyat","📝 Adminǵa shaǵım","📝 Жалоба администратору"}
PLATFORMS = ("Instagram","TikTok","YouTube","Telegram","Super Download")
ADMIN_SCREENS = {"admin","trading","trading_symbols","archive","subscription","stats","admin_errors","archive_manual","subscription_manual","broadcast_input","broadcast_preview","maintenance","qaravul"}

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
        if not sub.get("session"):sub["enabled"]=False
        self.office_settings["subscription"]=sub
        self.office_settings["maintenance"]=self.office_settings.get("maintenance") is True
        self.office_settings.pop("services",None)
        self.stats_path = self.data/"office_stats.json"
        self.stats = read_json(self.stats_path)
        for key in ("users","platforms"):
            raw_stats=self.stats.get(key)
            self.stats[key]={str(k):v for k,v in raw_stats.items() if isinstance(v,int) and not isinstance(v,bool) and v>=0} if isinstance(raw_stats,dict) else {}
        profiles=self.stats.get("profiles")
        self.stats["profiles"]={str(k):str(v)[:120] for k,v in profiles.items() if str(k).isdigit() and isinstance(v,str) and v.strip()} if isinstance(profiles,dict) else {}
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
        self.pending_ui_presses={}
        self.pending_tool = {}
        self.pending_shazam_upload=set()
        self.broadcast_pending=None
        self.broadcast_task=None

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

    def track_user(self,user,profile=None):
        key=str(user)
        changed=key not in self.stats["users"]
        self.stats["users"].setdefault(key,0)
        if isinstance(profile,dict) and not profile.get("is_bot"):
            name=" ".join(str(profile.get(p) or "").strip() for p in ("first_name","last_name")).strip()[:120]
            if name and self.stats["profiles"].get(key)!=name:
                self.stats["profiles"][key]=name
                changed=True
        if changed:
            try:self._office_save(self.stats_path,self.stats)
            except OSError:LOG.warning("Could not save user counters")

    def top_users(self):
        return sorted(((uid,count) for uid,count in self.stats["users"].items() if uid.isdigit() and int(uid)>0 and count>0),
                      key=lambda item:(-item[1],int(item[0])))[:3]

    async def refresh_top_profiles(self):
        for uid,count in self.top_users():
            if uid in self.stats["profiles"]:continue
            try:
                info=await self.api("getChat",{"chat_id":int(uid)},timeout=6)
                self.track_user(int(uid),info)
            except Exception:
                pass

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
        if not self.is_admin(user):return ""
        l=lambda k:html.escape(self.office_label(user,k))
        users=self.stats["users"]
        ram,disk=resources(self.data)
        lines=[l("stats"),f'{l("users")}: {len(users)}',f'{l("jobs")}: {self.stats["jobs"]}',f'{l("downloads")}: {sum(self.stats["platforms"].values())}',
               f'{l("ram")}: {ram}',f'{l("disk")}: {disk}',"",l("top")]
        top=self.top_users()
        for i,(uid,count) in enumerate(top,1):
            name=html.escape(self.stats["profiles"].get(uid) or self.office_label(user,"profile_unknown"))
            lines.append(f'{i}. <a href="tg://user?id={uid}">{name}</a> — {count}')
        if not top:lines.append("—")
        lines+=["",*[f'{p}: {self.stats["platforms"].get(p,0)}' for p in PLATFORMS],
                "",f'{l("since")}: {time.strftime("%Y-%m-%d",time.gmtime(self.stats["since"]))}']
        return "\n".join(lines)

    def maintenance_active(self,user):
        return not self.is_admin(user) and self.office_settings.get("maintenance") is True

    def subscriber_admin_text(self,user):
        l=lambda k:self.office_label(user,k)
        sub=self.office_settings["subscription"]
        return l("sub")+"\n\n"+l("sub_title")+": "+str(sub.get("title") or sub.get("join_url") or l("sub_unset"))+"\n"+(l("sub_on") if sub.get("enabled") else l("sub_off"))

    def broadcast_users(self):
        return sorted({int(uid) for uid in self.stats["users"] if str(uid).isdigit() and int(uid)>0})

    async def broadcast_preview(self,user,text):
        if not self.is_admin(user):return
        if self.broadcast_task and not self.broadcast_task.done():
            await self.show_screen(user,"admin",self.office_label(user,"broadcast_busy"));return
        if not 1<=len(text.strip())<=3900:
            await self.show_screen(user,"broadcast_input",self.office_label(user,"broadcast_limit"));return
        token=uuid.uuid4().hex[:16]
        self.broadcast_pending=(token,text.strip(),time.monotonic()+600)
        count=len(self.broadcast_users())
        l=lambda k:self.office_label(user,k)
        await self.show_screen(user,"broadcast_preview",l("broadcast_confirm").format(count=count)+"\n\n"+text.strip(),
            markup={"inline_keyboard":[[{"text":l("broadcast_send"),"callback_data":"broadcast_send:"+token},
                                        {"text":l("broadcast_cancel"),"callback_data":"broadcast_cancel:"+token}]]})

    async def broadcast_confirm(self,user,token,send):
        if not self.is_admin(user):return
        entry=self.broadcast_pending
        if not entry or entry[0]!=token or entry[2]<time.monotonic():
            await self.tell(user,self.office_label(user,"broadcast_expired"));return
        self.broadcast_pending=None
        if not send:
            await self.show_screen(user,"admin");return
        if self.broadcast_task and not self.broadcast_task.done():
            await self.tell(user,self.office_label(user,"broadcast_busy"));return
        recipients=self.broadcast_users()
        self.broadcast_task=asyncio.create_task(self.run_broadcast(user,entry[1],recipients))
        await self.show_screen(user,"admin",self.office_label(user,"broadcast_started"))

    async def run_broadcast(self,admin,text,recipients):
        sent=failed=0
        for user in recipients:
            try:
                await self.api("sendMessage",{"chat_id":user,"text":text,"link_preview_options":{"is_disabled":True}},timeout=20)
                sent+=1
            except Exception as exc:
                if getattr(exc,"code",None)==429:
                    await asyncio.sleep(3)
                    try:
                        await self.api("sendMessage",{"chat_id":user,"text":text,"link_preview_options":{"is_disabled":True}},timeout=20)
                        sent+=1
                    except Exception:failed+=1
                else:failed+=1
            await asyncio.sleep(0.08)
        await self.tell(admin,self.office_label(admin,"broadcast_done").format(sent=sent,failed=failed))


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
            rows=[[l("save"),l("trading"),l("admin")]] if self.is_admin(user) else [[l("save")]]
        elif screen in {"trading","trading_symbols"}:
            return self.trading.keyboard(screen)
        elif screen=="save":
            rows=[]  # Save is a service overview; media actions appear after delivery.
        elif screen=="result":
            rows=[[c,b,a]] if source and source.kind=="video" else [[c,a]] if source and source.kind=="audio" else []
        elif screen=="language":
            rows=self.rows_of_three(list(LANG_CHOICES))
        elif screen in {"admin","archive","archive_manual"}:
            rows=[[l("sub"),l("stats")],[l("broadcast"),l("maintenance")],[_Q_MENU]]
        elif screen=="maintenance":
            rows=[[l("maintenance_off") if self.office_settings.get("maintenance") else l("maintenance_on")]]
        elif screen=="subscription":
            rows=[[{"text":l("choose_sub"),"request_chat":channel_request(SUB_REQUEST_ID,archive=False)}],[l("manual"),l("toggle")]]
        elif screen=="subscribe":
            rows=[[l("check_sub")]]
        else:
            rows=[]
        if screen not in {"main","language","maintenance_notice"}:rows.append([back])
        return {"keyboard":[[{"text":x} if isinstance(x,str) else x for x in row] for row in rows],"resize_keyboard":True,"is_persistent":True}

    async def delete_ui_message(self,user,mid):
        if isinstance(mid,int) and mid>0:
            try:await self.api("deleteMessage",{"chat_id":user,"message_id":mid},timeout=8)
            except Exception:pass

    def defer_ui_press(self,user,mid):
        if isinstance(mid,int) and mid>0:
            pending=self.pending_ui_presses.setdefault(user,[])
            if mid not in pending:pending.append(mid)
            if len(pending)>10:del pending[:-10]

    async def flush_ui_presses(self,user):
        for mid in self.pending_ui_presses.pop(user,[]):
            await self.delete_ui_message(user,mid)

    async def clear_screen(self,user):
        async with self.office_locks.setdefault(user,asyncio.Lock()):
            mid=self.office_messages.pop(user,None)
            if mid:self.save_ui_messages()
            await self.delete_ui_message(user,mid)

    async def show_screen(self,user,screen,text=None,*,greet=False,markup=None):
        if screen in ADMIN_SCREENS and not self.is_admin(user):screen="main"
        if screen in {"archive","archive_manual"}:screen="admin"
        if self.maintenance_active(user):
            screen="maintenance_notice";text=self.office_label(user,"maintenance_notice");greet=False
            markup={"remove_keyboard":True}
        if self.is_admin(user) and screen not in {"broadcast_input","broadcast_preview"}:self.broadcast_pending=None
        l=lambda k:self.office_label(user,k)
        if text is None:
            text={"main":l("intro"),"save":l("save_intro"),"trading":"📈 AZATBEY SIGNAL LAB\n\n"+self.trading.status_text(),"result":l("pick"),
                  "language":"Tilni tanlang / Til tańlań / Выберите язык","admin":l("admin"),"waiting":l("link"),
                  "stats":self.stats_text(user) if screen=="stats" and self.is_admin(user) else "",
                  "broadcast_input":l("broadcast_prompt"),"maintenance":l("maintenance_stopped") if self.office_settings.get("maintenance") else l("maintenance_running"),
                  "maintenance_notice":l("maintenance_notice"),
                  "archive":f'{l("archive_state")}: '+(l("selected") if self.archive_ready else self.archive_hint(user))+"\n\n"+l("archive_command"),
                  "archive_manual":l("manual_prompt"),"subscription_manual":l("manual_prompt"),
                  "subscription":self.subscriber_admin_text(user)
                  }.get(screen,l("pick"))
        if greet:
            name=self.stats.get("profiles",{}).get(str(user))
            welcome=(html.escape(l("welcome_name").format(name=name))+"\n\n") if name and screen!="language" else ""
            text="🤝 <b>"+html.escape(GREETING)+"</b>\n\n"+welcome+html.escape(text)
        async with self.office_locks.setdefault(user,asyncio.Lock()):
            previous=self.office_messages.get(user)
            msg=await self.tell(user,text,markup=markup or self.office_keyboard(user,screen),parse_mode="HTML" if greet or screen=="stats" and self.is_admin(user) else None)
            if msg is None:return
            self.office_screens[user]=screen
            if screen!="waiting":
                self.pending_tool.pop(user,None)
                self.pending_shazam_upload.discard(user)
            if isinstance(msg,dict) and isinstance(msg.get("message_id"),int):
                self.office_messages[user]=msg["message_id"]
                self.save_ui_messages()
                if previous!=msg["message_id"]:await self.delete_ui_message(user,previous)
                await self.flush_ui_presses(user)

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
            l=lambda k:self.office_label(user,k)
            await self.show_screen(user,"subscribe",l("need_sub"),markup={"inline_keyboard":[
                [{"text":l("join_now"),"url":str(sub["join_url"])}],
                [{"text":l("check_sub"),"callback_data":"subcheck"}],
                [{"text":self.t(user,"menu"),"callback_data":"subhome"}]]})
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
            self.office_settings["subscription"]={"channel_id":candidate,"join_url":join,"title":str(chat.get("title") or username or "")[:160],"enabled":False}
            self.save_office()
            await self.show_screen(user,"subscription",self.office_label(user,"sub_ready"))
        except Exception:
            await self.show_screen(user,"subscription",self.office_label(user,"sub_bad"))


    async def qaravul_panel(self,user,details=False):
        if not self.is_admin(user):return
        text,errors=await asyncio.to_thread(_q_view,"SkachatQr",list(self.errors.values()),details,self.data)
        rows=[[_Q_MENU]]
        if errors:rows.append([_Q_DETAIL])
        rows.append([_Q_BACK])
        markup={"keyboard":[[{"text":x} for x in row] for row in rows],"resize_keyboard":True,"is_persistent":True}
        await self.show_screen(user,"qaravul",text,markup=markup)

    async def office_handle(self,user,message,text,command):
        """Only handles menu presses or a screen-specific text input."""
        screen=self.office_screens.get(user,"main")
        l=lambda k:self.office_label(user,k)
        if message.get("text") and text in {_Q_MENU,_Q_DETAIL,_Q_BACK} and (screen=="qaravul" or text!=_Q_BACK):
            if self.is_admin(user) and screen in {"admin","qaravul"}:
                self.defer_ui_press(user,message.get("message_id"))
                if text==_Q_BACK:await self.show_screen(user,"admin")
                else:await self.qaravul_panel(user,text==_Q_DETAIL)
            return True
        shared=message.get("chat_shared")
        if shared and shared.get("request_id")==SUB_REQUEST_ID:
            self.defer_ui_press(user,message.get("message_id"))
            await self.select_subscription(user,shared)
            return True
        if message.get("chat_shared"):return False
        selected=LANG_INPUT.get(text)
        if str(user) not in self.languages:
            if selected:
                self.languages[str(user)]=selected
                self._office_save(self.languages_path,self.languages)
                self.defer_ui_press(user,message.get("message_id"))
                await self.show_screen(user,"main",greet=True)
            else:
                await self.show_screen(user,"language",greet=True)
            return True
        if message.get("text") and (command in RETIRED_COMMANDS or selected or text in RETIRED_LABELS or text in {b[3] for b in self._office_buttons.values()}):
            self.defer_ui_press(user,message.get("message_id"))
            await self.show_screen(user,"main")
            return True
        if screen in {"archive_manual","subscription_manual"} and self.is_admin(user) and text!=self.t(user,"menu") and command not in {"/start","/menu"}:
            candidate=channel_from_message(message)
            if not candidate:
                await self.show_screen(user,screen,self.office_label(user,"manual_prompt"));return True
            if message.get("text"):self.defer_ui_press(user,message.get("message_id"))
            if screen=="archive_manual":await self.select_archive(user,{"request_id":self._archive_request,"chat_id":candidate})
            else:await self.select_subscription(user,{"request_id":SUB_REQUEST_ID,"chat_id":candidate})
            return True
        if screen in {"trading","trading_symbols"} and await self.trading.handle(user,screen,message,text,command):
            return True
        if not message.get("text"):return False
        if command=="/start" or command=="/menu" or text==self.t(user,"menu"):
            if text and message.get("text"):self.defer_ui_press(user,message.get("message_id"))
            if str(user) not in self.languages:await self.show_screen(user,"language",greet=True)
            else:await self.show_screen(user,"main",greet=command=="/start")
            return True
        if screen=="broadcast_input" and self.is_admin(user):
            self.defer_ui_press(user,message.get("message_id"))
            await self.broadcast_preview(user,text)
            return True
        # Only textual messages may be menu presses; never delete user media.
        if not message.get("text"):
            return False
        keys={v[k]:k for v in LABELS.values() for k in MENU_KEYS}
        keys={**LEGACY_MAIN,**keys}
        action=keys.get(text)
        if command in {"/status","/errors","/trading"}:
            action={"/status":"status","/errors":"errors","/trading":"trading"}[command]
        if action or text in PLATFORMS:
            self.defer_ui_press(user,message.get("message_id"))
            if action in {"admin","trading","archive","sub","stats","toggle","status","errors","manual","broadcast","maintenance","maintenance_on","maintenance_off"} and not self.is_admin(user):
                await self.show_screen(user,"main")
                return True
            if action=="save" or text in PLATFORMS:
                if not await self.subscription_allowed(user):return True
            if action=="save":await self.show_screen(user,"save")
            elif action=="trading":await self.show_screen(user,"trading")
            elif action=="admin":await self.show_screen(user,"admin")
            elif action=="archive":await self.show_screen(user,"admin")
            elif action=="sub":await self.show_screen(user,"subscription")
            elif action=="manual":await self.show_screen(user,"subscription_manual" if screen=="subscription" else "archive_manual")
            elif action=="stats":
                await self.refresh_top_profiles()
                await self.show_screen(user,"stats")
            elif action=="broadcast":await self.show_screen(user,"broadcast_input")
            elif action=="maintenance":await self.show_screen(user,"maintenance")
            elif action in {"maintenance_on","maintenance_off"}:
                self.office_settings["maintenance"]=action=="maintenance_on"
                self.save_office()
                if self.office_settings["maintenance"]:
                    for uid,task in list(self.active_downloads.items()):
                        if not self.is_admin(uid) and not task.done():task.cancel()
                await self.show_screen(user,"maintenance")
            elif action=="toggle":
                sub=self.office_settings["subscription"]
                if not sub.get("channel_id"):await self.show_screen(user,"subscription",l("sub_missing"))
                else:
                    sub["enabled"]=not sub.get("enabled",False)
                    if sub["enabled"]:sub["session"]=uuid.uuid4().hex
                    self.save_office()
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
        return False
