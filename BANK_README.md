# Bank tahlili (AI)

SkachatQr → Qo‘shimcha xizmatlar → Bank tahlili (AI), yoki /bank.
PDF (30 betgacha), JPEG/PNG/WEBP rasm (10 MB gacha) yoki matn. 13 bandli, uch tildagi tahlil; topilmagan qiymat to‘qib chiqarilmaydi, mavjud qiymatlar uchun sahifa/band manbasi beriladi. Shaxsiy to‘lov jadvalini bankdan tekshirish kerak.

Tahlil faqat shaxsiy chatda, a'zolik tekshiruvidan keyin ishlaydi. Hujjat odatiy Telegram media arxiviga uzatilmaydi, bot serverida doimiy saqlanmaydi. Fayl tahlil uchun OpenAI API'ga uzatilishi oldindan ko‘rsatiladi. Pasport, karta, PIN va boshqa shaxsiy ma'lumotlarni yashirish tavsiya qilinadi. API store=false so‘rovidan foydalaniladi; provayder ma'lumot saqlash siyosati ham amal qiladi.

Hosting Environment Variables: OPENAI_API_KEY (haqiqiy kalit, GitHub'ga yozmang); OPENAI_BANK_MODEL ixtiyoriy (default: gpt-5.6-terra, PDF/vision va structured output mos model kerak). Bir vaqtda bitta tahlil, so‘rovlar orasida 10 soniya. OpenAI API hisobidan xarajat kelishi mumkin.

Testlar: python -m unittest discover -s tests -p 'test_bank*.py' -v
