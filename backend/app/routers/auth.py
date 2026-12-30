import time
from typing import Optional

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.auth import create_signed_token, get_current_user, get_optional_user, is_whitelisted_admin
from app.config import Settings, get_settings
from app.database import get_db
from app.models import User, UserRole
from app.schemas import UserOut, UserRegisterIn

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _to_user_out(user: User, settings: Settings) -> UserOut:
    is_admin = is_whitelisted_admin(user.telegram_id, user.username, settings)
    return UserOut(
        id=user.id,
        telegram_id=user.telegram_id,
        username=user.username,
        full_name=user.full_name,
        phone=user.phone,
        role=UserRole.ADMIN.value if is_admin else UserRole.CUSTOMER.value,
        is_admin=is_admin,
        is_registered=user.is_registered,
        created_at=user.created_at,
    )


@router.get("/me", response_model=UserOut)
def get_me(
    current_user: User = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
) -> UserOut:
    return _to_user_out(current_user, settings)


@router.post("/register")
def register_user(
    payload: UserRegisterIn,
    existing_user: Optional[User] = Depends(get_optional_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    if existing_user is None:
        # Web browser fallback user (negative synthetic telegram_id)
        synthetic_id = -int(time.time() * 1000)
        user = User(
            telegram_id=synthetic_id,
            username=None,
            full_name=payload.full_name,
            phone=payload.phone,
            role=UserRole.CUSTOMER.value,
            is_registered=True,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
    else:
        existing_user.full_name = payload.full_name
        existing_user.phone = payload.phone
        existing_user.is_registered = True
        db.add(existing_user)
        db.commit()
        db.refresh(existing_user)
        user = existing_user

    session_token = create_signed_token({"uid": user.id}, settings)
    out = _to_user_out(user, settings).model_dump(mode="json")
    out["session_token"] = session_token
    return out
