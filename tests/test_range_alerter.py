"""Tests for the RangeAlerter service and StrexClient.console_info()."""

from __future__ import annotations

import asyncio
import base64
import json
import time
from pathlib import Path
from typing import Any

import httpx
import respx

from strex_bot.config import Settings
from strex_bot.services.range_alerter import (
    RangeAlerter,
    _matches_filters,
    format_alert,
)
from strex_bot.services.strex import ConsoleEntry, StrexClient


def _fake_jwt(exp_offset: int) -> str:
    header = base64.urlsafe_b64encode(b'{"alg":"HS256","typ":"JWT"}').rstrip(b"=").decode()
    payload = json.dumps({"exp": int(time.time()) + exp_offset, "uid": "U"}).encode()
    payload_b64 = base64.urlsafe_b64encode(payload).rstrip(b"=").decode()
    return f"{header}.{payload_b64}.signature"


def _login_response(token: str) -> dict[str, object]:
    return {
        "data": {
            "redirect_to": "/mdashboard",
            "session_token": "S1",
            "token": token,
            "user": {
                "balance": 1.23,
                "email": "svc@example.com",
                "role": "user",
                "uid": "U1",
                "username": "svc",
            },
        },
        "message": "Login successful",
        "meta": {"code": 200, "status": "success"},
        "request_id": "X",
    }


def _console_response(entries: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "data": {
            "logs": entries,
            "bar_data": [],
            "pie_data": [],
            "timestamp": "08:04:09",
        },
        "message": "Console data retrieved",
        "meta": {"code": 200, "status": "success"},
        "request_id": "X",
    }


def _make_settings(tmp_path: Path, **overrides: Any) -> Settings:
    """Build a Settings object with sensible defaults for alerter tests."""
    base: dict[str, Any] = {
        "bot_token": "1234567890:test",
        "fernet_key": "QUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUE=",
        "database_path": tmp_path / "db.sqlite",
        "range_alerter_enabled": True,
        "range_alerter_email": "svc@example.com",
        "range_alerter_password": "p",
        "range_alerter_chat_id": -1003930987888,
        "range_alerter_interval_seconds": 1.0,
        "range_alerter_max_per_poll": 10,
        "range_alerter_state_path": tmp_path / "state.json",
    }
    base.update(overrides)
    return Settings(**base)  # type: ignore[arg-type]


# ---------------- ConsoleEntry parsing ----------------


@respx.mock
async def test_console_info_parses_entries() -> None:
    token = _fake_jwt(3600)
    respx.post("https://stexsms.com/mapi/v1/mauth/login").mock(
        return_value=httpx.Response(200, json=_login_response(token))
    )
    respx.get("https://stexsms.com/mapi/v1/mdashboard/console/info").mock(
        return_value=httpx.Response(
            200,
            json=_console_response(
                [
                    {
                        "id": 63017573,
                        "time": "08:04:06",
                        "carrier": "PostPaid",
                        "app_name": "12126851841",
                        "sms": "*****: ****",
                        "number": "22896752XXX",
                        "range": "2289675XXX",
                        "country": "PostPaid",
                    },
                    {
                        "id": 63017277,
                        "time": "08:03:17",
                        "carrier": "Nexttel",
                        "app_name": "FACEBOOK",
                        "sms": "<#> 12345 is your Facebook code",
                        "number": "237621435XXX",
                        "range": "237621",
                        "country": "Cameroon",
                    },
                    # malformed entry — should be skipped
                    {"id": "not-a-number"},
                    # entry with id 0 — should be skipped
                    {"id": 0, "time": "x"},
                ]
            ),
        )
    )

    client = StrexClient(email="svc@example.com", password="p")
    try:
        entries = await client.console_info()
        assert len(entries) == 2
        assert entries[0].id == 63017573
        assert entries[0].carrier == "PostPaid"
        assert entries[0].range_pattern == "2289675XXX"
        assert entries[1].app_name == "FACEBOOK"
        assert entries[1].country == "Cameroon"
        assert "12345" in entries[1].sms
    finally:
        await client.aclose()


# ---------------- filter logic ----------------


def test_filters_passthrough_when_empty() -> None:
    s = _make_settings(Path("/tmp"))  # paths unused here
    e = ConsoleEntry(
        id=1,
        time="t",
        carrier="X",
        app_name="WhatsApp",
        sms="s",
        number="n",
        range_pattern="r",
        country="Cameroon",
    )
    assert _matches_filters(e, s) is True


def test_filters_apps(tmp_path: Path) -> None:
    s = _make_settings(tmp_path, range_alerter_filter_apps=["WhatsApp", "FACEBOOK"])
    yes = ConsoleEntry(
        id=1,
        time="t",
        carrier="X",
        app_name="whatsapp",  # case-insensitive
        sms="s",
        number="n",
        range_pattern="r",
        country="Cameroon",
    )
    no = ConsoleEntry(
        id=2,
        time="t",
        carrier="X",
        app_name="Telegram",
        sms="s",
        number="n",
        range_pattern="r",
        country="Cameroon",
    )
    assert _matches_filters(yes, s) is True
    assert _matches_filters(no, s) is False


def test_filters_country_and_carrier_combined(tmp_path: Path) -> None:
    s = _make_settings(
        tmp_path,
        range_alerter_filter_countries=["Cameroon"],
        range_alerter_filter_carriers=["Nexttel"],
    )
    e_match = ConsoleEntry(
        id=1,
        time="t",
        carrier="Nexttel",
        app_name="FACEBOOK",
        sms="s",
        number="n",
        range_pattern="r",
        country="Cameroon",
    )
    e_wrong_country = ConsoleEntry(
        id=2,
        time="t",
        carrier="Nexttel",
        app_name="FACEBOOK",
        sms="s",
        number="n",
        range_pattern="r",
        country="Bolivia",
    )
    e_wrong_carrier = ConsoleEntry(
        id=3,
        time="t",
        carrier="SierraTel",
        app_name="FACEBOOK",
        sms="s",
        number="n",
        range_pattern="r",
        country="Cameroon",
    )
    assert _matches_filters(e_match, s) is True
    assert _matches_filters(e_wrong_country, s) is False
    assert _matches_filters(e_wrong_carrier, s) is False


# ---------------- format_alert ----------------


def test_format_alert_renders_html() -> None:
    e = ConsoleEntry(
        id=1,
        time="08:04:06",
        carrier="Nexttel",
        app_name="FACEBOOK",
        sms="<#> 12345 is your Facebook code\nhello",
        number="237621435XXX",
        range_pattern="237621",
        country="Cameroon",
    )
    html = format_alert(e)
    assert "Range alert" in html
    assert "08:04:06" in html
    assert "Cameroon" in html
    assert "FACEBOOK" in html
    assert "237621435XXX" in html
    # The angle brackets in the body must be escaped to HTML entities.
    assert "&lt;#&gt;" in html
    assert "<#>" not in html  # raw < must not survive
    assert "12345" in html


def test_format_alert_truncates_long_sms() -> None:
    body = "x" * 2000
    e = ConsoleEntry(
        id=1,
        time="t",
        carrier="c",
        app_name="a",
        sms=body,
        number="n",
        range_pattern="r",
        country="C",
    )
    html = format_alert(e)
    # Only the first 500 chars of the body should be embedded.
    assert html.count("x") == 500


# ---------------- RangeAlerter end-to-end (mocked HTTP + capturing send) ----------------


@respx.mock
async def test_range_alerter_initial_skips_backlog_then_sends_new(tmp_path: Path) -> None:
    """First poll just records the head; second poll sends only the genuinely new entries."""
    token = _fake_jwt(3600)
    respx.post("https://stexsms.com/mapi/v1/mauth/login").mock(
        return_value=httpx.Response(200, json=_login_response(token))
    )
    console_route = respx.get("https://stexsms.com/mapi/v1/mdashboard/console/info")
    # First call: 3 historical entries (these must NOT be sent).
    # Second call: 5 entries (3 old + 2 new). Only the 2 new should be sent.
    console_route.mock(
        side_effect=[
            httpx.Response(
                200,
                json=_console_response(
                    [
                        {
                            "id": 100,
                            "time": "t",
                            "carrier": "C",
                            "app_name": "WhatsApp",
                            "sms": "old1",
                            "number": "n",
                            "range": "r",
                            "country": "X",
                        },
                        {
                            "id": 99,
                            "time": "t",
                            "carrier": "C",
                            "app_name": "WhatsApp",
                            "sms": "old2",
                            "number": "n",
                            "range": "r",
                            "country": "X",
                        },
                        {
                            "id": 98,
                            "time": "t",
                            "carrier": "C",
                            "app_name": "WhatsApp",
                            "sms": "old3",
                            "number": "n",
                            "range": "r",
                            "country": "X",
                        },
                    ]
                ),
            ),
            httpx.Response(
                200,
                json=_console_response(
                    [
                        {
                            "id": 102,
                            "time": "t",
                            "carrier": "C",
                            "app_name": "WhatsApp",
                            "sms": "new2",
                            "number": "n",
                            "range": "r",
                            "country": "X",
                        },
                        {
                            "id": 101,
                            "time": "t",
                            "carrier": "C",
                            "app_name": "WhatsApp",
                            "sms": "new1",
                            "number": "n",
                            "range": "r",
                            "country": "X",
                        },
                        {
                            "id": 100,
                            "time": "t",
                            "carrier": "C",
                            "app_name": "WhatsApp",
                            "sms": "old1",
                            "number": "n",
                            "range": "r",
                            "country": "X",
                        },
                        {
                            "id": 99,
                            "time": "t",
                            "carrier": "C",
                            "app_name": "WhatsApp",
                            "sms": "old2",
                            "number": "n",
                            "range": "r",
                            "country": "X",
                        },
                        {
                            "id": 98,
                            "time": "t",
                            "carrier": "C",
                            "app_name": "WhatsApp",
                            "sms": "old3",
                            "number": "n",
                            "range": "r",
                            "country": "X",
                        },
                    ]
                ),
            ),
        ]
    )

    sent: list[tuple[int, str]] = []

    async def capture_send(chat_id: int, html: str) -> None:
        sent.append((chat_id, html))

    settings = _make_settings(tmp_path, range_alerter_interval_seconds=1.0)
    http = httpx.AsyncClient(timeout=10.0)
    alerter = RangeAlerter(settings=settings, http_client=http, send=capture_send)
    alerter.start()
    try:
        # Wait long enough for two ticks to fire.
        await asyncio.sleep(2.5)
    finally:
        await alerter.stop()
        await http.aclose()

    # First tick: skipped (backlog initialisation).
    # Second tick: should have sent exactly the 2 new entries (101, 102), in id-ascending order.
    assert len(sent) == 2, f"expected 2 sends, got {len(sent)}: {[s[1][:60] for s in sent]}"
    chat_id, _ = sent[0]
    assert chat_id == settings.range_alerter_chat_id
    assert "new1" in sent[0][1]
    assert "new2" in sent[1][1]


@respx.mock
async def test_range_alerter_persists_state(tmp_path: Path) -> None:
    """After a tick, the state file should record the last seen id."""
    token = _fake_jwt(3600)
    respx.post("https://stexsms.com/mapi/v1/mauth/login").mock(
        return_value=httpx.Response(200, json=_login_response(token))
    )
    respx.get("https://stexsms.com/mapi/v1/mdashboard/console/info").mock(
        return_value=httpx.Response(
            200,
            json=_console_response(
                [
                    {
                        "id": 555,
                        "time": "t",
                        "carrier": "C",
                        "app_name": "A",
                        "sms": "x",
                        "number": "n",
                        "range": "r",
                        "country": "X",
                    },
                ]
            ),
        )
    )

    async def noop(chat_id: int, html: str) -> None:
        return None

    settings = _make_settings(tmp_path, range_alerter_interval_seconds=1.0)
    http = httpx.AsyncClient(timeout=10.0)
    alerter = RangeAlerter(settings=settings, http_client=http, send=noop)
    alerter.start()
    try:
        await asyncio.sleep(1.5)
    finally:
        await alerter.stop()
        await http.aclose()

    raw = settings.range_alerter_state_path.read_text(encoding="utf-8")
    assert json.loads(raw)["last_seen_id"] == 555


@respx.mock
async def test_range_alerter_filters_apply_after_dedup(tmp_path: Path) -> None:
    """When filters drop all new entries, last_seen_id must still advance so they're not retested."""
    token = _fake_jwt(3600)
    respx.post("https://stexsms.com/mapi/v1/mauth/login").mock(
        return_value=httpx.Response(200, json=_login_response(token))
    )
    console_route = respx.get("https://stexsms.com/mapi/v1/mdashboard/console/info")
    console_route.mock(
        side_effect=[
            # tick1 init: head=200
            httpx.Response(
                200,
                json=_console_response(
                    [
                        {
                            "id": 200,
                            "time": "t",
                            "carrier": "C",
                            "app_name": "WhatsApp",
                            "sms": "x",
                            "number": "n",
                            "range": "r",
                            "country": "X",
                        }
                    ]
                ),
            ),
            # tick2: 3 new entries — but FACEBOOK is filtered out
            httpx.Response(
                200,
                json=_console_response(
                    [
                        {
                            "id": 203,
                            "time": "t",
                            "carrier": "C",
                            "app_name": "FACEBOOK",
                            "sms": "fb",
                            "number": "n",
                            "range": "r",
                            "country": "X",
                        },
                        {
                            "id": 202,
                            "time": "t",
                            "carrier": "C",
                            "app_name": "FACEBOOK",
                            "sms": "fb",
                            "number": "n",
                            "range": "r",
                            "country": "X",
                        },
                        {
                            "id": 201,
                            "time": "t",
                            "carrier": "C",
                            "app_name": "FACEBOOK",
                            "sms": "fb",
                            "number": "n",
                            "range": "r",
                            "country": "X",
                        },
                    ]
                ),
            ),
        ]
    )

    sent: list[str] = []

    async def capture(chat_id: int, html: str) -> None:
        sent.append(html)

    settings = _make_settings(
        tmp_path,
        range_alerter_interval_seconds=1.0,
        range_alerter_filter_apps=["WhatsApp"],  # explicitly NOT FACEBOOK
    )
    http = httpx.AsyncClient(timeout=10.0)
    alerter = RangeAlerter(settings=settings, http_client=http, send=capture)
    alerter.start()
    try:
        await asyncio.sleep(2.5)
    finally:
        await alerter.stop()
        await http.aclose()

    # Nothing matches the filter → no sends, but the state file must advance to 203
    # so we don't keep re-testing the same entries forever.
    assert sent == []
    state = json.loads(settings.range_alerter_state_path.read_text(encoding="utf-8"))
    assert state["last_seen_id"] == 203


async def test_range_alerter_disabled_when_creds_missing(tmp_path: Path) -> None:
    """An alerter without creds must refuse to start a real loop (logs and returns)."""
    settings = _make_settings(tmp_path, range_alerter_email="", range_alerter_password="")
    http = httpx.AsyncClient(timeout=10.0)

    async def noop(chat_id: int, html: str) -> None:
        return None

    alerter = RangeAlerter(settings=settings, http_client=http, send=noop)
    alerter.start()
    # The background coro must self-abort and the task must finish quickly.
    await asyncio.sleep(0.1)
    await alerter.stop()
    await http.aclose()
