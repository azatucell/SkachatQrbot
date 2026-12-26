# SkachatQr Lite

Bot-Hosting.net kabi kichik RAM'li Python hosting uchun Telegram media bot. Qayta yozilgan versiya: trading/signallar, watermark/logo, self-hosted Telegram Bot API, Node/npm kompilyatsiyasi olib tashlandi.

## Bot-Hosting.net sozlamalari

- Git repository: `https://github.com/azatucell/SkachatQrbot`
- Branch: `main`
- Python: **3.12** (3.11 ham mos)
- Requirements: `requirements.txt`
- Install command (agar panel qo'lda so'rasa): `python -m pip install --no-cache-dir -r requirements.txt`
- Start command: `python -u main.py`
- Docker kerak emas. Eski Local Bot API / logout/start.sh konfiguratsiyasini qayta ishlatmang. Agar panel faqat Docker beradigan bo'lsa, yangi minimal Dockerfile ham mavjud.
- Bitta bot tokenini bitta faol serverda ishlating. Eski botni to'xtating. Oldingi local Bot API'dan cloud Bot API'ga qaytilganda Telegram vaqtinchalik ulanishni cheklashi mumkin.
- Bot uchun faqat `BOT_TOKEN` majburiy. Sirlarni GitHub'ga commit qilmang. Panel Environment Variables bo'limida yoki serverdagi gitga kirmaydigan `.env` da yozing.

| Variable | Qiymat |
| --- | --- |
| BOT_TOKEN | BotFather tokeni |
| ADMIN_ID | Telegram raqamli ID (admin /status va xususiy havolalar) |
| API_ID, API_HASH, SESSION_STRING | Telegram postlarini user session orqali olish uchun ixtiyoriy; faqat ruxsatli akkaunt |
| ARCHIVE_CHANNEL_ID | Ixtiyoriy: bot ham admin bo'lgan arxiv kanalining -100... ID si; server-side nusxalash uchun |
| ALLOWED_TELEGRAM_USERS | Xususiy kanal havolasiga ruxsatli Telegram ID lar, vergul bilan |
| MAX_MEDIA_MB | 45 (1–48) |
| MAX_VIDEO_HEIGHT | 480 (144–720) |
| MAX_DURATION_SECONDS | 900 |
| JOB_TIMEOUT_SECONDS | 420 |
| CACHE_MB | 150 |
| CACHE_TTL_SECONDS | 1800 |
| SKACHATQR_DATA_DIR | Ixtiyoriy mavjud yoziladigan saqlash papkasi |
| EXTRA_ALLOWED_DOMAINS | Ixtiyoriy, administrator ishonadigan ochiq media domenlari, vergul bilan |

## Media xizmatlari

- Instagram, TikTok, YouTube, Facebook, Vimeo, Dailymotion, Reddit, X va SoundCloud'ning ochiq hamda yuklashga ruxsatli havolalari. Saytning o'z cheklovlari, hosting IP bloklari va talab etilgan JS runtime tufayli ayrim havolalar ishlamasligi mumkin.
- Telegram ochiq va ruxsatli xususiy kanal postlari. Avval bot server-side forward qilishga urinadi (manba saqlanadi va qayta ishlash uchun media file_id olinadi). Fallback uchun mavjud API_ID/API_HASH/SESSION_STRING kerak. Xususiy kanal havolalari admin yoki ALLOWED_TELEGRAM_USERS uchun.
- Audio (MP3): video yuborib, Audio olish tugmasini bosing; `/audio https://...` ham mumkin.
- Video xabar: oxirgi videoning 60 soniyasigacha Telegram dumaloq video. 
- Qo'shiqni tanish: standart requirements ichiga kiritilgan. Bu xizmat alohida child processda ishlaydi.
- Uch til: Qaraqalpaq, O'zbek, Русский.
- /cancel, /status (admin), /language. Video yoki audioni qayta ishlash uchun oxirgi fayl vaqtinchalik (standart 30 daqiqa) saqlanadi.

## Xotira va limitlar

Bitta bot jarayoni, **bitta global yuklash yoki konvertatsiya**. yt-dlp va FFmpeg alohida jarayonda; FFmpeg 1 thread; parallel fragmentlar 1; fayl va ish vaqti limitlari; vaqtinchalik fayllar tozalanadi. Video standarti 480p, maksimal yuklanadigan fayl 45 MB. Juda kichik tarifda 360p, 25 MB bilan boshlash mumkin.

Bot API qabul qilingan fayllarni qayta yuklab olishda 20 MB limitiga ega. Kattaroq Telegram postlari bot orqali bevosita yoki arxiv orqali server-side nusxalanishi mumkin; bunday katta faylni konvertatsiya qilish cheklangan. Private post himoyasi va ruxsatlar chetlab o'tilmaydi. Ixtiyoriy media domenlarini qo'shishda hosting darajasida outbound private-network blokirovkasidan ham foydalaning.

FFmpeg tizimda bo'lmasa imageio-ffmpeg wheel ichidagi binary ishlatiladi. Standart requirements ichida Node.js binary wheel va yt-dlp EJS mavjud; npm kompilyatsiyasi kerak emas. YouTube va boshqa saytlar server IP manzilini bloklashi yoki akkauntga kirishni so'rashi mumkin: bunday holatda bot aniq sababni ko'rsatadi va ruxsatli original faylni yuborishni tavsiya qiladi. Katta videolar uchun 360p/240p/144p sifatlariga avtomatik pasaytirish sinab ko'riladi.

## Tekshirish

```sh
python -m compileall -q .
python -m unittest discover -s tests -v
```

Testlar URL, limitlar, bitta jarayonli yuklash, bekor qilish, xususiy kanallarga ruxsat va FFmpeg media konvertatsiyasini tekshiradi. Real Telegram va platforma integratsiyasi token hamda ishlab turgan host bilan alohida sinov talab qiladi.
