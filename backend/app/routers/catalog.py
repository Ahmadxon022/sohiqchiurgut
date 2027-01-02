from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload

from app.database import get_db
from app.models import Product, ProductVariant
from app.schemas import ProductOut

router = APIRouter(prefix="/api", tags=["catalog"])


@router.get("/products", response_model=List[ProductOut])
def list_products(
    search: Optional[str] = Query(default=None, max_length=100),
    category: Optional[str] = Query(default=None, max_length=80),
    size: Optional[str] = Query(default=None, max_length=60),
    sort: Optional[str] = Query(default="newest", max_length=20),
    db: Session = Depends(get_db),
) -> List[Product]:
    stmt = (
        select(Product)
        .options(selectinload(Product.variants), selectinload(Product.image_rows))
        .where(Product.is_active.is_(True))
        .order_by(Product.created_at.desc())
    )

    if search and search.strip():
        term = f"%{search.strip()}%"
        stmt = stmt.where(or_(Product.name.ilike(term), Product.description.ilike(term)))

    if category and category.strip() and category.strip().lower() != "all":
        stmt = stmt.where(Product.category == category.strip())

    if size and size.strip() and size.strip().lower() != "all":
        size_term = f"%{size.strip()}%"
        stmt = stmt.where(
            Product.variants.any(ProductVariant.size.ilike(size_term))
        )

    items = list(db.scalars(stmt).unique().all())
    if sort == "price_asc":
        items.sort(key=lambda p: min((v.price for v in p.variants), default=0))
    elif sort == "price_desc":
        items.sort(key=lambda p: max((v.price for v in p.variants), default=0), reverse=True)
    return items


@router.get("/products/{product_id}", response_model=ProductOut)
def get_product(product_id: int, db: Session = Depends(get_db)) -> Product:
    stmt = (
        select(Product)
        .options(selectinload(Product.variants), selectinload(Product.image_rows))
        .where(Product.id == product_id, Product.is_active.is_(True))
    )
    product = db.scalar(stmt)
    if product is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Mahsulot topilmadi.",
        )
    return product


@router.get("/meta/filters")
def get_catalog_filters(db: Session = Depends(get_db)):
    categories = list(
        db.scalars(
            select(Product.category)
            .where(Product.is_active.is_(True))
            .distinct()
            .order_by(Product.category.asc())
        ).all()
    )
    sizes = list(
        db.scalars(
            select(ProductVariant.size)
            .join(Product, Product.id == ProductVariant.product_id)
            .where(Product.is_active.is_(True), ProductVariant.is_available.is_(True))
            .distinct()
            .order_by(ProductVariant.size.asc())
        ).all()
    )
    return {"categories": categories, "sizes": sizes}


@router.get("/meta/payment-info")
def get_payment_info(db: Session = Depends(get_db)):
    from app.config import get_settings
    from app.models import AppSetting

    settings = get_settings()
    card_row = db.get(AppSetting, "admin_card_number")
    holder_row = db.get(AppSetting, "admin_card_holder")
    ig_row = db.get(AppSetting, "instagram_url")
    tg_row = db.get(AppSetting, "telegram_url")
    note_row = db.get(AppSetting, "social_note")
    return {
        "card_number": (card_row.value if card_row and card_row.value else settings.admin_card_number) or "8600 0000 0000 0000",
        "card_holder": (holder_row.value if holder_row and holder_row.value else settings.admin_card_holder) or "Sochiqchi Urgut",
        "instagram_url": (ig_row.value if ig_row and ig_row.value else ""),
        "telegram_url": (tg_row.value if tg_row and tg_row.value else ""),
        "social_note": (note_row.value if note_row and note_row.value else ""),
    }


@router.get("/favorites")
def list_my_favorites(
    db: Session = Depends(get_db),
    current_user=Depends(__import__("app.auth", fromlist=["get_current_user"]).get_current_user),
):
    from app.models import Favorite

    ids = list(
        db.scalars(select(Favorite.product_id).where(Favorite.user_id == current_user.id)).all()
    )
    return {"favorites": ids}


@router.post("/favorites/{product_id}/toggle")
def toggle_my_favorite(
    product_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(__import__("app.auth", fromlist=["get_current_user"]).get_current_user),
):
    from app.models import Favorite

    product = db.get(Product, product_id)
    if product is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Mahsulot topilmadi.")

    existing = db.scalar(
        select(Favorite).where(
            Favorite.user_id == current_user.id, Favorite.product_id == product_id
        )
    )
    if existing is not None:
        db.delete(existing)
        is_fav = False
    else:
        db.add(Favorite(user_id=current_user.id, product_id=product_id))
        is_fav = True
    db.commit()

    ids = list(
        db.scalars(select(Favorite.product_id).where(Favorite.user_id == current_user.id)).all()
    )
    return {"product_id": product_id, "is_favorite": is_fav, "favorites": ids}


@router.get("/stock-alerts")
def list_my_stock_alerts(
    db: Session = Depends(get_db),
    current_user=Depends(__import__("app.auth", fromlist=["get_current_user"]).get_current_user),
):
    from app.models import StockAlert

    ids = list(
        db.scalars(select(StockAlert.product_id).where(StockAlert.user_id == current_user.id)).all()
    )
    return {"alerts": ids}


@router.post("/products/{product_id}/notify-stock")
def toggle_stock_alert(
    product_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(__import__("app.auth", fromlist=["get_current_user"]).get_current_user),
):
    from app.models import StockAlert

    product = db.get(Product, product_id)
    if product is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Mahsulot topilmadi.")

    existing = db.scalar(
        select(StockAlert).where(
            StockAlert.user_id == current_user.id, StockAlert.product_id == product_id
        )
    )
    if existing is not None:
        db.delete(existing)
        subscribed = False
    else:
        db.add(StockAlert(user_id=current_user.id, product_id=product_id))
        subscribed = True
    db.commit()

    ids = list(
        db.scalars(select(StockAlert.product_id).where(StockAlert.user_id == current_user.id)).all()
    )
    return {"product_id": product_id, "subscribed": subscribed, "alerts": ids}
