"""Tests for the 2FA / TOTP feature: secret normalization, OTP generation,
and the handler's delete-then-reply-then-self-destruct flow.
"""

from __future__ import annotations

import asyncio
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pyotp
import pytest

from strex_bot.handlers import totp as totp_handler
from strex_bot.services.totp import generate_otp, normalize_secret

# ---------------- normalize_secret ----------------


@pytest.mark.parametrize(
    "raw,expected",
    [
        # Real-world authenticator-app paste with spaces.
        ("HHP7 VLOL 6ROM GU5J RZQX CR5Y B57L HU56", "HHP7VLOL6ROMGU5JRZQXCR5YB57LHU56"),
        # Lowercase → uppercase.
        ("jbswy3dpehpk3pxp", "JBSWY3DPEHPK3PXP"),
        # Dashes and underscores OK.
        ("JBSWY3DP-EHPK_3PXP", "JBSWY3DPEHPK3PXP"),
        # Padding accepted.
        ("MFRGGZDFMZTWQ2LK===", "MFRGGZDFMZTWQ2LK==="),
        # Tabs / newlines treated as whitespace.
        ("JBSWY3DP\tEHPK\n3PXP", "JBSWY3DPEHPK3PXP"),
    ],
)
def test_normalize_secret_happy_paths(raw: str, expected: str) -> None:
    assert normalize_secret(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "",  # empty
        None,  # None
        "short",  # < 16 chars
        "HELLO WORLD!!!",  # contains chars outside [A-Z2-7]
        "01234567890123456",  # contains 0 and 1 (not base32)
        "a" * 200,  # too long even after upper (>128)
        "Tap Check Again",  # plain English, contains lowercase + spaces
        "+12345678901234",  # phone-like, not base32
    ],
)
def test_normalize_secret_rejects_non_base32(raw: Any) -> None:
    assert normalize_secret(raw) is None


def test_normalize_secret_strips_outer_whitespace() -> None:
    assert normalize_secret("   JBSWY3DPEHPK3PXP   ") == "JBSWY3DPEHPK3PXP"


# ---------------- generate_otp ----------------


def test_generate_otp_matches_pyotp_reference() -> None:
    """Our wrapper must agree byte-for-byte with pyotp.TOTP.now()."""
    secret = "HHP7VLOL6ROMGU5JRZQXCR5YB57LHU56"
    result = generate_otp(secret)
    assert result.code == pyotp.TOTP(secret).now()
    assert len(result.code) == 6
    assert result.code.isdigit()
    assert result.interval == 30
    assert 1 <= result.seconds_remaining <= 30


def test_generate_otp_raises_on_invalid_base32() -> None:
    # pyotp accepts the string but raises on .now() decode. Our wrapper turns
    # that into a clean ValueError.
    with pytest.raises(ValueError):
        generate_otp("NOTBASE32!!!")


# ---------------- handler: cmd_totp and msg_maybe_totp ----------------


def _make_msg(text: str | None) -> Any:
    msg = MagicMock(name="Message")
    msg.text = text
    msg.chat = MagicMock()
    msg.chat.id = 42
    msg.message_id = 100
    msg.delete = AsyncMock()
    reply = MagicMock(name="ReplyMessage")
    reply.chat = MagicMock()
    reply.chat.id = 42
    reply.message_id = 200
    msg.answer = AsyncMock(return_value=reply)
    msg.bot = MagicMock()
    msg.bot.delete_message = AsyncMock()
    return msg


async def test_msg_maybe_totp_ignores_non_base32_text() -> None:
    msg = _make_msg("just regular chat, not a 2fa key")
    await totp_handler.msg_maybe_totp(msg)
    msg.delete.assert_not_called()
    msg.answer.assert_not_called()


async def test_msg_maybe_totp_handles_pasted_secret() -> None:
    """Happy path: paste with spaces → delete user msg, send OTP, schedule auto-delete."""
    msg = _make_msg("HHP7 VLOL 6ROM GU5J RZQX CR5Y B57L HU56")
    await totp_handler.msg_maybe_totp(msg)

    # The user's paste was deleted.
    msg.delete.assert_awaited_once()
    # The bot replied.
    msg.answer.assert_awaited_once()
    sent_text = msg.answer.await_args.args[0]
    assert "2FA code" in sent_text
    assert "self-destruct" in sent_text

    # An auto-delete task was scheduled. Wait for it (since we're using a
    # zero-second monkeypatch in another test, here we cancel pending tasks).
    pending = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
    for t in pending:
        t.cancel()


async def test_msg_maybe_totp_replies_with_error_for_invalid_secret(monkeypatch: Any) -> None:
    """If pyotp decoding fails after normalization (e.g. bad padding length),
    the bot must reply with an error message instead of crashing — and that
    error message also auto-deletes.
    """

    # Force generate_otp to raise so we exercise the error branch.
    def _raise(_: str) -> None:
        raise ValueError("simulated decode error")

    monkeypatch.setattr(totp_handler, "generate_otp", _raise)

    msg = _make_msg("HHP7VLOL6ROMGU5JRZQXCR5YB57LHU56")
    await totp_handler.msg_maybe_totp(msg)

    msg.delete.assert_awaited_once()
    msg.answer.assert_awaited_once()
    sent_text = msg.answer.await_args.args[0]
    assert "Couldn't generate" in sent_text

    # Cancel any spawned auto-delete task so the test doesn't hang.
    pending = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
    for t in pending:
        t.cancel()


async def test_msg_maybe_totp_keeps_going_when_delete_fails() -> None:
    """If we can't delete the user's paste (e.g. no admin in a group), we must
    still deliver the OTP."""
    msg = _make_msg("HHP7 VLOL 6ROM GU5J RZQX CR5Y B57L HU56")
    msg.delete.side_effect = RuntimeError("not allowed to delete")
    await totp_handler.msg_maybe_totp(msg)

    msg.answer.assert_awaited_once()
    pending = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
    for t in pending:
        t.cancel()


async def test_cmd_totp_without_args_shows_prompt() -> None:
    msg = _make_msg(None)
    cmd = MagicMock()
    cmd.args = None
    await totp_handler.cmd_totp(msg, cmd)
    msg.answer.assert_awaited_once()
    sent_text = msg.answer.await_args.args[0]
    assert "TOTP generator" in sent_text


async def test_cmd_totp_with_invalid_secret_replies_with_error() -> None:
    msg = _make_msg(None)
    cmd = MagicMock()
    cmd.args = "short"
    await totp_handler.cmd_totp(msg, cmd)
    msg.answer.assert_awaited_once()
    sent_text = msg.answer.await_args.args[0]
    assert "Couldn't generate" in sent_text or "Expected a base32" in sent_text


async def test_cmd_totp_with_valid_secret_delegates_to_handler() -> None:
    """The /totp command with a valid base32 secret goes through the same path
    as auto-detect (deletes user msg, sends OTP, schedules auto-delete)."""
    msg = _make_msg(None)
    cmd = MagicMock()
    cmd.args = "HHP7 VLOL 6ROM GU5J RZQX CR5Y B57L HU56"
    await totp_handler.cmd_totp(msg, cmd)

    msg.delete.assert_awaited_once()
    msg.answer.assert_awaited_once()
    sent_text = msg.answer.await_args.args[0]
    assert "2FA code" in sent_text
    pending = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
    for t in pending:
        t.cancel()


async def test_delete_after_calls_bot_delete_message() -> None:
    """The auto-delete coroutine should call ``bot.delete_message`` after sleep
    completes. We use a 0-second delay so the test runs fast.
    """
    bot = MagicMock()
    bot.delete_message = AsyncMock()
    await totp_handler._delete_after(bot, chat_id=42, message_id=200, delay=0)
    bot.delete_message.assert_awaited_once_with(chat_id=42, message_id=200)


async def test_delete_after_swallows_errors() -> None:
    """If the message is already gone or we can't delete, don't raise."""
    bot = MagicMock()
    bot.delete_message = AsyncMock(side_effect=RuntimeError("not found"))
    # Must not raise.
    await totp_handler._delete_after(bot, chat_id=42, message_id=200, delay=0)


# Auto-asyncio mode is enabled via pyproject.toml.
pytest  # silence "unused import" warning — pytest required for the mode side effect
