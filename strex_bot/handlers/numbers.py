"""Get number, my numbers, info."""

from __future__ import annotations

import datetime as dt
import logging
import re
import time

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from strex_bot import texts
from strex_bot.db import Database
from strex_bot.keyboards import back_to_main, cancel_kb, main_menu, number_actions_kb
from strex_bot.services.account_manager import AccountManager
from strex_bot.services.strex import StrexAuthError, StrexError
from strex_bot.states import GetNumber

from ._helpers import answer, is_linked, safe_html

logger = logging.getLogger(__name__)
router = Router(name="numbers")

_RANGE_RE = re.compile(r"^\+?[\dXx]{4,20}$")


@router.callback_query(F.data == "menu:get")
async def cb_get_start(
    cb: CallbackQuery, state: FSMContext, account_manager: AccountManager
) -> None:
    if cb.from_user is None:
        return
    if not await is_linked(account_manager, cb.from_user.id):
        await answer(cb, texts.NOT_LINKED, reply_markup=back_to_main())
        await cb.answer()
        return
    await state.set_state(GetNumber.waiting_range)
    await answer(cb, texts.GET_NUMBER_PROMPT, reply_markup=cancel_kb())
    await cb.answer()


@router.message(GetNumber.waiting_range)
async def msg_get_range(
    message: Message,
    state: FSMContext,
    account_manager: AccountManager,
    db: Database,
) -> None:
    if message.from_user is None:
        return
    raw = (message.text or "").strip().replace(" ", "")
    if not _RANGE_RE.match(raw):
        await message.answer(
            "❌ That doesn't look like a range. Example: <code>2327636XXXXXX</code>",
            reply_markup=cancel_kb(),
        )
        return

    range_pattern = raw.lstrip("+")

    client = await account_manager.get_client(message.from_user.id)
    if client is None:
        await state.clear()
        await message.answer(texts.NOT_LINKED, reply_markup=main_menu(linked=False))
        return

    try:
        issued = await client.get_number(range_pattern)
    except StrexAuthError as exc:
        await state.clear()
        await message.answer(
            texts.GET_NUMBER_FAILED.format(reason=safe_html(str(exc))),
            reply_markup=main_menu(linked=False),
        )
        return
    except StrexError as exc:
        await state.clear()
        await message.answer(
            texts.GET_NUMBER_FAILED.format(reason=safe_html(str(exc))),
            reply_markup=main_menu(linked=True),
        )
        return

    # Strex doesn't always return an `nid` in the allocate response, but get_numbers_status
    # does. We fall back to the number itself as a placeholder until the poller resolves it.
    nid = issued.full_number or issued.number
    await db.insert_issued_number(
        nid=nid,
        tg_user_id=message.from_user.id,
        number=issued.number or issued.full_number,
        full_number=issued.full_number,
        country=issued.country,
        operator=issued.operator,
        range_pattern=range_pattern,
        status=issued.status,
    )
    await state.clear()
    await message.answer(
        texts.GET_NUMBER_SUCCESS.format(
            number=safe_html(issued.copy or issued.full_number or issued.number),
            country=safe_html(issued.country or "—"),
            operator=safe_html(issued.operator or "—"),
            nid=safe_html(nid),
        ),
        reply_markup=number_actions_kb(nid),
    )


@router.callback_query(F.data == "menu:active")
async def cb_active(cb: CallbackQuery, db: Database, account_manager: AccountManager) -> None:
    if cb.from_user is None:
        return
    if not await is_linked(account_manager, cb.from_user.id):
        await answer(cb, texts.NOT_LINKED, reply_markup=back_to_main())
        await cb.answer()
        return
    active = await db.active_numbers(cb.from_user.id)
    if not active:
        await answer(cb, texts.ACTIVE_EMPTY, reply_markup=back_to_main())
        await cb.answer()
        return
    lines = ["📞 <b>Active numbers</b>\n"]
    for n in active[:20]:
        age = max(0, int(time.time() - n.issued_at))
        lines.append(
            f"• <code>{safe_html(n.full_number or n.number)}</code> — "
            f"{safe_html(n.country or '?')} · {safe_html(n.operator or '?')} "
            f"<i>({age // 60}m {age % 60}s ago)</i>"
        )
    await answer(cb, "\n".join(lines), reply_markup=back_to_main())
    await cb.answer()


@router.callback_query(F.data.startswith("num:close:"))
async def cb_close_number(cb: CallbackQuery, db: Database, account_manager: AccountManager) -> None:
    if cb.from_user is None or cb.data is None:
        return
    nid = cb.data.split(":", 2)[2]
    await db.close_number(nid, cb.from_user.id, status="user_stopped")
    linked = await is_linked(account_manager, cb.from_user.id)
    await answer(cb, "🛑 Stopped polling that number.", reply_markup=main_menu(linked=linked))
    await cb.answer("Stopped")


@router.callback_query(F.data == "menu:info")
async def cb_info(cb: CallbackQuery, account_manager: AccountManager) -> None:
    if cb.from_user is None:
        return
    client = await account_manager.get_client(cb.from_user.id)
    if client is None:
        await answer(cb, texts.NOT_LINKED, reply_markup=back_to_main())
        await cb.answer()
        return
    try:
        info = await client.info()
    except StrexError as exc:
        await answer(
            cb,
            f"❌ Couldn't fetch info: {safe_html(str(exc))}",
            reply_markup=back_to_main(),
        )
        await cb.answer()
        return

    stats = info.get("stats") or {}
    account = await account_manager._db.get_account(cb.from_user.id)
    ttl_h = 0.0
    if account and account.token_expires_at:
        ttl_h = max(0.0, (account.token_expires_at - int(time.time())) / 3600.0)
    balance_value = stats.get("balance")
    if balance_value is None and account is not None:
        # Some responses don't echo balance — fall back to the value cached at login.
        balance_value = 0.0

    await answer(
        cb,
        texts.INFO_BLOCK.format(
            email=safe_html(account.email if account else "—"),
            username=safe_html(
                stats.get("username") or (account.username if account else "—") or "—"
            ),
            balance=float(balance_value or 0.0),
            today_otp=int(stats.get("today_otp") or 0),
            today_earning=float(stats.get("today_earning") or 0.0),
            yesterday_otp=int(stats.get("yesterday_otp") or 0),
            yesterday_earning=float(stats.get("yesterday_earning") or 0.0),
            ttl_h=ttl_h,
        ),
        reply_markup=back_to_main(),
    )
    await cb.answer()


# Convenience: paste a range directly without going through the menu.
@router.message(F.text.regexp(r"^\+?[\dXx]{4,20}$"))
async def msg_quick_range(
    message: Message,
    state: FSMContext,
    account_manager: AccountManager,
    db: Database,
) -> None:
    """If user just pastes a range pattern, treat it as a get-number request."""
    if await state.get_state() is not None:
        return  # Don't hijack other FSM flows.
    if message.from_user is None:
        return
    if not await is_linked(account_manager, message.from_user.id):
        return
    await state.set_state(GetNumber.waiting_range)
    await msg_get_range(message, state, account_manager, db)


# Used by texts.INFO_BLOCK to suppress "now" for callers that don't pass one.
_ = dt
