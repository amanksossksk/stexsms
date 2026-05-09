"""FSM states used by multi-step conversations (link account, get number)."""

from __future__ import annotations

from aiogram.fsm.state import State, StatesGroup


class LinkAccount(StatesGroup):
    waiting_email = State()
    waiting_password = State()


class GetNumber(StatesGroup):
    waiting_range = State()
