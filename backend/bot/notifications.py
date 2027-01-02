import html
import logging
from typing import Any, Dict, Set

from sqlalchemy import select

from app.config import get_settings
from app.database import SessionLocal
from app.models import User, UserRole
from bot.bot import get_bot

logger = logging.getLogger(__name__)

STATUS_LABELS = {
    "pending_review": "Ko‘rib chiqilmoqda",
    "paid_demo": "Demo to‘lov qilindi (kutilmoqda)",
    "accepted": "✅ Qabul qilindi",
    "rejected": "❌ Rad etildi",
    "completed": "🎉 Yakunlandi",
}

PAYMENT_LABELS = {
    "naqd": "💵 Naqd to‘lov (yetkazib berishda)",
    "karta": "💳 Karta orqali to‘lov (chek biriktirilgan)",
    "demo_card": "Bank kartasi (Demo)",
    "demo_click": "Click (Demo)",
    "demo_payme": "Payme (Demo)",
}


def format_uzs(amount: int) -> str:
    return f"{amount:,}".replace(",", " ") + " so‘m"


def _get_all_admin_telegram_ids() -> Set[int]:
    settings = get_settings()
    ids: Set[int] = set(settings.admin_ids)
    allowed_usernames = settings.allowed_admin_usernames
    try:
        with SessionLocal() as db:
            users = db.scalars(select(User)).all()
            for u in users:
                uname = (u.username or "").strip().lstrip("@").lower()
                if u.telegram_id and (
                    u.telegram_id in settings.admin_ids or (uname and uname in allowed_usernames)
                ):
                    ids.add(int(u.telegram_id))
    except Exception as exc:
        logger.warning("DB adminlarini olishda xato: %s", exc)
    return ids


async def notify_admins_new_order(order_data: Dict[str, Any]) -> None:
    from pathlib import Path
    from aiogram.types import FSInputFile

    bot = get_bot()
    if bot is None:
        logger.info("BOT_TOKEN sozlanmagan — admin xabarnomasi o'tkazib yuborildi (Order #%s).", order_data.get("id"))
        return

    admin_ids = _get_all_admin_telegram_ids()
    if not admin_ids:
        logger.info("Adminlar ro'yxati bo'sh — admin xabarnomasi yuborilmadi (Order #%s).", order_data.get("id"))
        return

    items_lines = []
    for item in order_data.get("items", []):
        name = html.escape(str(item["product_name"]))
        size = html.escape(str(item["size"]))
        qty = item["quantity"]
        subtotal = format_uzs(int(item["subtotal"]))
        items_lines.append(f"• {name} ({size}) × {qty} = <b>{subtotal}</b>")

    username_line = f" (@{html.escape(order_data['username'])})" if order_data.get("username") else ""
    address = html.escape(order_data.get("delivery_address") or "Ko‘rsatilmagan")
    note = html.escape(order_data.get("note") or "Yo‘q")
    payment_label = PAYMENT_LABELS.get(order_data.get("payment_method", ""), "To‘lov")

    lat = order_data.get("latitude")
    lng = order_data.get("longitude")
    loc_line = (
        f"\n🗺 Xarita: https://maps.google.com/?q={lat},{lng}"
        if lat is not None and lng is not None
        else ""
    )

    text = (
        f"🆕 <b>Yangi buyurtma #{order_data['id']}</b>\n\n"
        f"👤 Mijoz: <b>{html.escape(str(order_data['customer_name']))}</b>{username_line}\n"
        f"📞 Telefon: <b>{html.escape(str(order_data['customer_phone']))}</b>\n"
        f"📍 Manzil: <b>{address}</b>{loc_line}\n"
        f"💳 To‘lov: {payment_label}\n"
        f"📝 Izoh: {note}\n"
        f"🕒 Vaqt: {order_data.get('created_at', '')}\n\n"
        f"<b>Mahsulotlar:</b>\n"
        + "\n".join(items_lines)
        + f"\n\n💰 <b>Jami: {format_uzs(int(order_data['total_amount']))}</b>"
    )

    receipt_file_path = order_data.get("receipt_file_path")
    has_receipt_file = bool(receipt_file_path and Path(receipt_file_path).exists())

    for admin_id in admin_ids:
        try:
            if has_receipt_file:
                await bot.send_photo(
                    chat_id=admin_id,
                    photo=FSInputFile(receipt_file_path),
                    caption=text,
                )
            else:
                await bot.send_message(chat_id=admin_id, text=text)
            if lat is not None and lng is not None:
                await bot.send_location(
                    chat_id=admin_id,
                    latitude=float(lat),
                    longitude=float(lng),
                )
        except Exception as exc:
            logger.warning("Adminga (%s) xabar yuborib bo'lmadi: %s", admin_id, exc)


async def notify_customer_order_status(
    customer_telegram_id: int,
    order_id: int,
    status: str,
    total_amount: int,
) -> None:
    bot = get_bot()
    if bot is None:
        logger.info("BOT_TOKEN sozlanmagan — mijoz xabarnomasi o'tkazib yuborildi (Order #%s).", order_id)
        return

    status_label = STATUS_LABELS.get(status, status)
    text = (
        f"📦 <b>Buyurtma #{order_id} holati yangilandi</b>\n\n"
        f"Holat: <b>{status_label}</b>\n"
        f"Summa: <b>{format_uzs(int(total_amount))}</b>\n\n"
        "<b>Sochiqchi Urgut</b> xizmatidan foydalanganingiz uchun rahmat!"
    )

    try:
        await bot.send_message(chat_id=customer_telegram_id, text=text)
    except Exception as exc:
        logger.warning("Mijozga (%s) xabar yuborib bo'lmadi: %s", customer_telegram_id, exc)


async def push_admin_keyboard_to_user(admin_telegram_id: int) -> None:
    bot = get_bot()
    if bot is None:
        return
    try:
        from bot.handlers import build_admin_reply_kb

        settings = get_settings()
        await bot.send_message(
            chat_id=admin_telegram_id,
            text="⚙️ <b>Admin menyusi faollashtirildi!</b>\nQuyidagi tugmalardan foydalaning:",
            reply_markup=build_admin_reply_kb(settings.webapp_url),
        )
    except Exception as exc:
        logger.warning("Admin tugmalarini (%s) yuborib bo'lmadi: %s", admin_telegram_id, exc)


def _clean_color_label(raw: Any) -> str:
    import re
    return re.sub(r"\s*#[0-9a-fA-F]{6}\b", "", str(raw or "")).strip()


def _build_product_channel_caption(product_data: Dict[str, Any], bot_username: str) -> str:
    """Build concise, clean channel post caption WITHOUT low_stock_threshold."""
    variants = list(product_data.get("variants") or [])
    colors: list[str] = []
    seen_colors: set[str] = set()
    size_price_map: dict[str, tuple[int, int]] = {}  # size -> (min_price, max_price)

    for v in variants:
        c = _clean_color_label(v.get("color"))
        if c and c.lower() not in seen_colors:
            seen_colors.add(c.lower())
            colors.append(c)
        sz = str(v.get("size") or "").strip()
        pr = int(v.get("price") or 0)
        if sz:
            if sz not in size_price_map:
                size_price_map[sz] = (pr, pr)
            else:
                lo, hi = size_price_map[sz]
                size_price_map[sz] = (min(lo, pr), max(hi, pr))

    size_items = list(size_price_map.items())
    shown_sizes = size_items[:7]
    extra_count = max(0, len(size_items) - 7)

    size_lines = []
    for sz, (lo, hi) in shown_sizes:
        price_txt = format_uzs(lo) if lo == hi else f"{format_uzs(lo)} dan"
        size_lines.append(f"• {html.escape(sz)} — <b>{price_txt}</b>")
    if extra_count > 0:
        size_lines.append(f"<i>… va yana {extra_count} ta razmeri bor</i>")

    color_line = f"🎨 Ranglar: {html.escape(', '.join(colors))}\n" if colors else ""
    sizes_block = "\n".join(size_lines)
    return (
        f"🆕 <b>{html.escape(str(product_data['name']))}</b>\n"
        f"{color_line}\n"
        f"{sizes_block}\n\n"
        f"🛍 Buyurtma: @{bot_username}"
    )


async def broadcast_new_product_to_channels(product_data: Dict[str, Any]) -> None:
    """Send newly created product photos, details, stock, and bot link to all active channels where the bot is admin."""
    from pathlib import Path
    from aiogram.types import BufferedInputFile, InlineKeyboardButton, InlineKeyboardMarkup, InputMediaPhoto
    from app.models import BotChannel, ChannelPost, StoredFile

    bot = get_bot()
    if bot is None:
        return

    settings = get_settings()
    bot_username = (settings.bot_username or "Sochiqchiurgutbot").lstrip("@")
    bot_link = f"https://t.me/{bot_username}"

    with SessionLocal() as db:
        channels = list(
            db.scalars(select(BotChannel).where(BotChannel.is_active.is_(True))).all()
        )
        if not channels:
            logger.info("Bot admin bo'lgan faol kanallar topilmadi — e'lon yuborilmadi.")
            return

        # Resolve image bytes (disk first, then PostgreSQL StoredFile)
        media_items: list[tuple[str, bytes]] = []
        for url in (product_data.get("images") or [])[:10]:
            if not url or not url.startswith("/uploads/"):
                continue
            fname = Path(url).name
            disk_path = settings.upload_path / fname
            if disk_path.exists() and disk_path.is_file():
                media_items.append((fname, disk_path.read_bytes()))
            else:
                sf = db.get(StoredFile, fname)
                if sf is not None and sf.data:
                    media_items.append((fname, sf.data))

    caption = _build_product_channel_caption(product_data, bot_username)
    kb = InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="🛍 Buyurtma berish", url=bot_link)]]
    )
    prod_id = product_data.get("id")

    for ch in channels:
        try:
            sent_msg_id = None
            has_photo = False
            if len(media_items) >= 2:
                group = [
                    InputMediaPhoto(
                        media=BufferedInputFile(raw, filename=fname),
                        caption=caption if idx == 0 else None,
                    )
                    for idx, (fname, raw) in enumerate(media_items)
                ]
                msgs = await bot.send_media_group(chat_id=ch.chat_id, media=group)
                if msgs:
                    sent_msg_id = msgs[0].message_id
                    has_photo = True
                await bot.send_message(
                    chat_id=ch.chat_id,
                    text=f"👆 <b>{html.escape(str(product_data['name']))}</b> — buyurtma uchun tugmani bosing:",
                    reply_markup=kb,
                )
            elif len(media_items) == 1:
                fname, raw = media_items[0]
                msg = await bot.send_photo(
                    chat_id=ch.chat_id,
                    photo=BufferedInputFile(raw, filename=fname),
                    caption=caption,
                    reply_markup=kb,
                )
                sent_msg_id = msg.message_id
                has_photo = True
            else:
                msg = await bot.send_message(
                    chat_id=ch.chat_id,
                    text=caption,
                    reply_markup=kb,
                )
                sent_msg_id = msg.message_id
                has_photo = False

            if prod_id and sent_msg_id:
                with SessionLocal() as db:
                    db.add(
                        ChannelPost(
                            product_id=int(prod_id),
                            chat_id=ch.chat_id,
                            message_id=int(sent_msg_id),
                            has_photo=has_photo,
                        )
                    )
                    db.commit()
        except Exception as exc:
            logger.warning("Kanalga (%s) mahsulot yuborib bo'lmadi: %s", ch.chat_id, exc)


async def update_product_channel_posts(product_id: int) -> None:
    """Edit existing channel posts for a product so stock counts stay synced with bot orders & restocks."""
    from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
    from sqlalchemy.orm import selectinload
    from app.models import ChannelPost, Product

    bot = get_bot()
    if bot is None:
        return

    settings = get_settings()
    bot_username = (settings.bot_username or "Sochiqchiurgutbot").lstrip("@")
    bot_link = f"https://t.me/{bot_username}"
    kb = InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="🛍 Buyurtma berish", url=bot_link)]]
    )

    with SessionLocal() as db:
        posts = list(
            db.scalars(select(ChannelPost).where(ChannelPost.product_id == product_id)).all()
        )
        if not posts:
            return
        product = db.scalar(
            select(Product)
            .options(selectinload(Product.variants))
            .where(Product.id == product_id)
        )
        if product is None:
            return
        product_data = {
            "id": product.id,
            "name": product.name,
            "category": product.category,
            "description": product.description,
            "variants": [
                {"size": v.size, "color": v.color, "price": v.price, "stock": v.stock}
                for v in product.variants
            ],
        }

    caption = _build_product_channel_caption(product_data, bot_username)
    for post in posts:
        try:
            if post.has_photo:
                await bot.edit_message_caption(
                    chat_id=post.chat_id,
                    message_id=post.message_id,
                    caption=caption,
                    reply_markup=kb,
                )
            else:
                await bot.edit_message_text(
                    chat_id=post.chat_id,
                    message_id=post.message_id,
                    text=caption,
                    reply_markup=kb,
                )
        except Exception as exc:
            # Ignore "message is not modified" or deleted channel posts
            if "message is not modified" not in str(exc).lower():
                logger.warning(
                    "Kanal postini tahrirlab bo'lmadi (chat=%s, msg=%s): %s",
                    post.chat_id,
                    post.message_id,
                    exc,
                )


async def announce_restock_to_channels(
    product_id: int,
    product_name: str,
    restocked_lines: list[str],
) -> None:
    """Reply to the original channel post with product photo announcing that previously out-of-stock sizes are back in stock."""
    from pathlib import Path
    from aiogram.types import BufferedInputFile, InlineKeyboardButton, InlineKeyboardMarkup
    from sqlalchemy.orm import selectinload
    from app.models import BotChannel, ChannelPost, Product, StoredFile

    bot = get_bot()
    if bot is None:
        return

    settings = get_settings()
    bot_username = (settings.bot_username or "Sochiqchiurgutbot").lstrip("@")
    bot_link = f"https://t.me/{bot_username}"
    kb = InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="🛍 Buyurtma berish", url=bot_link)]]
    )

    text = (
        f"✅ <b>Qayta keldi!</b>\n\n"
        f"🧺 <b>{html.escape(product_name)}</b> — avval qolmagan edi, endi buyurtma berishingiz mumkin:\n\n"
        + "\n".join(restocked_lines)
        + f"\n\n🛍 Buyurtma berish: @{bot_username}"
    )

    photo_item: tuple[str, bytes] | None = None
    with SessionLocal() as db:
        product = db.scalar(
            select(Product)
            .options(selectinload(Product.image_rows))
            .where(Product.id == product_id)
        )
        if product is not None:
            img_urls = [r.image_url for r in sorted(product.image_rows, key=lambda x: x.sort_order) if r.image_url]
            if not img_urls and product.image_url:
                img_urls = [product.image_url]
            for url in img_urls:
                if not url.startswith("/uploads/"):
                    continue
                fname = Path(url).name
                disk_path = settings.upload_path / fname
                if disk_path.exists() and disk_path.is_file():
                    photo_item = (fname, disk_path.read_bytes())
                    break
                sf = db.get(StoredFile, fname)
                if sf is not None and sf.data:
                    photo_item = (fname, sf.data)
                    break

        posts = list(
            db.scalars(
                select(ChannelPost)
                .where(ChannelPost.product_id == product_id)
                .order_by(ChannelPost.created_at.desc())
            ).all()
        )
        # Keep latest post per channel
        latest_by_chat: dict[int, ChannelPost] = {}
        for p in posts:
            if p.chat_id not in latest_by_chat:
                latest_by_chat[p.chat_id] = p
        active_channels = list(
            db.scalars(select(BotChannel).where(BotChannel.is_active.is_(True))).all()
        )

    for ch in active_channels:
        prev_post = latest_by_chat.get(ch.chat_id)
        reply_id = prev_post.message_id if prev_post else None
        try:
            if photo_item is not None:
                fname, raw = photo_item
                await bot.send_photo(
                    chat_id=ch.chat_id,
                    photo=BufferedInputFile(raw, filename=fname),
                    caption=text,
                    reply_to_message_id=reply_id,
                    reply_markup=kb,
                )
            else:
                await bot.send_message(
                    chat_id=ch.chat_id,
                    text=text,
                    reply_to_message_id=reply_id,
                    reply_markup=kb,
                )
        except Exception as exc:
            logger.warning("Restock e'loni kanalga (%s) yuborilmadi: %s", ch.chat_id, exc)


async def notify_low_stock_to_admins(product_name: str, size: str, remaining: int) -> None:
    bot = get_bot()
    if bot is None:
        return
    admin_ids = _get_all_admin_telegram_ids()
    if not admin_ids:
        return
    icon = "🔴" if remaining <= 0 else "⚠️"
    status_txt = "TUGAGAN (0 dona)!" if remaining <= 0 else f"kam qoldi: <b>{remaining} dona</b>"
    text = (
        f"{icon} <b>Ombor ogohlantirishi</b>\n\n"
        f"🧺 <b>{html.escape(product_name)}</b> ({html.escape(size)})\n"
        f"Holat: {status_txt}"
    )
    for admin_id in admin_ids:
        try:
            await bot.send_message(chat_id=admin_id, text=text)
        except Exception as exc:
            logger.warning("Low-stock alert (%s) yuborilmadi: %s", admin_id, exc)


async def notify_users_product_restocked(product_id: int, product_name: str, summary: str) -> None:
    from app.models import StockAlert

    bot = get_bot()
    if bot is None:
        return
    settings = get_settings()
    bot_username = (settings.bot_username or "Sochiqchiurgutbot").lstrip("@")
    with SessionLocal() as db:
        alerts = list(
            db.scalars(select(StockAlert).where(StockAlert.product_id == product_id)).all()
        )
        if not alerts:
            return
        user_ids = [a.user_id for a in alerts]
        users = list(db.scalars(select(User).where(User.id.in_(user_ids))).all())
        tg_ids = [u.telegram_id for u in users if u.telegram_id and u.telegram_id > 0]
        for a in alerts:
            db.delete(a)
        db.commit()

    text = (
        f"🎉 <b>Mahsulot qayta keldi!</b>\n\n"
        f"🧺 <b>{html.escape(product_name)}</b>\n"
        f"{html.escape(summary)}\n\n"
        f"🛍 Buyurtma berish: @{bot_username}"
    )
    for tg_id in tg_ids:
        try:
            await bot.send_message(chat_id=tg_id, text=text)
        except Exception as exc:
            logger.warning("Restock alert (%s) yuborilmadi: %s", tg_id, exc)


async def notify_customer_order_note(customer_telegram_id: int, order_id: int, admin_note: str) -> None:
    bot = get_bot()
    if bot is None or not customer_telegram_id:
        return
    text = (
        f"📝 <b>Buyurtma #{order_id} bo‘yicha xabar</b>\n\n"
        f"{html.escape(admin_note)}\n\n"
        "<b>Sochiqchi Urgut</b>"
    )
    try:
        await bot.send_message(chat_id=customer_telegram_id, text=text)
    except Exception as exc:
        logger.warning("Order note (%s) yuborilmadi: %s", customer_telegram_id, exc)


async def send_direct_message_to_customer(customer_telegram_id: int, message_text: str) -> bool:
    bot = get_bot()
    if bot is None or not customer_telegram_id:
        return False
    text = f"✉️ <b>Sochiqchi Urgut dan xabar:</b>\n\n{html.escape(message_text)}"
    try:
        await bot.send_message(chat_id=customer_telegram_id, text=text)
        return True
    except Exception as exc:
        logger.warning("Mijozga (%s) shaxsiy xabar yuborilmadi: %s", customer_telegram_id, exc)
        return False


async def notify_customer_order_edited(
    customer_telegram_id: int,
    order_id: int,
    reason: str,
    changes_text: str,
    total_amount: int,
) -> None:
    bot = get_bot()
    if bot is None or not customer_telegram_id:
        return
    text = (
        f"✏️ <b>Buyurtma #{order_id} tahrirlandi</b>\n\n"
        f"📌 <b>Sabab:</b> {html.escape(reason)}\n"
        + (f"🔄 <b>O‘zgarishlar:</b>\n{html.escape(changes_text)}\n" if changes_text else "")
        + f"\n💰 <b>Yangi jami: {format_uzs(int(total_amount))}</b>\n\n"
        "<b>Sochiqchi Urgut</b>"
    )
    try:
        await bot.send_message(chat_id=customer_telegram_id, text=text)
    except Exception as exc:
        logger.warning("Buyurtma tahriri xabari (%s) yuborilmadi: %s", customer_telegram_id, exc)


async def send_daily_pdf_report_to_admins() -> int:
    """Generate today's structured PDF report and send it to every admin via Telegram."""
    from datetime import datetime, timedelta, timezone
    from aiogram.types import BufferedInputFile
    from app.pdf_reports import generate_daily_report_pdf

    bot = get_bot()
    if bot is None:
        return 0
    admin_ids = _get_all_admin_telegram_ids()
    if not admin_ids:
        return 0

    try:
        with SessionLocal() as db:
            pdf_bytes = generate_daily_report_pdf(db)
    except Exception as exc:
        logger.exception("Kunlik PDF hisobot yaratishda xato: %s", exc)
        return 0

    date_str = datetime.now(timezone(timedelta(hours=5))).strftime("%Y-%m-%d")
    filename = f"Sochiqchi_Urgut_kunlik_{date_str}.pdf"
    caption = (
        f"📊 <b>Kunlik PDF hisobot ({date_str})</b>\n"
        "Bugungi tushum, buyurtmalar, ombor qoldig‘i, mijozlar va harakatlar tarixi."
    )
    sent = 0
    for admin_id in admin_ids:
        try:
            await bot.send_document(
                chat_id=admin_id,
                document=BufferedInputFile(pdf_bytes, filename=filename),
                caption=caption,
            )
            sent += 1
        except Exception as exc:
            logger.warning("Kunlik PDF (%s) yuborilmadi: %s", admin_id, exc)
    return sent


async def dispatch_reminder(title: str, message_text: str, target: str) -> tuple[int, int]:
    """Send a scheduled or manual reminder to admins, customers, or both."""
    bot = get_bot()
    if bot is None:
        return (0, 0)

    admin_ids = _get_all_admin_telegram_ids()
    recipient_ids: Set[int] = set()
    if target in ("admins", "both"):
        recipient_ids.update(admin_ids)
    if target in ("customers", "both"):
        with SessionLocal() as db:
            users = list(db.scalars(select(User)).all())
            for u in users:
                if u.telegram_id and u.telegram_id > 0:
                    if target == "customers" and u.telegram_id in admin_ids:
                        continue
                    recipient_ids.add(int(u.telegram_id))

    text = f"⏰ <b>{html.escape(title)}</b>\n\n{html.escape(message_text)}"
    sent = 0
    failed = 0
    for chat_id in recipient_ids:
        try:
            await bot.send_message(chat_id=chat_id, text=text)
            sent += 1
        except Exception as exc:
            failed += 1
            logger.warning("Eslatma (%s) yuborilmadi: %s", chat_id, exc)
    return (sent, failed)


async def send_order_receipt_pdf_to_user(telegram_id: int, order_id: int) -> None:
    """Send the QR-coded receipt IMAGE (PNG) combined with full order details in ONE single Telegram message."""
    from aiogram.types import BufferedInputFile
    from sqlalchemy.orm import selectinload
    from app.models import Order
    from app.pdf_reports import generate_order_receipt_png

    bot = get_bot()
    if bot is None or not telegram_id or telegram_id <= 0:
        return
    try:
        with SessionLocal() as db:
            order = db.scalar(
                select(Order).options(selectinload(Order.items)).where(Order.id == order_id)
            )
            if order is None:
                return
            png_bytes = generate_order_receipt_png(order)
            items_lines = [
                f"• {html.escape(it.product_name)} ({html.escape(it.size)}) × {it.quantity} = <b>{format_uzs(int(it.subtotal))}</b>"
                for it in (order.items or [])
            ]
            pay_label = PAYMENT_LABELS.get(order.payment_method, order.payment_method)
            caption = (
                f"🧾 <b>Buyurtma #{order.id} — qabul qilindi!</b>\n\n"
                f"👤 Mijoz: <b>{html.escape(order.customer_name)}</b>\n"
                f"📞 Tel: <b>{html.escape(order.customer_phone)}</b>\n"
                f"📍 Manzil: <b>{html.escape(order.delivery_address or '-')}</b>\n"
                f"💳 To‘lov: {pay_label}\n\n"
                f"<b>Mahsulotlar:</b>\n"
                + "\n".join(items_lines)
                + f"\n\n💰 <b>Jami: {format_uzs(int(order.total_amount))}</b>\n\n"
                "Sochiqchi Urgut — xaridingiz uchun rahmat!"
            )
        await bot.send_photo(
            chat_id=telegram_id,
            photo=BufferedInputFile(png_bytes, filename=f"Sochiqchi_chek_{order_id}.png"),
            caption=caption[:1020],
        )
    except Exception as exc:
        logger.warning("Buyurtma cheki rasmi (%s, #%s) yuborilmadi: %s", telegram_id, order_id, exc)
