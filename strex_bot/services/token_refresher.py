"""Proactive token refresher.

Every minute, walks all linked accounts and re-logs any whose JWT will expire within
`TOKEN_REFRESH_LEAD_SECONDS`. This is a belt-and-suspenders companion to the
on-401-retry that the StrexClient does on every API call — it keeps tokens fresh
even for users who are not actively polling numbers.
"""

from __future__ import annotations

import asyncio
import logging
import time

from .account_manager import AccountManager

logger = logging.getLogger(__name__)


class TokenRefresher:
    def __init__(
        self,
        *,
        account_manager: AccountManager,
        check_interval_seconds: int = 60,
    ) -> None:
        self._am = account_manager
        self._interval = check_interval_seconds
        self._task: asyncio.Task[None] | None = None
        self._stop = asyncio.Event()

    def start(self) -> None:
        if self._task is not None and not self._task.done():
            return
        self._stop.clear()
        self._task = asyncio.create_task(self._run(), name="token-refresher")

    async def stop(self) -> None:
        self._stop.set()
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
        logger.info("Token refresher started (every %ss)", self._interval)
        while not self._stop.is_set():
            try:
                await self._tick()
            except Exception:
                logger.exception("Token refresh tick failed")
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=self._interval)
            except TimeoutError:
                pass
        logger.info("Token refresher stopped")

    async def _tick(self) -> None:
        accounts = await self._am.all_linked_accounts()
        now = int(time.time())
        for account in accounts:
            if account.token_expires_at and (account.token_expires_at - now) > 3600:
                # More than an hour left — let on-demand refresh handle it.
                continue
            try:
                refreshed = await self._am.refresh_if_needed(account.tg_user_id)
                if refreshed:
                    logger.info("Refreshed Strex token for tg_user_id=%s", account.tg_user_id)
            except Exception:
                logger.exception("Refresh failed for tg_user_id=%s", account.tg_user_id)
