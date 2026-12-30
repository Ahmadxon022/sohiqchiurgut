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

    return list(db.scalars(stmt).unique().all())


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
    return {
        "card_number": (card_row.value if card_row and card_row.value else settings.admin_card_number) or "8600 0000 0000 0000",
        "card_holder": (holder_row.value if holder_row and holder_row.value else settings.admin_card_holder) or "Sohiqchiurgut",
    }
