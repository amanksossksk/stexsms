"""End-to-end test for the on-demand OTP check flow.

Reproduces the exact bug Muhammad reported: a number issued from /getnum/number
(returned as +23276367134) must still match its row in /getnum/info (returned
as 23276367134). The fix normalizes both sides to digits-only.
"""

from __future__ import annotations

import base64
import json
import time
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
import pytest_asyncio
import respx

from strex_bot.config import Settings
from strex_bot.crypto import CredentialCipher, generate_key
from strex_bot.db import Database
from strex_bot.services.account_manager import AccountManager
from strex_bot.services.otp_check import CheckOutcome, check_otp


def _fake_jwt(exp_offset: int) -> str:
    header = base64.urlsafe_b64encode(b'{"alg":"HS256","typ":"JWT"}').rstrip(b"=").decode()
    payload = json.dumps({"exp": int(time.time()) + exp_offset, "uid": "U"}).encode()
    payload_b64 = base64.urlsafe_b64encode(payload).rstrip(b"=").decode()
    return f"{header}.{payload_b64}.signature"


@pytest_asyncio.fixture
async def setup(tmp_path: Path) -> AsyncIterator[tuple[Database, AccountManager, CredentialCipher]]:
    db = Database(tmp_path / "test.db")
    await db.connect()
    fernet_key = generate_key()
    cipher = CredentialCipher(fernet_key)
    settings = Settings(
        bot_token="1234567890:dummy_test_token_xxxxxxxxxxx",
        fernet_key=fernet_key,
        database_path=tmp_path / "test.db",
    )
    http = httpx.AsyncClient(timeout=10.0)
    am = AccountManager(db=db, cipher=cipher, settings=settings, http_client=http)
    try:
        yield db, am, cipher
    finally:
        await am.aclose()
        await http.aclose()
        await db.close()


@respx.mock
async def test_check_otp_finds_message_by_normalized_number(
    setup: tuple[Database, AccountManager, CredentialCipher],
) -> None:
    db, am, _cipher = setup
    tg_user_id = 42

    # Mock Strex login + getnum/info responses.
    token = _fake_jwt(3600)
    respx.post("https://stexsms.com/mapi/v1/mauth/login").mock(
        return_value=httpx.Response(
            200,
            json={
                "data": {
                    "redirect_to": "/x",
                    "session_token": "S",
                    "token": token,
                    "user": {
                        "balance": 0.5,
                        "email": "u@x.com",
                        "role": "user",
                        "uid": "U1",
                        "username": "u",
                    },
                },
                "message": "ok",
                "meta": {"code": 200, "status": "success"},
            },
        )
    )
    respx.get("https://stexsms.com/mapi/v1/mdashboard/getnum/info").mock(
        return_value=httpx.Response(
            200,
            json={
                "data": {
                    "numbers": [
                        {
                            "nid": "M_DF1FWZ978",
                            "number": "237621990303",  # no '+', digits only
                            "full_number": "FACEBOOK",  # this is the SENDER
                            "message": "<#> 44984 is your Facebook code\nLaz+nxCarLW",
                            "otp": "<#> 44984 is your Facebook code\nLaz+nxCarLW",
                            "country": "Cameroon",
                            "operator": "Nexttel",
                            "status": "success",
                            "last_activity": "Just Now",
                        }
                    ],
                    "page": 1,
                    "stats": {},
                },
                "meta": {"status": "success"},
            },
        )
    )

    # Link account and seed an issued number using the +-prefixed display form
    # (simulating what /getnum/number returned).
    await am.link_account(tg_user_id, "u@x.com", "pw")
    await db.insert_issued_number(
        tg_user_id=tg_user_id,
        number="237621990303",  # digits-only — what the bot now stores
        display_number="+237621990303",
        country="Cameroon",
        operator="Nexttel",
        range_pattern="237621XXXXXX",
        status="pending",
    )

    result = await check_otp(
        db=db, account_manager=am, tg_user_id=tg_user_id, number="237621990303"
    )

    assert result.outcome == CheckOutcome.NEW_OTP
    assert result.code == "44984"
    assert result.message is not None
    assert "Facebook" in result.message
    assert result.entry is not None
    assert result.entry.nid == "M_DF1FWZ978"
    assert result.entry.sender == "FACEBOOK"

    # The nid should have been backfilled into the issued_numbers row.
    issued = await db.get_issued(tg_user_id, "237621990303")
    assert issued is not None
    assert issued.nid == "M_DF1FWZ978"
    assert issued.sender == "FACEBOOK"

    # OTP should be in history.
    history = await db.otp_history(tg_user_id)
    assert len(history) == 1
    assert history[0].code == "44984"

    # On success the number should be auto-closed.
    active = await db.active_numbers(tg_user_id)
    assert active == []


@respx.mock
async def test_check_otp_returns_pending_when_no_message(
    setup: tuple[Database, AccountManager, CredentialCipher],
) -> None:
    db, am, _ = setup
    tg_user_id = 99

    token = _fake_jwt(3600)
    respx.post("https://stexsms.com/mapi/v1/mauth/login").mock(
        return_value=httpx.Response(
            200,
            json={
                "data": {
                    "redirect_to": "/x",
                    "session_token": "S",
                    "token": token,
                    "user": {
                        "balance": 0.0,
                        "email": "u@x.com",
                        "role": "user",
                        "uid": "U1",
                        "username": "u",
                    },
                },
                "message": "ok",
                "meta": {"code": 200, "status": "success"},
            },
        )
    )
    respx.get("https://stexsms.com/mapi/v1/mdashboard/getnum/info").mock(
        return_value=httpx.Response(
            200,
            json={
                "data": {
                    "numbers": [
                        {
                            "nid": "M_W",
                            "number": "23276367134",
                            "full_number": "",
                            "message": "",
                            "otp": "",
                            "country": "Sierra Leone",
                            "operator": "SierraTel",
                            "status": "pending",
                            "last_activity": "Just Now",
                        }
                    ],
                    "page": 1,
                    "stats": {},
                },
                "meta": {"status": "success"},
            },
        )
    )

    await am.link_account(tg_user_id, "u@x.com", "pw")
    await db.insert_issued_number(
        tg_user_id=tg_user_id,
        number="23276367134",
        display_number="+23276367134",
    )

    result = await check_otp(db=db, account_manager=am, tg_user_id=tg_user_id, number="23276367134")
    assert result.outcome == CheckOutcome.PENDING

    # Still active.
    active = await db.active_numbers(tg_user_id)
    assert len(active) == 1
    assert active[0].nid == "M_W"  # learned even though no OTP yet


async def test_check_otp_unknown_number(
    setup: tuple[Database, AccountManager, CredentialCipher],
) -> None:
    db, am, _ = setup
    result = await check_otp(db=db, account_manager=am, tg_user_id=999, number="0000000000")
    assert result.outcome == CheckOutcome.NOT_FOUND


# Quiet "unused fixture argument" lint (it triggers cipher creation as side-effect).
_ = pytest
