import uuid
from pathlib import Path

from fastapi import HTTPException, UploadFile, status

from app.config import Settings

ALLOWED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}
ALLOWED_CONTENT_TYPES = {"image/jpeg", "image/png", "image/webp"}


def _detect_image_type(data: bytes) -> str | None:
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    return None


async def save_product_image(file: UploadFile, settings: Settings) -> str:
    filename = file.filename or ""
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Faqat jpg, png yoki webp formatidagi rasmlar qabul qilinadi.",
        )

    if file.content_type and file.content_type.lower() not in ALLOWED_CONTENT_TYPES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Noto'g'ri rasm MIME turi.",
        )

    data = await file.read()
    if not data:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Yuklangan fayl bo'sh.",
        )
    if len(data) > settings.max_upload_bytes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Rasm hajmi {settings.max_upload_mb} MB dan oshmasligi kerak.",
        )

    detected_ext = _detect_image_type(data)
    if detected_ext is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Fayl haqiqiy rasm emas (jpg/png/webp).",
        )

    safe_name = f"{uuid.uuid4().hex}{detected_ext}"
    target_path = settings.upload_path / safe_name
    target_path.write_bytes(data)

    # Also persist in database (survives Render ephemeral container restarts/deploys)
    mime_map = {".jpg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}
    try:
        from app.database import SessionLocal
        from app.models import StoredFile

        with SessionLocal() as db:
            db.merge(
                StoredFile(
                    filename=safe_name,
                    content_type=mime_map.get(detected_ext, "image/jpeg"),
                    data=data,
                )
            )
            db.commit()
    except Exception:
        pass

    return f"/uploads/{safe_name}"


def remove_uploaded_image(image_url: str | None, settings: Settings) -> None:
    if not image_url or not image_url.startswith("/uploads/"):
        return
    name = Path(image_url).name
    target = settings.upload_path / name
    if target.exists() and target.is_file():
        try:
            target.unlink()
        except OSError:
            pass
    try:
        from app.database import SessionLocal
        from app.models import StoredFile

        with SessionLocal() as db:
            row = db.get(StoredFile, name)
            if row is not None:
                db.delete(row)
                db.commit()
    except Exception:
        pass
