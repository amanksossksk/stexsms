"""Background "range alerter" that mirrors the global SMS console feed to a Telegram chat.

Independent of the per-user OTP flow:
- Logs in once with a dedicated *service* account (RANGE_ALERTER_EMAIL / _PASSWORD).
- Polls /mapi/v1/mdashboard/console/info every RANGE_ALERTER_INTERVAL_SECONDS.
- Dedupes by entry id (persisted to RANGE_ALERTER_STATE_PATH).
- Optionally filters by app / country / carrier.
- Posts up to RANGE_ALERTER_MAX_PER_POLL new entries per tick to RANGE_ALERTER_CHAT_ID.

This is a discovery feed, NOT for OTP — phone numbers are masked (last 3 digits as XXX).
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable

import httpx

from strex_bot.config import Settings

from .strex import ConsoleEntry, StrexAuthError, StrexClient, StrexError

logger = logging.getLogger(__name__)


SendCallback = Callable[[int, str], Awaitable[None]]
"""Async callback used to post a formatted message to a Telegram chat.

Signature: (chat_id, html_text) -> None
"""


def _matches_filters(entry: ConsoleEntry, settings: Settings) -> bool:
    """Return True if `entry` passes all configured filters (case-insensitive)."""
    if settings.range_alerter_filter_apps:
        wanted = {a.lower() for a in settings.range_alerter_filter_apps}
        if entry.app_name.lower() not in wanted:
            return False
    if settings.range_alerter_filter_countries:
        wanted = {c.lower() for c in settings.range_alerter_filter_countries}
        if entry.country.lower() not in wanted:
            return False
    if settings.range_alerter_filter_carriers:
        wanted = {c.lower() for c in settings.range_alerter_filter_carriers}
        if entry.carrier.lower() not in wanted:
            return False
    return True


class RangeAlerter:
    """Polls the platform-wide console feed and forwards new SMS to a chat."""

    def __init__(
        self,
        *,
        settings: Settings,
        http_client: httpx.AsyncClient,
        send: SendCallback,
    ) -> None:
        self._settings = settings
        self._http = http_client
        self._send = send
        self._client: StrexClient | None = None
        self._task: asyncio.Task[None] | None = None
        self._stop_event = asyncio.Event()
        self._last_seen_id: int = 0

    # ---------------- lifecycle ----------------

    def start(self) -> None:
        if self._task is not None and not self._task.done():
            return
        self._stop_event.clear()
        self._task = asyncio.create_task(self._run(), name="range-alerter")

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
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    # ---------------- state persistence ----------------

    def _load_state(self) -> None:
        path = self._settings.range_alerter_state_path
        try:
            raw = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            self._last_seen_id = 0
            return
        except OSError as exc:
            logger.warning("Couldn't read %s: %s — starting fresh", path, exc)
            self._last_seen_id = 0
            return
        try:
            data = json.loads(raw)
            self._last_seen_id = int(data.get("last_seen_id") or 0)
        except (json.JSONDecodeError, ValueError, TypeError):
            logger.warning("State file %s is corrupt — starting fresh", path)
            self._last_seen_id = 0

    def _save_state(self) -> None:
        path = self._settings.range_alerter_state_path
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                json.dumps({"last_seen_id": self._last_seen_id}),
                encoding="utf-8",
            )
        except OSError as exc:
            logger.warning("Couldn't write %s: %s", path, exc)

    # ---------------- main loop ----------------

    async def _run(self) -> None:
        s = self._settings
        if not s.range_alerter_email or not s.range_alerter_password:
            logger.error("RangeAlerter: missing email/password — alerter disabled")
            return
        if not s.range_alerter_chat_id:
            logger.error("RangeAlerter: missing chat_id — alerter disabled")
            return

        self._load_state()
        self._client = StrexClient(
            email=s.range_alerter_email,
            password=s.range_alerter_password,
            http_client=self._http,
            base_url=s.strex_base_url,
            refresh_lead_seconds=s.token_refresh_lead_seconds,
        )
        try:
            await self._client.login()
        except StrexAuthError as exc:
            logger.error("RangeAlerter login failed: %s — alerter disabled", exc)
            return
        except StrexError as exc:
            logger.warning("RangeAlerter login error (will retry): %s", exc)

        # First tick after login: don't replay history. Just record current head.
        if self._last_seen_id == 0:
            try:
                head = await self._client.console_info()
            except StrexError as exc:
                logger.warning("RangeAlerter initial fetch failed: %s", exc)
                head = []
            if head:
                self._last_seen_id = max(e.id for e in head)
                self._save_state()
                logger.info(
                    "RangeAlerter: initialised at last_seen_id=%d (skipping backlog)",
                    self._last_seen_id,
                )

        logger.info(
            "RangeAlerter started: chat=%d interval=%ss filters(apps=%s,countries=%s,carriers=%s)",
            s.range_alerter_chat_id,
            s.range_alerter_interval_seconds,
            s.range_alerter_filter_apps or "*",
            s.range_alerter_filter_countries or "*",
            s.range_alerter_filter_carriers or "*",
        )

        while not self._stop_event.is_set():
            try:
                await self._tick()
            except Exception:
                logger.exception("RangeAlerter tick failed")
            try:
                await asyncio.wait_for(
                    self._stop_event.wait(),
                    timeout=s.range_alerter_interval_seconds,
                )
            except TimeoutError:
                pass

        logger.info("RangeAlerter stopped")

    async def _tick(self) -> None:
        if self._client is None:
            return
        try:
            entries = await self._client.console_info()
        except StrexAuthError as exc:
            logger.warning("RangeAlerter: auth error: %s", exc)
            return
        except StrexError as exc:
            logger.warning("RangeAlerter: fetch error: %s", exc)
            return

        # Newest first by id; we want to send oldest → newest.
        new_entries = [e for e in entries if e.id > self._last_seen_id]
        new_entries.sort(key=lambda e: e.id)

        # Apply filters AFTER dedup so we still advance last_seen_id past filtered items
        # (otherwise they'd re-test forever).
        filtered = [e for e in new_entries if _matches_filters(e, self._settings)]

        # Cap to max-per-poll on the matching ones (filtered only).
        cap = self._settings.range_alerter_max_per_poll
        to_send = filtered[-cap:] if len(filtered) > cap else filtered
        skipped_due_to_cap = len(filtered) - len(to_send)

        for entry in to_send:
            html = format_alert(entry)
            try:
                await self._send(self._settings.range_alerter_chat_id, html)
            except Exception:
                logger.exception("RangeAlerter: failed to send entry id=%d", entry.id)

        if skipped_due_to_cap > 0:
            try:
                await self._send(
                    self._settings.range_alerter_chat_id,
                    f"⚠️ <i>RangeAlerter: dropped {skipped_due_to_cap} additional matching "
                    f"entries this poll to avoid flooding (cap = {cap}).</i>",
                )
            except Exception:
                logger.exception("RangeAlerter: failed to send overflow notice")

        if new_entries:
            self._last_seen_id = max(e.id for e in new_entries)
            self._save_state()


def format_alert(entry: ConsoleEntry) -> str:
    """Render a single ConsoleEntry as Telegram HTML."""
    from strex_bot import texts

    return texts.RANGE_ALERT.format(
        time=_html_escape(entry.time or "—"),
        country=_html_escape(entry.country or "—"),
        carrier=_html_escape(entry.carrier or "—"),
        app_name=_html_escape(entry.app_name or "—"),
        number=_html_escape(entry.number or "—"),
        range_pattern=_html_escape(entry.range_pattern or "—"),
        sms=_html_escape((entry.sms or "")[:500]) or "—",
    )


def _html_escape(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")
