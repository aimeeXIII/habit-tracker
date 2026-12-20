"""Общие команды и кнопки: /start, /help, /menu, /cancel, отмена мастеров."""

from __future__ import annotations

from aiogram import F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from habit_tracker.bot import views
from habit_tracker.bot.keyboards import menu_kb
from habit_tracker.bot.ui import edit_screen


async def cmd_start(message: Message, state: FSMContext) -> None:
    await state.clear()
    first_name = message.from_user.first_name if message.from_user else ""
    await message.answer(views.welcome_text(first_name), reply_markup=menu_kb())


async def cmd_help(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer(views.help_text(), reply_markup=menu_kb())


async def cmd_menu(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer("🏠 <b>Главное меню</b>", reply_markup=menu_kb())


async def cmd_cancel(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer("❌ Действие отменено.", reply_markup=menu_kb())


async def cb_menu(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await edit_screen(callback, "🏠 <b>Главное меню</b>", menu_kb())
    await callback.answer()


async def cb_cancel_flow(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await edit_screen(callback, "❌ Действие отменено.", menu_kb())
    await callback.answer()


def build_router() -> Router:
    router = Router(name="common")
    router.message.register(cmd_start, CommandStart())
    router.message.register(cmd_help, Command("help"))
    router.message.register(cmd_menu, Command("menu"))
    router.message.register(cmd_cancel, Command("cancel"))
    router.callback_query.register(cb_menu, F.data == "menu:show")
    router.callback_query.register(cb_cancel_flow, F.data.in_({"wizard:cancel", "edit:cancel"}))
    return router
