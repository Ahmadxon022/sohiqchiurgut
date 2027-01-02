import html
import hmac
import logging
import uuid
from pathlib import Path

from aiogram import F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    FSInputFile,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
    WebAppInfo,
)
from sqlalchemy import func, select
from sqlalchemy.orm import selectinload

from app.config import get_settings
from app.database import SessionLocal
from app.models import Order, OrderItem, OrderStatus, Product, ProductVariant, User, UserRole
from bot.notifications import (
    PAYMENT_LABELS,
    STATUS_LABELS,
    format_uzs,
    notify_admins_new_order,
    notify_customer_order_status,
)

logger = logging.getLogger(__name__)
router = Router()


class RegisterState(StatesGroup):
    full_name = State()
    phone = State()


class OrderState(StatesGroup):
    choosing_product = State()
    choosing_variant = State()
    choosing_qty = State()
    entering_address = State()
    choosing_payment = State()
    waiting_receipt = State()


class AdminLoginState(StatesGroup):
    waiting_password = State()


# ---------- Helpers ----------
def _is_user_admin(telegram_id: int, username: str | None = None) -> bool:
    settings = get_settings()
    if telegram_id in settings.admin_ids:
        return True
    if username and username.strip().lstrip("@").lower() in settings.allowed_admin_usernames:
        return True
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.telegram_id == telegram_id))
        if user and user.username:
            return user.username.strip().lstrip("@").lower() in settings.allowed_admin_usernames
    return False


def _resolve_image_path(image_url: str | None) -> Path | None:
    if not image_url or not image_url.startswith("/uploads/"):
        return None
    settings = get_settings()
    candidate = settings.upload_path / Path(image_url).name
    return candidate if candidate.exists() and candidate.is_file() else None


def _make_admin_webapp_url(webapp_url: str, telegram_id: int | None) -> str:
    if not webapp_url.startswith("https://") or not telegram_id:
        return webapp_url
    try:
        from app.auth import create_signed_token

        settings = get_settings()
        with SessionLocal() as db:
            u = db.scalar(select(User).where(User.telegram_id == telegram_id))
            if u is None:
                return webapp_url
            token = create_signed_token({"role": UserRole.ADMIN.value, "uid": u.id}, settings)
        sep = "&" if "?" in webapp_url else "?"
        return f"{webapp_url}{sep}adm_t={token}"
    except Exception:
        return webapp_url


# ---------- Keyboards (Strict Customer vs Admin Separation) ----------
def build_customer_reply_kb(webapp_url: str) -> ReplyKeyboardMarkup:
    rows = []
    if webapp_url.startswith("https://"):
        rows.append(
            [KeyboardButton(text="🛍 Mini App ni ochish", web_app=WebAppInfo(url=webapp_url))]
        )
    rows.extend(
        [
            [
                KeyboardButton(text="🧺 Mahsulotlar"),
                KeyboardButton(text="🛒 Buyurtma berish"),
            ],
            [
                KeyboardButton(text="📝 Ro‘yxatdan o‘tish"),
                KeyboardButton(text="📦 Buyurtmalarim"),
            ],
        ]
    )
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True, is_persistent=True)


def build_admin_reply_kb(webapp_url: str, telegram_id: int | None = None) -> ReplyKeyboardMarkup:
    rows = []
    if webapp_url.startswith("https://"):
        admin_url = _make_admin_webapp_url(webapp_url, telegram_id)
        rows.append(
            [KeyboardButton(text="⚙️ Mini App Admin", web_app=WebAppInfo(url=admin_url))]
        )
    rows.extend(
        [
            [
                KeyboardButton(text="📦 Buyurtmalar"),
                KeyboardButton(text="🧺 Mahsulotlar"),
            ],
            [
                KeyboardButton(text="👥 Mijozlar"),
                KeyboardButton(text="📊 Statistika"),
            ],
        ]
    )
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True, is_persistent=True)


def build_user_reply_kb(telegram_id: int) -> ReplyKeyboardMarkup:
    url = get_settings().webapp_url
    if _is_user_admin(telegram_id):
        return build_admin_reply_kb(url, telegram_id)
    return build_customer_reply_kb(url)


def build_webapp_inline_kb(webapp_url: str, is_admin: bool = False, telegram_id: int | None = None) -> InlineKeyboardMarkup:
    label = "⚙️ Admin Panel (Mini App)" if is_admin else "🛍 Katalog va Buyurtma (Mini App)"
    target_url = _make_admin_webapp_url(webapp_url, telegram_id) if is_admin else webapp_url
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text=label, web_app=WebAppInfo(url=target_url))]]
    )


def build_contact_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="📱 Telefon raqamni yuborish", request_contact=True)],
            [KeyboardButton(text="❌ Bekor qilish")],
        ],
        resize_keyboard=True,
        one_time_keyboard=True,
    )


def build_cancel_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="❌ Bekor qilish")]],
        resize_keyboard=True,
        one_time_keyboard=True,
    )


def build_location_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="📍 Joylashuvni yuborish", request_location=True)],
            [KeyboardButton(text="❌ Bekor qilish")],
        ],
        resize_keyboard=True,
        one_time_keyboard=True,
    )


def build_admin_menu_kb() -> InlineKeyboardMarkup:
    settings = get_settings()
    rows = [
        [
            InlineKeyboardButton(text="📊 Statistika", callback_data="adm:stats"),
            InlineKeyboardButton(text="📦 Buyurtmalar", callback_data="adm:orders"),
        ],
        [
            InlineKeyboardButton(text="👥 Mijozlar", callback_data="adm:customers"),
            InlineKeyboardButton(text="🧺 Mahsulotlar", callback_data="adm:products"),
        ],
    ]
    if settings.webapp_url.startswith("https://"):
        rows.append(
            [InlineKeyboardButton(text="⚙️ Mini App Admin Panel", web_app=WebAppInfo(url=settings.webapp_url))]
        )
    return InlineKeyboardMarkup(inline_keyboard=rows)


# ---------- /start, /help, /id, Cancel ----------
@router.message(F.text == "❌ Bekor qilish")
async def cancel_flow(message: Message, state: FSMContext) -> None:
    await state.clear()
    tg_id = message.from_user.id if message.from_user else 0
    await message.answer(
        "Amal bekor qilindi.",
        reply_markup=build_user_reply_kb(tg_id),
    )


@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext) -> None:
    await state.clear()
    settings = get_settings()
    tg_user = message.from_user
    if tg_user is None:
        return

    full_name = f"{tg_user.first_name or ''} {tg_user.last_name or ''}".strip() or f"User {tg_user.id}"
    is_admin = _is_user_admin(tg_user.id, tg_user.username)
    role_val = UserRole.ADMIN.value if is_admin else UserRole.CUSTOMER.value

    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.telegram_id == tg_user.id))
        if user is None:
            user = User(
                telegram_id=tg_user.id,
                username=tg_user.username,
                full_name=full_name,
                role=role_val,
                is_registered=False,
            )
            db.add(user)
            db.commit()
        else:
            user.username = tg_user.username
            user.role = role_val
            if not user.full_name:
                user.full_name = full_name
            db.commit()

    is_https = settings.webapp_url.startswith("https://")

    if is_admin:
        text = (
            f"Assalomu alaykum, <b>{html.escape(full_name)}</b>! ⚙️\n\n"
            "Siz <b>Admin</b> sifatida kirgansiz. Quyidagi tugmalar orqali "
            "buyurtmalar, mahsulotlar, mijozlar va statistikani boshqarishingiz mumkin."
        )
        if is_https:
            await message.answer(
                text,
                reply_markup=build_webapp_inline_kb(settings.webapp_url, is_admin=True, telegram_id=tg_user.id),
            )
        else:
            await message.answer(text)
        await message.answer("Admin menyusi:", reply_markup=build_admin_reply_kb(settings.webapp_url, tg_user.id))
    else:
        text = (
            f"Assalomu alaykum, <b>{html.escape(full_name)}</b>! 👋\n\n"
            "<b>Sochiqchi Urgut</b> — sifatli sochiqlar onlayn katalogi va buyurtma botiga xush kelibsiz!\n\n"
            "• <b>🛍 Mini App</b> — zamonaviy ilova orqali ko‘rish va buyurtma berish\n"
            "• <b>🧺 Mahsulotlar / 🛒 Buyurtma berish</b> — bot tugmalari orqali buyurtma berish\n"
            "• <b>📝 Ro‘yxatdan o‘tish</b> — ism va telefon raqamni saqlash\n"
            "• <b>🔐 Admin Panel</b> — admin uchun (parol bilan)"
        )
        if is_https:
            await message.answer(text, reply_markup=build_webapp_inline_kb(settings.webapp_url, is_admin=False))
        else:
            await message.answer(text)
        await message.answer("Asosiy menyu:", reply_markup=build_customer_reply_kb(settings.webapp_url))


@router.message(Command("id"))
async def cmd_id(message: Message) -> None:
    if message.from_user is None:
        return
    await message.answer(f"Sizning Telegram ID: <code>{message.from_user.id}</code>")


@router.message(Command("help"))
async def cmd_help(message: Message) -> None:
    await message.answer(
        "<b>Sochiqchi Urgut bot buyruqlari:</b>\n"
        "/start — Asosiy menyu va Mini App tugmasi\n"
        "/admin — Admin Panelga kirish\n"
        "/id — Telegram ID raqamingizni bilish\n"
        "/help — Yordam"
    )


# ---------- Admin Direct Reply Buttons ----------
@router.message(F.text == "📦 Buyurtmalar")
async def admin_orders_reply_btn(message: Message) -> None:
    if not message.from_user or not _is_user_admin(message.from_user.id):
        return
    await _send_admin_orders(message)


@router.message(F.text == "👥 Mijozlar")
async def admin_customers_reply_btn(message: Message) -> None:
    if not message.from_user or not _is_user_admin(message.from_user.id):
        return
    await _send_admin_customers(message)


@router.message(F.text == "📊 Statistika")
async def admin_stats_reply_btn(message: Message) -> None:
    if not message.from_user or not _is_user_admin(message.from_user.id):
        return
    await _send_admin_stats(message)


# ---------- Registration Flow (Customers Only) ----------
@router.message(F.text == "📝 Ro‘yxatdan o‘tish")
async def start_register(message: Message, state: FSMContext) -> None:
    if message.from_user and _is_user_admin(message.from_user.id):
        await message.answer(
            "Siz Admin sifatida kirgansiz. Admin menyusi:",
            reply_markup=build_admin_reply_kb(get_settings().webapp_url),
        )
        return
    await state.set_state(RegisterState.full_name)
    await message.answer(
        "📝 <b>Ro‘yxatdan o‘tish</b>\n\nIsm-familiyangizni kiriting:",
        reply_markup=build_cancel_kb(),
    )


@router.message(RegisterState.full_name, F.text)
async def register_name(message: Message, state: FSMContext) -> None:
    name = (message.text or "").strip()
    if len(name) < 2:
        await message.answer("Iltimos, kamida 2 ta harfdan iborat ism-familiya kiriting:")
        return
    await state.update_data(full_name=name)
    await state.set_state(RegisterState.phone)
    await message.answer(
        f"Rahmat, <b>{html.escape(name)}</b>!\nEndi telefon raqamingizni yuboring (tugma orqali yoki yozib):",
        reply_markup=build_contact_kb(),
    )


@router.message(RegisterState.phone, F.contact)
async def register_phone_contact(message: Message, state: FSMContext) -> None:
    contact = message.contact
    tg_user = message.from_user
    if tg_user is None or contact is None:
        return
    data = await state.get_data()
    full_name = data.get("full_name") or f"{tg_user.first_name or ''} {tg_user.last_name or ''}".strip()
    await _save_registration(message, state, tg_user, full_name, contact.phone_number)


@router.message(RegisterState.phone, F.text)
async def register_phone_text(message: Message, state: FSMContext) -> None:
    tg_user = message.from_user
    if tg_user is None:
        return
    phone = (message.text or "").strip()
    if len(phone) < 7:
        await message.answer("Iltimos, to‘g‘ri telefon raqam kiriting (masalan: +998901234567):")
        return
    data = await state.get_data()
    full_name = data.get("full_name") or f"{tg_user.first_name or ''} {tg_user.last_name or ''}".strip()
    await _save_registration(message, state, tg_user, full_name, phone)


async def _save_registration(message: Message, state: FSMContext, tg_user, full_name: str, phone: str) -> None:
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.telegram_id == tg_user.id))
        if user is None:
            user = User(
                telegram_id=tg_user.id,
                username=tg_user.username,
                full_name=full_name,
                phone=phone,
                role=UserRole.CUSTOMER.value,
                is_registered=True,
            )
            db.add(user)
        else:
            user.full_name = full_name
            user.phone = phone
            user.username = tg_user.username
            user.is_registered = True
        db.commit()

    await state.clear()
    await message.answer(
        f"✅ <b>Ro‘yxatdan o‘tish yakunlandi!</b>\n\n"
        f"👤 Ism: <b>{html.escape(full_name)}</b>\n"
        f"📞 Telefon: <b>{html.escape(phone)}</b>",
        reply_markup=build_user_reply_kb(tg_user.id),
    )


@router.message(F.contact)
async def handle_standalone_contact(message: Message) -> None:
    tg_user = message.from_user
    contact = message.contact
    if tg_user is None or contact is None:
        return
    full_name = f"{contact.first_name or tg_user.first_name or ''} {contact.last_name or tg_user.last_name or ''}".strip()
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.telegram_id == tg_user.id))
        if user is None:
            user = User(
                telegram_id=tg_user.id,
                username=tg_user.username,
                full_name=full_name or f"User {tg_user.id}",
                phone=contact.phone_number,
                role=UserRole.CUSTOMER.value,
                is_registered=True,
            )
            db.add(user)
        else:
            user.phone = contact.phone_number
            user.is_registered = True
        db.commit()
    await message.answer(
        f"✅ Telefon raqamingiz saqlandi: <b>{html.escape(contact.phone_number)}</b>",
        reply_markup=build_user_reply_kb(tg_user.id),
    )


# ---------- Products & Order Flow (With Product Photos!) ----------
@router.message(F.text.in_({"🧺 Mahsulotlar", "🛒 Buyurtma berish"}))
async def handle_products_or_order(message: Message, state: FSMContext) -> None:
    tg_user = message.from_user
    if tg_user is None:
        return

    # If Admin clicks "🧺 Mahsulotlar", show Admin products view (WITH photos!)
    if _is_user_admin(tg_user.id):
        await _send_admin_products(message)
        return

    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.telegram_id == tg_user.id))
        if message.text == "🛒 Buyurtma berish" and (user is None or not user.is_registered or not user.phone):
            await state.set_state(RegisterState.full_name)
            await message.answer(
                "Buyurtma berishdan oldin ro‘yxatdan o‘ting.\nIsm-familiyangizni kiriting:",
                reply_markup=build_cancel_kb(),
            )
            return

        products = list(
            db.scalars(
                select(Product)
                .options(selectinload(Product.variants))
                .where(Product.is_active.is_(True))
                .order_by(Product.created_at.desc())
            ).unique().all()
        )

    if not products:
        await message.answer("Hozircha faol mahsulotlar mavjud emas.")
        return

    kb_rows = [
        [InlineKeyboardButton(text=f"🧺 {p.name}", callback_data=f"ord:prod:{p.id}")]
        for p in products
    ]
    kb_rows.append([InlineKeyboardButton(text="❌ Bekor qilish", callback_data="ord:cancel")])

    await state.set_state(OrderState.choosing_product)
    await message.answer(
        "🧺 <b>Mahsulotni tanlang:</b>",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=kb_rows),
    )


@router.callback_query(F.data == "ord:cancel")
async def order_cancel_cb(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    try:
        await callback.message.delete()
    except Exception:
        pass
    await callback.message.answer(
        "Buyurtma bekor qilindi.",
        reply_markup=build_user_reply_kb(callback.from_user.id),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("ord:prod:"))
async def order_pick_product(callback: CallbackQuery, state: FSMContext) -> None:
    prod_id = int(callback.data.split(":")[2])
    with SessionLocal() as db:
        product = db.scalar(
            select(Product)
            .options(selectinload(Product.variants))
            .where(Product.id == prod_id, Product.is_active.is_(True))
        )
        if product is None:
            await callback.answer("Mahsulot topilmadi", show_alert=True)
            return
        variants = [v for v in product.variants if v.is_available]
        prod_name = product.name
        prod_desc = product.description
        img_path = _resolve_image_path(product.image_url)

    if not variants:
        await callback.answer("Mavjud razmer yo‘q", show_alert=True)
        return

    await state.update_data(product_id=prod_id, product_name=prod_name)
    await state.set_state(OrderState.choosing_variant)

    kb_rows = [
        [
            InlineKeyboardButton(
                text=f"{v.size} — {format_uzs(v.price)}",
                callback_data=f"ord:var:{v.id}",
            )
        ]
        for v in variants
    ]
    kb_rows.append([InlineKeyboardButton(text="❌ Bekor qilish", callback_data="ord:cancel")])
    kb = InlineKeyboardMarkup(inline_keyboard=kb_rows)
    caption = (
        f"<b>{html.escape(prod_name)}</b>\n"
        f"{html.escape(prod_desc)}\n\n"
        "📐 <b>Razmerni tanlang:</b>"
    )

    if img_path is not None:
        try:
            await callback.message.answer_photo(
                photo=FSInputFile(str(img_path)),
                caption=caption,
                reply_markup=kb,
            )
        except Exception as exc:
            logger.warning("Mahsulot rasmini yuborib bo'lmadi: %s", exc)
            await callback.message.answer(caption, reply_markup=kb)
    else:
        await callback.message.answer(caption, reply_markup=kb)

    await callback.answer()


@router.callback_query(F.data.startswith("ord:var:"))
async def order_pick_variant(callback: CallbackQuery, state: FSMContext) -> None:
    var_id = int(callback.data.split(":")[2])
    with SessionLocal() as db:
        variant = db.scalar(
            select(ProductVariant).where(
                ProductVariant.id == var_id, ProductVariant.is_available.is_(True)
            )
        )
        if variant is None:
            await callback.answer("Razmer topilmadi", show_alert=True)
            return
        size = variant.size
        price = variant.price

    data = await state.get_data()
    await state.update_data(variant_id=var_id, size=size, price=price)
    await state.set_state(OrderState.choosing_qty)

    qty_kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text=str(q), callback_data=f"ord:qty:{q}")
                for q in (1, 2, 3, 5, 10)
            ],
            [InlineKeyboardButton(text="❌ Bekor qilish", callback_data="ord:cancel")],
        ]
    )
    await callback.message.answer(
        f"<b>{html.escape(data.get('product_name', ''))}</b>\n"
        f"Razmer: <b>{html.escape(size)}</b> ({format_uzs(price)})\n\n"
        "🔢 <b>Miqdorni tanlang:</b>",
        reply_markup=qty_kb,
    )
    await callback.answer()


@router.callback_query(F.data.startswith("ord:qty:"))
async def order_pick_qty(callback: CallbackQuery, state: FSMContext) -> None:
    tg_user = callback.from_user
    if tg_user is None:
        return

    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.telegram_id == tg_user.id))
        registered = bool(user and user.is_registered and user.phone)

    if not registered:
        await callback.answer("Avval ro‘yxatdan o‘ting!", show_alert=True)
        await state.set_state(RegisterState.full_name)
        await callback.message.answer(
            "Buyurtmani yakunlash uchun avval ism-familiyangizni kiriting:",
            reply_markup=build_cancel_kb(),
        )
        return

    qty = int(callback.data.split(":")[2])
    data = await state.get_data()
    total = int(data["price"]) * qty
    await state.update_data(qty=qty, total=total)
    await state.set_state(OrderState.entering_address)

    await callback.message.answer(
        f"<b>{html.escape(data['product_name'])}</b> ({html.escape(data['size'])}) × {qty}\n"
        f"💰 Jami: <b>{format_uzs(total)}</b>\n\n"
        "📍 <b>Yetkazib berish joyini yuboring</b> (tugma orqali lokatsiya yoki manzilni yozing):",
        reply_markup=build_location_kb(),
    )
    await callback.answer()


@router.message(OrderState.entering_address, F.location)
async def order_enter_location(message: Message, state: FSMContext) -> None:
    loc = message.location
    if loc is None:
        return
    lat, lng = float(loc.latitude), float(loc.longitude)
    address = f"Lokatsiya ({lat:.5f}, {lng:.5f})"
    await state.update_data(delivery_address=address, latitude=lat, longitude=lng)
    await state.set_state(OrderState.choosing_payment)
    data = await state.get_data()

    pay_kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="💵 Naqd to‘lov", callback_data="ord:pay:naqd"),
                InlineKeyboardButton(text="💳 Karta orqali", callback_data="ord:pay:karta"),
            ],
            [InlineKeyboardButton(text="❌ Bekor qilish", callback_data="ord:cancel")],
        ]
    )
    await message.answer(
        f"📍 Joylashuv qabul qilindi: <b>{html.escape(address)}</b>\n"
        f"💰 Jami summa: <b>{format_uzs(int(data['total']))}</b>\n\n"
        "To‘lov turini tanlang:",
        reply_markup=pay_kb,
    )


@router.message(OrderState.entering_address, F.text)
async def order_enter_address(message: Message, state: FSMContext) -> None:
    address = (message.text or "").strip()
    if len(address) < 3:
        await message.answer("Iltimos, to‘liq yetkazib berish manzilini kiriting:")
        return

    await state.update_data(delivery_address=address)
    await state.set_state(OrderState.choosing_payment)
    data = await state.get_data()

    pay_kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="💵 Naqd to‘lov", callback_data="ord:pay:naqd"),
                InlineKeyboardButton(text="💳 Karta orqali", callback_data="ord:pay:karta"),
            ],
            [InlineKeyboardButton(text="❌ Bekor qilish", callback_data="ord:cancel")],
        ]
    )
    await message.answer(
        f"📍 Manzil: <b>{html.escape(address)}</b>\n"
        f"💰 Jami summa: <b>{format_uzs(int(data['total']))}</b>\n\n"
        "To‘lov turini tanlang:",
        reply_markup=pay_kb,
    )


@router.callback_query(F.data == "ord:pay:naqd")
async def order_pay_cash(callback: CallbackQuery, state: FSMContext) -> None:
    await _finalize_bot_order(callback.message, callback.from_user, state, "naqd", None, None)
    await callback.answer("Buyurtma yuborildi!")


@router.callback_query(F.data == "ord:pay:karta")
async def order_pay_card(callback: CallbackQuery, state: FSMContext) -> None:
    from app.models import AppSetting

    settings = get_settings()
    with SessionLocal() as db:
        card_row = db.get(AppSetting, "admin_card_number")
        holder_row = db.get(AppSetting, "admin_card_holder")
        card_num = (card_row.value if card_row and card_row.value else settings.admin_card_number) or "8600 0000 0000 0000"
        card_holder = (holder_row.value if holder_row and holder_row.value else settings.admin_card_holder) or "Sochiqchi Urgut"
    data = await state.get_data()

    await state.set_state(OrderState.waiting_receipt)
    await callback.message.answer(
        "💳 <b>Karta orqali to‘lov</b>\n\n"
        f"Karta raqami: <code>{html.escape(card_num)}</code>\n"
        f"Karta egasi: <b>{html.escape(card_holder)}</b>\n"
        f"To‘lov summasi: <b>{format_uzs(int(data.get('total', 0)))}</b>\n\n"
        "📸 To‘lovni amalga oshirgach, <b>chek rasmini (skrinshotini)</b> shu yerga yuboring:",
        reply_markup=build_cancel_kb(),
    )
    await callback.answer()


@router.message(OrderState.waiting_receipt, F.photo)
async def order_receive_receipt(message: Message, state: FSMContext) -> None:
    settings = get_settings()
    photo = message.photo[-1]
    file_info = await message.bot.get_file(photo.file_id)
    filename = f"{uuid.uuid4().hex}.jpg"
    dest_path = settings.upload_path / filename
    await message.bot.download_file(file_info.file_path, destination=dest_path)

    receipt_url = f"/uploads/{filename}"
    await _finalize_bot_order(
        message, message.from_user, state, "karta", receipt_url, str(dest_path)
    )


@router.message(OrderState.waiting_receipt)
async def order_receipt_invalid(message: Message) -> None:
    await message.answer("Iltimos, to‘lov chekini <b>rasm</b> ko‘rinishida yuboring:")


async def _finalize_bot_order(
    target_message: Message,
    tg_user,
    state: FSMContext,
    payment_method: str,
    receipt_url: str | None,
    receipt_file_path: str | None,
) -> None:
    data = await state.get_data()
    if tg_user is None or not data.get("variant_id"):
        await state.clear()
        await target_message.answer(
            "Sessiya tugadi, qaytadan urinib ko‘ring.",
            reply_markup=build_user_reply_kb(tg_user.id if tg_user else 0),
        )
        return

    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.telegram_id == tg_user.id))
        variant = db.scalar(select(ProductVariant).where(ProductVariant.id == int(data["variant_id"])))
        product = db.scalar(select(Product).where(Product.id == int(data["product_id"])))
        if not user or not variant or not product:
            await state.clear()
            await target_message.answer(
                "Mahsulot yoki foydalanuvchi topilmadi.",
                reply_markup=build_user_reply_kb(tg_user.id),
            )
            return

        qty = int(data["qty"])
        subtotal = variant.price * qty
        address = data.get("delivery_address", "")
        lat = data.get("latitude")
        lng = data.get("longitude")

        order = Order(
            user_id=user.id,
            customer_name=user.full_name,
            customer_phone=user.phone or "",
            delivery_address=address,
            latitude=lat,
            longitude=lng,
            note="Telegram bot tugmalari orqali buyurtma",
            payment_method=payment_method,
            receipt_url=receipt_url,
            is_demo_payment=False,
            status=OrderStatus.PENDING_REVIEW.value,
            total_amount=subtotal,
            items=[
                OrderItem(
                    product_id=product.id,
                    variant_id=variant.id,
                    product_name=product.name,
                    size=variant.size,
                    unit_price=variant.price,
                    quantity=qty,
                    subtotal=subtotal,
                )
            ],
        )
        db.add(order)
        db.commit()
        db.refresh(order)

        snapshot = {
            "id": order.id,
            "customer_name": order.customer_name,
            "customer_phone": order.customer_phone,
            "username": user.username,
            "delivery_address": address,
            "latitude": lat,
            "longitude": lng,
            "note": order.note,
            "payment_method": payment_method,
            "receipt_file_path": receipt_file_path,
            "total_amount": order.total_amount,
            "created_at": order.created_at.strftime("%Y-%m-%d %H:%M"),
            "items": [
                {
                    "product_name": product.name,
                    "size": variant.size,
                    "quantity": qty,
                    "subtotal": subtotal,
                }
            ],
        }

    await state.clear()
    extra = "Chekingiz adminga yuborildi. " if payment_method == "karta" else ""
    await target_message.answer(
        f"✅ <b>Buyurtma #{snapshot['id']} qabul qilindi!</b>\n\n"
        f"📍 Manzil: <b>{html.escape(snapshot['delivery_address'])}</b>\n"
        f"💳 To‘lov: {PAYMENT_LABELS.get(payment_method, payment_method)}\n"
        f"💰 Jami: <b>{format_uzs(snapshot['total_amount'])}</b>\n\n"
        f"{extra}Status o‘zgarganda sizga xabar keladi.",
        reply_markup=build_user_reply_kb(tg_user.id),
    )
    await notify_admins_new_order(snapshot)


# ---------- My Orders (Customers) ----------
@router.message(F.text == "📦 Buyurtmalarim")
async def my_orders_btn(message: Message) -> None:
    tg_user = message.from_user
    if tg_user is None:
        return
    if _is_user_admin(tg_user.id):
        await _send_admin_orders(message)
        return
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.telegram_id == tg_user.id))
        if user is None:
            await message.answer("Sizda hali buyurtmalar yo‘q.")
            return
        orders = list(
            db.scalars(
                select(Order)
                .options(selectinload(Order.items))
                .where(Order.user_id == user.id)
                .order_by(Order.created_at.desc())
                .limit(10)
            ).unique().all()
        )

    if not orders:
        await message.answer("Sizda hali buyurtmalar mavjud emas.")
        return

    lines = ["📦 <b>Sizning oxirgi buyurtmalaringiz:</b>\n"]
    for o in orders:
        status_label = STATUS_LABELS.get(o.status, o.status)
        items_text = ", ".join(f"{it.product_name} ({it.size}) × {it.quantity}" for it in o.items)
        lines.append(
            f"<b>#{o.id}</b> — {status_label}\n"
            f"• {html.escape(items_text)}\n"
            f"• Manzil: {html.escape(o.delivery_address or '-')}\n"
            f"• Summa: <b>{format_uzs(o.total_amount)}</b>\n"
        )
    await message.answer("\n".join(lines))


# ---------- Admin Panel (Password ONLY if not yet registered as admin) ----------
@router.message(Command("admin"))
@router.message(F.text == "🔐 Admin Panel")
async def open_admin_panel(message: Message, state: FSMContext) -> None:
    tg_user = message.from_user
    if tg_user is None:
        return
    if _is_user_admin(tg_user.id, tg_user.username):
        await message.answer(
            "⚙️ <b>Admin Panel — Sochiqchi Urgut</b>",
            reply_markup=build_admin_reply_kb(get_settings().webapp_url),
        )
        await message.answer("Kerakli bo‘limni tanlang:", reply_markup=build_admin_menu_kb())
        return

    await message.answer(
        "⛔ <b>Ruxsat yo‘q.</b>\nAdmin Panel faqat belgilangan adminlar (@IRW77, @ir0100, @abdurohman_007, @Ahmadxon022) uchun ochiq."
    )


@router.message(AdminLoginState.waiting_password, F.text)
async def check_admin_password(message: Message, state: FSMContext) -> None:
    settings = get_settings()
    entered = (message.text or "").strip()
    expected = (settings.admin_password or "").strip()

    try:
        await message.delete()
    except Exception:
        pass

    if not expected:
        await state.clear()
        await message.answer(
            "Serverda ADMIN_PASSWORD sozlanmagan.",
            reply_markup=build_customer_reply_kb(settings.webapp_url),
        )
        return

    if not hmac.compare_digest(entered.encode("utf-8"), expected.encode("utf-8")):
        await message.answer("❌ Parol noto‘g‘ri. Qaytadan kiriting yoki «❌ Bekor qilish» ni bosing:")
        return

    tg_user = message.from_user
    if tg_user:
        with SessionLocal() as db:
            user = db.scalar(select(User).where(User.telegram_id == tg_user.id))
            if user is None:
                user = User(
                    telegram_id=tg_user.id,
                    username=tg_user.username,
                    full_name=f"{tg_user.first_name or ''} {tg_user.last_name or ''}".strip() or f"User {tg_user.id}",
                    role=UserRole.ADMIN.value,
                )
                db.add(user)
            else:
                user.role = UserRole.ADMIN.value
            db.commit()

    await state.clear()
    await message.answer(
        "✅ <b>Admin Panel ochildi!</b> Endi sizdan qayta parol so‘ralmaydi va yangi buyurtmalar shu yerga keladi.",
        reply_markup=build_admin_reply_kb(settings.webapp_url),
    )
    await message.answer("Kerakli bo‘limni tanlang:", reply_markup=build_admin_menu_kb())


# ---------- Shared Admin View Helpers ----------
async def _send_admin_stats(target_message: Message) -> None:
    from datetime import datetime, timezone

    with SessionLocal() as db:
        total_customers = db.scalar(select(func.count(User.id))) or 0
        registered_customers = db.scalar(select(func.count(User.id)).where(User.is_registered.is_(True))) or 0
        total_orders = db.scalar(select(func.count(Order.id))) or 0
        pending_orders = (
            db.scalar(
                select(func.count(Order.id)).where(
                    Order.status.in_([OrderStatus.PENDING_REVIEW.value, OrderStatus.PAID_DEMO.value])
                )
            )
            or 0
        )
        valid_orders = list(
            db.scalars(select(Order).where(Order.status != OrderStatus.REJECTED.value)).all()
        )

    today = datetime.now(timezone.utc).date()
    total_rev = total_card = total_cash = 0
    today_cnt = today_rev = today_card = today_cash = 0

    for o in valid_orders:
        amt = int(o.total_amount or 0)
        is_card = (o.payment_method or "").lower() in {"karta", "demo_card"}
        total_rev += amt
        if is_card:
            total_card += amt
        else:
            total_cash += amt
        if o.created_at and o.created_at.date() == today:
            today_cnt += 1
            today_rev += amt
            if is_card:
                today_card += amt
            else:
                today_cash += amt

    await target_message.answer(
        "📊 <b>Statistika va Kunlik Tushum</b>\n\n"
        f"📅 <b>Bugungi buyurtmalar:</b> {today_cnt}\n"
        f"💰 <b>Bugungi tushum:</b> {format_uzs(today_rev)}\n"
        f"   • 💳 Karta: <b>{format_uzs(today_card)}</b>\n"
        f"   • 💵 Naqd: <b>{format_uzs(today_cash)}</b>\n\n"
        f"📈 <b>Jami tushum:</b> {format_uzs(total_rev)}\n"
        f"   • 💳 Karta: <b>{format_uzs(total_card)}</b>\n"
        f"   • 💵 Naqd: <b>{format_uzs(total_cash)}</b>\n\n"
        f"👥 Jami mijozlar: <b>{total_customers}</b> (ro‘yxatdan o‘tgan: <b>{registered_customers}</b>)\n"
        f"📦 Jami buyurtmalar: <b>{total_orders}</b> (kutilmoqda: <b>{pending_orders}</b>)",
        reply_markup=build_admin_menu_kb(),
    )


async def _send_admin_customers(target_message: Message) -> None:
    with SessionLocal() as db:
        users = list(db.scalars(select(User).order_by(User.created_at.desc()).limit(25)).all())

    if not users:
        await target_message.answer("Hozircha mijozlar yo‘q.")
        return

    lines = ["👥 <b>Ro‘yxatdan o‘tgan mijozlar:</b>\n"]
    for u in users:
        uname = f"@{html.escape(u.username)}" if u.username else "username yo‘q"
        phone = html.escape(u.phone or "kiritilmagan")
        reg = "✅" if u.is_registered else "⏳"
        lines.append(
            f"{reg} <b>{html.escape(u.full_name)}</b> ({uname})\n"
            f"   📞 {phone} | ID: <code>{u.telegram_id}</code>"
        )
    await target_message.answer("\n".join(lines), reply_markup=build_admin_menu_kb())


async def _send_admin_products(target_message: Message) -> None:
    with SessionLocal() as db:
        products = list(
            db.scalars(select(Product).options(selectinload(Product.variants)).order_by(Product.created_at.desc()))
            .unique()
            .all()
        )

    if not products:
        await target_message.answer("Mahsulotlar yo‘q.")
        return

    for p in products:
        st = "🟢 Faol" if p.is_active else "🔴 Nofaol"
        v_text = "\n".join(f"• {html.escape(v.size)}: <b>{format_uzs(v.price)}</b>" for v in p.variants)
        caption = (
            f"<b>{html.escape(p.name)}</b> ({st})\n"
            f"{html.escape(p.description)}\n\n"
            f"{v_text}"
        )
        img_path = _resolve_image_path(p.image_url)
        if img_path is not None:
            try:
                await target_message.answer_photo(photo=FSInputFile(str(img_path)), caption=caption)
                continue
            except Exception:
                pass
        await target_message.answer(caption)

    await target_message.answer(
        "<i>Yangi mahsulot qo‘shish, tahrirlash va o‘chirish uchun Mini App Admin Paneldan foydalaning.</i>",
        reply_markup=build_admin_menu_kb(),
    )


async def _send_admin_orders(target_message: Message) -> None:
    with SessionLocal() as db:
        orders = list(
            db.scalars(
                select(Order)
                .options(selectinload(Order.items))
                .order_by(Order.created_at.desc())
                .limit(5)
            ).unique().all()
        )

    if not orders:
        await target_message.answer("Hozircha buyurtmalar yo‘q.")
        return

    for o in orders:
        items_text = "\n".join(
            f"• {html.escape(it.product_name)} ({html.escape(it.size)}) × {it.quantity} = {format_uzs(it.subtotal)}"
            for it in o.items
        )
        buttons = []
        if o.status not in (OrderStatus.ACCEPTED.value, OrderStatus.COMPLETED.value):
            buttons.append(InlineKeyboardButton(text="✅ Qabul qilish", callback_data=f"adm:st:{o.id}:accepted"))
        if o.status == OrderStatus.ACCEPTED.value:
            buttons.append(InlineKeyboardButton(text="🎉 Yakunlash", callback_data=f"adm:st:{o.id}:completed"))
        if o.status not in (OrderStatus.REJECTED.value, OrderStatus.COMPLETED.value):
            buttons.append(InlineKeyboardButton(text="❌ Rad etish", callback_data=f"adm:st:{o.id}:rejected"))

        kb = InlineKeyboardMarkup(inline_keyboard=[buttons]) if buttons else None
        text = (
            f"<b>Buyurtma #{o.id}</b> | {STATUS_LABELS.get(o.status, o.status)}\n"
            f"👤 {html.escape(o.customer_name)} · 📞 {html.escape(o.customer_phone)}\n"
            f"📍 Manzil: {html.escape(o.delivery_address or '-')}\n"
            f"💳 To‘lov: {PAYMENT_LABELS.get(o.payment_method, o.payment_method)}\n"
            f"{items_text}\n"
            f"💰 Jami: <b>{format_uzs(o.total_amount)}</b>"
        )
        receipt_path = _resolve_image_path(o.receipt_url)
        if receipt_path is not None:
            try:
                await target_message.answer_photo(
                    photo=FSInputFile(str(receipt_path)),
                    caption=text,
                    reply_markup=kb,
                )
                continue
            except Exception:
                pass
        await target_message.answer(text, reply_markup=kb)


@router.callback_query(F.data == "adm:stats")
async def admin_stats_cb(callback: CallbackQuery) -> None:
    if not callback.from_user or not _is_user_admin(callback.from_user.id):
        await callback.answer("Ruxsat yo‘q!", show_alert=True)
        return
    await _send_admin_stats(callback.message)
    await callback.answer()


@router.callback_query(F.data == "adm:customers")
async def admin_customers_cb(callback: CallbackQuery) -> None:
    if not callback.from_user or not _is_user_admin(callback.from_user.id):
        await callback.answer("Ruxsat yo‘q!", show_alert=True)
        return
    await _send_admin_customers(callback.message)
    await callback.answer()


@router.callback_query(F.data == "adm:products")
async def admin_products_cb(callback: CallbackQuery) -> None:
    if not callback.from_user or not _is_user_admin(callback.from_user.id):
        await callback.answer("Ruxsat yo‘q!", show_alert=True)
        return
    await _send_admin_products(callback.message)
    await callback.answer()


@router.callback_query(F.data == "adm:orders")
async def admin_orders_cb(callback: CallbackQuery) -> None:
    if not callback.from_user or not _is_user_admin(callback.from_user.id):
        await callback.answer("Ruxsat yo‘q!", show_alert=True)
        return
    await _send_admin_orders(callback.message)
    await callback.answer()


@router.callback_query(F.data.startswith("adm:st:"))
async def admin_update_status_cb(callback: CallbackQuery) -> None:
    if not callback.from_user or not _is_user_admin(callback.from_user.id):
        await callback.answer("Ruxsat yo‘q!", show_alert=True)
        return

    _, _, order_id_str, new_status = callback.data.split(":")
    order_id = int(order_id_str)

    from app.models import AuditLog

    adm_tg = callback.from_user
    adm_full = f"{adm_tg.first_name or ''} {adm_tg.last_name or ''}".strip() or adm_tg.username or "Admin"

    with SessionLocal() as db:
        order = db.scalar(
            select(Order).options(selectinload(Order.user), selectinload(Order.items)).where(Order.id == order_id)
        )
        if order is None:
            await callback.answer("Buyurtma topilmadi", show_alert=True)
            return
        order.status = new_status
        order.handled_by_name = adm_full
        order.handled_by_username = adm_tg.username
        action_map = {
            "accepted": "Buyurtmani qabul qildi (bot)",
            "completed": "Yukni topshirib yakunladi (bot)",
            "rejected": "Buyurtmani rad etdi (bot)",
        }
        items_summary = ", ".join(f"{it.product_name} ({it.size})×{it.quantity}" for it in order.items)
        db.add(
            AuditLog(
                admin_name=adm_full,
                admin_username=adm_tg.username,
                action=new_status,
                order_id=order.id,
                customer_name=order.customer_name,
                customer_phone=order.customer_phone,
                details=f"{action_map.get(new_status, new_status)} — #{order.id} ({order.total_amount:,} so‘m). {items_summary}".replace(",", " "),
            )
        )
        db.commit()
        customer_tg_id = order.user.telegram_id if order.user else None
        total = order.total_amount

    await callback.message.edit_reply_markup(reply_markup=None)
    await callback.message.answer(
        f"✅ Buyurtma <b>#{order_id}</b> holati: <b>{STATUS_LABELS.get(new_status, new_status)}</b>"
    )
    await callback.answer("Yangilandi!")
    if customer_tg_id:
        await notify_customer_order_status(customer_tg_id, order_id, new_status, total)
        if new_status == "completed":
            from bot.notifications import send_order_receipt_pdf_to_user

            await send_order_receipt_pdf_to_user(customer_tg_id, order_id)


@router.my_chat_member()
async def track_bot_channel_membership(event) -> None:
    """Automatically register/deactivate channels or groups when the bot becomes/leaves admin."""
    from app.models import BotChannel

    chat = event.chat
    if chat.type not in ("channel", "supergroup", "group"):
        return

    new_status = getattr(event.new_chat_member, "status", "")
    is_admin = new_status in ("administrator", "creator")

    with SessionLocal() as db:
        row = db.get(BotChannel, chat.id)
        if is_admin:
            if row is None:
                db.add(
                    BotChannel(
                        chat_id=chat.id,
                        title=chat.title or str(chat.id),
                        username=chat.username,
                        is_active=True,
                    )
                )
            else:
                row.title = chat.title or row.title
                row.username = chat.username
                row.is_active = True
            logger.info("Kanal/guruh ulandi: %s (%s)", chat.title, chat.id)
        elif row is not None:
            row.is_active = False
            logger.info("Kanal/guruh uzildi: %s (%s)", chat.title, chat.id)
        db.commit()
