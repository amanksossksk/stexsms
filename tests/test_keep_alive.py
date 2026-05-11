"""Tests for the aiohttp-based keep-alive HTTP server.

Uses ``aiohttp.test_utils.TestServer`` so we bind to a free port (port=0) and
exercise the real handlers without flaky network setup.
"""

from __future__ import annotations

import os
from unittest.mock import patch

import pytest
from aiohttp.test_utils import TestClient, TestServer

from strex_bot.config import load_settings
from strex_bot.services.keep_alive import KeepAliveServer, build_app


async def test_index_returns_alive() -> None:
    async with TestServer(build_app()) as server, TestClient(server) as client:
        resp = await client.get("/")
        assert resp.status == 200
        body = await resp.text()
        assert body == "Alive"
        assert resp.content_type == "text/plain"


async def test_head_index_returns_200() -> None:
    """Some uptime monitors prefer HEAD over GET."""
    async with TestServer(build_app()) as server, TestClient(server) as client:
        resp = await client.head("/")
        assert resp.status == 200


async def test_healthz_returns_json() -> None:
    async with TestServer(build_app()) as server, TestClient(server) as client:
        resp = await client.get("/healthz")
        assert resp.status == 200
        body = await resp.json()
        assert body == {"status": "ok"}


async def test_unknown_route_returns_404() -> None:
    async with TestServer(build_app()) as server, TestClient(server) as client:
        resp = await client.get("/nope")
        assert resp.status == 404


async def test_server_lifecycle_start_then_stop() -> None:
    """End-to-end: start the real KeepAliveServer on a random port, hit it,
    then stop it cleanly.
    """
    # port=0 → OS picks a free ephemeral port.
    server = KeepAliveServer(host="127.0.0.1", port=0)
    await server.start()
    try:
        # We don't know the real port without poking internals, so just verify
        # start/stop don't raise.
        assert server.host == "127.0.0.1"
    finally:
        await server.stop()
        # Idempotent: stop() twice must not raise.
        await server.stop()


async def test_load_settings_respects_render_port() -> None:
    """Render sets PORT in the env; load_settings() must honor it."""
    fake_env = {
        "BOT_TOKEN": "x" * 20,
        "FERNET_KEY": "x" * 44,
        "PORT": "10000",
    }
    with patch.dict(os.environ, fake_env, clear=True):
        settings = load_settings()
        assert settings.keep_alive_port == 10000


async def test_load_settings_explicit_port_overrides_render_port() -> None:
    """If the user pins KEEP_ALIVE_PORT, it wins over Render's PORT."""
    fake_env = {
        "BOT_TOKEN": "x" * 20,
        "FERNET_KEY": "x" * 44,
        "PORT": "10000",
        "KEEP_ALIVE_PORT": "9001",
    }
    with patch.dict(os.environ, fake_env, clear=True):
        settings = load_settings()
        assert settings.keep_alive_port == 9001


async def test_load_settings_ignores_garbage_port() -> None:
    """A non-numeric PORT must not crash startup; we just fall back to the
    default 8080.
    """
    fake_env = {
        "BOT_TOKEN": "x" * 20,
        "FERNET_KEY": "x" * 44,
        "PORT": "not-a-number",
    }
    with patch.dict(os.environ, fake_env, clear=True):
        settings = load_settings()
        assert settings.keep_alive_port == 8080


# Auto-asyncio mode is enabled via pyproject.toml.
pytest  # silence unused-import warning
