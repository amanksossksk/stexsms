"""Bot bootstrap: builds Dispatcher, registers routers, wires services into `workflow_data`."""

from __future__ import annotations

import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage

from strex_bot import texts
from strex_bot.config import Settings
from strex_bot.db import Database, IssuedNumber
from strex_bot.handlers import build_router
from strex_bot.services.account_manager import AccountManager

logger = logging.getLogger(__name__)


def build_bot(settings: Settings) -> Bot:
    return Bot(
        token=settings.bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )


def build_dispatcher(
    *,
    settings: Settings,
    db: Database,
    account_manager: AccountManager,
) -> Dispatcher:
    dp = Dispatcher(storage=MemoryStorage())
    dp.workflow_data.update(
        {
            "settings": settings,
            "db": db,
            "account_manager": account_manager,
        }
    )
    dp.include_router(build_router())
    return dp


async def send_otp_notification(
    bot: Bot,
    tg_user_id: int,
    issued: IssuedNumber,
    code: str | None,
    message: str,
) -> None:
    """Format and deliver an incoming OTP/SMS to a Telegram user (auto-poll mode)."""
    import html as _html

    safe_msg = _html.escape(message[:1000])
    display = issued.display_number or f"+{issued.number}"
    number = _html.escape(display)
    if code:
        text = texts.OTP_FOUND.format(number=number, code=_html.escape(code), message=safe_msg)
    else:
        text = texts.OTP_FOUND_NO_CODE.format(number=number, message=safe_msg)
    try:
        await bot.send_message(tg_user_id, text)
    except Exception:
        logger.exception("Failed to deliver OTP to %s", tg_user_id)
