from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


# --- Auth / User ---
class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    telegram_id: int
    username: Optional[str] = None
    full_name: str
    phone: Optional[str] = None
    role: str
    is_admin: bool = False
    is_registered: bool
    last_address: Optional[str] = None
    last_latitude: Optional[float] = None
    last_longitude: Optional[float] = None
    created_at: datetime


class UserRegisterIn(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=160)
    phone: str = Field(..., min_length=7, max_length=40)

    @field_validator("full_name", "phone")
    @classmethod
    def strip_value(cls, v: str) -> str:
        return v.strip()


# --- Product / Variant ---
class ProductVariantIn(BaseModel):
    size: str = Field(..., min_length=1, max_length=60)
    color: Optional[str] = Field(default=None, max_length=60)
    price: int = Field(..., gt=0, le=100_000_000)
    stock: Optional[int] = Field(default=None, ge=0, le=1_000_000)
    is_available: bool = True

    @field_validator("size")
    @classmethod
    def strip_size(cls, v: str) -> str:
        return v.strip()


class ProductVariantOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    size: str
    color: Optional[str] = None
    price: int
    stock: Optional[int] = None
    is_available: bool


class ProductOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    description: str
    category: str
    image_url: Optional[str] = None
    images: List[str] = Field(default_factory=list)
    is_active: bool
    low_stock_threshold: Optional[int] = None
    created_at: datetime
    variants: List[ProductVariantOut] = Field(default_factory=list)


class PaymentSettingsIn(BaseModel):
    card_number: str = Field(..., min_length=8, max_length=40)
    card_holder: str = Field(default="Sohiqchiurgut", min_length=2, max_length=120)


class ProductUpdateIn(BaseModel):
    name: Optional[str] = Field(default=None, min_length=2, max_length=180)
    description: Optional[str] = Field(default=None, max_length=2000)
    category: Optional[str] = Field(default=None, min_length=2, max_length=80)
    is_active: Optional[bool] = None
    variants: Optional[List[ProductVariantIn]] = None


# --- Orders ---
class OrderItemIn(BaseModel):
    product_id: int
    variant_id: int
    quantity: int = Field(..., ge=1, le=500)


class OrderCreateIn(BaseModel):
    items: List[OrderItemIn] = Field(..., min_length=1)
    customer_name: Optional[str] = Field(default=None, max_length=160)
    customer_phone: Optional[str] = Field(default=None, max_length=40)
    delivery_address: str = Field(..., min_length=3, max_length=300)
    latitude: Optional[float] = Field(default=None, ge=-90, le=90)
    longitude: Optional[float] = Field(default=None, ge=-180, le=180)
    note: str = Field(default="", max_length=1000)
    payment_method: str = Field(default="naqd", max_length=40)
    receipt_url: Optional[str] = Field(default=None, max_length=400)


class OrderItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    product_id: Optional[int] = None
    variant_id: Optional[int] = None
    product_name: str
    size: str
    color: Optional[str] = None
    unit_price: int
    quantity: int
    subtotal: int
    product_image_url: Optional[str] = None


class OrderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    customer_name: str
    customer_phone: str
    delivery_address: str
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    note: str
    admin_note: Optional[str] = None
    payment_method: str
    receipt_url: Optional[str] = None
    is_demo_payment: bool
    status: str
    handled_by_name: Optional[str] = None
    handled_by_username: Optional[str] = None
    total_amount: int
    created_at: datetime
    updated_at: datetime
    items: List[OrderItemOut] = Field(default_factory=list)


class AuditLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    admin_name: str
    admin_username: Optional[str] = None
    action: str
    order_id: Optional[int] = None
    customer_name: Optional[str] = None
    customer_phone: Optional[str] = None
    details: str
    created_at: datetime


class OrderStatusUpdateIn(BaseModel):
    status: str


# --- Admin stats & customers ---
class AdminCustomerOut(BaseModel):
    id: int
    telegram_id: int
    username: Optional[str] = None
    full_name: str
    phone: Optional[str] = None
    role: str
    is_registered: bool
    orders_count: int
    total_spent: int
    created_at: datetime


class AdminStatsOut(BaseModel):
    total_customers: int
    registered_customers: int
    total_products: int
    active_products: int
    total_orders: int
    pending_orders: int
    accepted_orders: int
    completed_orders: int
    rejected_orders: int
    demo_revenue: int
    card_revenue: int = 0
    cash_revenue: int = 0
    today_orders: int = 0
    today_revenue: int = 0
    today_card_revenue: int = 0
    today_cash_revenue: int = 0
