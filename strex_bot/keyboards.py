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


def number_actions_kb(number: str) -> InlineKeyboardMarkup:
    """Inline keyboard shown right after a number is issued.

    `number` is the digits-only normalized phone number.
    """
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="🔄 Check OTP", callback_data=f"otp:check:{number}"),
            ],
            [
                InlineKeyboardButton(text="🛑 Close", callback_data=f"num:close:{number}"),
                InlineKeyboardButton(text="📞 My Numbers", callback_data="menu:active"),
            ],
        ]
    )


def active_numbers_kb(numbers: list[tuple[str, str]]) -> InlineKeyboardMarkup:
    """Render one row per active number: '📞 +XXX  |  🔄 Check'.

    `numbers` is a list of (display_number, normalized_number) tuples.
    """
    rows: list[list[InlineKeyboardButton]] = []
    for display, normalized in numbers[:20]:
        rows.append(
            [
                InlineKeyboardButton(text=f"📞 {display}", callback_data=f"otp:check:{normalized}"),
                InlineKeyboardButton(text="🔄 Check", callback_data=f"otp:check:{normalized}"),
            ]
        )
    rows.append([InlineKeyboardButton(text="⬅️ Back to Menu", callback_data="menu:main")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def otp_result_kb(number: str) -> InlineKeyboardMarkup:
    """Keyboard shown alongside an OTP check result."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="🔄 Check Again", callback_data=f"otp:check:{number}"),
                InlineKeyboardButton(text="🛑 Close", callback_data=f"num:close:{number}"),
            ],
            [
                InlineKeyboardButton(text="📞 My Numbers", callback_data="menu:active"),
                InlineKeyboardButton(text="⬅️ Menu", callback_data="menu:main"),
            ],
        ]
    )
