"""On-demand OTP check — what runs when the user taps the 🔄 Check OTP button.

Performs a single round-trip to Strex's `getnum/info` endpoint, looks for the
issued number, persists any new OTP, and returns a structured result the bot
handler can render.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from enum import StrEnum

from strex_bot.db import Database, IssuedNumber
from strex_bot.services.account_manager import AccountManager
from strex_bot.services.otp import extract_otp
from strex_bot.services.strex import (
    NumberStatusEntry,
    StrexAuthError,
    StrexClient,
    StrexError,
)

logger = logging.getLogger(__name__)


class CheckOutcome(StrEnum):
    NEW_OTP = "new_otp"
    SAME_OTP = "same_otp"
    PENDING = "pending"
    NOT_FOUND = "not_found"
    TERMINAL = "terminal"  # number is failed / expired / cancelled
    NOT_LINKED = "not_linked"
    AUTH_ERROR = "auth_error"
    ERROR = "error"


_TERMINAL_STATUSES = {"failed", "expired", "cancelled", "canceled"}


@dataclass(slots=True)
class CheckResult:
    outcome: CheckOutcome
    issued: IssuedNumber | None
    entry: NumberStatusEntry | None
    code: str | None
    message: str | None
    error: str | None = None

    @property
    def is_success_with_otp(self) -> bool:
        return self.outcome in (CheckOutcome.NEW_OTP, CheckOutcome.SAME_OTP)


async def check_otp(
    *,
    db: Database,
    account_manager: AccountManager,
    tg_user_id: int,
    number: str,
) -> CheckResult:
    """Single-shot OTP check for an issued number.

    `number` must be the digits-only normalized form already stored in the DB.
    """
    issued = await db.get_issued(tg_user_id, number)
    if issued is None:
        return CheckResult(
            outcome=CheckOutcome.NOT_FOUND,
            issued=None,
            entry=None,
            code=None,
            message=None,
        )

    client = await account_manager.get_client(tg_user_id)
    if client is None:
        return CheckResult(
            outcome=CheckOutcome.NOT_LINKED,
            issued=issued,
            entry=None,
            code=None,
            message=None,
        )

    try:
        entry = await _find_entry(client, issued)
    except StrexAuthError as exc:
        return CheckResult(
            outcome=CheckOutcome.AUTH_ERROR,
            issued=issued,
            entry=None,
            code=None,
            message=None,
            error=str(exc),
        )
    except StrexError as exc:
        logger.warning("OTP check failed for %s/%s: %s", tg_user_id, number, exc)
        return CheckResult(
            outcome=CheckOutcome.ERROR,
            issued=issued,
            entry=None,
            code=None,
            message=None,
            error=str(exc),
        )

    await db.mark_polled(tg_user_id, number)

    if entry is None:
        # Strex doesn't yet know about this number (race after issue) — still pending.
        return CheckResult(
            outcome=CheckOutcome.PENDING,
            issued=issued,
            entry=None,
            code=None,
            message=None,
        )

    # Backfill metadata learned from getnum/info.
    if entry.nid and entry.nid != issued.nid:
        await db.update_issued_metadata(
            tg_user_id, number, nid=entry.nid, sender=entry.sender, status=entry.status
        )
        issued.nid = entry.nid
        issued.sender = entry.sender

    body = entry.best_otp_text()
    if body:
        code = extract_otp(body)
        is_new = await db.insert_otp(
            tg_user_id=tg_user_id,
            number=number,
            nid=entry.nid or issued.nid,
            code=code,
            message=body,
        )
        if entry.status in _TERMINAL_STATUSES:
            await db.close_number(tg_user_id, number, status=entry.status)
        elif entry.status == "success":
            # OTP arrived — close the number unless caller wants to keep polling.
            await db.close_number(tg_user_id, number, status="success")
        return CheckResult(
            outcome=CheckOutcome.NEW_OTP if is_new else CheckOutcome.SAME_OTP,
            issued=issued,
            entry=entry,
            code=code,
            message=body,
        )

    if entry.status in _TERMINAL_STATUSES:
        await db.close_number(tg_user_id, number, status=entry.status)
        return CheckResult(
            outcome=CheckOutcome.TERMINAL,
            issued=issued,
            entry=entry,
            code=None,
            message=None,
        )

    return CheckResult(
        outcome=CheckOutcome.PENDING,
        issued=issued,
        entry=entry,
        code=None,
        message=None,
    )


async def _find_entry(client: StrexClient, issued: IssuedNumber) -> NumberStatusEntry | None:
    """Look up an issued number across today + yesterday in Strex."""
    return await client.find_status(
        nid=issued.nid or None,
        number_normalized=issued.number,
    )
