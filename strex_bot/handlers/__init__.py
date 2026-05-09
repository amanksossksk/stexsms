"""Aggregate router that combines all handler routers."""

from __future__ import annotations

from aiogram import Router

from . import history, numbers, settings, start


def build_router() -> Router:
    router = Router(name="strex-bot-main")
    router.include_routers(
        start.router,
        settings.router,
        numbers.router,
        history.router,
    )
    return router
