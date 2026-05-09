"""Manages per-Telegram-user Strex sessions: persistent storage + in-memory client cache."""

from __future__ import annotations

import asyncio
import logging
import time

import httpx

from strex_bot.config import Settings
from strex_bot.crypto import CredentialCipher
from strex_bot.db import Account, Database

from .strex import LoginResult, StrexAuthError, StrexClient, StrexError

logger = logging.getLogger(__name__)


class AccountManager:
    """Caches a `StrexClient` per Telegram user. Thread-safe via per-user locks."""

    def __init__(
        self,
        *,
        db: Database,
        cipher: CredentialCipher,
        settings: Settings,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._db = db
        self._cipher = cipher
        self._settings = settings
        self._owns_http = http_client is None
        self._http = http_client or httpx.AsyncClient(
            timeout=20.0,
            follow_redirects=False,
        )
        self._clients: dict[int, StrexClient] = {}
        self._locks: dict[int, asyncio.Lock] = {}

    async def aclose(self) -> None:
        for client in self._clients.values():
            await client.aclose()
        self._clients.clear()
        if self._owns_http:
            await self._http.aclose()

    def _lock_for(self, tg_user_id: int) -> asyncio.Lock:
        lock = self._locks.get(tg_user_id)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[tg_user_id] = lock
        return lock

    async def link_account(self, tg_user_id: int, email: str, password: str) -> LoginResult:
        """Validate Strex credentials by logging in, then persist them encrypted."""
        # Try logging in first; only persist if successful.
        async with StrexClient(
            email=email,
            password=password,
            base_url=self._settings.strex_base_url,
            refresh_lead_seconds=self._settings.token_refresh_lead_seconds,
            http_client=self._http,
        ) as probe:
            login = await probe.login()

        password_enc = self._cipher.encrypt(password)
        await self._db.upsert_account(tg_user_id, email, password_enc)
        await self._db.update_token(
            tg_user_id,
            token=login.token,
            expires_at=login.expires_at,
            strex_uid=login.uid,
            username=login.username,
        )

        # Drop any stale cached client; next get_client() will rebuild from DB.
        async with self._lock_for(tg_user_id):
            old = self._clients.pop(tg_user_id, None)
        if old is not None:
            await old.aclose()
        return login

    async def unlink_account(self, tg_user_id: int) -> None:
        async with self._lock_for(tg_user_id):
            client = self._clients.pop(tg_user_id, None)
        if client is not None:
            await client.aclose()
        await self._db.delete_account(tg_user_id)

    async def get_client(self, tg_user_id: int) -> StrexClient | None:
        """Return a Strex client for the user, or None if they haven't linked an account."""
        async with self._lock_for(tg_user_id):
            client = self._clients.get(tg_user_id)
            if client is not None:
                return client
            account = await self._db.get_account(tg_user_id)
            if account is None:
                return None
            try:
                password = self._cipher.decrypt(account.password_enc)
            except ValueError:
                logger.error("Cannot decrypt password for user %s — credentials wiped", tg_user_id)
                await self._db.delete_account(tg_user_id)
                return None
            client = StrexClient(
                email=account.email,
                password=password,
                base_url=self._settings.strex_base_url,
                token=account.token,
                token_expires_at=account.token_expires_at,
                refresh_lead_seconds=self._settings.token_refresh_lead_seconds,
                http_client=self._http,
            )
            self._clients[tg_user_id] = client
            return client

    async def refresh_if_needed(self, tg_user_id: int) -> bool:
        """Proactively re-login if token is missing or close to expiry. Returns True if refreshed."""
        client = await self.get_client(tg_user_id)
        if client is None:
            return False
        # Only refresh if needed; ensure_token() handles the lead window.
        before = client.token
        try:
            await client.ensure_token()
        except StrexAuthError as exc:
            logger.warning("Auto-refresh failed for %s: %s", tg_user_id, exc)
            await self._db.clear_token(tg_user_id)
            return False
        except StrexError as exc:
            logger.warning("Auto-refresh transient error for %s: %s", tg_user_id, exc)
            return False
        after = client.token
        if before != after and after is not None and client.token_expires_at is not None:
            await self._db.update_token(
                tg_user_id,
                token=after,
                expires_at=client.token_expires_at,
                strex_uid=None,
                username=None,
            )
            return True
        return False

    async def all_linked_accounts(self) -> list[Account]:
        return await self._db.all_accounts()

    @staticmethod
    def token_expires_in(account: Account) -> int | None:
        if not account.token_expires_at:
            return None
        return account.token_expires_at - int(time.time())
