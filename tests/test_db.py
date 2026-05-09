from __future__ import annotations

from strex_bot.db import Database


async def test_account_lifecycle(db: Database) -> None:
    await db.upsert_account(1, "a@b.com", "enc-pw")
    acc = await db.get_account(1)
    assert acc is not None
    assert acc.email == "a@b.com"
    assert acc.token is None

    await db.update_token(1, token="tok", expires_at=9999999999, strex_uid="U", username="user")
    acc = await db.get_account(1)
    assert acc is not None
    assert acc.token == "tok"
    assert acc.username == "user"

    await db.delete_account(1)
    assert (await db.get_account(1)) is None


async def test_issued_numbers_and_otps(db: Database) -> None:
    await db.upsert_account(2, "x@y.com", "enc")
    await db.insert_issued_number(
        tg_user_id=2,
        number="23276367134",
        display_number="+23276367134",
        country="Sierra Leone",
        operator="SierraTel",
        range_pattern="2327636XXXXXX",
        status="pending",
    )
    active = await db.active_numbers(2)
    assert len(active) == 1
    assert active[0].number == "23276367134"
    assert active[0].display_number == "+23276367134"
    assert active[0].nid is None  # not yet learned from /getnum/info

    # Learn the nid from a poll.
    await db.update_issued_metadata(
        2, "23276367134", nid="M_DF1FWZ978", sender="FACEBOOK", status="success"
    )
    refreshed = await db.get_issued(2, "23276367134")
    assert refreshed is not None
    assert refreshed.nid == "M_DF1FWZ978"
    assert refreshed.sender == "FACEBOOK"
    assert refreshed.status == "success"

    new = await db.insert_otp(
        tg_user_id=2,
        number="23276367134",
        nid="M_DF1FWZ978",
        code="44984",
        message="44984 is your Facebook code",
    )
    assert new is True
    dup = await db.insert_otp(
        tg_user_id=2,
        number="23276367134",
        nid="M_DF1FWZ978",
        code="44984",
        message="44984 is your Facebook code",
    )
    assert dup is False

    history = await db.otp_history(2)
    assert len(history) == 1
    assert history[0].code == "44984"
    assert history[0].nid == "M_DF1FWZ978"

    await db.close_number(2, "23276367134", status="success")
    active = await db.active_numbers(2)
    assert active == []


async def test_get_issued_returns_none_for_unknown(db: Database) -> None:
    await db.upsert_account(7, "u@v.com", "enc")
    assert await db.get_issued(7, "9999") is None


async def test_relinking_clears_token(db: Database) -> None:
    await db.upsert_account(3, "a@a.com", "enc1")
    await db.update_token(3, token="t", expires_at=9999999999, strex_uid=None, username=None)
    await db.upsert_account(3, "a@a.com", "enc2")  # re-link
    acc = await db.get_account(3)
    assert acc is not None
    assert acc.password_enc == "enc2"
    assert acc.token is None
