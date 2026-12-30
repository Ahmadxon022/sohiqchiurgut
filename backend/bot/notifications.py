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
