import logging
from typing import Optional

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode

from app.config import get_settings

logger = logging.getLogger(__name__)

_bot: Optional[Bot] = None
_dp: Optional[Dispatcher] = None


def get_bot() -> Optional[Bot]:
    global _bot
    if _bot is not None:
        return _bot
    settings = get_settings()
    token = (settings.bot_token or "").strip()
    if not token or token == "your_telegram_bot_token_here":
        return None
    _bot = Bot(
        token=token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    return _bot


def get_dispatcher() -> Dispatcher:
    global _dp
    if _dp is None:
        _dp = Dispatcher()
        from bot.handlers import router as bot_router

        _dp.include_router(bot_router)
    return _dp


async def close_bot() -> None:
    global _bot
    if _bot is not None:
        try:
            await _bot.session.close()
        except Exception as exc:  # pragma: no cover
            logger.warning("Bot session close warning: %s", exc)
        _bot = None
