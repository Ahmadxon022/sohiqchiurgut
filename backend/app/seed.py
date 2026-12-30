from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Product, ProductVariant

DEMO_PRODUCTS = [
    {
        "name": "Paxta qo‘l sochiq — Classic",
        "description": "100% tabiiy o‘zbek paxtasi, yumshoq va suvni tez shimadi. Kundalik foydalanish uchun qulay.",
        "category": "Qo‘l sochiqlar",
        "variants": [
            {"size": "30x50 sm", "price": 22000},
            {"size": "50x90 sm", "price": 45000},
        ],
    },
    {
        "name": "Hammom sochiq — Lux Soft",
        "description": "Qalin 550 g/m² zichlikdagi premium paxta sochiq. Yuvilgandan keyin ham yumshoqligini saqlaydi.",
        "category": "Hammom sochiqlar",
        "variants": [
            {"size": "70x140 sm", "price": 95000},
            {"size": "100x150 sm", "price": 135000},
        ],
    },
    {
        "name": "Oshxona sochiqlar to‘plami (3 dona)",
        "description": "Tez quriydigan va chidamli paxta-vafli to‘plam. Oshxona uchun zamonaviy ranglar.",
        "category": "Oshxona",
        "variants": [
            {"size": "40x60 sm (3 dona)", "price": 52000},
            {"size": "45x70 sm (3 dona)", "price": 65000},
        ],
    },
    {
        "name": "Mehmonxona sochiq — Premium White",
        "description": "Oq rangli mehmonxona darajasidagi ikki qavatli chet tikishli sochiq. Sovg‘a uchun ham mos.",
        "category": "Premium",
        "variants": [
            {"size": "50x90 sm", "price": 55000},
            {"size": "70x140 sm", "price": 115000},
            {"size": "100x150 sm", "price": 159000},
        ],
    },
]


def seed_products_if_empty(db: Session) -> None:
    count = db.scalar(select(func.count(Product.id))) or 0
    if count > 0:
        return

    for item in DEMO_PRODUCTS:
        product = Product(
            name=item["name"],
            description=item["description"],
            category=item["category"],
            image_url=None,
            is_active=True,
        )
        db.add(product)
        db.flush()

        for v in item["variants"]:
            db.add(
                ProductVariant(
                    product_id=product.id,
                    size=v["size"],
                    price=v["price"],
                    is_available=True,
                )
            )
    db.commit()
