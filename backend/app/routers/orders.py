from typing import List

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, UploadFile, status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.auth import get_current_user
from app.config import Settings, get_settings
from app.database import get_db
from app.models import Order, OrderItem, OrderStatus, Product, ProductVariant, User
from app.schemas import OrderCreateIn, OrderOut
from app.uploads import save_product_image
from bot.notifications import notify_admins_new_order

router = APIRouter(prefix="/api/orders", tags=["orders"])

ALLOWED_PAYMENT_METHODS = {"naqd", "karta"}


@router.post("/upload-receipt")
async def upload_receipt(
    file: UploadFile = File(...),
    _: User = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
):
    receipt_url = await save_product_image(file, settings)
    return {"receipt_url": receipt_url}


def attach_item_images(db: Session, orders: List[Order]) -> None:
    """Attach product_image_url to each OrderItem without changing DB schema."""
    prod_ids = {
        it.product_id
        for o in orders
        for it in (o.items or [])
        if it.product_id is not None
    }
    if not prod_ids:
        return
    prods = list(
        db.scalars(
            select(Product)
            .options(selectinload(Product.image_rows))
            .where(Product.id.in_(prod_ids))
        ).unique().all()
    )
    img_map = {}
    for p in prods:
        urls = p.images
        img_map[p.id] = urls[0] if urls else p.image_url
    for o in orders:
        for it in o.items or []:
            setattr(it, "product_image_url", img_map.get(it.product_id))


@router.get("/my", response_model=List[OrderOut])
def list_my_orders(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[Order]:
    stmt = (
        select(Order)
        .options(selectinload(Order.items))
        .where(Order.user_id == current_user.id)
        .order_by(Order.created_at.desc())
    )
    orders = list(db.scalars(stmt).unique().all())
    attach_item_images(db, orders)
    return orders


@router.get("/{order_id}/receipt-pdf")
def download_order_receipt_pdf(
    order_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    from fastapi.responses import Response
    from app.auth import is_whitelisted_admin
    from app.pdf_reports import generate_order_receipt_pdf

    order = db.scalar(
        select(Order).options(selectinload(Order.items)).where(Order.id == order_id)
    )
    if order is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Buyurtma topilmadi.")
    is_adm = is_whitelisted_admin(current_user.telegram_id, current_user.username, settings)
    if order.user_id != current_user.id and not is_adm:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Ruxsat yo'q.")
    pdf_bytes = generate_order_receipt_pdf(order)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="Sochiqchi_chek_{order.id}.pdf"'},
    )


@router.get("/{order_id}/receipt-link")
def get_order_receipt_link(
    order_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    from datetime import timedelta, timezone
    from app.auth import is_whitelisted_admin, make_receipt_sig

    order = db.scalar(
        select(Order).options(selectinload(Order.items)).where(Order.id == order_id)
    )
    if order is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Buyurtma topilmadi.")
    is_adm = (
        current_user.role == "admin"
        or is_whitelisted_admin(current_user.telegram_id, current_user.username, settings)
    )
    if order.user_id != current_user.id and not is_adm:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Ruxsat yo'q.")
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


@router.post("", response_model=OrderOut, status_code=status.HTTP_201_CREATED)
def create_order(
    payload: OrderCreateIn,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> Order:
    customer_name = (payload.customer_name or current_user.full_name or "").strip()
    customer_phone = (payload.customer_phone or current_user.phone or "").strip()
    delivery_address = (payload.delivery_address or "").strip()

    if len(customer_name) < 2 or len(customer_phone) < 7:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Buyurtma berish uchun ism va telefon raqam kiritilishi shart.",
        )

    if len(delivery_address) < 3:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Yetkazib berish manzilini kiritish majburiy.",
        )

    payment_method = payload.payment_method.strip().lower()
    if payment_method not in ALLOWED_PAYMENT_METHODS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="To'lov usuli faqat 'naqd' yoki 'karta' bo'lishi kerak.",
        )

    receipt_url = (payload.receipt_url or "").strip() or None
    if payment_method == "karta" and not receipt_url:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Karta orqali to'lovda to'lov chekini (rasm) yuklash majburiy.",
        )

    # Update user profile if not yet registered, and always remember last delivery address
    if not current_user.is_registered:
        current_user.full_name = customer_name
        current_user.phone = customer_phone
        current_user.is_registered = True
    current_user.last_address = delivery_address
    if payload.latitude is not None and payload.longitude is not None:
        current_user.last_latitude = payload.latitude
        current_user.last_longitude = payload.longitude
    db.add(current_user)

    order_items: List[OrderItem] = []
    total_amount = 0
    low_stock_alerts: List[tuple[str, str, int]] = []
    updated_product_ids: set[int] = set()

    for item in payload.items:
        product = db.scalar(
            select(Product).where(Product.id == item.product_id, Product.is_active.is_(True))
        )
        if product is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Mahsulot topilmadi (ID: {item.product_id}).",
            )

        variant = db.scalar(
            select(ProductVariant).where(
                ProductVariant.id == item.variant_id,
                ProductVariant.product_id == product.id,
                ProductVariant.is_available.is_(True),
            )
        )
        if variant is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"'{product.name}' uchun tanlangan razmer mavjud emas.",
            )

        if variant.stock is not None:
            if item.quantity > variant.stock:
                msg = (
                    f"'{product.name}' ({variant.size}) omborda tugagan."
                    if variant.stock <= 0
                    else f"'{product.name}' ({variant.size}) dan omborda faqat {variant.stock} dona qolgan."
                )
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=msg,
                )
            variant.stock -= item.quantity
            db.add(variant)
            updated_product_ids.add(product.id)
            threshold = product.low_stock_threshold if product.low_stock_threshold is not None else 5
            if variant.stock == 0 or (threshold > 0 and variant.stock < threshold):
                low_stock_alerts.append((product.name, variant.size, variant.stock))

        subtotal = variant.price * item.quantity
        total_amount += subtotal
        order_items.append(
            OrderItem(
                product_id=product.id,
                variant_id=variant.id,
                product_name=product.name,
                size=variant.size,
                color=variant.color,
                unit_price=variant.price,
                quantity=item.quantity,
                subtotal=subtotal,
            )
        )

    order = Order(
        user_id=current_user.id,
        customer_name=customer_name,
        customer_phone=customer_phone,
        delivery_address=delivery_address,
        latitude=payload.latitude,
        longitude=payload.longitude,
        note=payload.note.strip(),
        payment_method=payment_method,
        receipt_url=receipt_url,
        is_demo_payment=False,
        status=OrderStatus.PENDING_REVIEW.value,
        total_amount=total_amount,
        items=order_items,
    )

    db.add(order)
    db.commit()
    db.refresh(order)

    receipt_file_path = None
    if receipt_url and receipt_url.startswith("/uploads/"):
        from pathlib import Path

        candidate = settings.upload_path / Path(receipt_url).name
        if candidate.exists():
            receipt_file_path = str(candidate)

    order_snapshot = {
        "id": order.id,
        "customer_name": order.customer_name,
        "customer_phone": order.customer_phone,
        "username": current_user.username,
        "delivery_address": order.delivery_address,
        "latitude": order.latitude,
        "longitude": order.longitude,
        "note": order.note,
        "payment_method": order.payment_method,
        "receipt_file_path": receipt_file_path,
        "total_amount": order.total_amount,
        "created_at": order.created_at.strftime("%Y-%m-%d %H:%M"),
        "items": [
            {
                "product_name": oi.product_name,
                "size": oi.size,
                "quantity": oi.quantity,
                "subtotal": oi.subtotal,
            }
            for oi in order.items
        ],
    }
    background_tasks.add_task(notify_admins_new_order, order_snapshot)
    if low_stock_alerts:
        from bot.notifications import notify_low_stock_to_admins

        for p_name, v_size, rem in low_stock_alerts:
            background_tasks.add_task(notify_low_stock_to_admins, p_name, v_size, rem)
    if updated_product_ids:
        from bot.notifications import update_product_channel_posts

        for pid in updated_product_ids:
            background_tasks.add_task(update_product_channel_posts, pid)
    if current_user.telegram_id and current_user.telegram_id > 0:
        from bot.notifications import send_order_receipt_pdf_to_user

        background_tasks.add_task(send_order_receipt_pdf_to_user, current_user.telegram_id, order.id)

    return order
