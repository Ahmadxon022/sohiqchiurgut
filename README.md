# Sohiqchiurgut — Telegram Bot + Mini App

Sochiq mahsulotlarini onlayn katalog ko‘rinishida namoyish etuvchi, **test/demo online to‘lov** bilan buyurtma qabul qiluvchi va Mini App ichidagi **Admin Panel** orqali mahsulotlar, buyurtmalar hamda mijozlar statistikasini boshqaruvchi tizim.

## Xususiyatlar
- **Telegram `initData` autentifikatsiyasi:** HMAC-SHA256 imzo tekshiruvi (`backend/app/auth.py`).
- **Ro‘yxatdan o‘tish:** Birinchi kirishda ism-familiya va telefon raqamini so‘rab bazaga saqlash (ham Mini App’da, ham bot’da contact orqali).
- **Katalog:** Rasm, kategoriya, razmerlar (`30x50`, `50x90`, `70x140`, `100x150 sm`), narxlar so‘mda, qidiruv va filtr.
- **Savatcha va Demo Online To‘lov:** "Test/demo to‘lov rejimi" belgisi bilan karta / Click / Payme simulyatsiyasi. Haqiqiy to‘lov shlyuzi ulanmagan.
- **Bot xabarnomalari:** Yangi buyurtma darhol barcha `ADMIN_IDS` ga yuboriladi; buyurtma statusi o‘zgarsa mijozga avtomatik xabar ketadi.
- **Admin Panel (faqat `ADMIN_IDS`):**
  - Mahsulot qo‘shish/tahrirlash, rasm yuklash (`jpg`, `png`, `webp`, max 5 MB), razmer va narxlar, faol/nofaol holat.
  - Buyurtmalarni qabul qilish (`accepted`), rad etish (`rejected`), yakunlash (`completed`).
  - Statistika: jami mijozlar, ro‘yxatdan o‘tganlar, buyurtmalar soni va demo tushum.

## Xavfsizlik
- Bot tokeni, `ADMIN_IDS` va DB parollari **faqat `.env`** faylida saqlanadi (git’ga kiritilmaydi).
- Agar bot tokeni chatda yoki ochiq joyda ko‘ringan bo‘lsa, `@BotFather` da `/revoke` orqali yangilang.
- Production’da `DEV_AUTH_BYPASS=false` bo‘lishi shart.

## Tez ishga tushirish (Lokal SQLite)

1. `.env` faylini yarating:
```powershell
Copy-Item .env.example .env
```
`.env` ichida `BOT_TOKEN`, `ADMIN_IDS` va `WEBAPP_URL` ni to‘ldiring.

2. Virtual muhit va paketlarni o‘rnating:
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r backend\requirements.txt
```

3. Server va botni ishga tushiring:
```powershell
$env:PYTHONPATH="backend"
uvicorn app.main:app --host 0.0.0.0 --port 8000
```
Brauzerda `http://localhost:8000/api/health` ni tekshiring.

4. Telegram Mini App uchun **HTTPS tunnel** oching (masalan, ngrok yoki Cloudflare Tunnel):
```powershell
ngrok http 8000
```
Olingan `https://...` manzilni `.env` dagi `WEBAPP_URL` ga yozib, serverni qayta ishga tushiring. Botda `/start` yuborib Mini App tugmasini oching.

*(O‘z Telegram ID raqamingizni bilish uchun botga `/id` yuboring.)*

## Docker Compose bilan ishga tushirish (PostgreSQL)

```powershell
Copy-Item .env.example .env
# .env ichida BOT_TOKEN, ADMIN_IDS, WEBAPP_URL va POSTGRES_PASSWORD ni sozlang
docker compose up --build -d
```

## Asosiy API endpointlar
- `GET /api/health` — tizim holati
- `GET /api/auth/me` — joriy foydalanuvchi (`X-Telegram-Init-Data`)
- `POST /api/auth/register` — ism va telefon raqamni saqlash
- `GET /api/products` — katalog (`search`, `category`, `size` filtrlari)
- `GET /api/meta/filters` — mavjud kategoriya va razmerlar
- `POST /api/orders` — demo online to‘lov bilan buyurtma yaratish
- `GET /api/orders/my` — mijozning buyurtmalari
- `GET /api/admin/stats` — admin statistikasi
- `GET /api/admin/products` — barcha mahsulotlar
- `POST /api/admin/products` — mahsulot qo‘shish (`multipart/form-data`)
- `PUT /api/admin/products/{id}` — mahsulot tahrirlash
- `PATCH /api/admin/products/{id}/toggle` — faol/nofaol qilish
- `GET /api/admin/orders` — barcha buyurtmalar
- `PATCH /api/admin/orders/{id}/status` — buyurtma statusini yangilash + mijozga xabar
