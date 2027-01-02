import hmac
import json
from typing import List, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Query, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.auth import create_signed_token, get_optional_user, is_whitelisted_admin, require_admin
from app.config import Settings, get_settings
from app.database import get_db
from app.models import AuditLog, BotChannel, Order, OrderStatus, Product, ProductVariant, User, UserRole
from app.schemas import AdminCustomerOut, AdminStatsOut, AuditLogOut, OrderOut, OrderStatusUpdateIn, ProductOut
from app.uploads import remove_uploaded_image, save_product_image
from bot.notifications import (
    announce_restock_to_channels,
    broadcast_new_product_to_channels,
    notify_customer_order_edited,
    notify_customer_order_note,
    notify_customer_order_status,
    notify_users_product_restocked,
    send_direct_message_to_customer,
    update_product_channel_posts,
)

router = APIRouter(prefix="/api/admin", tags=["admin"])

VALID_ORDER_STATUSES = {s.value for s in OrderStatus}


def _log_admin_action(
    db: Session,
    admin_user: Optional[User],
    action: str,
    details: str,
    order: Optional[Order] = None,
) -> None:
    admin_name = (admin_user.full_name if admin_user and admin_user.full_name else None) or "Admin"
    admin_username = admin_user.username if admin_user else None
    db.add(
        AuditLog(
            admin_name=admin_name,
            admin_username=admin_username,
            action=action,
            order_id=order.id if order else None,
            customer_name=order.customer_name if order else None,
            customer_phone=order.customer_phone if order else None,
            details=details,
        )
    )


class AdminLoginIn(BaseModel):
    password: str = Field(..., min_length=1, max_length=200)


@router.post("/login")
def admin_login(
    payload: AdminLoginIn,
    background_tasks: BackgroundTasks,
    current_user: Optional[User] = Depends(get_optional_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    expected = (settings.admin_password or "").strip()
    if not expected:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Serverda ADMIN_PASSWORD sozlanmagan.",
        )
    if current_user is None or not is_whitelisted_admin(
        current_user.telegram_id, current_user.username, settings
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin Panel faqat @IRW77, @ir0100, @abdurohman_007, @Ahmadxon022 uchun ochiq.",
        )
    if not hmac.compare_digest(payload.password.encode("utf-8"), expected.encode("utf-8")):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin paroli noto‘g‘ri.",
        )
    current_user.role = UserRole.ADMIN.value
    db.add(current_user)
    db.commit()
    db.refresh(current_user)

    if current_user.telegram_id and current_user.telegram_id > 0:
        from bot.notifications import push_admin_keyboard_to_user

        background_tasks.add_task(push_admin_keyboard_to_user, current_user.telegram_id)

    admin_token = create_signed_token({"role": UserRole.ADMIN.value, "uid": current_user.id}, settings)
    return {
        "ok": True,
        "is_admin": True,
        "role": UserRole.ADMIN.value,
        "admin_token": admin_token,
        "message": "Admin Panel muvaffaqiyatli ochildi!",
    }


def _parse_variants(variants_json: str) -> List[dict]:
    try:
        raw = json.loads(variants_json)
    except json.JSONDecodeError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Razmerlar JSON formati noto'g'ri.",
        ) from exc

    if not isinstance(raw, list) or not raw:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Kamida bitta razmer va narx kiritilishi kerak.",
        )

    parsed: List[dict] = []
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        size = str(entry.get("size", "")).strip()
        try:
            price = int(entry.get("price", 0))
        except (TypeError, ValueError):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Razmer narxi butun son bo'lishi kerak.",
            )
        if not size or price <= 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Har bir razmer nomi va 0 dan katta narxga ega bo'lishi kerak.",
            )
        raw_stock = entry.get("stock", None)
        stock_val: Optional[int] = None
        if raw_stock is not None and str(raw_stock).strip() != "":
            try:
                stock_val = int(raw_stock)
            except (TypeError, ValueError):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Mahsulot soni butun son bo'lishi kerak.",
                )
            if stock_val < 0:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Mahsulot soni manfiy bo'lishi mumkin emas.",
                )
        raw_color = str(entry.get("color", "") or "").strip()
        color_val: Optional[str] = raw_color[:60] if raw_color else None
        parsed.append(
            {
                "size": size[:60],
                "color": color_val,
                "price": price,
                "stock": stock_val,
                "is_available": bool(entry.get("is_available", True)),
            }
        )

    if not parsed:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Kamida bitta to'g'ri razmer kiriting.",
        )
    return parsed


@router.get("/stats", response_model=AdminStatsOut)
def get_admin_stats(
    _: Optional[User] = Depends(require_admin),
    db: Session = Depends(get_db),
) -> AdminStatsOut:
    from datetime import datetime, timezone

    total_customers = db.scalar(select(func.count(User.id))) or 0
    registered_customers = (
        db.scalar(select(func.count(User.id)).where(User.is_registered.is_(True))) or 0
    )
    total_products = db.scalar(select(func.count(Product.id))) or 0
    active_products = (
        db.scalar(select(func.count(Product.id)).where(Product.is_active.is_(True))) or 0
    )
    total_orders = db.scalar(select(func.count(Order.id))) or 0
    pending_orders = (
        db.scalar(
            select(func.count(Order.id)).where(
                Order.status.in_([OrderStatus.PENDING_REVIEW.value, OrderStatus.PAID_DEMO.value])
            )
        )
        or 0
    )
    accepted_orders = (
        db.scalar(select(func.count(Order.id)).where(Order.status == OrderStatus.ACCEPTED.value)) or 0
    )
    completed_orders = (
        db.scalar(select(func.count(Order.id)).where(Order.status == OrderStatus.COMPLETED.value))
        or 0
    )
    rejected_orders = (
        db.scalar(select(func.count(Order.id)).where(Order.status == OrderStatus.REJECTED.value)) or 0
    )

    valid_orders = list(
        db.scalars(select(Order).where(Order.status != OrderStatus.REJECTED.value)).all()
    )
    now_local = datetime.now(timezone.utc)
    today_date = now_local.date()

    from app.models import AppSetting

    reset_row = db.get(AppSetting, "revenue_reset_at")
    reset_dt = None
    if reset_row and reset_row.value:
        try:
            reset_dt = datetime.fromisoformat(reset_row.value)
            if reset_dt.tzinfo is None:
                reset_dt = reset_dt.replace(tzinfo=timezone.utc)
        except ValueError:
            reset_dt = None

    demo_revenue = 0
    card_revenue = 0
    cash_revenue = 0
    today_orders = 0
    today_revenue = 0
    today_card_revenue = 0
    today_cash_revenue = 0

    for o in valid_orders:
        amt = int(o.total_amount or 0)
        is_card = (o.payment_method or "").lower() in {"karta", "demo_card"}
        o_dt = o.created_at
        if o_dt and o_dt.tzinfo is None:
            o_dt = o_dt.replace(tzinfo=timezone.utc)

        include_money = reset_dt is None or (o_dt is not None and o_dt > reset_dt)
        if include_money:
            demo_revenue += amt
            if is_card:
                card_revenue += amt
            else:
                cash_revenue += amt

        if o_dt and o_dt.date() == today_date:
            today_orders += 1
            if include_money:
                today_revenue += amt
                if is_card:
                    today_card_revenue += amt
                else:
                    today_cash_revenue += amt

    return AdminStatsOut(
        total_customers=total_customers,
        registered_customers=registered_customers,
        total_products=total_products,
        active_products=active_products,
        total_orders=total_orders,
        pending_orders=pending_orders,
        accepted_orders=accepted_orders,
        completed_orders=completed_orders,
        rejected_orders=rejected_orders,
        demo_revenue=demo_revenue,
        card_revenue=card_revenue,
        cash_revenue=cash_revenue,
        today_orders=today_orders,
        today_revenue=today_revenue,
        today_card_revenue=today_card_revenue,
        today_cash_revenue=today_cash_revenue,
    )


class ResetRevenueIn(BaseModel):
    code: str = Field(..., min_length=1, max_length=40)


@router.post("/stats/reset-revenue")
def admin_reset_revenue(
    payload: ResetRevenueIn,
    admin_user: Optional[User] = Depends(require_admin),
    db: Session = Depends(get_db),
):
    from datetime import datetime, timezone
    from app.models import AppSetting

    expected = "7654321"
    provided = payload.code.strip()
    if not hmac.compare_digest(provided.encode("utf-8"), expected.encode("utf-8")):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Kod noto‘g‘ri!",
        )

    now_iso = datetime.now(timezone.utc).isoformat()
    row = db.get(AppSetting, "revenue_reset_at")
    if row is None:
        db.add(AppSetting(key="revenue_reset_at", value=now_iso))
    else:
        row.value = now_iso

    _log_admin_action(
        db=db,
        admin_user=admin_user,
        action="reset_revenue",
        details="Tushumlar hisobi (karta va naqd) 0 qilindi. Boshqa ma’lumotlar o‘zgarmadi.",
    )
    db.commit()
    return {"ok": True, "reset_at": now_iso}


@router.get("/settings")
def admin_get_settings(
    _: Optional[User] = Depends(require_admin),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    from app.models import AppSetting

    card_row = db.get(AppSetting, "admin_card_number")
    holder_row = db.get(AppSetting, "admin_card_holder")
    ig_row = db.get(AppSetting, "instagram_url")
    tg_row = db.get(AppSetting, "telegram_url")
    note_row = db.get(AppSetting, "social_note")
    return {
        "card_number": (card_row.value if card_row and card_row.value else settings.admin_card_number) or "8600 0000 0000 0000",
        "card_holder": (holder_row.value if holder_row and holder_row.value else settings.admin_card_holder) or "Sohiqchiurgut",
        "instagram_url": (ig_row.value if ig_row and ig_row.value else ""),
        "telegram_url": (tg_row.value if tg_row and tg_row.value else ""),
        "social_note": (note_row.value if note_row and note_row.value else ""),
    }


@router.put("/settings")
def admin_update_settings(
    payload: dict,
    _: Optional[User] = Depends(require_admin),
    db: Session = Depends(get_db),
):
    from app.models import AppSetting

    updates: dict[str, str] = {}
    if "card_number" in payload:
        card_number = str(payload.get("card_number", "")).strip()
        if len(card_number) < 8:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Karta raqami noto‘g‘ri (kamida 8 belgi).",
            )
        updates["admin_card_number"] = card_number[:40]
    if "card_holder" in payload:
        updates["admin_card_holder"] = (str(payload.get("card_holder", "")).strip() or "Sochiqchi Urgut")[:120]
    if "instagram_url" in payload:
        updates["instagram_url"] = str(payload.get("instagram_url", "")).strip()[:300]
    if "telegram_url" in payload:
        updates["telegram_url"] = str(payload.get("telegram_url", "")).strip()[:300]
    if "social_note" in payload:
        updates["social_note"] = str(payload.get("social_note", "")).strip()[:500]

    for k, v in updates.items():
        row = db.get(AppSetting, k)
        if row is None:
            db.add(AppSetting(key=k, value=v))
        else:
            row.value = v
    db.commit()

    def _get_val(key: str, default: str = "") -> str:
        r = db.get(AppSetting, key)
        return r.value if r and r.value else default

    return {
        "ok": True,
        "card_number": _get_val("admin_card_number", "8600 0000 0000 0000"),
        "card_holder": _get_val("admin_card_holder", "Sochiqchi Urgut"),
        "instagram_url": _get_val("instagram_url"),
        "telegram_url": _get_val("telegram_url"),
        "social_note": _get_val("social_note"),
    }


@router.get("/products", response_model=List[ProductOut])
def admin_list_products(
    _: Optional[User] = Depends(require_admin),
    db: Session = Depends(get_db),
) -> List[Product]:
    stmt = (
        select(Product)
        .options(selectinload(Product.variants), selectinload(Product.image_rows))
        .order_by(Product.created_at.desc())
    )
    return list(db.scalars(stmt).unique().all())


@router.post("/products", response_model=ProductOut, status_code=status.HTTP_201_CREATED)
async def admin_create_product(
    background_tasks: BackgroundTasks,
    name: str = Form(..., min_length=2, max_length=180),
    description: str = Form(default="", max_length=2000),
    category: str = Form(default="Sochiqlar", max_length=80),
    variants: str = Form(...),
    is_active: bool = Form(default=True),
    low_stock_threshold: Optional[str] = Form(default=None),
    image: Optional[UploadFile] = File(default=None),
    images: List[UploadFile] = File(default=[]),
    _: Optional[User] = Depends(require_admin),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> Product:
    from app.models import ProductImage

    parsed_variants = _parse_variants(variants)
    threshold_val: Optional[int] = None
    if low_stock_threshold is not None and str(low_stock_threshold).strip() != "":
        try:
            threshold_val = max(0, int(str(low_stock_threshold).strip()))
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Kam qolish limiti butun son bo'lishi kerak.",
            )

    all_files = [f for f in images if f and f.filename]
    if image is not None and image.filename and not all_files:
        all_files = [image]
    if len(all_files) > 10:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Bitta mahsulot uchun maksimal 10 ta rasm yuklash mumkin.",
        )

    saved_urls: List[str] = []
    for f in all_files[:10]:
        saved_urls.append(await save_product_image(f, settings))

    product = Product(
        name=name.strip(),
        description=description.strip(),
        category=category.strip() or "Sochiqlar",
        image_url=saved_urls[0] if saved_urls else None,
        is_active=is_active,
        low_stock_threshold=threshold_val,
        variants=[ProductVariant(**v) for v in parsed_variants],
        image_rows=[ProductImage(image_url=u, sort_order=i) for i, u in enumerate(saved_urls)],
    )
    db.add(product)
    db.commit()
    db.refresh(product)

    created = db.scalar(
        select(Product)
        .options(selectinload(Product.variants), selectinload(Product.image_rows))
        .where(Product.id == product.id)
    )
    if created and created.is_active:
        product_snapshot = {
            "id": created.id,
            "name": created.name,
            "category": created.category,
            "description": created.description,
            "images": [r.image_url for r in sorted(created.image_rows, key=lambda x: x.sort_order)]
            or ([created.image_url] if created.image_url else []),
            "variants": [
                {"size": v.size, "color": v.color, "price": v.price, "stock": v.stock}
                for v in created.variants
            ],
        }
        background_tasks.add_task(broadcast_new_product_to_channels, product_snapshot)
    return created


@router.put("/products/{product_id}", response_model=ProductOut)
async def admin_update_product(
    product_id: int,
    background_tasks: BackgroundTasks,
    name: Optional[str] = Form(default=None, max_length=180),
    description: Optional[str] = Form(default=None, max_length=2000),
    category: Optional[str] = Form(default=None, max_length=80),
    variants: Optional[str] = Form(default=None),
    is_active: Optional[bool] = Form(default=None),
    low_stock_threshold: Optional[str] = Form(default=None),
    image: Optional[UploadFile] = File(default=None),
    images: List[UploadFile] = File(default=[]),
    _: Optional[User] = Depends(require_admin),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> Product:
    from app.models import ProductImage

    product = db.scalar(
        select(Product)
        .options(selectinload(Product.variants), selectinload(Product.image_rows))
        .where(Product.id == product_id)
    )
    if product is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Mahsulot topilmadi.")

    if name is not None and name.strip():
        product.name = name.strip()
    if description is not None:
        product.description = description.strip()
    if category is not None and category.strip():
        product.category = category.strip()
    if is_active is not None:
        product.is_active = is_active
    if low_stock_threshold is not None:
        cleaned = str(low_stock_threshold).strip()
        if cleaned == "":
            product.low_stock_threshold = None
        else:
            try:
                product.low_stock_threshold = max(0, int(cleaned))
            except ValueError:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Kam qolish limiti butun son bo'lishi kerak.",
                )

    all_files = [f for f in images if f and f.filename]
    if image is not None and image.filename and not all_files:
        all_files = [image]
    if len(all_files) > 10:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Bitta mahsulot uchun maksimal 10 ta rasm yuklash mumkin.",
        )

    if all_files:
        existing_rows = sorted(product.image_rows, key=lambda x: x.sort_order)
        existing_count = len(existing_rows)
        if existing_count == 0 and product.image_url:
            product.image_rows.append(ProductImage(image_url=product.image_url, sort_order=0))
            existing_count = 1
        remaining_slots = max(0, 10 - existing_count)
        if remaining_slots == 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Bitta mahsulot uchun maksimal 10 ta rasm bo'lishi mumkin. Avval biror rasmni o'chiring.",
            )
        for offset, f in enumerate(all_files[:remaining_slots]):
            url = await save_product_image(f, settings)
            product.image_rows.append(ProductImage(image_url=url, sort_order=existing_count + offset))
        if not product.image_url and product.image_rows:
            product.image_url = product.image_rows[0].image_url

    if variants is not None:
        parsed_variants = _parse_variants(variants)
        product.variants.clear()
        for v in parsed_variants:
            product.variants.append(ProductVariant(**v))

    db.commit()
    db.refresh(product)
    background_tasks.add_task(update_product_channel_posts, product.id)
    return db.scalar(
        select(Product)
        .options(selectinload(Product.variants), selectinload(Product.image_rows))
        .where(Product.id == product.id)
    )


class DeleteProductImageIn(BaseModel):
    image_url: str = Field(..., min_length=1, max_length=400)


@router.post("/products/{product_id}/images/delete", response_model=ProductOut)
def admin_delete_product_image(
    product_id: int,
    payload: DeleteProductImageIn,
    _: User = Depends(require_admin),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> Product:
    target_url = payload.image_url.strip()
    product = db.scalar(
        select(Product)
        .options(selectinload(Product.variants), selectinload(Product.image_rows))
        .where(Product.id == product_id)
    )
    if product is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Mahsulot topilmadi.")

    removed = False
    for row in list(product.image_rows):
        if row.image_url == target_url:
            product.image_rows.remove(row)
            removed = True
    if product.image_url == target_url:
        remaining = [r.image_url for r in sorted(product.image_rows, key=lambda x: x.sort_order) if r.image_url]
        product.image_url = remaining[0] if remaining else None
        removed = True

    if not removed:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Rasm topilmadi.")

    # Re-index sort_order cleanly
    for idx, row in enumerate(sorted(product.image_rows, key=lambda x: x.sort_order)):
        row.sort_order = idx

    db.commit()
    remove_uploaded_image(target_url, settings)
    return db.scalar(
        select(Product)
        .options(selectinload(Product.variants), selectinload(Product.image_rows))
        .where(Product.id == product.id)
    )


@router.patch("/products/{product_id}/toggle", response_model=ProductOut)
def admin_toggle_product(
    product_id: int,
    _: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> Product:
    product = db.scalar(
        select(Product).options(selectinload(Product.variants)).where(Product.id == product_id)
    )
    if product is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Mahsulot topilmadi.")

    product.is_active = not product.is_active
    db.commit()
    db.refresh(product)
    return product


@router.delete("/products/{product_id}")
def admin_delete_product(
    product_id: int,
    _: User = Depends(require_admin),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    product = db.scalar(select(Product).where(Product.id == product_id))
    if product is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Mahsulot topilmadi.")
    old_url = product.image_url
    db.delete(product)
    db.commit()
    remove_uploaded_image(old_url, settings)
    return {"ok": True, "deleted_id": product_id}


@router.get("/customers", response_model=List[AdminCustomerOut])
def admin_list_customers(
    _: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> List[AdminCustomerOut]:
    users = list(db.scalars(select(User).order_by(User.created_at.desc())).all())
    stats_rows = db.execute(
        select(
            Order.user_id,
            func.count(Order.id),
            func.coalesce(func.sum(Order.total_amount), 0),
        )
        .where(Order.status != OrderStatus.REJECTED.value)
        .group_by(Order.user_id)
    ).all()
    order_stats = {row[0]: (int(row[1]), int(row[2])) for row in stats_rows}

    result: List[AdminCustomerOut] = []
    for u in users:
        cnt, spent = order_stats.get(u.id, (0, 0))
        result.append(
            AdminCustomerOut(
                id=u.id,
                telegram_id=u.telegram_id,
                username=u.username,
                full_name=u.full_name,
                phone=u.phone,
                role=u.role,
                is_registered=u.is_registered,
                orders_count=cnt,
                total_spent=spent,
                created_at=u.created_at,
            )
        )
    return result


@router.get("/orders", response_model=List[OrderOut])
def admin_list_orders(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    _: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> List[Order]:
    stmt = (
        select(Order)
        .options(selectinload(Order.items))
        .order_by(Order.created_at.desc())
    )
    if status_filter and status_filter != "all":
        if status_filter == "pending":
            stmt = stmt.where(
                Order.status.in_([OrderStatus.PENDING_REVIEW.value, OrderStatus.PAID_DEMO.value])
            )
        elif status_filter in VALID_ORDER_STATUSES:
            stmt = stmt.where(Order.status == status_filter)
    orders = list(db.scalars(stmt).unique().all())
    from app.routers.orders import attach_item_images

    attach_item_images(db, orders)
    return orders


@router.get("/orders/{order_id}/receipt-link")
def admin_get_order_receipt_link(
    order_id: int,
    _: Optional[User] = Depends(require_admin),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    from datetime import timedelta, timezone
    from app.auth import make_receipt_sig

    order = db.scalar(
        select(Order).options(selectinload(Order.items)).where(Order.id == order_id)
    )
    if order is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Buyurtma topilmadi.")
    sig = make_receipt_sig(order.id, settings)
    base_url = (settings.webapp_url or "https://sohiqchiurgut.onrender.com").rstrip("/")
    tz5 = timezone(timedelta(hours=5))
    dt_str = "-"
    if order.created_at:
        dt = order.created_at if order.created_at.tzinfo else order.created_at.replace(tzinfo=timezone.utc)
        dt_str = dt.astimezone(tz5).strftime("%Y-%m-%d %H:%M")

    return {
        "order_id": order.id,
        "url": f"/receipt/{order.id}?sig={sig}",
        "full_url": f"{base_url}/receipt/{order.id}?sig={sig}",
        "qr_svg_url": f"/receipt/{order.id}/qr.svg?sig={sig}",
        "pdf_url": f"/receipt/{order.id}/pdf?sig={sig}",
        "full_pdf_url": f"{base_url}/receipt/{order.id}/pdf?sig={sig}",
        "receipt": {
            "id": order.id,
            "created_at": dt_str,
            "customer_name": order.customer_name,
            "customer_phone": order.customer_phone,
            "delivery_address": order.delivery_address or "-",
            "payment_method": order.payment_method,
            "note": order.note or "",
            "admin_note": order.admin_note or "",
            "latitude": order.latitude,
            "longitude": order.longitude,
            "total_amount": int(order.total_amount or 0),
            "items": [
                {
                    "product_name": it.product_name,
                    "size": it.size,
                    "quantity": it.quantity,
                    "unit_price": int(it.unit_price or 0),
                    "subtotal": int(it.subtotal or 0),
                }
                for it in (order.items or [])
            ],
        },
    }


@router.patch("/orders/{order_id}/status", response_model=OrderOut)
def admin_update_order_status(
    order_id: int,
    payload: OrderStatusUpdateIn,
    background_tasks: BackgroundTasks,
    admin_user: Optional[User] = Depends(require_admin),
    db: Session = Depends(get_db),
) -> Order:
    new_status = payload.status.strip().lower()
    if new_status not in VALID_ORDER_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Noto'g'ri buyurtma statusi.",
        )

    order = db.scalar(
        select(Order)
        .options(selectinload(Order.items), selectinload(Order.user))
        .where(Order.id == order_id)
    )
    if order is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Buyurtma topilmadi.")

    order.status = new_status
    if admin_user is not None:
        order.handled_by_name = admin_user.full_name or admin_user.username or "Admin"
        order.handled_by_username = admin_user.username

    action_map = {
        "accepted": "Buyurtmani qabul qildi",
        "completed": "Yukni topshirib yakunladi",
        "rejected": "Buyurtmani rad etdi",
    }
    action_text = action_map.get(new_status, f"Statusni o‘zgartirdi: {new_status}")
    items_summary = ", ".join(f"{it.product_name} ({it.size})×{it.quantity}" for it in order.items)
    _log_admin_action(
        db,
        admin_user,
        action=new_status,
        order=order,
        details=f"{action_text} — #{order.id} ({order.total_amount:,} so‘m). {items_summary}".replace(",", " "),
    )
    db.commit()
    db.refresh(order)

    if order.user and order.user.telegram_id:
        background_tasks.add_task(
            notify_customer_order_status,
            order.user.telegram_id,
            order.id,
            new_status,
            order.total_amount,
        )
        if new_status == OrderStatus.COMPLETED.value:
            from bot.notifications import send_order_receipt_pdf_to_user

            background_tasks.add_task(
                send_order_receipt_pdf_to_user,
                order.user.telegram_id,
                order.id,
            )

    return order


@router.get("/history", response_model=List[AuditLogOut])
def admin_list_history(
    _: Optional[User] = Depends(require_admin),
    db: Session = Depends(get_db),
) -> List[AuditLog]:
    return list(
        db.scalars(select(AuditLog).order_by(AuditLog.created_at.desc()).limit(100)).all()
    )


@router.get("/sales-history")
def admin_sales_history(
    _: Optional[User] = Depends(require_admin),
    db: Session = Depends(get_db),
):
    orders = list(
        db.scalars(
            select(Order)
            .where(Order.status != OrderStatus.REJECTED.value)
            .order_by(Order.created_at.desc())
            .limit(500)
        ).all()
    )

    days_map: dict = {}
    for o in orders:
        day_key = o.created_at.strftime("%Y-%m-%d") if o.created_at else "Noma'lum"
        if day_key not in days_map:
            days_map[day_key] = {
                "date": day_key,
                "orders_count": 0,
                "total_revenue": 0,
                "card_revenue": 0,
                "cash_revenue": 0,
                "orders": [],
            }
        entry = days_map[day_key]
        amt = int(o.total_amount or 0)
        is_card = (o.payment_method or "").lower() in {"karta", "demo_card"}
        entry["orders_count"] += 1
        entry["total_revenue"] += amt
        if is_card:
            entry["card_revenue"] += amt
        else:
            entry["cash_revenue"] += amt
        entry["orders"].append(
            {
                "id": o.id,
                "time": o.created_at.strftime("%H:%M") if o.created_at else "",
                "customer_name": o.customer_name,
                "payment_method": o.payment_method,
                "status": o.status,
                "total_amount": amt,
                "handled_by_name": o.handled_by_name,
            }
        )

    return sorted(days_map.values(), key=lambda d: d["date"], reverse=True)


@router.get("/channels")
def admin_list_channels(
    _: Optional[User] = Depends(require_admin),
    db: Session = Depends(get_db),
):
    channels = list(
        db.scalars(select(BotChannel).order_by(BotChannel.is_active.desc(), BotChannel.added_at.desc())).all()
    )
    return [
        {
            "chat_id": ch.chat_id,
            "title": ch.title,
            "username": ch.username,
            "is_active": ch.is_active,
            "added_at": ch.added_at.isoformat() if ch.added_at else None,
        }
        for ch in channels
    ]


class AdminChannelAddIn(BaseModel):
    chat: str = Field(..., min_length=2, max_length=120)


@router.post("/channels")
async def admin_add_channel(
    payload: AdminChannelAddIn,
    _: Optional[User] = Depends(require_admin),
    db: Session = Depends(get_db),
):
    from bot.bot import get_bot

    raw = payload.chat.strip()
    if raw.startswith("https://t.me/"):
        raw = "@" + raw.removeprefix("https://t.me/").split("/")[0].split("?")[0]
    elif raw.startswith("t.me/"):
        raw = "@" + raw.removeprefix("t.me/").split("/")[0].split("?")[0]

    target: int | str = int(raw) if raw.lstrip("-").isdigit() else (raw if raw.startswith("@") else f"@{raw}")

    bot = get_bot()
    if bot is None:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Bot sozlanmagan (BOT_TOKEN yo'q).",
        )

    try:
        chat = await bot.get_chat(target)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Kanal topilmadi yoki bot kanalga qo'shilmagan: {exc}",
        )

    if chat.type not in ("channel", "supergroup", "group"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Faqat kanal yoki guruh qo'shish mumkin.",
        )

    try:
        me = await bot.get_me()
        member = await bot.get_chat_member(chat.id, me.id)
        if member.status not in ("administrator", "creator"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Bot bu kanalda ADMIN emas! Avval @Sochiqchiurgutbot ni kanalga admin qilib qo'shing.",
            )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Bot huquqini tekshirib bo'lmadi: {exc}",
        )

    row = db.get(BotChannel, chat.id)
    if row is None:
        row = BotChannel(
            chat_id=chat.id,
            title=chat.title or str(chat.id),
            username=chat.username,
            is_active=True,
        )
        db.add(row)
    else:
        row.title = chat.title or row.title
        row.username = chat.username
        row.is_active = True
    db.commit()
    db.refresh(row)

    return {
        "ok": True,
        "chat_id": row.chat_id,
        "title": row.title,
        "username": row.username,
        "is_active": row.is_active,
    }


@router.delete("/channels/{chat_id}")
def admin_delete_channel(
    chat_id: int,
    _: Optional[User] = Depends(require_admin),
    db: Session = Depends(get_db),
):
    row = db.get(BotChannel, chat_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Kanal topilmadi.")
    db.delete(row)
    db.commit()
    return {"ok": True, "deleted_chat_id": chat_id}


@router.post("/products/{product_id}/broadcast")
def admin_broadcast_product(
    product_id: int,
    background_tasks: BackgroundTasks,
    _: Optional[User] = Depends(require_admin),
    db: Session = Depends(get_db),
):
    product = db.scalar(
        select(Product)
        .options(selectinload(Product.variants), selectinload(Product.image_rows))
        .where(Product.id == product_id)
    )
    if product is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Mahsulot topilmadi.")

    active_channels = db.scalar(
        select(func.count(BotChannel.chat_id)).where(BotChannel.is_active.is_(True))
    ) or 0
    if active_channels == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Hozircha ulangan faol kanal yo'q. Ma'lumotlar bo'limidan kanalni ulang.",
        )

    product_snapshot = {
        "id": product.id,
        "name": product.name,
        "category": product.category,
        "description": product.description,
        "images": [r.image_url for r in sorted(product.image_rows, key=lambda x: x.sort_order)]
        or ([product.image_url] if product.image_url else []),
        "variants": [
            {"size": v.size, "price": v.price, "stock": v.stock}
            for v in product.variants
        ],
    }
    background_tasks.add_task(broadcast_new_product_to_channels, product_snapshot)
    return {"ok": True, "channels_count": active_channels}


class RestockItemIn(BaseModel):
    variant_id: int
    add_qty: int = Field(..., ge=0, le=1000000)


class ProductRestockIn(BaseModel):
    items: List[RestockItemIn] = Field(..., min_length=1)
    notify_channels: bool = False


@router.post("/products/{product_id}/restock", response_model=ProductOut)
def admin_restock_product(
    product_id: int,
    payload: ProductRestockIn,
    background_tasks: BackgroundTasks,
    admin_user: Optional[User] = Depends(require_admin),
    db: Session = Depends(get_db),
) -> Product:
    import html as _html

    product = db.scalar(
        select(Product)
        .options(selectinload(Product.variants), selectinload(Product.image_rows))
        .where(Product.id == product_id)
    )
    if product is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Mahsulot topilmadi.")

    variants_by_id = {v.id: v for v in product.variants}
    changes: List[str] = []
    channel_lines: List[str] = []
    for entry in payload.items:
        if entry.add_qty <= 0:
            continue
        variant = variants_by_id.get(entry.variant_id)
        if variant is None:
            continue
        prev = int(variant.stock or 0) if variant.stock is not None else 0
        variant.stock = prev + entry.add_qty
        db.add(variant)
        changes.append(f"{variant.size}: +{entry.add_qty} (jami {variant.stock})")
        channel_lines.append(
            f"• <b>{_html.escape(variant.size)}</b>: +{entry.add_qty} dona (hozir <b>{variant.stock} dona</b>)"
        )

    if not changes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Kamida bitta razmer uchun 0 dan katta son kiriting.",
        )

    summary = ", ".join(changes)
    _log_admin_action(
        db=db,
        admin_user=admin_user,
        action="restock",
        details=f"Mahsulot keldi — {product.name}: {summary}",
    )
    db.commit()
    background_tasks.add_task(notify_users_product_restocked, product.id, product.name, summary)
    background_tasks.add_task(update_product_channel_posts, product.id)
    if payload.notify_channels and channel_lines:
        background_tasks.add_task(
            announce_restock_to_channels,
            product.id,
            product.name,
            channel_lines,
        )
    return db.scalar(
        select(Product)
        .options(selectinload(Product.variants), selectinload(Product.image_rows))
        .where(Product.id == product.id)
    )


class OrderNoteIn(BaseModel):
    admin_note: str = Field(..., max_length=1000)
    notify_customer: bool = True


@router.patch("/orders/{order_id}/note", response_model=OrderOut)
def admin_update_order_note(
    order_id: int,
    payload: OrderNoteIn,
    background_tasks: BackgroundTasks,
    admin_user: Optional[User] = Depends(require_admin),
    db: Session = Depends(get_db),
) -> Order:
    order = db.scalar(
        select(Order)
        .options(selectinload(Order.items), selectinload(Order.user))
        .where(Order.id == order_id)
    )
    if order is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Buyurtma topilmadi.")
    note_txt = payload.admin_note.strip()
    order.admin_note = note_txt or None
    _log_admin_action(
        db=db,
        admin_user=admin_user,
        action="order_note",
        order=order,
        details=f"Buyurtma #{order.id} izohi yangilandi: {note_txt or '(bo‘sh)'}",
    )
    db.commit()
    db.refresh(order)
    if payload.notify_customer and note_txt and order.user and order.user.telegram_id:
        background_tasks.add_task(
            notify_customer_order_note,
            order.user.telegram_id,
            order.id,
            note_txt,
        )
    return order


@router.get("/sales-history/export")
def admin_export_sales_csv(
    _: Optional[User] = Depends(require_admin),
    db: Session = Depends(get_db),
):
    import csv
    import io
    from fastapi.responses import StreamingResponse

    orders = list(
        db.scalars(
            select(Order)
            .where(Order.status != OrderStatus.REJECTED.value)
            .order_by(Order.created_at.desc())
        ).all()
    )
    buf = io.StringIO()
    buf.write("\ufeff")  # UTF-8 BOM for Microsoft Excel
    writer = csv.writer(buf, delimiter=";")
    writer.writerow(["ID", "Sana", "Mijoz", "Telefon", "Manzil", "To'lov turi", "Holat", "Summa (so'm)", "Mas'ul admin"])
    for o in orders:
        writer.writerow([
            o.id,
            o.created_at.strftime("%Y-%m-%d %H:%M") if o.created_at else "",
            o.customer_name,
            o.customer_phone,
            o.delivery_address,
            o.payment_method,
            o.status,
            int(o.total_amount or 0),
            o.handled_by_name or "",
        ])
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": "attachment; filename=sochiqchi_savdo_tarixi.csv"},
    )


class CustomerMessageIn(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000)


@router.post("/customers/{user_id}/message")
async def admin_message_customer(
    user_id: int,
    payload: CustomerMessageIn,
    admin_user: Optional[User] = Depends(require_admin),
    db: Session = Depends(get_db),
):
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Mijoz topilmadi.")
    if not user.telegram_id or user.telegram_id <= 0:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Bu mijozning Telegram ID si mavjud emas.")
    ok = await send_direct_message_to_customer(user.telegram_id, payload.message.strip())
    if not ok:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Mijozga xabar yuborib bo‘lmadi (botni bloklagan bo‘lishi mumkin).")
    _log_admin_action(
        db=db,
        admin_user=admin_user,
        action="direct_message",
        details=f"Mijozga ({user.full_name}) xabar yuborildi: {payload.message.strip()[:120]}",
    )
    db.commit()
    return {"ok": True}


class OrderEditItemIn(BaseModel):
    item_id: int
    quantity: int = Field(..., ge=0, le=500)


class OrderEditIn(BaseModel):
    reason: str = Field(..., min_length=3, max_length=1000)
    customer_name: Optional[str] = Field(default=None, min_length=2, max_length=160)
    customer_phone: Optional[str] = Field(default=None, min_length=7, max_length=40)
    delivery_address: Optional[str] = Field(default=None, min_length=3, max_length=300)
    payment_method: Optional[str] = Field(default=None, max_length=40)
    items: Optional[List[OrderEditItemIn]] = None


@router.patch("/orders/{order_id}/edit", response_model=OrderOut)
def admin_edit_order(
    order_id: int,
    payload: OrderEditIn,
    background_tasks: BackgroundTasks,
    admin_user: Optional[User] = Depends(require_admin),
    db: Session = Depends(get_db),
) -> Order:
    reason = payload.reason.strip()
    if len(reason) < 3:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Tahrirlash sababi (izoh) kiritilishi majburiy (kamida 3 belgi).",
        )

    order = db.scalar(
        select(Order)
        .options(selectinload(Order.items), selectinload(Order.user))
        .where(Order.id == order_id)
    )
    if order is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Buyurtma topilmadi.")

    changes: List[str] = []
    updated_product_ids: set[int] = set()

    if payload.customer_name is not None and payload.customer_name.strip() != order.customer_name:
        changes.append(f"Ism: {order.customer_name} → {payload.customer_name.strip()}")
        order.customer_name = payload.customer_name.strip()
    if payload.customer_phone is not None and payload.customer_phone.strip() != order.customer_phone:
        changes.append(f"Tel: {order.customer_phone} → {payload.customer_phone.strip()}")
        order.customer_phone = payload.customer_phone.strip()
    if payload.delivery_address is not None and payload.delivery_address.strip() != order.delivery_address:
        changes.append(f"Manzil: {order.delivery_address} → {payload.delivery_address.strip()}")
        order.delivery_address = payload.delivery_address.strip()
    if payload.payment_method is not None:
        pm = payload.payment_method.strip().lower()
        if pm in {"naqd", "karta"} and pm != order.payment_method:
            changes.append(f"To‘lov: {order.payment_method} → {pm}")
            order.payment_method = pm

    if payload.items is not None:
        items_by_id = {it.id: it for it in order.items}
        for edit_it in payload.items:
            oi = items_by_id.get(edit_it.item_id)
            if oi is None:
                continue
            new_qty = int(edit_it.quantity)
            old_qty = int(oi.quantity)
            if new_qty == old_qty:
                continue
            delta = new_qty - old_qty  # positive means admin added more items -> subtract from stock
            if oi.variant_id:
                variant = db.get(ProductVariant, oi.variant_id)
                if variant is not None and variant.stock is not None:
                    if delta > 0 and delta > variant.stock:
                        raise HTTPException(
                            status_code=status.HTTP_400_BAD_REQUEST,
                            detail=f"'{oi.product_name}' ({oi.size}) omborda faqat {variant.stock} dona qolgan.",
                        )
                    variant.stock = max(0, variant.stock - delta)
                    db.add(variant)
                    if variant.product_id:
                        updated_product_ids.add(variant.product_id)

            if new_qty <= 0:
                changes.append(f"{oi.product_name} ({oi.size}): {old_qty} → o‘chirildi")
                db.delete(oi)
            else:
                oi.quantity = new_qty
                oi.subtotal = oi.unit_price * new_qty
                db.add(oi)
                changes.append(f"{oi.product_name} ({oi.size}): {old_qty} → {new_qty} dona")

        db.flush()
        db.refresh(order)
        if not order.items:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Buyurtmada kamida bitta mahsulot qolishi kerak.",
            )
        old_total = int(order.total_amount or 0)
        new_total = sum(int(x.subtotal) for x in order.items)
        if new_total != old_total:
            order.total_amount = new_total
            changes.append(f"Jami: {old_total:,} → {new_total:,} so‘m".replace(",", " "))

    changes_text = "\n".join(f"• {c}" for c in changes) if changes else "Ma’lumotlar yangilandi"
    _log_admin_action(
        db=db,
        admin_user=admin_user,
        action="order_edit",
        order=order,
        details=f"Buyurtma #{order.id} tahrirlandi. Sabab: {reason}. O‘zgarishlar: {'; '.join(changes) if changes else 'izoh'}",
    )
    db.commit()
    db.refresh(order)

    if order.user and order.user.telegram_id:
        background_tasks.add_task(
            notify_customer_order_edited,
            order.user.telegram_id,
            order.id,
            reason,
            changes_text,
            order.total_amount,
        )
    if updated_product_ids:
        for pid in updated_product_ids:
            background_tasks.add_task(update_product_channel_posts, pid)

    return order


@router.get("/reports/daily-pdf")
def admin_daily_report_pdf(
    _: Optional[User] = Depends(require_admin),
    db: Session = Depends(get_db),
):
    from datetime import datetime, timedelta, timezone
    from fastapi.responses import Response
    from app.pdf_reports import generate_daily_report_pdf

    pdf_bytes = generate_daily_report_pdf(db)
    date_str = datetime.now(timezone(timedelta(hours=5))).strftime("%Y-%m-%d")
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="sochiqchi_kunlik_{date_str}.pdf"'},
    )


@router.get("/reports/full-pdf")
def admin_full_report_pdf(
    _: Optional[User] = Depends(require_admin),
    db: Session = Depends(get_db),
):
    from datetime import datetime, timedelta, timezone
    from fastapi.responses import Response
    from app.pdf_reports import generate_full_report_pdf

    pdf_bytes = generate_full_report_pdf(db)
    date_str = datetime.now(timezone(timedelta(hours=5))).strftime("%Y-%m-%d")
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="sochiqchi_toliq_{date_str}.pdf"'},
    )


@router.get("/reports/orders-pdf")
def admin_orders_report_pdf(
    _: Optional[User] = Depends(require_admin),
    db: Session = Depends(get_db),
):
    from datetime import datetime, timedelta, timezone
    from fastapi.responses import Response
    from app.pdf_reports import generate_orders_report_pdf

    pdf_bytes = generate_orders_report_pdf(db)
    date_str = datetime.now(timezone(timedelta(hours=5))).strftime("%Y-%m-%d")
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="sochiqchi_buyurtmalar_{date_str}.pdf"'},
    )


@router.post("/customers/broadcast-message")
async def admin_broadcast_customers(
    payload: CustomerMessageIn,
    admin_user: Optional[User] = Depends(require_admin),
    db: Session = Depends(get_db),
):
    msg_txt = payload.message.strip()
    users = list(db.scalars(select(User)).all())
    sent = 0
    failed = 0
    for u in users:
        if not u.telegram_id or u.telegram_id <= 0:
            continue
        ok = await send_direct_message_to_customer(u.telegram_id, msg_txt)
        if ok:
            sent += 1
        else:
            failed += 1
    _log_admin_action(
        db=db,
        admin_user=admin_user,
        action="broadcast_message",
        details=f"Hammaga xabar yuborildi ({sent} ta muvaffaqiyatli, {failed} ta xato): {msg_txt[:120]}",
    )
    db.commit()
    return {"ok": True, "sent": sent, "failed": failed}


class ReminderCreateIn(BaseModel):
    title: str = Field(..., min_length=2, max_length=160)
    message: str = Field(..., min_length=2, max_length=2000)
    target: str = Field(default="admins", max_length=20)
    send_time: str = Field(default="09:00", max_length=5)
    repeat_days: int = Field(default=1, ge=1, le=365)


@router.get("/reminders")
def admin_list_reminders(
    _: Optional[User] = Depends(require_admin),
    db: Session = Depends(get_db),
):
    from app.models import Reminder

    rows = list(db.scalars(select(Reminder).order_by(Reminder.is_active.desc(), Reminder.created_at.desc())).all())
    return [
        {
            "id": r.id,
            "title": r.title,
            "message": r.message,
            "target": r.target,
            "send_time": r.send_time,
            "repeat_days": r.repeat_days,
            "is_active": r.is_active,
            "last_sent_at": r.last_sent_at.isoformat() if r.last_sent_at else None,
        }
        for r in rows
    ]


@router.post("/reminders", status_code=status.HTTP_201_CREATED)
def admin_create_reminder(
    payload: ReminderCreateIn,
    admin_user: Optional[User] = Depends(require_admin),
    db: Session = Depends(get_db),
):
    import re
    from app.models import Reminder

    target = payload.target.strip().lower()
    if target not in ("admins", "customers", "both"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Maqsad faqat admins, customers yoki both bo'lishi kerak.")
    send_time = payload.send_time.strip()
    if not re.match(r"^([01]\d|2[0-3]):[0-5]\d$", send_time):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Vaqt HH:MM formatida bo'lishi kerak (masalan, 09:00).")

    r = Reminder(
        title=payload.title.strip(),
        message=payload.message.strip(),
        target=target,
        send_time=send_time,
        repeat_days=int(payload.repeat_days),
        is_active=True,
    )
    db.add(r)
    _log_admin_action(
        db=db,
        admin_user=admin_user,
        action="reminder_create",
        details=f"Eslatma qo'shildi: {r.title} ({r.target}, {r.send_time}, har {r.repeat_days} kunda)",
    )
    db.commit()
    db.refresh(r)
    return {
        "id": r.id,
        "title": r.title,
        "message": r.message,
        "target": r.target,
        "send_time": r.send_time,
        "repeat_days": r.repeat_days,
        "is_active": r.is_active,
        "last_sent_at": None,
    }


@router.patch("/reminders/{reminder_id}/toggle")
def admin_toggle_reminder(
    reminder_id: int,
    _: Optional[User] = Depends(require_admin),
    db: Session = Depends(get_db),
):
    from app.models import Reminder

    r = db.get(Reminder, reminder_id)
    if r is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Eslatma topilmadi.")
    r.is_active = not r.is_active
    db.commit()
    return {"ok": True, "id": r.id, "is_active": r.is_active}


@router.post("/reminders/{reminder_id}/send-now")
async def admin_send_reminder_now(
    reminder_id: int,
    admin_user: Optional[User] = Depends(require_admin),
    db: Session = Depends(get_db),
):
    from datetime import datetime, timezone
    from app.models import Reminder
    from bot.notifications import dispatch_reminder

    r = db.get(Reminder, reminder_id)
    if r is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Eslatma topilmadi.")
    sent, failed = await dispatch_reminder(r.title, r.message, r.target)
    r.last_sent_at = datetime.now(timezone.utc)
    _log_admin_action(
        db=db,
        admin_user=admin_user,
        action="reminder_send",
        details=f"Eslatma hozir yuborildi: {r.title} ({sent} ta muvaffaqiyatli, {failed} ta xato)",
    )
    db.commit()
    return {"ok": True, "sent": sent, "failed": failed}


@router.delete("/reminders/{reminder_id}")
def admin_delete_reminder(
    reminder_id: int,
    _: Optional[User] = Depends(require_admin),
    db: Session = Depends(get_db),
):
    from app.models import Reminder

    r = db.get(Reminder, reminder_id)
    if r is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Eslatma topilmadi.")
    db.delete(r)
    db.commit()
    return {"ok": True, "deleted_id": reminder_id}
