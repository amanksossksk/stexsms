"""Tiny aiohttp HTTP server used to keep the bot alive on free-tier PaaS hosts.

Why this exists: Render, Replit, Fly.io free tiers spin a Web Service down after
~15 min of inactivity. Their wake-up trigger is an HTTP request to the service's
public URL. So we expose a no-op HTTP endpoint and the user points an external
uptime monitor (UptimeRobot, BetterUptime, cron-job.org) at it. The monitor
pings every ~5 min → the dyno never sleeps.

Routes:
- ``GET /``        → ``Alive`` (text/plain, 200)
- ``GET /healthz`` → ``{"status": "ok"}`` (machine-readable, useful for monitors)

aiohttp auto-handles ``HEAD /`` for any registered ``GET`` route, so uptime
monitors that prefer HEAD requests work without explicit setup.

This is intentionally **synchronous-free**: we run on the same asyncio loop as
the bot, so no thread / GIL juggling and no risk of deadlock.
"""

from __future__ import annotations

import logging

from aiohttp import web

logger = logging.getLogger(__name__)


async def _index(_: web.Request) -> web.Response:
    return web.Response(text="Alive", content_type="text/plain")


async def _healthz(_: web.Request) -> web.Response:
    return web.json_response({"status": "ok"})


def build_app() -> web.Application:
    """Build the aiohttp app. Exposed for tests."""
    app = web.Application()
    app.router.add_get("/", _index)
    app.router.add_get("/healthz", _healthz)
    return app


class KeepAliveServer:
    """Lifecycle wrapper: ``await start()`` → bound, ``await stop()`` → torn down.

    Mirrors the conventions of ``RangeAlerter`` / ``OtpPoller`` so ``__main__.py``
    can manage them the same way.
    """

    def __init__(self, *, host: str = "0.0.0.0", port: int = 8080) -> None:
        self._host = host
        self._port = port
        self._runner: web.AppRunner | None = None
        self._site: web.BaseSite | None = None

    @property
    def host(self) -> str:
        return self._host

    @property
    def port(self) -> int:
        return self._port

    async def start(self) -> None:
        app = build_app()
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, host=self._host, port=self._port)
        await site.start()
        self._runner = runner
        self._site = site
        logger.info("KeepAliveServer listening on http://%s:%d", self._host, self._port)

    async def stop(self) -> None:
        try:
            if self._site is not None:
                await self._site.stop()
            if self._runner is not None:
                await self._runner.cleanup()
        except Exception:
            logger.exception("KeepAliveServer: error during shutdown")
        finally:
            self._site = None
            self._runner = None


__all__ = ["KeepAliveServer", "build_app"]
