# SkachatQr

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
| ALLOWED_TELEGRAM_USERS | Ixtiyoriy eski MTProto sozlamasi; native private post uchun foydalanuvchi a’zoligi tekshiriladi |
| MAX_MEDIA_MB | 45 (1–48) |
| MAX_VIDEO_HEIGHT | 1080 (144–1080) |
| MAX_DURATION_SECONDS | 900 |
| JOB_TIMEOUT_SECONDS | 420 |
| SKACHATQR_DATA_DIR | Ixtiyoriy mavjud yoziladigan saqlash papkasi |
| EXTRA_ALLOWED_DOMAINS | Ixtiyoriy, administrator ishonadigan ochiq media domenlari, vergul bilan |

## Media xizmatlari

- Instagram, TikTok, YouTube, Facebook, Vimeo, Dailymotion, Reddit, X va SoundCloud'ning ochiq hamda yuklashga ruxsatli havolalari. Saytning o'z cheklovlari, hosting IP bloklari va talab etilgan JS runtime tufayli ayrim havolalar ishlamasligi mumkin.
- Telegram ochiq va ruxsatli xususiy kanal postlari: botga kirish ruxsati va xususiy kanal uchun foydalanuvchining a’zoligi tekshiriladi. Telegram server-side forward/copy ishlatadi: original format/sifat saqlanadi, 1 GB kabi katta mavjud Telegram fayllarida serverga media tushmaydi. Himoyalangan yoki ruxsatsiz postlar ko‘chirilmaydi.
- Audio (MP3): video yuborib, Audio olish tugmasini bosing; `/audio https://...` ham mumkin.
- Video xabar: oxirgi videoning 60 soniyasigacha Telegram dumaloq video. 
- Qo'shiqni tanish: standart requirements ichiga kiritilgan. Bu xizmat alohida child processda ishlaydi.
- Uch til: Qaraqalpaq, O'zbek, Русский.
- /cancel, /status (admin). Buyruqlar menyusida faqat /start ko‘rinadi. Oxirgi manbaning faqat Telegram file_id va arxiv xabar ID si saqlanadi; serverda doimiy media kesh yo‘q.

## Telegram arxivi\n\nAdmin panel → Arxiv kanali orqali yopiq kanalni tanlaydi yoki kanalning o‘ziga `/kanal` yozadi. Kanal posti anonim bo‘lgani uchun bot ADMIN_ID egasiga shaxsiy tasdiqlash tugmasini yuboradi; tasdiqlanganda admin huquqlari va haqiqiy test posti tekshiriladi. Bot va admin huquqlari tekshiriladi. Tanlov serverning maxfiy JSON sozlamasida saqlanadi, GitHubga yuborilmaydi. `ARCHIVE_CHANNEL_ID` server sozlamasi bo‘lsa, u ustun. Kanalda nusxalash ruxsati yoqilgan bo‘lishi kerak. Telegramdagi asli 1 GB va undan katta ruxsatli fayllar server-side ko‘chiriladi; agar Bot API oddiy kanalga kira olmasa, sozlangan va ruxsatli MTProto sessiyasi ham kanaldagi himoya hamda foydalanuvchi a’zoligini tekshirib, native forward orqali arxivga uzatishi mumkin; boshqa saytdan yangi upload limiti 45 MB. Audio ajratish, video note va musiqa tanish uchun cloud Bot API qayta yuklab olish limiti 20 MB (ixtiyoriy ruxsatli MTProto session bo‘lsa, mavjud 45 MB ishlov limiti).\n\n## Xotira va limitlar

Bitta bot jarayoni, **bitta og‘ir yuklash yoki konvertatsiya va har foydalanuvchi uchun mustaqil navbat**. yt-dlp va FFmpeg alohida jarayonda; FFmpeg 1 thread; parallel fragmentlar 1; fayl va ish vaqti limitlari; vaqtinchalik fayllar tozalanadi. Video standarti 1080p, maksimal yuklanadigan fayl 45 MB. Juda kichik tarifda 360p, 25 MB bilan boshlash mumkin.

Bot API qabul qilingan fayllarni qayta yuklab olishda 20 MB limitiga ega. Kattaroq Telegram postlari bot orqali bevosita yoki arxiv orqali server-side nusxalanishi mumkin; bunday katta faylni konvertatsiya qilish cheklangan. Private post himoyasi va ruxsatlar chetlab o'tilmaydi. Ixtiyoriy media domenlarini qo'shishda hosting darajasida outbound private-network blokirovkasidan ham foydalaning.

FFmpeg tizimda bo'lmasa imageio-ffmpeg wheel ichidagi binary ishlatiladi. Standart requirements ichida Node.js binary wheel va yt-dlp EJS mavjud; npm kompilyatsiyasi kerak emas. YouTube va boshqa saytlar server IP manzilini bloklashi yoki akkauntga kirishni so'rashi mumkin: bunday holatda bot aniq sababni ko'rsatadi va ruxsatli original faylni yuborishni tavsiya qiladi. Katta videolar uchun 720p/480p/360p/240p/144p sifatlariga avtomatik pasaytirish sinab ko'riladi.

## Tekshirish

```sh
python -m compileall -q .
python -m unittest discover -s tests -v
```

Testlar URL, limitlar, bitta jarayonli yuklash, bekor qilish, xususiy kanallarga ruxsat va FFmpeg media konvertatsiyasini tekshiradi. Real Telegram va platforma integratsiyasi token hamda ishlab turgan host bilan alohida sinov talab qiladi.

## Master yo‘riqnoma asosidagi yangilanish

- Birinchi /start: tilni tanlash, ism bilan salom; til JSON faylda saqlanadi. Video tayyor bo‘lgach media menyusi va bosh menyu.
- iPhone: MP4 / H.264 / AAC / yuv420p / avc1 / faststart; mos oqimlar qayta kodlanmaydi. Oddiy video kesilmaydi. Toq piksel o‘lchamlari kodek uchun 1 pikselgacha to‘ldirilishi mumkin. Dumaloq xabar 480×480, 30 FPS, 60 soniya.
- Progress va bekor qilish har foydalanuvchi uchun alohida; bir og‘ir ish, 12 tagacha faol/navbatdagi so‘rov. Tugagach progress o‘chiriladi. Terminal xatolari maxfiy ma’lumotsiz saqlanadi.
- Agar shaxsiy ARCHIVE_CHANNEL_ID konfiguratsiya qilingan va bot post yozish huquqiga ega bo‘lsa, video avval arxivga, keyin foydalanuvchiga copyMessage orqali yetkaziladi. Arxiv ishlamasa bevosita yuborish saqlanadi. Oxirgi media bog‘lanishi JSON orqali qayta ishga tushganda saqlanadi.
- Diagnostika: maxfiy URL/kalit yoki exception qiymatini yozmaydigan stack lokatsiyalari; takroriy holatlar guruhlanadi. Admin panel, /status va /errors faqat ADMIN_ID uchun. Arxiv xatolari administrator-only callback bilan.
- Shazam bir nechta 12 soniyalik namunani tekshiradi, haqiqiy natijalarni va mos iTunes katalog variantlarini 5 tagacha raqamli tanlovda ko‘rsatadi; aniqlangan va katalog variantlari ajratiladi. Tanlanganda rasmiy musiqa sahifasi beriladi. Shazam havolasi alohida metadata so‘rovi sifatida qabul qilinadi; tashqi audioni yuklamaydi, foydalanuvchi yuborgan faylni MP3ga aylantirish uchun kutadi. Foydalanuvchi bevosita yuborgan faylda yagona tanilgan qo‘shiq tanlansa, uning yuborgan faylidan MP3 ajratiladi; bu tashqi to‘liq studiya yozuvi emas. Yangi qo‘shiqni MP3 sifatida tashqi saytdan olish funksiyasi yo‘q.
- Super Download: qo‘shimcha ommaviy platformalar, xavfsiz tekshirilgan ommaviy bevosita audio/video URL va administrator tomonidan EXTRA_ALLOWED_DOMAINS orqali kiritilgan ishonchli domenlar. Xususiy tarmoq, pullik/himoyalangan/view-once mediani aylanib o‘tishga yo‘l qo‘yilmaydi.
- Watermark/reklama funksiyasi, tugmalari va FFmpeg overlay qo‘llanilmaydi. Yuklangan asl medianing mavjud logotipi o‘zgartirilmaydi.
- Python 3.11 joriy hostingda tekshirilgan; FFmpeg/FFprobe kerak. Joriy aiohttp Telegram Bot API va Pyrogram saqlangan. YouTube IP-login cheklovini kod orqali bartaraf etish kafolatlanmaydi.

- Instagram/TikTok share URL tracking parametrlari olib tashlanadi. Uzilib qolgan tarmoq so‘rovi bir marta xuddi shu sifatda qayta uriniladi; ochiq rate-limit va login cheklovlari qayta urinish bilan chetlab o‘tilmaydi.

- Instagram ochiq postlari uchun metadata bir marta olinadi; yt-dlp `--load-info-json` orqali o‘sha tekshirilgan natijadan faylni oladi. Faqat ochiq Instagram CDN manbalari ishlatiladi; metadata fayli vaqtinchalik va maxfiy. Login talab qilingan yoki DRM/yopiq postlar chetlab o‘tilmaydi.

- Har bir xatoda platforma, bosqich, aniq tasniflangan sabab va texnik kod chiqariladi. Admin diagnostikasida sabab, subprocess exit code va bosqich saqlanadi. Secret, cookie, signed URL, traceback va maxfiy qiymatlar oddiy foydalanuvchi xabariga yuborilmaydi. Instagram share redirect havolalari ham metadata bosqichida tekshiriladi.

- yt-dlp rasmiy `curl-cffi` qo‘shimcha HTTP transporti standart dependency ichida saqlanadi. Instagramning ommaviy metadata mexanizmi uni zarur bo‘lganda o‘zi ishlatadi; shaxsiy akkaunt cookie yoki login talab qilinmaydi. Bo‘sh metadata javobi va aniq login/obuna cheklovlari alohida tasniflanadi.

Instagramda muvaffaqiyatli yetkazilgan bitta post faqat o‘sha foydalanuvchiga 24 soat davomida Telegram file_id yoki arxiv xabar ID orqali qayta yuboriladi. Serverda media yoki raw URL saqlanmaydi. Anonim sessiya token va video metadatasini bermaganda bot aynan shu bosqichni ko‘rsatadi; himoya yoki akkaunt cheklovlarini chetlab o‘tmaydi.

## Admin ofis va yangi menyu

/start ekranida Save | Qo‘shimcha xizmatlar | Yordam, keyingi qatorda faqat ADMIN_ID uchun Admin panel bor. Til faqat birinchi kirishda tanlanadi. Save ichida barcha media xizmatlari matnli ro‘yxati; tugmalar faqat media tayyor bo‘lgandan keyin chiqadi; qo‘shimcha xizmatlar administrator yangi xizmat qo‘shmaguncha bo‘sh. Admin panelida majburiy obuna, ismli eng faol 3 foydalanuvchi statistikasi, xizmat qo‘shish, tasdiqlanadigan umumiy xabar tarqatish va 404 texnik xizmat rejimi mavjud. Arxiv faqat kanalning o‘zida /kanal orqali boshqariladi; mavjud arxiv o‘zgarmaydi. Obuna tanlanmaguncha o‘chirilgan; admin bot ham administrator bo‘lgan alohida kanalni tanlaganda yoqiladi. Arxiv kanalidan obuna uchun foydalanilmaydi. Xizmatlar mavjud save/audio/note/recognize amallariga nom biriktirishi yoki HTTPS havolasini ko‘rsatishi mumkin; tasodifiy kod bajarilmaydi. Statistika yangilanishdan keyingi muvaffaqiyatli xizmat va platforma hisoblarini saqlaydi, eski ma’lum foydalanuvchilarni hisobga oladi. Faqat sozlamalar, hisoblar va Telegram file_id/xabar ID serverda saqlanadi. Yordam xabari administratorga uzatiladi, alohida matn keshiga yozilmaydi. Progress faqat mahalliy tilda yuklanish va foizni ko‘rsatadi; 100% fayl yetkazilgach, xabar o‘chadi. Telegram native arxiv nusxasida 50% birinchi bosqich tugaganini bildiradi (baytlar foizi API orqali kelmaydi).

## Barqarorlik
Arxiv uchun Telegram kanal tanlashda minimal post huquqi so‘raladi. Muqobil kanal ID yoki ruxsatli forward post orqali tekshirish mumkin. Ochiq, himoyalangan yoki admin huquqi yetishmagan kanal bo‘yicha aniq admin diagnostikasi beriladi. Arxiv ulanganida oxirgi 10 ta yuborilmagan xatolik guruhi yetkazishga uriniladi. Eski progress tugmalari keyingi ishni bekor qilmaydi. Menyu xabar IDlari restartdan keyin ham saqlanadi, yangi menyu yoki progress xabari muvaffaqiyatli yuborilgach eski menyu va tanlov yozuvi tozalanadi. Faqat foydalanuvchi bevosita yuborgan va sarlavha/ijrochisi aniqlangan MP3 fayllarning Telegram identifikatorlari shaxsiy indeksga yoziladi. Shazam natijasi aynan mos kelsa, o‘sha foydalanuvchiga o‘z fayli qayta yuboriladi; tashqi audio yuklanmaydi.


## Kreativ studiyalar — Qo‘shimcha xizmatlar

- Privacy Studio: 3×3 kataklarni tanlab rasmni xiralashtirish yoki `mask 2 5` bilan qora rangda yopish. Maxfiy rasm arxivga yuborilmaydi; mask uchun metadata ko‘chirilmaydi.
- Caption Studio: 60 soniyagacha videoga yozuv yoki `0-3 | Salom` shaklida qo‘lda vaqtlangan subtitrlar (8 qatordan oshmasin).
- Sticker Studio: rasmni statik WebP, videoning dastlabki 3 soniyasini ovozsiz WebM stikerga aylantirish.
- Photo Puzzle: o‘z rasmi bilan 3×3 siljitma pazl; seans 15 daqiqa, 32 faol pazlgacha, qayta ishga tushganda tozalanadi.
- GIF Maker: video boshlanish vaqti va 1–10 soniya davomiylik bo‘yicha animatsiya yaratadi.

Hamma ish foydalanuvchi yuborgan ruxsatli fayllar bilan amalga oshiriladi. Kirish 20 MB gacha; rasm 12 MP gacha. Bir og‘ir ish navbati, FFmpeg 1 oqim, vaqtinchalik fayllar avtomatik tozalanadi. Qo‘shimcha pullik API yo‘q.
