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


@asynccontextmanager
async def lifespan(_: FastAPI):
    settings = get_settings()
    init_db()
    if settings.seed_demo_data:
        with SessionLocal() as db:
            seed_products_if_empty(db)

    bot_task = None
    if settings.run_bot and get_bot() is not None:
        bot_task = asyncio.create_task(_run_polling())

    yield

    if bot_task is not None:
        bot_task.cancel()
        try:
            await bot_task
        except asyncio.CancelledError:
            pass
    await close_bot()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="Sohiqchiurgut API",
        description="Telegram Bot & Mini App backend for towel catalog, demo checkout, and admin panel.",
        version="1.0.0",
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

    # Serve uploaded product images
    app.mount("/uploads", StaticFiles(directory=str(settings.upload_path)), name="uploads")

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
