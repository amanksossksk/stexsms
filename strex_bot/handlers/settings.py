"""Settings: link / unlink / refresh Strex account."""

from __future__ import annotations

import logging
import re

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from strex_bot import texts
from strex_bot.keyboards import back_to_main, cancel_kb, confirm_unlink_kb, settings_menu
from strex_bot.services.account_manager import AccountManager
from strex_bot.services.strex import StrexAuthError, StrexError
from strex_bot.states import LinkAccount

from ._helpers import answer, is_linked, safe_html

logger = logging.getLogger(__name__)
router = Router(name="settings")

_EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")


@router.callback_query(F.data == "menu:settings")
async def cb_settings(cb: CallbackQuery, account_manager: AccountManager) -> None:
    if cb.from_user is None:
        return
    linked = await is_linked(account_manager, cb.from_user.id)
    header = (
        "⚙️ <b>Settings</b>\n\nYour Strex account is currently <b>linked</b>."
        if linked
        else "⚙️ <b>Settings</b>\n\nNo Strex account linked yet."
    )
    await answer(cb, header, reply_markup=settings_menu(linked=linked))
    await cb.answer()


# ---------- Link flow ----------


@router.callback_query(F.data == "settings:link")
async def cb_link_start(cb: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(LinkAccount.waiting_email)
    await answer(cb, texts.LINK_PROMPT_EMAIL, reply_markup=cancel_kb())
    await cb.answer()


@router.message(LinkAccount.waiting_email)
async def msg_link_email(message: Message, state: FSMContext) -> None:
    email = (message.text or "").strip()
    if not _EMAIL_RE.match(email):
        await message.answer(texts.LINK_INVALID_EMAIL, reply_markup=cancel_kb())
        return
    await state.update_data(email=email)
    await state.set_state(LinkAccount.waiting_password)
    await message.answer(texts.LINK_PROMPT_PASSWORD, reply_markup=cancel_kb())


@router.message(LinkAccount.waiting_password)
async def msg_link_password(
    message: Message,
    state: FSMContext,
    account_manager: AccountManager,
) -> None:
    if message.from_user is None:
        return
    password = (message.text or "").strip()
    data = await state.get_data()
    email = data.get("email") or ""

    # Try to delete the user's password message immediately for safety.
    try:
        await message.delete()
    except Exception:
        pass

    if not password:
        await message.answer("❌ Empty password. Send /cancel to abort or try again.")
        return

    try:
        login = await account_manager.link_account(message.from_user.id, email, password)
    except StrexAuthError as exc:
        await state.clear()
        await message.answer(
            texts.LINK_LOGIN_FAILED.format(reason=safe_html(str(exc))),
            reply_markup=settings_menu(linked=False),
        )
        return
    except StrexError as exc:
        await state.clear()
        logger.exception("Link account failed for %s", message.from_user.id)
        await message.answer(
            texts.LINK_LOGIN_FAILED.format(reason=safe_html(str(exc) or "network error")),
            reply_markup=settings_menu(linked=False),
        )
        return

    await state.clear()
    ttl_h = max(0.0, (login.expires_at - _now()) / 3600.0)
    await message.answer(
        texts.LINK_SUCCESS.format(
            email=safe_html(login.email or email),
            username=safe_html(login.username or "—"),
            balance=login.balance or 0.0,
            ttl_h=ttl_h,
        ),
        reply_markup=settings_menu(linked=True),
    )


# ---------- Unlink flow ----------


@router.callback_query(F.data == "settings:unlink")
async def cb_unlink_confirm(cb: CallbackQuery) -> None:
    await answer(
        cb,
        "⚠️ Unlink your Strex account from this bot? Your stored credentials will be deleted.",
        reply_markup=confirm_unlink_kb(),
    )
    await cb.answer()


@router.callback_query(F.data == "settings:unlink_yes")
async def cb_unlink_yes(cb: CallbackQuery, account_manager: AccountManager) -> None:
    if cb.from_user is None:
        return
    await account_manager.unlink_account(cb.from_user.id)
    await answer(cb, texts.UNLINK_DONE, reply_markup=settings_menu(linked=False))
    await cb.answer("Unlinked")


# ---------- Manual refresh ----------


@router.callback_query(F.data == "settings:refresh")
async def cb_refresh(cb: CallbackQuery, account_manager: AccountManager) -> None:
    if cb.from_user is None:
        return
    client = await account_manager.get_client(cb.from_user.id)
    if client is None:
        await answer(cb, texts.NOT_LINKED, reply_markup=settings_menu(linked=False))
        await cb.answer()
        return
    try:
        login = await client.login()
    except StrexAuthError as exc:
        await answer(
            cb,
            texts.LINK_LOGIN_FAILED.format(reason=safe_html(str(exc))),
            reply_markup=settings_menu(linked=True),
        )
        await cb.answer("Refresh failed", show_alert=True)
        return
    except StrexError as exc:
        await answer(
            cb,
            texts.LINK_LOGIN_FAILED.format(reason=safe_html(str(exc))),
            reply_markup=settings_menu(linked=True),
        )
        await cb.answer("Refresh failed", show_alert=True)
        return

    # Persist refreshed token.
    await account_manager._db.update_token(
        cb.from_user.id,
        token=login.token,
        expires_at=login.expires_at,
        strex_uid=login.uid,
        username=login.username,
    )
    ttl_h = max(0.0, (login.expires_at - _now()) / 3600.0)
    await answer(
        cb,
        f"🔄 Token refreshed.\nValid for ~<b>{ttl_h:.1f} h</b>.",
        reply_markup=settings_menu(linked=True),
    )
    await cb.answer("Token refreshed")


def _now() -> int:
    import time

    return int(time.time())


# ---------- Fallback: catch help-request from non-linked menu ----------


@router.callback_query(F.data == "settings:none")
async def cb_settings_none(cb: CallbackQuery) -> None:
    await answer(cb, texts.NOT_LINKED, reply_markup=back_to_main())
    await cb.answer()
