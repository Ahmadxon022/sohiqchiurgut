import base64
import hashlib
import hmac
import json
import time
from typing import Any, Dict, Optional
from urllib.parse import parse_qsl

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.database import get_db
from app.models import User, UserRole


def _signing_secret(settings: Settings) -> bytes:
    seed = f"{settings.bot_token}:{settings.admin_password}:sohiqchiurgut-v1"
    return hashlib.sha256(seed.encode("utf-8")).digest()


def create_signed_token(payload: Dict[str, Any], settings: Settings, ttl_seconds: int = 30 * 86400) -> str:
    data = dict(payload)
    data["exp"] = int(time.time()) + ttl_seconds
    raw = json.dumps(data, separators=(",", ":")).encode("utf-8")
    b64 = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
    sig = hmac.new(_signing_secret(settings), b64.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{b64}.{sig}"


def verify_signed_token(token: str, settings: Settings) -> Optional[Dict[str, Any]]:
    if not token or "." not in token:
        return None
    parts = token.split(".", 1)
    if len(parts) != 2:
        return None
    b64, sig = parts
    expected = hmac.new(_signing_secret(settings), b64.encode("ascii"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected):
        return None
    padding = "=" * ((4 - len(b64) % 4) % 4)
    try:
        data = json.loads(base64.urlsafe_b64decode(b64 + padding).decode("utf-8"))
    except Exception:
        return None
    if int(data.get("exp", 0)) < int(time.time()):
        return None
    return data


def make_receipt_sig(order_id: int, settings: Settings) -> str:
    msg = f"receipt:{int(order_id)}".encode("utf-8")
    return hmac.new(_signing_secret(settings), msg, hashlib.sha256).hexdigest()[:24]


def verify_receipt_sig(order_id: int, sig: str, settings: Settings) -> bool:
    if not sig:
        return False
    expected = make_receipt_sig(order_id, settings)
    return hmac.compare_digest(sig.strip(), expected)


import logging

logger = logging.getLogger(__name__)


def verify_telegram_init_data(init_data: str, bot_token: str, max_age_seconds: int = 86400) -> Dict[str, Any]:
    if not init_data:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Telegram initData yuborilmadi.",
        )
    token = (bot_token or "").strip()
    if not token:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Serverda BOT_TOKEN sozlanmagan.",
        )

    pairs = dict(parse_qsl(init_data, keep_blank_values=True))
    received_hash = pairs.pop("hash", None)
    if not received_hash:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Telegram initData hash topilmadi.",
        )

    data_check_string = "\n".join(f"{k}={v}" for k, v in sorted(pairs.items()))
    secret_key = hmac.new(b"WebAppData", token.encode("utf-8"), hashlib.sha256).digest()
    computed_hash = hmac.new(secret_key, data_check_string.encode("utf-8"), hashlib.sha256).hexdigest()

    if not hmac.compare_digest(computed_hash, received_hash):
        logger.warning("initData HMAC mismatch (received prefix=%s)", received_hash[:8])
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Telegram initData imzosi noto'g'ri.",
        )

    auth_date_raw = pairs.get("auth_date")
    if auth_date_raw:
        try:
            auth_date = int(auth_date_raw)
            if time.time() - auth_date > max_age_seconds:
                logger.warning("initData expired: auth_date=%s", auth_date)
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Telegram sessiya muddati tugagan. Mini App ni qayta oching.",
                )
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Telegram auth_date formati noto'g'ri.",
            )

    user_raw = pairs.get("user")
    if not user_raw:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Telegram foydalanuvchi ma'lumotlari topilmadi.",
        )

    try:
        user_data = json.loads(user_raw)
    except json.JSONDecodeError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Telegram foydalanuvchi JSON formati noto'g'ri.",
        ) from exc

    if "id" not in user_data:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Telegram user ID topilmadi.",
        )

    return user_data


def is_whitelisted_admin(telegram_id: Optional[int], username: Optional[str], settings: Settings) -> bool:
    if telegram_id is not None and telegram_id in settings.admin_ids:
        return True
    if username:
        cleaned = username.strip().lstrip("@").lower()
        if cleaned in settings.allowed_admin_usernames:
            return True
    return False


def _upsert_user(db: Session, tg_user: Dict[str, Any], settings: Settings) -> User:
    telegram_id = int(tg_user["id"])
    username = tg_user.get("username")
    first_name = (tg_user.get("first_name") or "").strip()
    last_name = (tg_user.get("last_name") or "").strip()
    tg_full_name = f"{first_name} {last_name}".strip() or f"User {telegram_id}"

    user = db.scalar(select(User).where(User.telegram_id == telegram_id))
    effective_username = username if username else (user.username if user else None)
    is_admin = is_whitelisted_admin(telegram_id, effective_username, settings)
    role = UserRole.ADMIN.value if is_admin else UserRole.CUSTOMER.value

    if user is None:
        user = User(
            telegram_id=telegram_id,
            username=username,
            full_name=tg_full_name,
            role=role,
            is_registered=False,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
    else:
        changed = False
        if username and user.username != username:
            user.username = username
            changed = True
        if user.role != role:
            user.role = role
            changed = True
        if not user.full_name and tg_full_name:
            user.full_name = tg_full_name
            changed = True
        if changed:
            db.commit()
            db.refresh(user)

    return user


def get_optional_user(
    x_telegram_init_data: Optional[str] = Header(default=None, alias="X-Telegram-Init-Data"),
    x_session_token: Optional[str] = Header(default=None, alias="X-Session-Token"),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> Optional[User]:
    if x_telegram_init_data:
        try:
            tg_user = verify_telegram_init_data(
                x_telegram_init_data,
                settings.bot_token,
                settings.init_data_max_age_seconds,
            )
            return _upsert_user(db, tg_user, settings)
        except HTTPException:
            return None

    if x_session_token:
        payload = verify_signed_token(x_session_token, settings)
        if payload and payload.get("uid"):
            user = db.scalar(select(User).where(User.id == int(payload["uid"])))
            if user is not None:
                return user

    if settings.dev_auth_bypass:
        dev_user = {
            "id": settings.dev_user_id,
            "first_name": settings.dev_user_first_name,
            "last_name": settings.dev_user_last_name,
            "username": settings.dev_user_username,
        }
        return _upsert_user(db, dev_user, settings)

    return None


def get_current_user(
    user: Optional[User] = Depends(get_optional_user),
) -> User:
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Avval ro‘yxatdan o‘ting yoki Telegram Mini App orqali kiring.",
        )
    return user


def require_admin(
    x_telegram_init_data: Optional[str] = Header(default=None, alias="X-Telegram-Init-Data"),
    x_admin_token: Optional[str] = Header(default=None, alias="X-Admin-Token"),
    x_session_token: Optional[str] = Header(default=None, alias="X-Session-Token"),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> Optional[User]:
    # 1. Signed admin token (MUST belong to one of the 4 whitelisted admins)
    if x_admin_token:
        payload = verify_signed_token(x_admin_token, settings)
        if payload and payload.get("role") == UserRole.ADMIN.value and payload.get("uid"):
            u = db.scalar(select(User).where(User.id == int(payload["uid"])))
            if u is not None and is_whitelisted_admin(u.telegram_id, u.username, settings):
                return u

    # 2. Telegram initData or session token for strictly whitelisted admin
    user = get_optional_user(x_telegram_init_data, x_session_token, db, settings)
    if user is not None and is_whitelisted_admin(user.telegram_id, user.username, settings):
        return user

    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Ruxsat yo‘q. Admin Panel faqat @IRW77, @ir0100, @abdurohman_007, @Ahmadxon022 uchun.",
    )
