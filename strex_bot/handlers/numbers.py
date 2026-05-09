"""Get number, my numbers, info, on-demand OTP check."""

from __future__ import annotations

import datetime as dt
import logging
import re
import time

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message

from strex_bot import texts
from strex_bot.db import Database
from strex_bot.keyboards import (
    active_numbers_kb,
    back_to_main,
    cancel_kb,
    main_menu,
    number_actions_kb,
    otp_result_kb,
    post_close_kb,
)
from strex_bot.services.account_manager import AccountManager
from strex_bot.services.otp_check import CheckOutcome, check_otp
from strex_bot.services.strex import (
    StrexAuthError,
    StrexError,
    normalize_number,
)
from strex_bot.states import GetNumber

from ._helpers import answer, edit_anchor_or_reply, is_linked, safe_html, set_fsm_anchor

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
    # Anchor on the prompt we just rendered — subsequent steps will edit it in place
    # rather than stacking new messages on top.
    await set_fsm_anchor(state, cb)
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
        await edit_anchor_or_reply(
            message,
            state,
            "❌ That doesn't look like a range. Example: <code>2327636XXXXXX</code>",
            reply_markup=cancel_kb(),
        )
        return

    range_pattern = raw.lstrip("+")

    client = await account_manager.get_client(message.from_user.id)
    if client is None:
        await edit_anchor_or_reply(
            message, state, texts.NOT_LINKED, reply_markup=main_menu(linked=False)
        )
        await state.clear()
        return

    try:
        issued = await client.get_number(range_pattern)
    except StrexAuthError as exc:
        await edit_anchor_or_reply(
            message,
            state,
            texts.GET_NUMBER_FAILED.format(reason=safe_html(str(exc))),
            reply_markup=main_menu(linked=False),
        )
        await state.clear()
        return
    except StrexError as exc:
        await edit_anchor_or_reply(
            message,
            state,
            texts.GET_NUMBER_FAILED.format(reason=safe_html(str(exc))),
            reply_markup=main_menu(linked=True),
        )
        await state.clear()
        return

    normalized = normalize_number(issued.full_number or issued.number)
    display = issued.copy or issued.number or f"+{normalized}"

    await db.insert_issued_number(
        tg_user_id=message.from_user.id,
        number=normalized,
        display_number=display,
        country=issued.country,
        operator=issued.operator,
        range_pattern=range_pattern,
        status=issued.status,
    )
    await edit_anchor_or_reply(
        message,
        state,
        texts.GET_NUMBER_SUCCESS.format(
            number=safe_html(display),
            country=safe_html(issued.country or "—"),
            operator=safe_html(issued.operator or "—"),
        ),
        reply_markup=number_actions_kb(normalized),
    )
    await state.clear()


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

    lines = ["📞 <b>Your active numbers</b>", "Tap any to check for OTP.", ""]
    btn_pairs: list[tuple[str, str]] = []
    for n in active[:20]:
        age = max(0, int(time.time() - n.issued_at))
        display = n.display_number or f"+{n.number}"
        lines.append(
            f"• <code>{safe_html(display)}</code> — "
            f"{safe_html(n.country or '?')} · {safe_html(n.operator or '?')} "
            f"<i>({age // 60}m {age % 60}s ago)</i>"
        )
        btn_pairs.append((display, n.number))
    await answer(cb, "\n".join(lines), reply_markup=active_numbers_kb(btn_pairs))
    await cb.answer()


@router.callback_query(F.data.startswith("otp:check:"))
async def cb_check_otp(cb: CallbackQuery, db: Database, account_manager: AccountManager) -> None:
    if cb.from_user is None or cb.data is None:
        return
    number = cb.data.split(":", 2)[2]
    await cb.answer("Checking…")

    result = await check_otp(
        db=db,
        account_manager=account_manager,
        tg_user_id=cb.from_user.id,
        number=number,
    )

    issued = result.issued
    display = issued.display_number if issued and issued.display_number else f"+{number}"

    rng = issued.range_pattern if issued else None

    if result.outcome in (CheckOutcome.NEW_OTP, CheckOutcome.SAME_OTP):
        msg_body = (result.message or "")[:1000]
        if result.code:
            text = texts.OTP_FOUND.format(
                number=safe_html(display),
                code=safe_html(result.code),
                message=safe_html(msg_body),
            )
        else:
            text = texts.OTP_FOUND_NO_CODE.format(
                number=safe_html(display),
                message=safe_html(msg_body),
            )
        await answer(cb, text, reply_markup=otp_result_kb(number, range_pattern=rng))
        return

    if result.outcome == CheckOutcome.PENDING:
        status = (result.entry.status if result.entry else None) or "pending"
        # Include the check timestamp so successive "Check Again" taps produce a
        # visibly-different message (and are accepted by Telegram's edit_text).
        checked_at = dt.datetime.now().strftime("%H:%M:%S")
        await answer(
            cb,
            texts.OTP_PENDING.format(
                number=safe_html(display),
                status=safe_html(status),
                checked_at=checked_at,
            ),
            reply_markup=otp_result_kb(number, range_pattern=rng),
        )
        return

    if result.outcome == CheckOutcome.TERMINAL:
        status = (result.entry.status if result.entry else None) or "expired"
        await answer(
            cb,
            texts.OTP_TERMINAL.format(number=safe_html(display), status=safe_html(status)),
            reply_markup=otp_result_kb(number, range_pattern=rng),
        )
        return

    if result.outcome == CheckOutcome.NOT_FOUND:
        await answer(cb, texts.OTP_NOT_FOUND, reply_markup=back_to_main())
        return

    if result.outcome == CheckOutcome.NOT_LINKED:
        await answer(cb, texts.NOT_LINKED, reply_markup=back_to_main())
        return

    if result.outcome == CheckOutcome.AUTH_ERROR:
        await answer(
            cb,
            texts.OTP_CHECK_FAILED.format(reason=safe_html(result.error or "auth failed")),
            reply_markup=back_to_main(),
        )
        return

    # ERROR
    await answer(
        cb,
        texts.OTP_CHECK_FAILED.format(reason=safe_html(result.error or "unknown error")),
        reply_markup=otp_result_kb(number, range_pattern=rng),
    )


@router.callback_query(F.data.startswith("num:retry:"))
async def cb_retry_range(cb: CallbackQuery, db: Database, account_manager: AccountManager) -> None:
    """Get a new number from the same range the user used before."""
    if cb.from_user is None or cb.data is None:
        return
    range_pattern = cb.data.split(":", 2)[2]
    await cb.answer("Allocating…")

    client = await account_manager.get_client(cb.from_user.id)
    if client is None:
        await answer(cb, texts.NOT_LINKED, reply_markup=back_to_main())
        return

    try:
        issued = await client.get_number(range_pattern)
    except StrexAuthError as exc:
        await answer(
            cb,
            texts.GET_NUMBER_FAILED.format(reason=safe_html(str(exc))),
            reply_markup=main_menu(linked=False),
        )
        return
    except StrexError as exc:
        await answer(
            cb,
            texts.GET_NUMBER_FAILED.format(reason=safe_html(str(exc))),
            reply_markup=main_menu(linked=True),
        )
        return

    normalized = normalize_number(issued.full_number or issued.number)
    display = issued.copy or issued.number or f"+{normalized}"

    await db.insert_issued_number(
        tg_user_id=cb.from_user.id,
        number=normalized,
        display_number=display,
        country=issued.country,
        operator=issued.operator,
        range_pattern=range_pattern,
        status=issued.status,
    )
    await answer(
        cb,
        texts.GET_NUMBER_SUCCESS.format(
            number=safe_html(display),
            country=safe_html(issued.country or "\u2014"),
            operator=safe_html(issued.operator or "\u2014"),
        ),
        reply_markup=number_actions_kb(normalized),
    )


@router.callback_query(F.data.startswith("num:close:"))
async def cb_close_number(cb: CallbackQuery, db: Database, account_manager: AccountManager) -> None:
    if cb.from_user is None or cb.data is None:
        return
    number = cb.data.split(":", 2)[2]
    issued = await db.get_issued(cb.from_user.id, number)
    rng = issued.range_pattern if issued else None
    await db.close_number(cb.from_user.id, number, status="user_stopped")
    linked = await is_linked(account_manager, cb.from_user.id)
    if rng:
        kb: InlineKeyboardMarkup = post_close_kb(range_pattern=rng)
    else:
        kb = main_menu(linked=linked)
    await answer(cb, "🛑 Closed that number.", reply_markup=kb)
    await cb.answer("Closed")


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
        return
    if message.from_user is None:
        return
    if not await is_linked(account_manager, message.from_user.id):
        return
    await state.set_state(GetNumber.waiting_range)
    await msg_get_range(message, state, account_manager, db)


_ = dt
