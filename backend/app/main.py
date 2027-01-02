import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from aiogram.types import BotCommand, MenuButtonWebApp, WebAppInfo

from app.config import get_settings
from app.database import SessionLocal, init_db
from app.routers import admin, auth, catalog, orders
from app.seed import seed_products_if_empty
from bot.bot import close_bot, get_bot, get_dispatcher

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger(__name__)


async def _run_polling() -> None:
    settings = get_settings()
    bot = get_bot()
    if bot is None:
        logger.info("BOT_TOKEN topilmadi — aiogram polling ishga tushirilmadi.")
        return
    try:
        await bot.set_my_commands(
            [
                BotCommand(command="start", description="Asosiy menyu va Mini App"),
                BotCommand(command="admin", description="Admin Panel (parol bilan)"),
                BotCommand(command="id", description="Telegram ID ni bilish"),
                BotCommand(command="help", description="Yordam"),
            ]
        )
        if settings.webapp_url.startswith("https://"):
            await bot.set_chat_menu_button(
                menu_button=MenuButtonWebApp(
                    text="🛍 Katalog",
                    web_app=WebAppInfo(url=settings.webapp_url),
                )
            )
            logger.info("Chat menu button sozlandi: %s", settings.webapp_url)
    except Exception as exc:
        logger.warning("Bot menu button/commands sozlashda ogohlantirish: %s", exc)

    dp = get_dispatcher()
    logger.info("Telegram bot polling ishga tushdi...")
    try:
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    except asyncio.CancelledError:
        logger.info("Telegram bot polling to'xtatildi.")
    except Exception as exc:
        logger.exception("Telegram bot polling xatosi: %s", exc)


async def _keep_alive_loop(url: str) -> None:
    import httpx

    ping_url = url.rstrip("/") + "/api/health"
    logger.info("Keep-alive faol: %s (har 10 daqiqada)", ping_url)
    await asyncio.sleep(60)
    while True:
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                await client.get(ping_url)
        except Exception as exc:
            logger.debug("Keep-alive ping ogohlantirish: %s", exc)
        await asyncio.sleep(600)


async def _daily_report_scheduler() -> None:
    """Send structured daily PDF report to every admin each evening at 21:00 Asia/Tashkent (UTC+5)."""
    from datetime import datetime, timedelta, timezone
    from bot.notifications import send_daily_pdf_report_to_admins

    tashkent_tz = timezone(timedelta(hours=5))
    last_sent_date = None
    logger.info("Kunlik kechki PDF hisobot jadvali faol (har kuni 21:00 Toshkent).")
    await asyncio.sleep(30)
    while True:
        try:
            now_t = datetime.now(tashkent_tz)
            if now_t.hour == 21 and last_sent_date != now_t.date():
                sent = await send_daily_pdf_report_to_admins()
                last_sent_date = now_t.date()
                logger.info("Kunlik kechki PDF hisobot %s ta adminga yuborildi.", sent)
        except asyncio.CancelledError:
            break
        except Exception as exc:
            logger.warning("Kunlik PDF jadvali ogohlantirishi: %s", exc)
        await asyncio.sleep(60)


async def _reminders_scheduler() -> None:
    """Check and dispatch active Reminder rows every minute using Asia/Tashkent (UTC+5) time."""
    from datetime import datetime, timedelta, timezone
    from sqlalchemy import select
    from app.models import Reminder
    from bot.notifications import dispatch_reminder

    tashkent_tz = timezone(timedelta(hours=5))
    logger.info("Eslatmalar jadvali faol (har daqiqada tekshiriladi).")
    await asyncio.sleep(45)
    while True:
        try:
            now_utc = datetime.now(timezone.utc)
            now_t = now_utc.astimezone(tashkent_tz)
            hhmm = now_t.strftime("%H:%M")

            due: list[tuple[int, str, str, str]] = []
            with SessionLocal() as db:
                reminders = list(
                    db.scalars(select(Reminder).where(Reminder.is_active.is_(True))).all()
                )
                for r in reminders:
                    if (r.send_time or "").strip() != hhmm:
                        continue
                    if r.last_sent_at is not None:
                        last_t = (
                            r.last_sent_at.replace(tzinfo=timezone.utc)
                            if r.last_sent_at.tzinfo is None
                            else r.last_sent_at
                        ).astimezone(tashkent_tz)
                        if (now_t.date() - last_t.date()).days < max(1, int(r.repeat_days or 1)):
                            continue
                    r.last_sent_at = now_utc
                    due.append((r.id, r.title, r.message, r.target))
                if due:
                    db.commit()

            for rid, title, message, target in due:
                sent, failed = await dispatch_reminder(title, message, target)
                logger.info("Eslatma #%s (%s) yuborildi: ok=%s, xato=%s", rid, target, sent, failed)
        except asyncio.CancelledError:
            break
        except Exception as exc:
            logger.warning("Eslatmalar jadvali ogohlantirishi: %s", exc)
        await asyncio.sleep(30)


async def _no_product_5days_watcher() -> None:
    """Send a daily alert to admins at 10:00 Tashkent time ONLY if no product was added in the last 5 days."""
    from datetime import datetime, timedelta, timezone
    from sqlalchemy import func, select
    from app.models import Product
    from bot.notifications import dispatch_reminder

    tashkent_tz = timezone(timedelta(hours=5))
    last_alert_date = None
    logger.info("5 kunlik mahsulot kiritilmaganlik nazorati faol (10:00 Toshkent).")
    await asyncio.sleep(50)
    while True:
        try:
            now_utc = datetime.now(timezone.utc)
            now_t = now_utc.astimezone(tashkent_tz)
            if now_t.hour == 10 and last_alert_date != now_t.date():
                with SessionLocal() as db:
                    latest_dt = db.scalar(select(func.max(Product.created_at)))
                if latest_dt is not None:
                    if latest_dt.tzinfo is None:
                        latest_dt = latest_dt.replace(tzinfo=timezone.utc)
                    days_since = (now_utc - latest_dt).total_seconds() / 86400.0
                else:
                    days_since = 999.0

                if days_since >= 5.0:
                    whole_days = int(days_since) if days_since < 900 else 5
                    sent, _ = await dispatch_reminder(
                        "Yangi mahsulot kiritilmadi",
                        f"{whole_days} kundan beri katalogga yangi mahsulot qo‘shilmadi! Iltimos, Admin Panelga kirib yangi mahsulot kiriting.",
                        "admins",
                    )
                    last_alert_date = now_t.date()
                    logger.info("5 kunlik mahsulot eslatmasi %s ta adminga yuborildi (oxirgi qo'shilganiga %.1f kun).", sent, days_since)
                else:
                    # Product was added within the last 5 days -> do NOT send alert
                    last_alert_date = now_t.date()
                    logger.debug("Oxirgi 5 kunda mahsulot qo'shilgan (%.1f kun) — eslatma yuborilmadi.", days_since)
        except asyncio.CancelledError:
            break
        except Exception as exc:
            logger.warning("5 kunlik mahsulot nazorati ogohlantirishi: %s", exc)
        await asyncio.sleep(60)


@asynccontextmanager
async def lifespan(_: FastAPI):
    settings = get_settings()
    init_db()
    if settings.seed_demo_data:
        with SessionLocal() as db:
            seed_products_if_empty(db)

    bot_task = None
    daily_report_task = None
    reminders_task = None
    no_product_task = None
    if settings.run_bot and get_bot() is not None:
        bot_task = asyncio.create_task(_run_polling())
        daily_report_task = asyncio.create_task(_daily_report_scheduler())
        reminders_task = asyncio.create_task(_reminders_scheduler())
        no_product_task = asyncio.create_task(_no_product_5days_watcher())

    keep_alive_task = None
    if settings.keep_alive and settings.webapp_url.startswith("https://"):
        keep_alive_task = asyncio.create_task(_keep_alive_loop(settings.webapp_url))

    yield

    for task in (bot_task, daily_report_task, reminders_task, no_product_task, keep_alive_task):
        if task is not None:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
    await close_bot()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="Sochiqchi Urgut API",
        description="Telegram Bot & Mini App backend for towel catalog, orders, and admin panel.",
        version="2.0.0",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(auth.router)
    app.include_router(catalog.router)
    app.include_router(orders.router)
    app.include_router(admin.router)

    @app.get("/api/health")
    def health():
        return {
            "status": "ok",
            "bot_configured": get_bot() is not None,
            "dev_auth_bypass": settings.dev_auth_bypass,
        }

    # Serve uploaded images from disk or persistent PostgreSQL fallback
    @app.get("/uploads/{filename}")
    def serve_uploaded_file(filename: str):
        from pathlib import Path
        from fastapi import HTTPException
        from fastapi.responses import Response
        from app.models import StoredFile

        safe_name = Path(filename).name
        disk_path = settings.upload_path / safe_name
        if disk_path.exists() and disk_path.is_file():
            return FileResponse(
                str(disk_path),
                headers={"Cache-Control": "public, max-age=86400"},
            )
        with SessionLocal() as db:
            row = db.get(StoredFile, safe_name)
            if row is not None:
                return Response(
                    content=row.data,
                    media_type=row.content_type or "image/jpeg",
                    headers={"Cache-Control": "public, max-age=86400"},
                )
        raise HTTPException(status_code=404, detail="Rasm topilmadi.")

    # Public HMAC-signed receipt page (exact view opened when scanning the QR code!)
    @app.get("/receipt/{order_id}/qr.svg")
    def public_receipt_qr(order_id: int, sig: str = ""):
        from fastapi import HTTPException
        from fastapi.responses import Response
        from app.auth import verify_receipt_sig
        from app.pdf_reports import generate_qr_svg

        if not verify_receipt_sig(order_id, sig, settings):
            raise HTTPException(status_code=403, detail="Noto'g'ri chek havolasi.")
        base_url = (settings.webapp_url or "https://sohiqchiurgut.onrender.com").rstrip("/")
        svg = generate_qr_svg(f"{base_url}/receipt/{order_id}?sig={sig}", size_px=180)
        return Response(content=svg, media_type="image/svg+xml")

    @app.get("/receipt/{order_id}/pdf")
    def public_receipt_pdf(order_id: int, sig: str = ""):
        from fastapi import HTTPException
        from fastapi.responses import Response
        from sqlalchemy import select
        from sqlalchemy.orm import selectinload
        from app.auth import verify_receipt_sig
        from app.models import Order
        from app.pdf_reports import generate_order_receipt_pdf

        if not verify_receipt_sig(order_id, sig, settings):
            raise HTTPException(status_code=403, detail="Noto'g'ri chek havolasi.")
        with SessionLocal() as db:
            order = db.scalar(
                select(Order).options(selectinload(Order.items)).where(Order.id == order_id)
            )
            if order is None:
                raise HTTPException(status_code=404, detail="Buyurtma topilmadi.")
            pdf_bytes = generate_order_receipt_pdf(order)
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="Sochiqchi_chek_{order_id}.pdf"'},
        )

    @app.get("/receipt/{order_id}")
    def public_receipt_html(order_id: int, sig: str = ""):
        import html as _h
        from datetime import timedelta, timezone
        from fastapi import HTTPException
        from fastapi.responses import HTMLResponse
        from sqlalchemy import select
        from sqlalchemy.orm import selectinload
        from app.auth import verify_receipt_sig
        from app.models import Order

        if not verify_receipt_sig(order_id, sig, settings):
            raise HTTPException(status_code=403, detail="Noto'g'ri chek havolasi.")
        with SessionLocal() as db:
            order = db.scalar(
                select(Order).options(selectinload(Order.items)).where(Order.id == order_id)
            )
            if order is None:
                raise HTTPException(status_code=404, detail="Buyurtma topilmadi.")

            tz5 = timezone(timedelta(hours=5))
            dt_str = "-"
            if order.created_at:
                dt = order.created_at if order.created_at.tzinfo else order.created_at.replace(tzinfo=timezone.utc)
                dt_str = dt.astimezone(tz5).strftime("%Y-%m-%d %H:%M")

            pay_map = {"naqd": "💵 Naqd (yetkazib berishda)", "karta": "💳 Karta", "demo_card": "💳 Karta"}
            pay_txt = pay_map.get((order.payment_method or "").lower(), order.payment_method or "-")
            fmt = lambda n: f"{int(n or 0):,}".replace(",", " ") + " so‘m"

            items_html = "".join(
                f"<tr><td>{_h.escape(it.product_name)}<br/><small>{_h.escape(it.size)}</small></td>"
                f"<td style='text-align:center;'>{it.quantity}</td>"
                f"<td style='text-align:right;'>{fmt(it.unit_price)}</td>"
                f"<td style='text-align:right;font-weight:700;'>{fmt(it.subtotal)}</td></tr>"
                for it in (order.items or [])
            )
            map_block = (
                f"<a class='btn btn-sec' href='https://maps.google.com/?q={order.latitude},{order.longitude}' target='_blank' rel='noopener'>🗺 Xaritada ochish</a>"
                if order.latitude is not None and order.longitude is not None
                else ""
            )
            note_row = f"<div><strong>Izoh:</strong> {_h.escape(order.note)}</div>" if order.note else ""
            adm_note_row = f"<div><strong>Admin/kuryer:</strong> {_h.escape(order.admin_note)}</div>" if order.admin_note else ""

            page = f"""<!DOCTYPE html>
<html lang="uz">
<head>
<meta charset="UTF-8"/>
<meta name="viewport" content="width=device-width,initial-scale=1.0"/>
<title>Sochiqchi Urgut — Chek #{order.id}</title>
<style>
  body{{margin:0;padding:16px;background:#0b1218;color:#0f172a;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;}}
  .receipt{{max-width:440px;margin:0 auto;background:#fff;border-radius:16px;padding:20px;box-shadow:0 12px 32px rgba(0,0,0,0.4);}}
  .brand{{text-align:center;border-bottom:2px dashed #cbd5e1;padding-bottom:12px;margin-bottom:12px;}}
  .brand h1{{margin:0;color:#0f766e;font-size:22px;}}
  .brand p{{margin:4px 0 0;color:#475569;font-size:12px;font-weight:600;}}
  .meta{{font-size:13px;line-height:1.55;margin-bottom:12px;background:#f8fafc;padding:10px 12px;border-radius:10px;border:1px solid #e2e8f0;}}
  table{{width:100%;border-collapse:collapse;font-size:12px;margin-bottom:12px;}}
  th{{background:#0f766e;color:#fff;padding:7px 6px;text-align:left;}}
  td{{padding:7px 6px;border-bottom:1px solid #e2e8f0;vertical-align:top;}}
  td small{{color:#64748b;}}
  .total{{display:flex;justify-content:space-between;align-items:center;background:#e6f4f2;border:1.5px solid #0f766e;border-radius:10px;padding:10px 12px;font-size:16px;font-weight:800;color:#0f766e;margin-bottom:14px;}}
  .qr-box{{display:flex;align-items:center;gap:12px;border:1px solid #cbd5e1;border-radius:10px;padding:10px;margin-bottom:14px;}}
  .qr-box img{{width:104px;height:104px;flex-shrink:0;}}
  .qr-box p{{margin:0;font-size:12px;color:#475569;line-height:1.4;}}
  .actions{{display:flex;gap:8px;flex-wrap:wrap;}}
  .btn{{flex:1;text-align:center;text-decoration:none;border:none;border-radius:10px;padding:10px 12px;font-size:13px;font-weight:700;cursor:pointer;background:#0f766e;color:#fff;}}
  .btn-sec{{background:#f1f5f9;color:#0f172a;border:1px solid #cbd5e1;}}
  @media print{{body{{background:#fff;padding:0;}}.receipt{{box-shadow:none;}}.actions{{display:none;}}}}
</style>
</head>
<body>
  <div class="receipt">
    <div class="brand">
      <h1>Sochiqchi Urgut</h1>
      <p>BUYURTMA CHEKI #{order.id} &middot; {_h.escape(dt_str)} (Toshkent)</p>
    </div>
    <div class="meta">
      <div><strong>Mijoz:</strong> {_h.escape(order.customer_name)}</div>
      <div><strong>Telefon:</strong> {_h.escape(order.customer_phone)}</div>
      <div><strong>Manzil:</strong> {_h.escape(order.delivery_address or "-")}</div>
      <div><strong>To‘lov:</strong> {_h.escape(pay_txt)}</div>
      {note_row}{adm_note_row}
    </div>
    <table>
      <thead><tr><th>Mahsulot</th><th style="text-align:center;">Soni</th><th style="text-align:right;">Narxi</th><th style="text-align:right;">Jami</th></tr></thead>
      <tbody>{items_html}</tbody>
    </table>
    <div class="total"><span>JAMI:</span><span>{fmt(order.total_amount)}</span></div>
    <div class="qr-box">
      <img src="/receipt/{order.id}/qr.svg?sig={_h.escape(sig)}" alt="QR kod"/>
      <p><strong>QR kod</strong><br/>Dastavchik buyurtmani tekshirish yoki lokatsiyani ochish uchun skanerlashi mumkin.<br/><em>Xaridingiz uchun rahmat!</em></p>
    </div>
    <div class="actions">
      <button class="btn" onclick="window.print()">🖨 Chop etish</button>
      <a class="btn btn-sec" href="/receipt/{order.id}/pdf?sig={_h.escape(sig)}">📄 PDF yuklash</a>
      {map_block}
    </div>
  </div>
</body>
</html>"""
        return HTMLResponse(content=page)

    # Serve Mini App static assets
    webapp_path = settings.webapp_path
    if (webapp_path / "css").exists():
        app.mount("/css", StaticFiles(directory=str(webapp_path / "css")), name="css")
    if (webapp_path / "js").exists():
        app.mount("/js", StaticFiles(directory=str(webapp_path / "js")), name="js")

    @app.get("/")
    def serve_webapp_index():
        index_file = webapp_path / "index.html"
        if index_file.exists():
            return FileResponse(str(index_file))
        return {"message": "Sohiqchiurgut API ishlayapti. webapp/index.html topilmadi."}

    return app


app = create_app()
