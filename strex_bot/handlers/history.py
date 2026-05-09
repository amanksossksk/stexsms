"""OTP history view."""

from __future__ import annotations

import datetime as dt

from aiogram import F, Router
from aiogram.types import CallbackQuery

from strex_bot import texts
from strex_bot.db import Database
from strex_bot.keyboards import back_to_main
from strex_bot.services.account_manager import AccountManager

from ._helpers import answer, is_linked, safe_html

router = Router(name="history")


@router.callback_query(F.data == "menu:history")
async def cb_history(cb: CallbackQuery, db: Database, account_manager: AccountManager) -> None:
    if cb.from_user is None:
        return
    if not await is_linked(account_manager, cb.from_user.id):
        await answer(cb, texts.NOT_LINKED, reply_markup=back_to_main())
        await cb.answer()
        return

    records = await db.otp_history(cb.from_user.id, limit=20)
    if not records:
        await answer(cb, texts.HISTORY_EMPTY, reply_markup=back_to_main())
        await cb.answer()
        return

    lines = ["📜 <b>Your last 20 OTPs</b>\n"]
    for r in records:
        ts = dt.datetime.fromtimestamp(r.received_at, tz=dt.UTC).strftime("%Y-%m-%d %H:%M UTC")
        code_str = f"<b><code>{safe_html(r.code)}</code></b>" if r.code else "—"
        snippet = (r.message or "")[:80]
        if r.message and len(r.message) > 80:
            snippet += "…"
        lines.append(
            f"• {ts}\n"
            f"  📞 <code>{safe_html(r.number)}</code>\n"
            f"  🔢 {code_str}\n"
            f"  💬 <i>{safe_html(snippet)}</i>"
        )
    await answer(cb, "\n\n".join(lines), reply_markup=back_to_main())
    await cb.answer()
