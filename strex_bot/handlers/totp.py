"""2FA / TOTP code generator.

Behavior:
1. User pastes a base32 secret (with or without spaces/dashes).
2. Bot deletes the user's message immediately so the secret doesn't linger.
3. Bot replies with the current 6-digit TOTP plus the seconds remaining.
4. Bot deletes its own reply after ``_AUTO_DELETE_SECONDS`` (default 30 s).

Also exposes a ``/totp <secret>`` command for explicit invocation.

This handler intentionally only fires when no FSM flow is active (``StateFilter(None)``)
so it never swallows email/password/range inputs from the link-account or
get-number flows.
"""

from __future__ import annotations

import asyncio
import logging

from aiogram import Bot, F, Router
from aiogram.filters import Command, CommandObject, StateFilter
from aiogram.types import Message

from strex_bot import texts
from strex_bot.services.totp import generate_otp, normalize_secret

from ._helpers import safe_html

logger = logging.getLogger(__name__)
router = Router(name="totp")

# How long the reply stays in chat before it auto-deletes.
_AUTO_DELETE_SECONDS = 30

# Hold strong refs to spawned auto-delete tasks so they aren't garbage-collected
# before they get a chance to run (per asyncio.create_task docs / RUF006).
_pending_deletes: set[asyncio.Task[None]] = set()


def _schedule_auto_delete(bot: Bot, chat_id: int, message_id: int) -> None:
    task = asyncio.create_task(_delete_after(bot, chat_id, message_id, _AUTO_DELETE_SECONDS))
    _pending_deletes.add(task)
    task.add_done_callback(_pending_deletes.discard)


async def _delete_after(bot: Bot, chat_id: int, message_id: int, delay: float) -> None:
    """Sleep ``delay`` seconds then quietly try to delete the given message."""
    try:
        await asyncio.sleep(delay)
        await bot.delete_message(chat_id=chat_id, message_id=message_id)
    except Exception:
        # Best-effort: message may already be gone, or > 48 h old, or bot
        # could lack delete perms in a group — don't crash the loop.
        logger.debug("TOTP auto-delete failed", exc_info=True)


async def _handle_secret(message: Message, secret: str) -> None:
    """Shared implementation: delete the user's message (if we can), reply with
    the current OTP, and schedule the reply's self-destruct.
    """
    # Step 1: delete the user's paste so the secret doesn't sit in chat.
    try:
        await message.delete()
    except Exception:
        # Permissions / >48h / etc. — keep going; we still want to deliver the OTP.
        logger.debug("TOTP: couldn't delete user message", exc_info=True)

    # Step 2: generate the code.
    try:
        result = generate_otp(secret)
    except ValueError as exc:
        reply = await message.answer(
            texts.TOTP_INVALID.format(reason=safe_html(str(exc))),
        )
        if message.bot is not None:
            _schedule_auto_delete(message.bot, reply.chat.id, reply.message_id)
        return

    # Step 3: send the OTP and schedule its deletion.
    text = texts.TOTP_RESULT.format(
        code=result.code,
        seconds=result.seconds_remaining,
        auto_delete=_AUTO_DELETE_SECONDS,
    )
    reply = await message.answer(text)
    if message.bot is not None:
        _schedule_auto_delete(message.bot, reply.chat.id, reply.message_id)


@router.message(Command("totp"), StateFilter(None))
async def cmd_totp(message: Message, command: CommandObject) -> None:
    """``/totp <secret>`` — explicit form, useful when auto-detect doesn't catch
    the pasted text (e.g. when the secret is inside a longer message).
    """
    arg = (command.args or "").strip()
    if not arg:
        await message.answer(texts.TOTP_PROMPT)
        return
    secret = normalize_secret(arg)
    if secret is None:
        await message.answer(texts.TOTP_INVALID.format(reason="not a base32 secret"))
        return
    await _handle_secret(message, secret)


@router.message(StateFilter(None), F.text)
async def msg_maybe_totp(message: Message) -> None:
    """Catch-all for plain text outside FSM flows: if it looks like a base32
    secret, treat it as a TOTP request. Otherwise silently no-op (existing
    behavior — the bot has never replied to arbitrary text).
    """
    secret = normalize_secret(message.text)
    if secret is None:
        return
    await _handle_secret(message, secret)
