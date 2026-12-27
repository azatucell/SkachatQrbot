# Bepul Groq AI
Bank tahlili va Yordam faqat GROQ_API_KEY orqali Groq API ga ulanadi. Eski OpenAI va Bot-Hosting AI kalitlari ishlatilmaydi. Groq Free Plan sahifasida ko‘rsatilgan limitlar amal qiladi; pullik fallback yo‘q. Alohida Groq Free Plan akkauntidan foydalaning va Developer/Paid tarifini yoqmang.

Yordam: openai/gpt-oss-20b. Bank matni/PDF: openai/gpt-oss-120b. Rasmlar va skanlangan PDF betlari: qwen/qwen3.8-27b.
PDF sahifa raqamlari saqlangan holda bo‘laklanadi. Uzun PDF ko‘p so‘rov talab qiladi, bepul limit sabab uzoqroq ishlashi mumkin; limit tugasa bot qisman tahlil yoki qayta yuborish xabarini beradi. Hujjatlar media arxiviga yuborilmaydi; bank fayli bot serverida doimiy saqlanmaydi; tahlil uchun Groq API'ga matn yoki rasm ko‘rinishida uzatiladi. Pasport, karta, PIN, SMS kod va boshqa shaxsiy ma'lumotlarni yashiring; Groq Data Controls'da Zero Data Retention'ni yoqing.

Faqat shaxsiy chatda: Qo‘shimcha xizmatlar → Bank tahlili (AI) yoki /bank. PDF 30 betgacha, 10 MB gacha. 13 raqamlangan band, sahifa/manba, noaniq ma'lumotlarni to‘qib chiqarish yo‘q. Shaxsiy to‘lov jadvalini bankdan tekshiring.

python -m unittest discover -s tests -p 'test_bank*.py' -v

Yordam faqat bot xizmatlari haqidagi savollarga javob beradi. Shikoyat oynasidan yuborilgan matn va Telegram ID faqat sozlangan adminga yuboriladi; AI yoki media arxiviga uzatilmaydi.
