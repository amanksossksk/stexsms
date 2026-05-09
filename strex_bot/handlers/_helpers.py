"""Helpers shared by handlers."""

from __future__ import annotations

import html

from aiogram.types import CallbackQuery, Message

from strex_bot.services.account_manager import AccountManager


async def is_linked(am: AccountManager, tg_user_id: int) -> bool:
    client = await am.get_client(tg_user_id)
    return client is not None


def safe_html(text: str | None) -> str:
    if not text:
        return ""
    return html.escape(text)


async def answer(target: Message | CallbackQuery, text: str, **kwargs: object) -> None:
    """Send `text` either as a new message (Message handler) or by editing the message
    that owns the callback button (CallbackQuery handler), with a graceful fallback."""
    if isinstance(target, CallbackQuery):
        msg = target.message
        if isinstance(msg, Message):
            try:
                await msg.edit_text(text, **kwargs)  # type: ignore[arg-type]
                return
            except Exception:
                # Editing isn't always possible (old message, no text, etc.) — fall back.
                pass
            await msg.answer(text, **kwargs)  # type: ignore[arg-type]
            return
    await target.answer(text, **kwargs)  # type: ignore[arg-type]
