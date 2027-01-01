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
    return list(db.scalars(stmt).unique().all())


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

    return order
