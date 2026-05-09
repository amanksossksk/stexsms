"""/start, main menu, and help."""

from __future__ import annotations

from aiogram import F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from strex_bot import texts
from strex_bot.keyboards import back_to_main, main_menu
from strex_bot.services.account_manager import AccountManager

from ._helpers import answer, edit_anchor_or_reply, is_linked

router = Router(name="start")


@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext, account_manager: AccountManager) -> None:
    await state.clear()
    if message.from_user is None:
        return
    linked = await is_linked(account_manager, message.from_user.id)
    await message.answer(texts.WELCOME, reply_markup=main_menu(linked=linked))


@router.message(Command("menu"))
async def cmd_menu(message: Message, state: FSMContext, account_manager: AccountManager) -> None:
    await state.clear()
    if message.from_user is None:
        return
    linked = await is_linked(account_manager, message.from_user.id)
    await message.answer(
        "🏠 <b>Main menu</b>\n<i>Made by AMAN</i>",
        reply_markup=main_menu(linked=linked),
    )


@router.message(Command("help"))
async def cmd_help(message: Message) -> None:
    await message.answer(texts.HELP, reply_markup=back_to_main())


@router.message(Command("cancel"))
async def cmd_cancel(message: Message, state: FSMContext, account_manager: AccountManager) -> None:
    if message.from_user is None:
        return
    linked = await is_linked(account_manager, message.from_user.id)
    # If we were mid-FSM, the anchor is still in state. Edit it in place
    # (and delete the /cancel message) so the chat doesn't pile up.
    has_anchor = bool((await state.get_data()).get("_anchor_msg_id"))
    if has_anchor:
        await edit_anchor_or_reply(
            message, state, texts.CANCELLED, reply_markup=main_menu(linked=linked)
        )
    else:
        await message.answer(texts.CANCELLED, reply_markup=main_menu(linked=linked))
    await state.clear()


@router.callback_query(F.data == "menu:main")
async def cb_main(cb: CallbackQuery, state: FSMContext, account_manager: AccountManager) -> None:
    await state.clear()
    if cb.from_user is None:
        return
    linked = await is_linked(account_manager, cb.from_user.id)
    await answer(
        cb,
        "🏠 <b>Main menu</b>\n<i>Made by AMAN</i>",
        reply_markup=main_menu(linked=linked),
    )
    await cb.answer()


@router.callback_query(F.data == "menu:help")
async def cb_help(cb: CallbackQuery) -> None:
    await answer(cb, texts.HELP, reply_markup=back_to_main())
    await cb.answer()


@router.callback_query(F.data == "cancel")
async def cb_cancel(cb: CallbackQuery, state: FSMContext, account_manager: AccountManager) -> None:
    await state.clear()
    if cb.from_user is None:
        return
    linked = await is_linked(account_manager, cb.from_user.id)
    await answer(cb, texts.CANCELLED, reply_markup=main_menu(linked=linked))
    await cb.answer()
