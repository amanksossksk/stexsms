"""Reusable inline keyboards for the bot UI."""

from __future__ import annotations

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder


def main_menu(*, linked: bool) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    if linked:
        b.button(text="📲 Get Number", callback_data="menu:get")
        b.button(text="📞 My Numbers", callback_data="menu:active")
        b.button(text="📜 History", callback_data="menu:history")
        b.button(text="📊 Info", callback_data="menu:info")
        b.button(text="⚙️ Settings", callback_data="menu:settings")
        b.button(text="ℹ️ Help", callback_data="menu:help")
        b.adjust(2, 2, 2)
    else:
        b.button(text="🔑 Link Strex Account", callback_data="settings:link")
        b.button(text="ℹ️ Help", callback_data="menu:help")
        b.adjust(1)
    return b.as_markup()


def settings_menu(*, linked: bool) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    if linked:
        b.button(text="🔁 Re-link / Update", callback_data="settings:link")
        b.button(text="🔄 Refresh Token Now", callback_data="settings:refresh")
        b.button(text="🗑 Unlink", callback_data="settings:unlink")
    else:
        b.button(text="🔑 Link Strex Account", callback_data="settings:link")
    b.button(text="⬅️ Back", callback_data="menu:main")
    b.adjust(1)
    return b.as_markup()


def back_to_main() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="⬅️ Back to Menu", callback_data="menu:main")]]
    )


def cancel_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="✖️ Cancel", callback_data="cancel")]]
    )


def confirm_unlink_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="✅ Yes, unlink", callback_data="settings:unlink_yes"),
                InlineKeyboardButton(text="✖️ No", callback_data="menu:settings"),
            ]
        ]
    )


def number_actions_kb(nid: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="🛑 Stop polling", callback_data=f"num:close:{nid}"),
                InlineKeyboardButton(text="📞 My Numbers", callback_data="menu:active"),
            ]
        ]
    )
