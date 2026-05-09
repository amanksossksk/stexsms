"""Tests for the StrexClient using respx to mock HTTP responses."""

from __future__ import annotations

import base64
import json
import time

import httpx
import pytest
import respx

from strex_bot.services.strex import (
    StrexAuthError,
    StrexBadRequest,
    StrexClient,
    parse_jwt_exp,
)


def _fake_jwt(exp_offset: int) -> str:
    """Build a minimal unsigned JWT with a custom `exp` claim."""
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
                "email": "test@example.com",
                "role": "user",
                "uid": "U1",
                "username": "testuser",
            },
        },
        "message": "Login successful",
        "meta": {"code": 200, "status": "success"},
        "request_id": "X",
    }


def test_parse_jwt_exp() -> None:
    tok = _fake_jwt(3600)
    exp = parse_jwt_exp(tok)
    assert exp - int(time.time()) > 3500


def test_parse_jwt_exp_invalid() -> None:
    with pytest.raises(ValueError):
        parse_jwt_exp("not.a.jwt")


@respx.mock
async def test_login_success() -> None:
    token = _fake_jwt(3600)
    respx.post("https://stexsms.com/mapi/v1/mauth/login").mock(
        return_value=httpx.Response(200, json=_login_response(token))
    )
    client = StrexClient(email="e@x.com", password="p")
    try:
        result = await client.login()
        assert result.token == token
        assert result.username == "testuser"
        assert result.balance == 1.23
    finally:
        await client.aclose()


@respx.mock
async def test_login_bad_credentials() -> None:
    respx.post("https://stexsms.com/mapi/v1/mauth/login").mock(
        return_value=httpx.Response(
            401,
            json={"meta": {"status": "error"}, "message": "Invalid credentials"},
        )
    )
    client = StrexClient(email="e@x.com", password="bad")
    try:
        with pytest.raises(StrexAuthError):
            await client.login()
    finally:
        await client.aclose()


@respx.mock
async def test_get_number_includes_token_and_persists() -> None:
    token = _fake_jwt(3600)
    respx.post("https://stexsms.com/mapi/v1/mauth/login").mock(
        return_value=httpx.Response(200, json=_login_response(token))
    )
    issue_route = respx.post("https://stexsms.com/mapi/v1/mdashboard/getnum/number").mock(
        return_value=httpx.Response(
            200,
            json={
                "data": {
                    "copy": "+23276367134",
                    "country": "Sierra Leone",
                    "full_number": "23276367134",
                    "iso": "SL",
                    "number": "+23276367134",
                    "operator": "SierraTel",
                    "status": "pending",
                },
                "message": "Number allocated successfully",
                "meta": {"code": 200, "status": "success"},
            },
        )
    )

    client = StrexClient(email="e@x.com", password="p")
    try:
        info = await client.get_number("2327636XXXXXX")
        assert info.number == "+23276367134"
        assert info.country == "Sierra Leone"
        assert issue_route.called
        # The auth header must be forwarded.
        sent = issue_route.calls.last.request
        assert sent.headers.get("mauthtoken") == token
    finally:
        await client.aclose()


@respx.mock
async def test_auto_relogin_on_401() -> None:
    """First request returns 401, client re-logs in and retries automatically."""
    expired = _fake_jwt(3600)  # not actually expired, but server says 401
    fresh = _fake_jwt(7200)
    login_route = respx.post("https://stexsms.com/mapi/v1/mauth/login")
    login_route.mock(
        side_effect=[
            httpx.Response(200, json=_login_response(expired)),
            httpx.Response(200, json=_login_response(fresh)),
        ]
    )
    info_route = respx.get("https://stexsms.com/mapi/v1/mdashboard/info")
    info_route.mock(
        side_effect=[
            httpx.Response(401, json={"message": "expired", "meta": {"status": "error"}}),
            httpx.Response(
                200,
                json={
                    "data": {"stats": {"today_otp": 0}},
                    "meta": {"status": "success"},
                },
            ),
        ]
    )
    client = StrexClient(email="e@x.com", password="p")
    try:
        data = await client.info()
        assert data["stats"]["today_otp"] == 0
        assert login_route.call_count == 2
        assert info_route.call_count == 2
        assert client.token == fresh
    finally:
        await client.aclose()


@respx.mock
async def test_proactive_refresh_when_token_near_expiry() -> None:
    """A token within the lead window should trigger a fresh login on next call."""
    near_expiry = _fake_jwt(60)  # 60s from now — well inside default 600s lead
    fresh = _fake_jwt(7200)
    login_route = respx.post("https://stexsms.com/mapi/v1/mauth/login").mock(
        return_value=httpx.Response(200, json=_login_response(fresh))
    )
    respx.get("https://stexsms.com/mapi/v1/mdashboard/info").mock(
        return_value=httpx.Response(
            200, json={"data": {"stats": {}}, "meta": {"status": "success"}}
        )
    )

    # Pre-seed a near-expiry token; client should refresh before calling info.
    client = StrexClient(
        email="e@x.com",
        password="p",
        token=near_expiry,
        token_expires_at=int(time.time()) + 60,
    )
    try:
        await client.info()
        assert login_route.called
        assert client.token == fresh
    finally:
        await client.aclose()


@respx.mock
async def test_get_numbers_status_parses_entries() -> None:
    """Verify getnum/info parsing matches Strex's actual response shape, including:
    - the dedicated `otp` field (sometimes cleaner than message)
    - `full_number` here is the SMS sender ("FACEBOOK"), NOT a phone number
    - phone numbers come back without a leading '+' (we normalize either way)
    """
    token = _fake_jwt(3600)
    respx.post("https://stexsms.com/mapi/v1/mauth/login").mock(
        return_value=httpx.Response(200, json=_login_response(token))
    )
    respx.get("https://stexsms.com/mapi/v1/mdashboard/getnum/info").mock(
        return_value=httpx.Response(
            200,
            json={
                "data": {
                    "numbers": [
                        {
                            "nid": "M_DF1FWZ978",
                            "number": "237621990303",
                            "full_number": "FACEBOOK",
                            "message": "<#> 44984 is your Facebook code\nLaz+nxCarLW",
                            "otp": "<#> 44984 is your Facebook code\nLaz+nxCarLW",
                            "country": "Cameroon",
                            "operator": "Nexttel",
                            "status": "Success",
                            "last_activity": "3 Minutes ago",
                        },
                        {
                            "nid": "M_M2Q2NBT8B",
                            "number": "23276367134",
                            "full_number": "",
                            "message": "",
                            "country": "Sierra Leone",
                            "operator": "SierraTel",
                            "status": "failed",
                            "last_activity": "1 Hour ago",
                        },
                    ],
                    "page": 1,
                    "stats": {},
                },
                "meta": {"status": "success"},
            },
        )
    )

    client = StrexClient(email="e@x.com", password="p")
    try:
        entries = await client.get_numbers_status(date="2026-05-09")
        assert len(entries) == 2

        e0 = entries[0]
        assert e0.nid == "M_DF1FWZ978"
        assert e0.number == "237621990303"  # digits-only; matches what we store
        assert e0.sender == "FACEBOOK"  # NOT a phone number — Strex reuses this field
        assert "44984" in e0.otp
        assert e0.status == "success"  # normalized to lowercase
        assert e0.has_otp() is True

        e1 = entries[1]
        assert e1.has_otp() is False
        assert e1.status == "failed"
    finally:
        await client.aclose()


@respx.mock
async def test_find_status_matches_by_normalized_number() -> None:
    """find_status should match the digits-only number even when the issued copy had a +."""
    token = _fake_jwt(3600)
    respx.post("https://stexsms.com/mapi/v1/mauth/login").mock(
        return_value=httpx.Response(200, json=_login_response(token))
    )
    respx.get("https://stexsms.com/mapi/v1/mdashboard/getnum/info").mock(
        return_value=httpx.Response(
            200,
            json={
                "data": {
                    "numbers": [
                        {
                            "nid": "M_X",
                            "number": "23276367134",  # no '+'
                            "full_number": "WhatsApp",
                            "message": "Code 123456",
                            "otp": "Code 123456",
                            "status": "success",
                        }
                    ],
                    "page": 1,
                    "stats": {},
                },
                "meta": {"status": "success"},
            },
        )
    )

    client = StrexClient(email="e@x.com", password="p")
    try:
        entry = await client.find_status(number_normalized="23276367134", dates=["2026-05-09"])
        assert entry is not None
        assert entry.nid == "M_X"
        assert entry.otp == "Code 123456"
    finally:
        await client.aclose()


@respx.mock
async def test_bad_request_raises() -> None:
    token = _fake_jwt(3600)
    respx.post("https://stexsms.com/mapi/v1/mauth/login").mock(
        return_value=httpx.Response(200, json=_login_response(token))
    )
    respx.post("https://stexsms.com/mapi/v1/mdashboard/getnum/number").mock(
        return_value=httpx.Response(
            400,
            json={"meta": {"status": "error"}, "message": "No numbers in range"},
        )
    )
    client = StrexClient(email="e@x.com", password="p")
    try:
        with pytest.raises(StrexBadRequest):
            await client.get_number("9999")
    finally:
        await client.aclose()
