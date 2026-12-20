"""Список привычек, карточка, архивирование, восстановление, удаление."""

from __future__ import annotations

from html import escape

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from sqlalchemy.orm import Session

from habit_tracker.bot import views
from habit_tracker.bot.keyboards import (
    after_archive_kb,
    archived_habit_kb,
    back_to_habits_kb,
    confirm_delete_kb,
    empty_habits_kb,
    habit_card_kb,
    habits_list_kb,
)
from habit_tracker.bot.ui import edit_screen, parse_callback_int
from habit_tracker.db.models import User
from habit_tracker.errors import ConflictError, NotFoundError
from habit_tracker.services import completions as completions_service
from habit_tracker.services import habits as habits_service
from habit_tracker.services import stats as stats_service


def _list_screen(session: Session, user: User) -> tuple[str, object]:
    habits = habits_service.list_habits(session, user)
    stats_list = [stats_service.habit_stats(session, habit) for habit in habits]
    text = views.habits_list_text(stats_list)
    keyboard = habits_list_kb(stats_list) if stats_list else empty_habits_kb()
    return text, keyboard


def _archived_screen(session: Session, user: User) -> tuple[str, object]:
    habits = habits_service.list_habits(session, user, include_archived=True)
    archived = [stats_service.habit_stats(session, h) for h in habits if not h.is_active]
    text = views.archived_text(archived)
    keyboard = archived_habit_kb(archived) if archived else back_to_habits_kb()
    return text, keyboard


async def cmd_habits(
    message: Message, state: FSMContext, session: Session, user: User
) -> None:
    await state.clear()
    text, keyboard = _list_screen(session, user)
    await message.answer(text, reply_markup=keyboard)


async def cb_habits_list(
    callback: CallbackQuery, state: FSMContext, session: Session, user: User
) -> None:
    await state.clear()
    text, keyboard = _list_screen(session, user)
    await edit_screen(callback, text, keyboard)
    await callback.answer()


async def cb_habit_open(
    callback: CallbackQuery, state: FSMContext, session: Session, user: User
) -> None:
    await state.clear()
    habit_id = parse_callback_int((callback.data or "").rsplit(":", 1)[-1])
    if habit_id is None:
        await callback.answer("Некорректная кнопка", show_alert=True)
        return
    try:
        habit = habits_service.get_habit(session, user, habit_id)
    except NotFoundError as exc:
        await callback.answer(str(exc), show_alert=True)
        return
    item = stats_service.habit_stats(session, habit)
    await edit_screen(callback, views.habit_card_text(item), habit_card_kb(item))
    await callback.answer()


async def cb_habit_toggle(callback: CallbackQuery, session: Session, user: User) -> None:
    habit_id = parse_callback_int((callback.data or "").rsplit(":", 1)[-1])
    if habit_id is None:
        await callback.answer("Некорректная кнопка", show_alert=True)
        return
    try:
        habit = habits_service.get_habit(session, user, habit_id, include_archived=False)
    except NotFoundError as exc:
        await callback.answer(str(exc), show_alert=True)
        return
    now_done, _ = completions_service.toggle_done(session, habit)
    item = stats_service.habit_stats(session, habit)
    await edit_screen(callback, views.habit_card_text(item), habit_card_kb(item))
    if now_done:
        await callback.answer(f"Отлично! 🔥 Серия: {item.current_streak}")
    else:
        await callback.answer("Отметка снята")


async def cb_habit_archive(
    callback: CallbackQuery, state: FSMContext, session: Session, user: User
) -> None:
    await state.clear()
    habit_id = parse_callback_int((callback.data or "").rsplit(":", 1)[-1])
    if habit_id is None:
        await callback.answer("Некорректная кнопка", show_alert=True)
        return
    try:
        habit = habits_service.get_habit(session, user, habit_id)
    except NotFoundError as exc:
        await callback.answer(str(exc), show_alert=True)
        return
    habits_service.set_active(session, habit, False)
    text = f"🗄 Привычка «{escape(habit.name)}» перемещена в архив."
    await edit_screen(callback, text, after_archive_kb(habit.id))
    await callback.answer("Привычка в архиве")


async def cb_habit_restore(
    callback: CallbackQuery, state: FSMContext, session: Session, user: User
) -> None:
    await state.clear()
    habit_id = parse_callback_int((callback.data or "").rsplit(":", 1)[-1])
    if habit_id is None:
        await callback.answer("Некорректная кнопка", show_alert=True)
        return
    try:
        habit = habits_service.get_habit(session, user, habit_id)
    except NotFoundError as exc:
        await callback.answer(str(exc), show_alert=True)
        return
    try:
        habits_service.set_active(session, habit, True)
    except ConflictError as exc:
        await callback.answer(str(exc), show_alert=True)
        return
    item = stats_service.habit_stats(session, habit)
    await edit_screen(callback, views.habit_card_text(item), habit_card_kb(item))
    await callback.answer("♻️ Привычка восстановлена")


async def cb_archived(
    callback: CallbackQuery, state: FSMContext, session: Session, user: User
) -> None:
    await state.clear()
    text, keyboard = _archived_screen(session, user)
    await edit_screen(callback, text, keyboard)
    await callback.answer()


async def cb_habit_delete_confirm(
    callback: CallbackQuery, session: Session, user: User
) -> None:
    habit_id = parse_callback_int((callback.data or "").rsplit(":", 1)[-1])
    if habit_id is None:
        await callback.answer("Некорректная кнопка", show_alert=True)
        return
    try:
        habit = habits_service.get_habit(session, user, habit_id)
    except NotFoundError as exc:
        await callback.answer(str(exc), show_alert=True)
        return
    await edit_screen(callback, views.delete_confirm_text(habit.name), confirm_delete_kb(habit.id))
    await callback.answer()


async def cb_habit_delete_yes(
    callback: CallbackQuery, session: Session, user: User
) -> None:
    habit_id = parse_callback_int((callback.data or "").rsplit(":", 1)[-1])
    if habit_id is None:
        await callback.answer("Некорректная кнопка", show_alert=True)
        return
    try:
        habit = habits_service.get_habit(session, user, habit_id)
    except NotFoundError as exc:
        await callback.answer(str(exc), show_alert=True)
        return
    name = habit.name
    habits_service.delete_habit(session, habit)
    text, keyboard = _archived_screen(session, user)
    await edit_screen(callback, f"🗑 Привычка «{escape(name)}» удалена.\n\n{text}", keyboard)
    await callback.answer("Удалено")


def build_router() -> Router:
    router = Router(name="habits")
    router.message.register(cmd_habits, Command("habits"))
    router.callback_query.register(cb_habits_list, F.data == "habits:list")
    router.callback_query.register(cb_habit_open, F.data.startswith("habit:open:"))
    router.callback_query.register(cb_habit_toggle, F.data.startswith("habit:toggle:"))
    router.callback_query.register(cb_habit_archive, F.data.startswith("habit:archive:"))
    router.callback_query.register(cb_habit_restore, F.data.startswith("habit:restore:"))
    router.callback_query.register(cb_archived, F.data == "habits:archived")
    router.callback_query.register(cb_habit_delete_confirm, F.data.startswith("habit:delete:"))
    router.callback_query.register(cb_habit_delete_yes, F.data.startswith("habit:delete_yes:"))
    return router
