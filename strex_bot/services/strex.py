"""Async HTTP client for the stexsms.com private API.

Implements only the endpoints needed by the bot:
    POST /mapi/v1/mauth/login                       -> login (returns JWT)
    GET  /mapi/v1/mdashboard/info                   -> dashboard stats
    POST /mapi/v1/mdashboard/getnum/number          -> allocate a phone number from a range
    GET  /mapi/v1/mdashboard/getnum/info?...        -> poll numbers/messages for a date

Includes:
- Automatic re-login on 401/403 (with one retry of the original request)
- Proactive token refresh `lead_seconds` before JWT expiry
- JWT expiry parsing (no signature check — server is the trust boundary)
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import time
from dataclasses import dataclass
from typing import Any

import httpx

logger = logging.getLogger(__name__)


class StrexError(Exception):
    """Base class for Strex API errors."""


class StrexAuthError(StrexError):
    """Raised when login fails (bad credentials, etc.)."""


class StrexRateLimited(StrexError):
    """Raised when the API returns 429."""


class StrexBadRequest(StrexError):
    """Raised on a 4xx that is not auth-related."""


@dataclass(slots=True)
class LoginResult:
    token: str
    expires_at: int  # unix seconds
    uid: str | None
    username: str | None
    balance: float | None
    email: str | None


@dataclass(slots=True)
class IssuedNumberInfo:
    number: str
    full_number: str
    copy: str
    country: str | None
    iso: str | None
    operator: str | None
    status: str | None


@dataclass(slots=True)
class NumberStatusEntry:
    nid: str
    number: str  # digits-only phone number, e.g. "23276367134"
    sender: str  # what Strex calls `full_number` here is actually the SMS sender (e.g. "FACEBOOK")
    message: str
    otp: str  # populated by Strex on the `otp` key — sometimes equals message, sometimes cleaner
    country: str | None
    operator: str | None
    status: str  # "pending" | "success" | "failed" | "expired" | ...
    last_activity: str

    def has_otp(self) -> bool:
        return bool(self.otp or self.message)

    def best_otp_text(self) -> str:
        """Return the cleanest available OTP body (prefer `otp`, fall back to `message`)."""
        return self.otp or self.message


@dataclass(slots=True)
class ConsoleEntry:
    """One row from the global console feed (/mapi/v1/mdashboard/console/info).

    Note: this feed is platform-wide, not user-specific. It shows recent SMS
    landings across the entire stexsms platform (with the last 3 digits of
    `number` masked as XXX). Useful as a "what ranges are active right now"
    discovery feed.
    """

    id: int
    time: str  # "08:04:06" — HH:MM:SS in some local TZ
    carrier: str
    app_name: str  # "WhatsApp" / "FACEBOOK" / etc — the SMS sender app
    sms: str  # the SMS body (often masked with ***)
    number: str  # phone number with last 3 digits masked as "XXX"
    range_pattern: str  # the range prefix that received this SMS
    country: str


def _b64url_pad(s: str) -> str:
    return s + "=" * (-len(s) % 4)


def parse_jwt_exp(token: str) -> int:
    """Return the `exp` claim (unix seconds) from a JWT. Raises ValueError if missing."""
    try:
        payload_b64 = token.split(".")[1]
        payload = json.loads(base64.urlsafe_b64decode(_b64url_pad(payload_b64)))
        exp = payload.get("exp") or payload.get("expiry")
        if not isinstance(exp, int):
            raise ValueError("JWT has no integer exp/expiry claim")
        return exp
    except (IndexError, ValueError, json.JSONDecodeError) as exc:
        raise ValueError(f"Cannot parse JWT exp: {exc}") from exc


_DEFAULT_HEADERS = {
    "accept": "application/json, text/plain, */*",
    "content-type": "application/json",
    "user-agent": (
        "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/137.0.0.0 Mobile Safari/537.36"
    ),
    "accept-language": "en-US,en;q=0.9",
    "sec-ch-ua-mobile": "?1",
    "sec-ch-ua-platform": '"Android"',
}


class StrexClient:
    """Per-account Strex client. Caches the JWT in memory and refreshes it on demand.

    A single instance is meant to represent one Strex login (one Telegram user).
    """

    def __init__(
        self,
        email: str,
        password: str,
        *,
        base_url: str = "https://stexsms.com",
        token: str | None = None,
        token_expires_at: int | None = None,
        refresh_lead_seconds: int = 600,
        http_client: httpx.AsyncClient | None = None,
        request_timeout: float = 20.0,
    ) -> None:
        self._email = email
        self._password = password
        self._base_url = base_url.rstrip("/")
        self._token = token
        self._token_expires_at = token_expires_at
        self._refresh_lead = refresh_lead_seconds
        self._owns_client = http_client is None
        self._http = http_client or httpx.AsyncClient(
            timeout=request_timeout,
            headers=_DEFAULT_HEADERS,
            follow_redirects=False,
        )
        self._lock = asyncio.Lock()

    @property
    def email(self) -> str:
        return self._email

    @property
    def token(self) -> str | None:
        return self._token

    @property
    def token_expires_at(self) -> int | None:
        return self._token_expires_at

    async def aclose(self) -> None:
        if self._owns_client:
            await self._http.aclose()

    async def __aenter__(self) -> StrexClient:
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self.aclose()

    # ---------- auth ----------

    def _token_valid(self, lead: int | None = None) -> bool:
        if not self._token or not self._token_expires_at:
            return False
        lead_s = self._refresh_lead if lead is None else lead
        return self._token_expires_at - lead_s > int(time.time())

    async def login(self) -> LoginResult:
        """Force a fresh login regardless of cached token."""
        async with self._lock:
            return await self._login_locked()

    async def _login_locked(self) -> LoginResult:
        url = f"{self._base_url}/mapi/v1/mauth/login"
        body = {"email": self._email, "password": self._password}
        try:
            resp = await self._http.post(url, json=body)
        except httpx.HTTPError as exc:
            raise StrexError(f"Network error during login: {exc}") from exc

        data = _safe_json(resp)
        if resp.status_code == 200 and data.get("meta", {}).get("status") == "success":
            d = data.get("data", {}) or {}
            token = d.get("token")
            if not token:
                raise StrexAuthError("Login response missing token")
            try:
                exp = parse_jwt_exp(token)
            except ValueError:
                exp = int(time.time()) + 4 * 3600  # conservative fallback
            user = d.get("user", {}) or {}
            self._token = token
            self._token_expires_at = exp
            return LoginResult(
                token=token,
                expires_at=exp,
                uid=user.get("uid"),
                username=user.get("username"),
                balance=_to_float(user.get("balance")),
                email=user.get("email"),
            )

        msg = data.get("message") or f"HTTP {resp.status_code}"
        if resp.status_code in (400, 401, 403, 422):
            raise StrexAuthError(f"Login failed: {msg}")
        if resp.status_code == 429:
            raise StrexRateLimited(f"Login rate-limited: {msg}")
        raise StrexError(f"Login failed: {msg}")

    async def ensure_token(self) -> str:
        """Return a usable token, refreshing it if it's missing or near expiry."""
        if self._token_valid():
            assert self._token is not None
            return self._token
        async with self._lock:
            if self._token_valid():
                assert self._token is not None
                return self._token
            await self._login_locked()
            assert self._token is not None
            return self._token

    # ---------- API helpers ----------

    def _auth_headers(self) -> dict[str, str]:
        if not self._token:
            return {}
        return {
            "mauthtoken": self._token,
            "cookie": f"mauthtoken={self._token}",
            "origin": self._base_url,
            "referer": f"{self._base_url}/mdashboard",
        }

    async def _request(
        self,
        method: str,
        path: str,
        *,
        json_body: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        retry_on_auth: bool = True,
    ) -> dict[str, Any]:
        await self.ensure_token()
        url = f"{self._base_url}{path}"
        headers = self._auth_headers()
        try:
            resp = await self._http.request(
                method, url, json=json_body, params=params, headers=headers
            )
        except httpx.HTTPError as exc:
            raise StrexError(f"Network error on {method} {path}: {exc}") from exc

        if resp.status_code in (401, 403) and retry_on_auth:
            logger.info("Strex returned %s — re-logging in for %s", resp.status_code, self._email)
            async with self._lock:
                await self._login_locked()
            return await self._request(
                method, path, json_body=json_body, params=params, retry_on_auth=False
            )

        data = _safe_json(resp)
        if resp.status_code == 429:
            raise StrexRateLimited(data.get("message") or "Rate-limited")
        if resp.status_code >= 400:
            raise StrexBadRequest(
                data.get("message") or f"HTTP {resp.status_code} on {method} {path}"
            )
        if data.get("meta", {}).get("status") not in (None, "success"):
            raise StrexBadRequest(data.get("message") or "Unsuccessful response")
        return data

    # ---------- public API ----------

    async def info(self) -> dict[str, Any]:
        """GET /mapi/v1/mdashboard/info — dashboard stats."""
        data = await self._request("GET", "/mapi/v1/mdashboard/info")
        d = data.get("data") or {}
        return d if isinstance(d, dict) else {}

    async def get_number(
        self,
        range_pattern: str,
        *,
        is_national: bool = False,
        remove_plus: bool = False,
    ) -> IssuedNumberInfo:
        """POST /mapi/v1/mdashboard/getnum/number — allocate a number for the given range."""
        body = {
            "range": range_pattern,
            "is_national": is_national,
            "remove_plus": remove_plus,
        }
        data = await self._request("POST", "/mapi/v1/mdashboard/getnum/number", json_body=body)
        d = data.get("data") or {}
        if not d.get("number") and not d.get("full_number"):
            raise StrexBadRequest(data.get("message") or "No number returned")
        # Note: in this endpoint `number` carries a leading `+`, while `full_number`
        # is digits-only. The /getnum/info endpoint returns digits-only `number`,
        # so we keep the digits-only form for cross-endpoint matching.
        return IssuedNumberInfo(
            number=str(d.get("number") or ""),
            full_number=normalize_number(str(d.get("full_number") or d.get("number") or "")),
            copy=str(d.get("copy") or d.get("number") or ""),
            country=d.get("country"),
            iso=d.get("iso"),
            operator=d.get("operator"),
            status=d.get("status"),
        )

    async def find_status(
        self,
        *,
        number_normalized: str | None = None,
        nid: str | None = None,
        dates: list[str] | None = None,
    ) -> NumberStatusEntry | None:
        """Find a single number's status across the given dates.

        Pass either `nid` (preferred — unique) or `number_normalized` (digits-only).
        If `dates` is None, today and yesterday (UTC) are searched.
        """
        if not nid and not number_normalized:
            raise ValueError("Either nid or number_normalized must be provided")

        import datetime as _dt

        if dates is None:
            today = _dt.datetime.now(_dt.UTC).date()
            dates = [today.isoformat(), (today - _dt.timedelta(days=1)).isoformat()]

        for date_str in dates:
            entries = await self.get_numbers_status(date=date_str)
            for entry in entries:
                if nid and entry.nid == nid:
                    return entry
                if number_normalized and entry.number == number_normalized:
                    return entry
        return None

    async def console_info(self) -> list[ConsoleEntry]:
        """GET /mapi/v1/mdashboard/console/info — global SMS feed.

        Returns the most recent ~50 SMS landings across the entire platform.
        Used by the `RangeAlerter` service to forward fresh activity to a
        Telegram group. Phone numbers in this feed are masked (last 3 digits
        replaced with "XXX") — useful for discovery, not for OTP.
        """
        data = await self._request("GET", "/mapi/v1/mdashboard/console/info")
        d = data.get("data") or {}
        items = d.get("logs") or []
        out: list[ConsoleEntry] = []
        for it in items:
            if not isinstance(it, dict):
                continue
            try:
                entry_id = int(it.get("id") or 0)
            except (TypeError, ValueError):
                continue
            if entry_id <= 0:
                continue
            out.append(
                ConsoleEntry(
                    id=entry_id,
                    time=str(it.get("time") or ""),
                    carrier=str(it.get("carrier") or ""),
                    app_name=str(it.get("app_name") or ""),
                    sms=str(it.get("sms") or ""),
                    number=str(it.get("number") or ""),
                    range_pattern=str(it.get("range") or ""),
                    country=str(it.get("country") or ""),
                )
            )
        return out

    async def get_numbers_status(
        self,
        *,
        date: str,
        page: int = 1,
        search: str = "",
        status: str = "",
    ) -> list[NumberStatusEntry]:
        """GET /mapi/v1/mdashboard/getnum/info — poll numbers/SMS messages for a date.

        `date` must be YYYY-MM-DD (UTC).
        """
        params = {"date": date, "page": page, "search": search, "status": status}
        data = await self._request("GET", "/mapi/v1/mdashboard/getnum/info", params=params)
        d = data.get("data") or {}
        items = d.get("numbers") or []
        out: list[NumberStatusEntry] = []
        for it in items:
            if not isinstance(it, dict):
                continue
            out.append(
                NumberStatusEntry(
                    nid=str(it.get("nid") or ""),
                    number=normalize_number(str(it.get("number") or "")),
                    sender=str(it.get("full_number") or ""),
                    message=str(it.get("message") or ""),
                    otp=str(it.get("otp") or ""),
                    country=it.get("country"),
                    operator=it.get("operator"),
                    status=str(it.get("status") or "").lower(),
                    last_activity=str(it.get("last_activity") or ""),
                )
            )
        return out


def normalize_number(value: str) -> str:
    """Reduce a phone number to digits only (strips +, spaces, dashes, parens).

    Strex reports numbers with a leading `+` from `getnum/number` but without
    one from `getnum/info`. We always store/compare the digits-only form.
    """
    return "".join(ch for ch in value if ch.isdigit())


# ---------------- helpers ----------------


def _safe_json(resp: httpx.Response) -> dict[str, Any]:
    try:
        data = resp.json()
        if isinstance(data, dict):
            return data
    except (json.JSONDecodeError, ValueError):
        pass
    return {}


def _to_float(v: object) -> float | None:
    if v is None:
        return None
    try:
        return float(v)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
