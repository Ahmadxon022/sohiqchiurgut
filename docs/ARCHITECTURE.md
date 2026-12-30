# Sohiqchiurgut — Arxitektura

## Komponentlar
1. **Telegram Bot (`backend/bot/`)** — `aiogram 3.x` asosida `/start`, `/id`, `/help`, contact qabul qilish va buyurtma xabarnomalari.
2. **Backend API (`backend/app/`)** — `FastAPI` + `SQLAlchemy 2.x`:
   - `auth.py`: Telegram `initData` HMAC-SHA256 imzo tekshiruvi (`WebAppData` kaliti).
   - `models.py`: `users`, `products`, `product_variants`, `orders`, `order_items`.
   - `uploads.py`: kengaytma (`jpg`, `jpeg`, `png`, `webp`), MIME turi, hajm (`MAX_UPLOAD_MB`) va fayl magic-byte tekshiruvi.
3. **Mini App Frontend (`webapp/`)** — Telegram WebApp SDK bilan ishlaydigan mobil-birinchi SPA (HTML/CSS/JS).
4. **Ma’lumotlar bazasi** — Lokal SQLite yoki Docker Compose orqali PostgreSQL 16.

## Buyurtma oqimi
1. Mijoz katalogdan mahsulot va razmer tanlab savatchaga qo‘shadi.
2. Demo online to‘lov oynasida buyurtmani tasdiqlaydi (`POST /api/orders`).
3. Backend narxlarni **faqat ma’lumotlar bazasidan** qayta hisoblab (`product_variants.price`) buyurtmani `paid_demo` holatida saqlaydi.
4. `BackgroundTasks` orqali barcha `ADMIN_IDS` ga Telegram xabarnoma yuboriladi.
5. Admin Mini App’da statusni `accepted`, `rejected` yoki `completed` ga o‘zgartirganda mijozga avtomatik xabar yuboriladi.
