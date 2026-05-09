"""Background OTP poller.

For every active number issued through the bot, the poller:
1. Fetches today's `getnum/info` page from Strex (one call per user, not per number).
2. Matches results against active numbers in our DB.
3. If a new SMS/OTP appears, persists it (deduped) and notifies the Telegram user.
4. Closes the number once it reaches a terminal status (success / failed / cancelled).
5. Auto-closes numbers older than `NUMBER_ACTIVE_TTL_SECONDS` to stop polling forever.

The poller also proactively refreshes Strex tokens so they don't silently expire.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
import time
from collections.abc import Awaitable, Callable

from strex_bot.config import Settings
from strex_bot.db import Database, IssuedNumber

from .account_manager import AccountManager
from .otp import extract_otp
from .strex import NumberStatusEntry, StrexAuthError, StrexError

logger = logging.getLogger(__name__)


# Statuses that end a number's life (we stop polling and mark closed_at).
_TERMINAL_STATUSES = {"success", "completed", "failed", "cancelled", "canceled", "expired"}


OtpCallback = Callable[[int, IssuedNumber, str | None, str], Awaitable[None]]
"""Async callback invoked when a new OTP/SMS arrives.

Signature: (tg_user_id, IssuedNumber, otp_code_or_None, raw_message)
"""


class OtpPoller:
    def __init__(
        self,
        *,
        db: Database,
        account_manager: AccountManager,
        settings: Settings,
        on_otp: OtpCallback,
    ) -> None:
        self._db = db
        self._am = account_manager
        self._settings = settings
        self._on_otp = on_otp
        self._task: asyncio.Task[None] | None = None
        self._stop_event = asyncio.Event()

    def start(self) -> None:
        if self._task is not None and not self._task.done():
            return
        self._stop_event.clear()
        self._task = asyncio.create_task(self._run(), name="otp-poller")

    async def stop(self) -> None:
        self._stop_event.set()
        if self._task is not None:
            try:
                await asyncio.wait_for(self._task, timeout=5.0)
            except TimeoutError:
                self._task.cancel()
                try:
                    await self._task
                except (asyncio.CancelledError, Exception):
                    pass
            self._task = None

    async def _run(self) -> None:
        logger.info("OTP poller started (interval=%ss)", self._settings.poll_interval_seconds)
        while not self._stop_event.is_set():
            try:
                await self._tick()
            except Exception:
                logger.exception("Poller tick failed")
            try:
                await asyncio.wait_for(
                    self._stop_event.wait(), timeout=self._settings.poll_interval_seconds
                )
            except TimeoutError:
                pass
        logger.info("OTP poller stopped")

    async def _tick(self) -> None:
        active = await self._db.active_numbers()
        if not active:
            return

        # Group active numbers by user so we issue ONE getnum/info call per user.
        by_user: dict[int, list[IssuedNumber]] = {}
        for n in active:
            by_user.setdefault(n.tg_user_id, []).append(n)

        # Auto-close stale numbers first.
        ttl = self._settings.number_active_ttl_seconds
        now = int(time.time())
        for user_numbers in list(by_user.values()):
            for num in list(user_numbers):
                if now - num.issued_at > ttl:
                    await self._db.close_number(num.tg_user_id, num.number, status="expired")
                    user_numbers.remove(num)

        await asyncio.gather(
            *(self._tick_user(uid, nums) for uid, nums in by_user.items() if nums),
            return_exceptions=True,
        )

    async def _tick_user(self, tg_user_id: int, numbers: list[IssuedNumber]) -> None:
        client = await self._am.get_client(tg_user_id)
        if client is None:
            for n in numbers:
                await self._db.close_number(tg_user_id, n.number, status="unlinked")
            return

        # Fetch today's status; if numbers were issued yesterday (UTC), also fetch yesterday.
        today = dt.datetime.now(dt.UTC).date()
        dates_needed = {today.isoformat()}
        for n in numbers:
            issued_date = dt.datetime.fromtimestamp(n.issued_at, tz=dt.UTC).date()
            dates_needed.add(issued_date.isoformat())

        entries: list[NumberStatusEntry] = []
        for date_str in sorted(dates_needed, reverse=True):
            try:
                page_entries = await client.get_numbers_status(date=date_str)
            except StrexAuthError as exc:
                logger.warning("Auth failed polling %s for %s: %s", date_str, tg_user_id, exc)
                # Token cleared; stop polling this user this tick.
                return
            except StrexError as exc:
                logger.warning("Polling error for %s on %s: %s", tg_user_id, date_str, exc)
                continue
            entries.extend(page_entries)

        # Index API entries by digits-only number AND nid; either may be the match key.
        api_by_number = {e.number: e for e in entries if e.number}
        api_by_nid = {e.nid: e for e in entries if e.nid}

        for num in numbers:
            entry = api_by_number.get(num.number)
            if entry is None and num.nid:
                entry = api_by_nid.get(num.nid)
            await self._db.mark_polled(tg_user_id, num.number)
            if entry is None:
                continue

            # Backfill nid (the issue endpoint doesn't return one).
            if entry.nid and entry.nid != num.nid:
                await self._db.update_issued_metadata(
                    tg_user_id,
                    num.number,
                    nid=entry.nid,
                    sender=entry.sender,
                    status=entry.status,
                )
                num.nid = entry.nid

            body = entry.best_otp_text()
            if body:
                code = extract_otp(body)
                inserted = await self._db.insert_otp(
                    tg_user_id=tg_user_id,
                    number=num.number,
                    nid=entry.nid or num.nid,
                    code=code,
                    message=body,
                )
                if inserted:
                    try:
                        await self._on_otp(tg_user_id, num, code, body)
                    except Exception:
                        logger.exception("on_otp callback failed")

            if entry.status in _TERMINAL_STATUSES:
                await self._db.close_number(tg_user_id, num.number, status=entry.status)
