"""Tests for handler helpers — especially the FSM "anchor message" pattern that
keeps multi-step text-input flows from spamming the chat with stacked messages.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.base import StorageKey
from aiogram.fsm.storage.memory import MemoryStorage

from strex_bot.handlers._helpers import (
    edit_anchor_or_reply,
    safe_html,
    set_fsm_anchor,
)


def _make_state() -> FSMContext:
    """Build a real in-memory FSMContext for use in helper tests."""
    storage = MemoryStorage()
    key = StorageKey(bot_id=1, chat_id=42, user_id=42, thread_id=None)
    return FSMContext(storage=storage, key=key)


def _make_message(*, message_id: int = 100, chat_id: int = 42) -> Any:
    """Build a stubbed aiogram Message with async bot methods.

    We only stub the bits the helpers touch — bot.edit_message_text,
    message.delete, message.answer, and the chat/message_id attributes.
    """
    msg = MagicMock(name="Message")
    msg.message_id = message_id
    msg.chat = MagicMock()
    msg.chat.id = chat_id
    msg.delete = AsyncMock()
    msg.answer = AsyncMock(return_value=_make_reply_message(chat_id=chat_id, message_id=999))
    msg.bot = MagicMock()
    msg.bot.edit_message_text = AsyncMock()
    return msg


def _make_reply_message(*, chat_id: int, message_id: int) -> Any:
    out = MagicMock(name="ReplyMessage")
    out.message_id = message_id
    out.chat = MagicMock()
    out.chat.id = chat_id
    return out


# ---------------- safe_html ----------------


def test_safe_html_escapes_dangerous_chars() -> None:
    assert safe_html("<#>") == "&lt;#&gt;"
    assert safe_html('a "b" & c') == "a &quot;b&quot; &amp; c"
    assert safe_html(None) == ""
    assert safe_html("") == ""


# ---------------- set_fsm_anchor ----------------


async def test_set_fsm_anchor_stores_message_coords_from_message() -> None:
    state = _make_state()
    msg = _make_message(message_id=555, chat_id=42)
    # Make isinstance(msg, Message) succeed for our isinstance-based dispatch.
    from aiogram.types import Message

    msg.__class__ = Message
    await set_fsm_anchor(state, msg)
    data = await state.get_data()
    assert data["_anchor_msg_id"] == 555
    assert data["_anchor_chat_id"] == 42


async def test_set_fsm_anchor_stores_message_coords_from_callback() -> None:
    state = _make_state()
    cb = MagicMock(name="CallbackQuery")
    # CallbackQuery.message is a Message — re-use our stub.
    cb.message = _make_message(message_id=777, chat_id=42)
    # But isinstance(cb, CallbackQuery) needs to be True for our branch.
    from aiogram.types import CallbackQuery, Message

    cb.__class__ = CallbackQuery
    cb.message.__class__ = Message
    await set_fsm_anchor(state, cb)
    data = await state.get_data()
    assert data["_anchor_msg_id"] == 777
    assert data["_anchor_chat_id"] == 42


# ---------------- edit_anchor_or_reply ----------------


async def test_edit_anchor_edits_in_place_and_deletes_user_input() -> None:
    """Happy path: anchor exists, edit succeeds, user's reply is deleted."""
    state = _make_state()
    await state.update_data(_anchor_msg_id=123, _anchor_chat_id=42)

    msg = _make_message()
    await edit_anchor_or_reply(msg, state, "Hello!", reply_markup=None)

    msg.delete.assert_awaited_once()
    msg.bot.edit_message_text.assert_awaited_once()
    call = msg.bot.edit_message_text.await_args
    assert call.kwargs["text"] == "Hello!"
    assert call.kwargs["chat_id"] == 42
    assert call.kwargs["message_id"] == 123
    msg.answer.assert_not_called()  # didn't fall back to send


async def test_edit_anchor_falls_back_when_edit_fails() -> None:
    """If edit_message_text raises, send a fresh message and re-anchor on it."""
    state = _make_state()
    await state.update_data(_anchor_msg_id=123, _anchor_chat_id=42)

    msg = _make_message()
    # Anchor was deleted by user manually → Telegram returns "message to edit not found".
    msg.bot.edit_message_text.side_effect = RuntimeError("message to edit not found")

    await edit_anchor_or_reply(msg, state, "Hello!", reply_markup=None)

    msg.delete.assert_awaited_once()
    msg.bot.edit_message_text.assert_awaited_once()
    msg.answer.assert_awaited_once()
    # State must now be re-anchored on the freshly-sent message.
    data = await state.get_data()
    assert data["_anchor_msg_id"] == 999  # the message_id our stub returned


async def test_edit_anchor_skips_delete_when_disabled() -> None:
    """delete_user_input=False keeps the user's typed text in chat."""
    state = _make_state()
    await state.update_data(_anchor_msg_id=123, _anchor_chat_id=42)

    msg = _make_message()
    await edit_anchor_or_reply(
        msg, state, "Keep my reply please", reply_markup=None, delete_user_input=False
    )

    msg.delete.assert_not_called()
    msg.bot.edit_message_text.assert_awaited_once()


async def test_edit_anchor_no_state_falls_back_to_send() -> None:
    """First-call edge case: no anchor stored yet → should just send a new message."""
    state = _make_state()
    msg = _make_message()
    await edit_anchor_or_reply(msg, state, "Hi!", reply_markup=None)
    msg.bot.edit_message_text.assert_not_called()
    msg.answer.assert_awaited_once()


async def test_edit_anchor_tolerates_delete_failure() -> None:
    """If we can't delete the user's message (e.g. >48h old), keep going."""
    state = _make_state()
    await state.update_data(_anchor_msg_id=123, _anchor_chat_id=42)

    msg = _make_message()
    msg.delete.side_effect = RuntimeError("can't delete")

    await edit_anchor_or_reply(msg, state, "Hello!", reply_markup=None)

    # Even though delete failed, edit must still happen.
    msg.bot.edit_message_text.assert_awaited_once()


# ---------------- "message is not modified" handling ----------------
#
# Regression: tapping Check Again on a still-waiting screen produced an
# identical edit. Telegram rejects identical edits with TelegramBadRequest.
# We must treat that as a silent no-op, NOT fall back to sending a new message
# (which was making the chat fill with duplicate "Still waiting..." cards).


async def test_answer_treats_not_modified_as_noop_no_duplicate() -> None:
    """`answer()` on a callback with identical content must NOT post a new message."""
    from aiogram.exceptions import TelegramBadRequest
    from aiogram.types import CallbackQuery, Message

    from strex_bot.handlers._helpers import answer

    cb = MagicMock(name="CallbackQuery")
    cb.message = MagicMock(name="OriginalMessage")
    cb.message.edit_text = AsyncMock(
        side_effect=TelegramBadRequest(method=MagicMock(), message="message is not modified")
    )
    cb.message.answer = AsyncMock()
    cb.answer = AsyncMock()
    # Make isinstance(cb, CallbackQuery) and isinstance(cb.message, Message) succeed.
    cb.__class__ = CallbackQuery
    cb.message.__class__ = Message

    await answer(cb, "Identical text")

    cb.message.edit_text.assert_awaited_once()
    cb.message.answer.assert_not_called()  # critical: no fallback duplicate
    cb.answer.assert_not_called()  # we didn't reach the Message-handler path


async def test_answer_other_bad_request_falls_back_to_send() -> None:
    """A different TelegramBadRequest (not 'not modified') should still fall back."""
    from aiogram.exceptions import TelegramBadRequest
    from aiogram.types import CallbackQuery, Message

    from strex_bot.handlers._helpers import answer

    cb = MagicMock(name="CallbackQuery")
    cb.message = MagicMock(name="OriginalMessage")
    cb.message.edit_text = AsyncMock(
        side_effect=TelegramBadRequest(method=MagicMock(), message="message to edit not found")
    )
    cb.message.answer = AsyncMock()
    cb.__class__ = CallbackQuery
    cb.message.__class__ = Message

    await answer(cb, "Different text")

    cb.message.edit_text.assert_awaited_once()
    cb.message.answer.assert_awaited_once()  # SHOULD fall back here


async def test_edit_anchor_treats_not_modified_as_noop() -> None:
    """The FSM-anchor path must also silently absorb 'message is not modified'."""
    from aiogram.exceptions import TelegramBadRequest

    state = _make_state()
    await state.update_data(_anchor_msg_id=123, _anchor_chat_id=42)

    msg = _make_message()
    msg.bot.edit_message_text.side_effect = TelegramBadRequest(
        method=MagicMock(), message="message is not modified"
    )

    await edit_anchor_or_reply(msg, state, "Same text", reply_markup=None)

    msg.bot.edit_message_text.assert_awaited_once()
    msg.answer.assert_not_called()  # critical: NO duplicate message sent


# Auto-asyncio mode is enabled in pyproject.toml — tests above are awaited automatically.
pytest  # silence "unused import" — pytest is required for the mode side effect
