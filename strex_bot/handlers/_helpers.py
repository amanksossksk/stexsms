"""Helpers shared by handlers."""

from __future__ import annotations

import html
import logging

from aiogram.exceptions import TelegramBadRequest
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message

from strex_bot.services.account_manager import AccountManager

logger = logging.getLogger(__name__)


def _is_not_modified(exc: BaseException) -> bool:
    """Telegram returns 'message is not modified' when the edited content (text +
    keyboard) is byte-for-byte identical to the existing message. That's a no-op,
    not an error — pretend we succeeded so we don't fall back to sending a new
    duplicate message and spam the chat.
    """
    msg = str(exc).lower()
    return "message is not modified" in msg or "message is not modified" in repr(exc).lower()


async def is_linked(am: AccountManager, tg_user_id: int) -> bool:
    client = await am.get_client(tg_user_id)
    return client is not None


def safe_html(text: str | None) -> str:
    if not text:
        return ""
    return html.escape(text)


async def answer(target: Message | CallbackQuery, text: str, **kwargs: object) -> None:
    """Render `text` either as a new message (Message handler) or by editing the
    message that owns the callback button (CallbackQuery handler), with a graceful
    fallback. This is the "edit-in-place" path that keeps chats from filling up
    with stacked stale messages.

    For FSM text-input flows where the user keeps typing replies, see
    `set_fsm_anchor` and `edit_anchor_or_reply` instead.
    """
    if isinstance(target, CallbackQuery):
        msg = target.message
        if isinstance(msg, Message):
            try:
                await msg.edit_text(text, **kwargs)  # type: ignore[arg-type]
                return
            except TelegramBadRequest as e:
                # "message is not modified" → silent no-op; the existing message
                # already shows what we wanted, so DON'T spawn a duplicate.
                if _is_not_modified(e):
                    return
                logger.debug("answer(): edit_text rejected, falling back to send", exc_info=True)
            except Exception:
                # Editing isn't always possible (old message, no text, etc.) — fall back.
                logger.debug("answer(): edit_text failed, falling back to send", exc_info=True)
            await msg.answer(text, **kwargs)  # type: ignore[arg-type]
            return
    await target.answer(text, **kwargs)  # type: ignore[arg-type]


# ---------------- FSM "anchor message" pattern ----------------
#
# Goal: keep the chat tidy during multi-step text-input flows (link account,
# get number, etc.). Without this, every user reply + bot prompt stacks up
# as separate messages. With this, the bot's prompt message becomes an
# "anchor" — the bot edits that single message in place at every step, and
# the user's typed reply is auto-deleted as soon as we've consumed it.


async def set_fsm_anchor(state: FSMContext, source: Message | CallbackQuery) -> None:
    """Record the anchor (chat_id + message_id) that subsequent FSM steps should edit.

    Call this from the callback that starts an FSM flow, AFTER `answer()` has
    already turned the callback's source message into the first prompt.
    """
    msg: Message | None = None
    if isinstance(source, CallbackQuery):
        if isinstance(source.message, Message):
            msg = source.message
    elif isinstance(source, Message):
        msg = source
    if msg is None:
        return
    await state.update_data(_anchor_msg_id=msg.message_id, _anchor_chat_id=msg.chat.id)


async def edit_anchor_or_reply(
    message: Message,
    state: FSMContext,
    text: str,
    *,
    reply_markup: InlineKeyboardMarkup | None = None,
    delete_user_input: bool = True,
) -> None:
    """Replace the FSM anchor message's content (edit-in-place) and clean up the user's reply.

    Steps:
    1. Optionally delete the user's incoming message (so the chat stays clean).
       Defaults to True. Pass False if you want to keep what the user typed.
    2. Try to edit the previously-stored anchor message in place.
    3. If editing fails (e.g. anchor was deleted manually), fall back to sending
       a new message and re-anchor on it.
    """
    if delete_user_input:
        try:
            await message.delete()
        except Exception:
            pass

    data = await state.get_data()
    anchor_id = data.get("_anchor_msg_id")
    anchor_chat = data.get("_anchor_chat_id")
    bot = message.bot
    if bot is not None and isinstance(anchor_id, int) and isinstance(anchor_chat, int):
        try:
            await bot.edit_message_text(
                text=text,
                chat_id=anchor_chat,
                message_id=anchor_id,
                reply_markup=reply_markup,
            )
            return
        except TelegramBadRequest as e:
            # No-op edit (identical content) → leave anchor as-is, do NOT send a duplicate.
            if _is_not_modified(e):
                return
            logger.debug("edit_anchor_or_reply: edit rejected, falling back", exc_info=True)
        except Exception:
            logger.debug("edit_anchor_or_reply: edit failed, falling back to send", exc_info=True)

    sent = await message.answer(text, reply_markup=reply_markup)
    # Re-anchor on the freshly-sent message so subsequent steps can edit it.
    await state.update_data(_anchor_msg_id=sent.message_id, _anchor_chat_id=sent.chat.id)
