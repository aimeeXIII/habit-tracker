"""Настройки пользователя: часовой пояс (/tz)."""

from __future__ import annotations

from html import escape

from aiogram import F, Router
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message
from sqlalchemy.orm import Session

from habit_tracker.bot import views
from habit_tracker.bot.keyboards import menu_kb, tz_cancel_kb, tz_kb
from habit_tracker.bot.ui import edit_screen
from habit_tracker.db.models import User
from habit_tracker.errors import ValidationError
from habit_tracker.services import users as users_service


class SettingsFlow(StatesGroup):
    waiting_tz = State()


async def cmd_tz(message: Message, state: FSMContext, user: User) -> None:
    await state.clear()
    await message.answer(views.tz_menu_text(user.timezone), reply_markup=tz_kb())


async def cb_tz_menu(callback: CallbackQuery, state: FSMContext, user: User) -> None:
    await state.clear()
    await edit_screen(callback, views.tz_menu_text(user.timezone), tz_kb())
    await callback.answer()


async def cb_tz_set(
    callback: CallbackQuery, state: FSMContext, session: Session, user: User
) -> None:
    await state.clear()
    zone = (callback.data or "").split(":", 2)[-1]
    try:
        users_service.set_timezone(session, user, zone)
    except ValidationError as exc:
        await callback.answer(str(exc), show_alert=True)
        return
    await edit_screen(callback, views.tz_done_text(user.timezone), menu_kb())
    await callback.answer("Часовой пояс изменён")


async def cb_tz_custom(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(SettingsFlow.waiting_tz)
    await edit_screen(callback, views.tz_ask_custom_text(), tz_cancel_kb())
    await callback.answer()


async def msg_tz_custom(
    message: Message, state: FSMContext, session: Session, user: User
) -> None:
    try:
        users_service.set_timezone(session, user, message.text or "")
    except ValidationError as exc:
        await message.answer(
            f"⚠️ {escape(str(exc))}\n\n{views.tz_ask_custom_text()}",
            reply_markup=tz_cancel_kb(),
        )
        return
    await state.clear()
    await message.answer(views.tz_done_text(user.timezone), reply_markup=menu_kb())


async def settings_fallback(message: Message) -> None:
    await message.answer(
        "🤔 Отправьте название часового пояса текстом или выберите вариант кнопкой.\n"
        "Отмена — /cancel."
    )


def build_router() -> Router:
    router = Router(name="settings")
    not_command = ~F.text.startswith("/")

    router.message.register(cmd_tz, Command("tz"))
    router.callback_query.register(cb_tz_menu, F.data == "tz:menu")
    router.callback_query.register(cb_tz_set, F.data.startswith("tz:set:"))
    router.callback_query.register(cb_tz_custom, F.data == "tz:custom")
    router.message.register(msg_tz_custom, SettingsFlow.waiting_tz, F.text, not_command)
    router.message.register(settings_fallback, StateFilter(SettingsFlow), not_command)
    return router
