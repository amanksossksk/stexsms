"""SQLite persistence layer (async via aiosqlite).

Schema:
    accounts        — one Strex account per Telegram user (encrypted password + cached token).
    issued_numbers  — every number issued through the bot (active + history).
    otps            — every distinct OTP/SMS detected on an issued number.
"""

from __future__ import annotations

import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import aiosqlite

SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (
    tg_user_id        INTEGER PRIMARY KEY,
    email             TEXT NOT NULL,
    password_enc      TEXT NOT NULL,
    token             TEXT,
    token_expires_at  INTEGER,
    strex_uid         TEXT,
    username          TEXT,
    last_login_at     INTEGER,
    created_at        INTEGER NOT NULL,
    updated_at        INTEGER NOT NULL
);

-- `number` is digits-only (normalized). `display_number` is the +-prefixed form
-- shown to users. `nid` is the Strex M_xxx id discovered from /getnum/info; it
-- starts NULL because the issue endpoint doesn't return one.
CREATE TABLE IF NOT EXISTS issued_numbers (
    tg_user_id        INTEGER NOT NULL,
    number            TEXT NOT NULL,
    display_number    TEXT,
    nid               TEXT,
    sender            TEXT,
    country           TEXT,
    operator          TEXT,
    range_pattern     TEXT,
    status            TEXT,
    issued_at         INTEGER NOT NULL,
    last_polled_at    INTEGER,
    closed_at         INTEGER,
    PRIMARY KEY (tg_user_id, number)
);
CREATE INDEX IF NOT EXISTS idx_issued_user ON issued_numbers(tg_user_id);
CREATE INDEX IF NOT EXISTS idx_issued_active
    ON issued_numbers(tg_user_id, closed_at) WHERE closed_at IS NULL;

CREATE TABLE IF NOT EXISTS otps (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    tg_user_id        INTEGER NOT NULL,
    number            TEXT NOT NULL,
    nid               TEXT,
    code              TEXT,
    message           TEXT,
    received_at       INTEGER NOT NULL,
    UNIQUE (tg_user_id, number, message)
);
CREATE INDEX IF NOT EXISTS idx_otps_user ON otps(tg_user_id, received_at DESC);
"""


@dataclass(slots=True)
class Account:
    tg_user_id: int
    email: str
    password_enc: str
    token: str | None
    token_expires_at: int | None
    strex_uid: str | None
    username: str | None
    last_login_at: int | None


@dataclass(slots=True)
class IssuedNumber:
    tg_user_id: int
    number: str  # digits-only
    display_number: str | None  # what we show in messages (e.g. "+23276367134")
    nid: str | None  # Strex M_xxx id; NULL until learned from /getnum/info
    sender: str | None
    country: str | None
    operator: str | None
    range_pattern: str | None
    status: str | None
    issued_at: int
    last_polled_at: int | None
    closed_at: int | None


@dataclass(slots=True)
class OtpRecord:
    id: int
    tg_user_id: int
    number: str
    nid: str | None
    code: str | None
    message: str | None
    received_at: int


def _now() -> int:
    return int(time.time())


class Database:
    """Thin async wrapper around aiosqlite for the bot's persistence needs."""

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self._conn: aiosqlite.Connection | None = None

    async def connect(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = await aiosqlite.connect(self.path)
        self._conn.row_factory = aiosqlite.Row
        await self._conn.executescript(SCHEMA)
        await self._conn.commit()

    async def close(self) -> None:
        if self._conn is not None:
            await self._conn.close()
            self._conn = None

    @property
    def conn(self) -> aiosqlite.Connection:
        if self._conn is None:
            raise RuntimeError("Database is not connected. Call connect() first.")
        return self._conn

    # ---------------- accounts ----------------

    async def upsert_account(
        self,
        tg_user_id: int,
        email: str,
        password_enc: str,
    ) -> None:
        now = _now()
        await self.conn.execute(
            """
            INSERT INTO accounts (tg_user_id, email, password_enc, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(tg_user_id) DO UPDATE SET
                email = excluded.email,
                password_enc = excluded.password_enc,
                updated_at = excluded.updated_at,
                token = NULL,
                token_expires_at = NULL
            """,
            (tg_user_id, email, password_enc, now, now),
        )
        await self.conn.commit()

    async def update_token(
        self,
        tg_user_id: int,
        token: str,
        expires_at: int,
        strex_uid: str | None,
        username: str | None,
    ) -> None:
        now = _now()
        await self.conn.execute(
            """
            UPDATE accounts SET
                token = ?,
                token_expires_at = ?,
                strex_uid = COALESCE(?, strex_uid),
                username = COALESCE(?, username),
                last_login_at = ?,
                updated_at = ?
            WHERE tg_user_id = ?
            """,
            (token, expires_at, strex_uid, username, now, now, tg_user_id),
        )
        await self.conn.commit()

    async def clear_token(self, tg_user_id: int) -> None:
        await self.conn.execute(
            "UPDATE accounts SET token = NULL, token_expires_at = NULL, updated_at = ? "
            "WHERE tg_user_id = ?",
            (_now(), tg_user_id),
        )
        await self.conn.commit()

    async def delete_account(self, tg_user_id: int) -> None:
        await self.conn.execute("DELETE FROM accounts WHERE tg_user_id = ?", (tg_user_id,))
        await self.conn.commit()

    async def get_account(self, tg_user_id: int) -> Account | None:
        async with self.conn.execute(
            "SELECT * FROM accounts WHERE tg_user_id = ?", (tg_user_id,)
        ) as cur:
            row = await cur.fetchone()
        return _row_to_account(row) if row else None

    async def all_accounts(self) -> list[Account]:
        async with self.conn.execute("SELECT * FROM accounts") as cur:
            rows = await cur.fetchall()
        return [_row_to_account(r) for r in rows]

    # ---------------- issued numbers ----------------

    async def insert_issued_number(
        self,
        *,
        tg_user_id: int,
        number: str,
        display_number: str | None,
        nid: str | None = None,
        sender: str | None = None,
        country: str | None = None,
        operator: str | None = None,
        range_pattern: str | None = None,
        status: str | None = None,
    ) -> None:
        """Insert (or upsert) an issued number keyed by (tg_user_id, normalized number)."""
        await self.conn.execute(
            """
            INSERT INTO issued_numbers
                (tg_user_id, number, display_number, nid, sender, country, operator,
                 range_pattern, status, issued_at, last_polled_at, closed_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL)
            ON CONFLICT(tg_user_id, number) DO UPDATE SET
                display_number = excluded.display_number,
                country = excluded.country,
                operator = excluded.operator,
                range_pattern = excluded.range_pattern,
                status = excluded.status,
                issued_at = excluded.issued_at,
                last_polled_at = NULL,
                closed_at = NULL
            """,
            (
                tg_user_id,
                number,
                display_number,
                nid,
                sender,
                country,
                operator,
                range_pattern,
                status,
                _now(),
            ),
        )
        await self.conn.commit()

    async def update_issued_metadata(
        self,
        tg_user_id: int,
        number: str,
        *,
        nid: str | None = None,
        sender: str | None = None,
        status: str | None = None,
    ) -> None:
        """Fill in metadata learned from /getnum/info (nid, sender, etc.)."""
        await self.conn.execute(
            """
            UPDATE issued_numbers SET
                nid = COALESCE(?, nid),
                sender = COALESCE(?, sender),
                status = COALESCE(?, status),
                last_polled_at = ?
            WHERE tg_user_id = ? AND number = ?
            """,
            (nid, sender, status, _now(), tg_user_id, number),
        )
        await self.conn.commit()

    async def mark_polled(self, tg_user_id: int, number: str) -> None:
        await self.conn.execute(
            "UPDATE issued_numbers SET last_polled_at = ? WHERE tg_user_id = ? AND number = ?",
            (_now(), tg_user_id, number),
        )
        await self.conn.commit()

    async def close_number(
        self,
        tg_user_id: int,
        number: str,
        status: str | None = None,
    ) -> None:
        await self.conn.execute(
            """
            UPDATE issued_numbers
            SET closed_at = ?, status = COALESCE(?, status)
            WHERE tg_user_id = ? AND number = ?
            """,
            (_now(), status, tg_user_id, number),
        )
        await self.conn.commit()

    async def get_issued(self, tg_user_id: int, number: str) -> IssuedNumber | None:
        async with self.conn.execute(
            "SELECT * FROM issued_numbers WHERE tg_user_id = ? AND number = ?",
            (tg_user_id, number),
        ) as cur:
            row = await cur.fetchone()
        return _row_to_number(row) if row else None

    async def active_numbers(self, tg_user_id: int | None = None) -> list[IssuedNumber]:
        if tg_user_id is None:
            sql = "SELECT * FROM issued_numbers WHERE closed_at IS NULL ORDER BY issued_at DESC"
            params: Sequence[Any] = ()
        else:
            sql = (
                "SELECT * FROM issued_numbers WHERE tg_user_id = ? AND closed_at IS NULL "
                "ORDER BY issued_at DESC"
            )
            params = (tg_user_id,)
        async with self.conn.execute(sql, params) as cur:
            rows = await cur.fetchall()
        return [_row_to_number(r) for r in rows]

    async def history_numbers(self, tg_user_id: int, limit: int = 20) -> list[IssuedNumber]:
        async with self.conn.execute(
            "SELECT * FROM issued_numbers WHERE tg_user_id = ? ORDER BY issued_at DESC LIMIT ?",
            (tg_user_id, limit),
        ) as cur:
            rows = await cur.fetchall()
        return [_row_to_number(r) for r in rows]

    # ---------------- OTPs ----------------

    async def insert_otp(
        self,
        *,
        tg_user_id: int,
        number: str,
        nid: str | None,
        code: str | None,
        message: str | None,
    ) -> bool:
        """Insert an OTP. Returns True if it was new, False if it was a duplicate."""
        cur = await self.conn.execute(
            """
            INSERT OR IGNORE INTO otps (tg_user_id, number, nid, code, message, received_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (tg_user_id, number, nid, code, message, _now()),
        )
        await self.conn.commit()
        return (cur.rowcount or 0) > 0

    async def otp_history(self, tg_user_id: int, limit: int = 20) -> list[OtpRecord]:
        async with self.conn.execute(
            """
            SELECT id, tg_user_id, number, nid, code, message, received_at
            FROM otps WHERE tg_user_id = ?
            ORDER BY received_at DESC LIMIT ?
            """,
            (tg_user_id, limit),
        ) as cur:
            rows = await cur.fetchall()
        return [
            OtpRecord(
                id=r["id"],
                tg_user_id=r["tg_user_id"],
                number=r["number"],
                nid=r["nid"],
                code=r["code"],
                message=r["message"],
                received_at=r["received_at"],
            )
            for r in rows
        ]


def _row_to_account(row: aiosqlite.Row) -> Account:
    return Account(
        tg_user_id=row["tg_user_id"],
        email=row["email"],
        password_enc=row["password_enc"],
        token=row["token"],
        token_expires_at=row["token_expires_at"],
        strex_uid=row["strex_uid"],
        username=row["username"],
        last_login_at=row["last_login_at"],
    )


def _row_to_number(row: aiosqlite.Row) -> IssuedNumber:
    return IssuedNumber(
        tg_user_id=row["tg_user_id"],
        number=row["number"],
        display_number=row["display_number"],
        nid=row["nid"],
        sender=row["sender"],
        country=row["country"],
        operator=row["operator"],
        range_pattern=row["range_pattern"],
        status=row["status"],
        issued_at=row["issued_at"],
        last_polled_at=row["last_polled_at"],
        closed_at=row["closed_at"],
    )
