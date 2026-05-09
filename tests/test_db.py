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
        nid="N1",
        tg_user_id=2,
        number="+12345",
        full_number="12345",
        country="US",
        operator="T",
        range_pattern="123XX",
        status="pending",
    )
    active = await db.active_numbers(2)
    assert len(active) == 1
    assert active[0].nid == "N1"

    new = await db.insert_otp(
        tg_user_id=2, nid="N1", number="12345", code="9999", message="hi 9999"
    )
    assert new is True
    dup = await db.insert_otp(
        tg_user_id=2, nid="N1", number="12345", code="9999", message="hi 9999"
    )
    assert dup is False

    history = await db.otp_history(2)
    assert len(history) == 1
    assert history[0].code == "9999"

    await db.close_number("N1", 2, status="success")
    active = await db.active_numbers(2)
    assert active == []


async def test_relinking_clears_token(db: Database) -> None:
    await db.upsert_account(3, "a@a.com", "enc1")
    await db.update_token(3, token="t", expires_at=9999999999, strex_uid=None, username=None)
    await db.upsert_account(3, "a@a.com", "enc2")  # re-link
    acc = await db.get_account(3)
    assert acc is not None
    assert acc.password_enc == "enc2"
    assert acc.token is None
