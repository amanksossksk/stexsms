"""Aggregate router that combines all handler routers."""

from __future__ import annotations

from aiogram import Router

from . import history, numbers, settings, start, totp


def build_router() -> Router:
    router = Router(name="strex-bot-main")
    router.include_routers(
        start.router,
        settings.router,
        numbers.router,
        history.router,
        # TOTP must come last: it's the only router that matches arbitrary text
        # (when no FSM is active). Putting it after the FSM-aware routers means
        # email/password/range inputs are still handled by their owners.
        totp.router,
    )
    return router
