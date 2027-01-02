from collections.abc import Generator

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings


class Base(DeclarativeBase):
    pass


settings = get_settings()

db_url = settings.database_url
if db_url.startswith("postgres://"):
    db_url = db_url.replace("postgres://", "postgresql+psycopg://", 1)
elif db_url.startswith("postgresql://") and "+psycopg" not in db_url:
    db_url = db_url.replace("postgresql://", "postgresql+psycopg://", 1)

connect_args = {}
if db_url.startswith("sqlite"):
    connect_args = {"check_same_thread": False}

engine = create_engine(
    db_url,
    connect_args=connect_args,
    pool_pre_ping=True,
    future=True,
)

SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    autocommit=False,
    expire_on_commit=False,
    class_=Session,
)


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db() -> None:
    from sqlalchemy import inspect, text
    from app import models  # noqa: F401

    Base.metadata.create_all(bind=engine)
    inspector = inspect(engine)
    if "orders" in inspector.get_table_names():
        cols = {c["name"] for c in inspector.get_columns("orders")}
        with engine.begin() as conn:
            if "receipt_url" not in cols:
                conn.execute(text("ALTER TABLE orders ADD COLUMN receipt_url VARCHAR(400)"))
            if "latitude" not in cols:
                conn.execute(text("ALTER TABLE orders ADD COLUMN latitude FLOAT"))
            if "longitude" not in cols:
                conn.execute(text("ALTER TABLE orders ADD COLUMN longitude FLOAT"))
            if "handled_by_name" not in cols:
                conn.execute(text("ALTER TABLE orders ADD COLUMN handled_by_name VARCHAR(160)"))
            if "handled_by_username" not in cols:
                conn.execute(text("ALTER TABLE orders ADD COLUMN handled_by_username VARCHAR(100)"))
            if "admin_note" not in cols:
                conn.execute(text("ALTER TABLE orders ADD COLUMN admin_note TEXT"))
    if "users" in inspector.get_table_names():
        ucols = {c["name"] for c in inspector.get_columns("users")}
        with engine.begin() as conn:
            if "last_address" not in ucols:
                conn.execute(text("ALTER TABLE users ADD COLUMN last_address VARCHAR(300)"))
            if "last_latitude" not in ucols:
                conn.execute(text("ALTER TABLE users ADD COLUMN last_latitude FLOAT"))
            if "last_longitude" not in ucols:
                conn.execute(text("ALTER TABLE users ADD COLUMN last_longitude FLOAT"))
    if "product_variants" in inspector.get_table_names():
        vcols = {c["name"] for c in inspector.get_columns("product_variants")}
        with engine.begin() as conn:
            if "stock" not in vcols:
                conn.execute(text("ALTER TABLE product_variants ADD COLUMN stock INTEGER"))
            if "color" not in vcols:
                conn.execute(text("ALTER TABLE product_variants ADD COLUMN color VARCHAR(60)"))
    if "order_items" in inspector.get_table_names():
        ocols = {c["name"] for c in inspector.get_columns("order_items")}
        if "color" not in ocols:
            with engine.begin() as conn:
                conn.execute(text("ALTER TABLE order_items ADD COLUMN color VARCHAR(60)"))
    if "products" in inspector.get_table_names():
        pcols = {c["name"] for c in inspector.get_columns("products")}
        if "low_stock_threshold" not in pcols:
            with engine.begin() as conn:
                conn.execute(text("ALTER TABLE products ADD COLUMN low_stock_threshold INTEGER"))
