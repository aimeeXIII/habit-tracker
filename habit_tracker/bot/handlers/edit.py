"""Редактирование привычки: название, эмодзи, напоминания, дни недели."""

from __future__ import annotations

from html import escape

from aiogram import F, Router
from aiogram.filters import StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message
from sqlalchemy.orm import Session

from habit_tracker.bot import views
from habit_tracker.bot.keyboards import (
    custom_times_kb,
    edit_cancel_kb,
    edit_days_kb,
    edit_menu_kb,
    edit_times_kb,
    habit_card_kb,
    menu_kb,
)
from habit_tracker.bot.ui import edit_screen, parse_callback_int, time_from_callback
from habit_tracker.db.models import Habit, User
from habit_tracker.errors import ConflictError, NotFoundError, ValidationError
from habit_tracker.services import habits as habits_service
from habit_tracker.services import stats as stats_service
from habit_tracker.utils.time import MAX_REMINDER_TIMES, parse_times

MAX_EMOJI_LENGTH = 16


class EditHabit(StatesGroup):
    name = State()
    description = State()
    emoji = State()
    times_picker = State()  # выбор времени кнопками
    times = State()  # ручной ввод времени текстом
    days = State()


def _habit_from_state(session: Session, user: User, data: dict) -> Habit:
    habit_id = data.get("habit_id")
    if not isinstance(habit_id, int):
        raise NotFoundError("Сессия редактирования устарела. Откройте привычку заново.")
    return habits_service.get_habit(session, user, habit_id, include_archived=False)


def _saved_card_text(item) -> str:
    return "✅ Сохранено\n\n" + views.habit_card_text(item)


async def cb_edit_menu(
    callback: CallbackQuery, state: FSMContext, session: Session, user: User
) -> None:
    await state.clear()
    habit_id = parse_callback_int((callback.data or "").rsplit(":", 1)[-1])
    if habit_id is None:
        await callback.answer("Некорректная кнопка", show_alert=True)
        return
    try:
        habit = habits_service.get_habit(session, user, habit_id, include_archived=False)
    except NotFoundError as exc:
        await callback.answer(str(exc), show_alert=True)
        return
    item = stats_service.habit_stats(session, habit)
    await edit_screen(callback, views.edit_menu_text(item), edit_menu_kb(habit.id))
    await callback.answer()


# ── Название ────────────────────────────────────────────────────────────────

async def cb_edit_name(
    callback: CallbackQuery, state: FSMContext, session: Session, user: User
) -> None:
    habit_id = parse_callback_int((callback.data or "").rsplit(":", 1)[-1])
    if habit_id is None:
        await callback.answer("Некорректная кнопка", show_alert=True)
        return
    try:
        habits_service.get_habit(session, user, habit_id, include_archived=False)
    except NotFoundError as exc:
        await callback.answer(str(exc), show_alert=True)
        return
    await state.set_state(EditHabit.name)
    await state.update_data(habit_id=habit_id)
    await edit_screen(callback, views.ask_edit_name_text(), edit_cancel_kb())
    await callback.answer()


async def msg_edit_name(
    message: Message, state: FSMContext, session: Session, user: User
) -> None:
    data = await state.get_data()
    try:
        habit = _habit_from_state(session, user, data)
        habits_service.update_habit(session, habit, name=message.text or "")
    except NotFoundError as exc:
        await state.clear()
        await message.answer(f"⚠️ {escape(str(exc))}", reply_markup=menu_kb())
        return
    except (ValidationError, ConflictError) as exc:
        await message.answer(
            f"⚠️ {escape(str(exc))}\n\n{views.ask_edit_name_text()}",
            reply_markup=edit_cancel_kb(),
        )
        return
    item = stats_service.habit_stats(session, habit)
    await state.clear()
    await message.answer(_saved_card_text(item), reply_markup=habit_card_kb(item))


# ── Описание ────────────────────────────────────────────────────────────────

async def cb_edit_desc(
    callback: CallbackQuery, state: FSMContext, session: Session, user: User
) -> None:
    habit_id = parse_callback_int((callback.data or "").rsplit(":", 1)[-1])
    if habit_id is None:
        await callback.answer("Некорректная кнопка", show_alert=True)
        return
    try:
        habits_service.get_habit(session, user, habit_id, include_archived=False)
    except NotFoundError as exc:
        await callback.answer(str(exc), show_alert=True)
        return
    await state.set_state(EditHabit.description)
    await state.update_data(habit_id=habit_id)
    await edit_screen(callback, views.ask_edit_description_text(), edit_cancel_kb())
    await callback.answer()


async def msg_edit_description(
    message: Message, state: FSMContext, session: Session, user: User
) -> None:
    raw = (message.text or "").strip()
    if raw in {"-", "—"}:
        description = ""  # пустая строка очищает описание
    elif len(raw) > habits_service.MAX_DESCRIPTION_LENGTH:
        await message.answer(
            f"⚠️ Описание слишком длинное: максимум "
            f"{habits_service.MAX_DESCRIPTION_LENGTH} символов.\n\n"
            f"{views.ask_edit_description_text()}",
            reply_markup=edit_cancel_kb(),
        )
        return
    else:
        description = raw
    data = await state.get_data()
    try:
        habit = _habit_from_state(session, user, data)
    except NotFoundError as exc:
        await state.clear()
        await message.answer(f"⚠️ {escape(str(exc))}", reply_markup=menu_kb())
        return
    habits_service.update_habit(session, habit, description=description)
    item = stats_service.habit_stats(session, habit)
    await state.clear()
    await message.answer(_saved_card_text(item), reply_markup=habit_card_kb(item))


# ── Эмодзи ──────────────────────────────────────────────────────────────────

async def cb_edit_emoji(
    callback: CallbackQuery, state: FSMContext, session: Session, user: User
) -> None:
    habit_id = parse_callback_int((callback.data or "").rsplit(":", 1)[-1])
    if habit_id is None:
        await callback.answer("Некорректная кнопка", show_alert=True)
        return
    try:
        habits_service.get_habit(session, user, habit_id, include_archived=False)
    except NotFoundError as exc:
        await callback.answer(str(exc), show_alert=True)
        return
    await state.set_state(EditHabit.emoji)
    await state.update_data(habit_id=habit_id)
    await edit_screen(callback, views.ask_edit_emoji_text(), edit_cancel_kb())
    await callback.answer()


async def msg_edit_emoji(
    message: Message, state: FSMContext, session: Session, user: User
) -> None:
    raw = (message.text or "").strip()
    if raw in {"", "-", "—"}:
        emoji = habits_service.DEFAULT_EMOJI
    elif len(raw) > MAX_EMOJI_LENGTH:
        await message.answer(
            f"⚠️ Эмодзи слишком длинное (максимум {MAX_EMOJI_LENGTH} символов). "
            "Отправьте один эмодзи или «-».",
            reply_markup=edit_cancel_kb(),
        )
        return
    else:
        emoji = raw
    data = await state.get_data()
    try:
        habit = _habit_from_state(session, user, data)
    except NotFoundError as exc:
        await state.clear()
        await message.answer(f"⚠️ {escape(str(exc))}", reply_markup=menu_kb())
        return
    habits_service.update_habit(session, habit, emoji=emoji)
    item = stats_service.habit_stats(session, habit)
    await state.clear()
    await message.answer(_saved_card_text(item), reply_markup=habit_card_kb(item))


# ── Напоминания (кнопки + своё время) ───────────────────────────────────────

async def cb_edit_times(
    callback: CallbackQuery, state: FSMContext, session: Session, user: User
) -> None:
    habit_id = parse_callback_int((callback.data or "").rsplit(":", 1)[-1])
    if habit_id is None:
        await callback.answer("Некорректная кнопка", show_alert=True)
        return
    try:
        habit = habits_service.get_habit(session, user, habit_id, include_archived=False)
    except NotFoundError as exc:
        await callback.answer(str(exc), show_alert=True)
        return
    selected = set(habit.reminder_times or [])
    await state.set_state(EditHabit.times_picker)
    await state.update_data(habit_id=habit_id, selected_times=sorted(selected))
    await edit_screen(callback, views.edit_times_text(), edit_times_kb(selected))
    await callback.answer()


async def cb_edit_time_toggle(callback: CallbackQuery, state: FSMContext) -> None:
    value = time_from_callback(callback.data)
    if value is None:
        await callback.answer("Некорректная кнопка", show_alert=True)
        return
    data = await state.get_data()
    selected = set(data.get("selected_times", []))
    if value in selected:
        selected.discard(value)
    else:
        if len(selected) >= MAX_REMINDER_TIMES:
            await callback.answer(
                f"Слишком много напоминаний: максимум {MAX_REMINDER_TIMES}", show_alert=True
            )
            return
        selected.add(value)
    await state.update_data(selected_times=sorted(selected))
    await edit_screen(callback, views.edit_times_text(), edit_times_kb(selected))
    await callback.answer()


async def cb_edit_time_custom(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(EditHabit.times)
    await edit_screen(callback, views.ask_times_custom_text(), custom_times_kb("edittime"))
    await callback.answer()


async def cb_edit_time_back(callback: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    selected = set(data.get("selected_times", []))
    await state.set_state(EditHabit.times_picker)
    await edit_screen(callback, views.edit_times_text(), edit_times_kb(selected))
    await callback.answer()


async def cb_edit_times_done(
    callback: CallbackQuery, state: FSMContext, session: Session, user: User
) -> None:
    data = await state.get_data()
    selected = sorted(set(data.get("selected_times", [])))
    try:
        habit = _habit_from_state(session, user, data)
    except NotFoundError as exc:
        await state.clear()
        await edit_screen(callback, f"⚠️ {escape(str(exc))}", menu_kb())
        await callback.answer()
        return
    habits_service.update_habit(session, habit, reminder_times=selected)
    item = stats_service.habit_stats(session, habit)
    await state.clear()
    await edit_screen(callback, _saved_card_text(item), habit_card_kb(item))
    await callback.answer("Сохранено")


async def msg_edit_times(
    message: Message, state: FSMContext, session: Session, user: User
) -> None:
    data = await state.get_data()
    try:
        times = parse_times(message.text or "")
    except ValidationError as exc:
        await message.answer(
            f"⚠️ {escape(str(exc))}\n\n{views.ask_times_custom_text()}",
            reply_markup=custom_times_kb("edittime"),
        )
        return
    try:
        habit = _habit_from_state(session, user, data)
    except NotFoundError as exc:
        await state.clear()
        await message.answer(f"⚠️ {escape(str(exc))}", reply_markup=menu_kb())
        return
    habits_service.update_habit(session, habit, reminder_times=times)
    item = stats_service.habit_stats(session, habit)
    await state.clear()
    await message.answer(_saved_card_text(item), reply_markup=habit_card_kb(item))


# ── Дни недели ──────────────────────────────────────────────────────────────

async def cb_edit_days(
    callback: CallbackQuery, state: FSMContext, session: Session, user: User
) -> None:
    habit_id = parse_callback_int((callback.data or "").rsplit(":", 1)[-1])
    if habit_id is None:
        await callback.answer("Некорректная кнопка", show_alert=True)
        return
    try:
        habit = habits_service.get_habit(session, user, habit_id, include_archived=False)
    except NotFoundError as exc:
        await callback.answer(str(exc), show_alert=True)
        return
    selected = set(habit.days_of_week or [])
    await state.set_state(EditHabit.days)
    await state.update_data(habit_id=habit_id, selected_days=sorted(selected))
    await edit_screen(callback, views.choose_edit_days_text(), edit_days_kb(selected))
    await callback.answer()


async def cb_edit_toggle_day(callback: CallbackQuery, state: FSMContext) -> None:
    day = parse_callback_int((callback.data or "").rsplit(":", 1)[-1])
    if day is None or not 0 <= day <= 6:
        await callback.answer("Некорректная кнопка", show_alert=True)
        return
    data = await state.get_data()
    selected = set(data.get("selected_days", []))
    if day in selected:
        selected.discard(day)
    else:
        selected.add(day)
    await state.update_data(selected_days=sorted(selected))
    await edit_screen(callback, views.choose_edit_days_text(), edit_days_kb(selected))
    await callback.answer()


async def cb_edit_days_done(
    callback: CallbackQuery, state: FSMContext, session: Session, user: User
) -> None:
    data = await state.get_data()
    selected = sorted(set(data.get("selected_days", [])))
    if not selected:
        await callback.answer("Выберите хотя бы один день", show_alert=True)
        return
    try:
        habit = _habit_from_state(session, user, data)
    except NotFoundError as exc:
        await state.clear()
        await edit_screen(callback, f"⚠️ {escape(str(exc))}", menu_kb())
        await callback.answer()
        return
    habits_service.update_habit(session, habit, days_of_week=selected)
    item = stats_service.habit_stats(session, habit)
    await state.clear()
    await edit_screen(callback, _saved_card_text(item), habit_card_kb(item))
    await callback.answer("Сохранено")


async def cb_edit_days_none(callback: CallbackQuery) -> None:
    await callback.answer("Выберите хотя бы один день", show_alert=True)


async def edit_fallback(message: Message) -> None:
    await message.answer(
        "🤔 Пожалуйста, воспользуйтесь кнопками выше, отправьте текст "
        "или отмените действие командой /cancel."
    )


def build_router() -> Router:
    router = Router(name="edit")
    not_command = ~F.text.startswith("/")

    router.callback_query.register(cb_edit_menu, F.data.startswith("habit:edit:"))
    router.callback_query.register(cb_edit_name, F.data.startswith("habit:edit_name:"))
    router.callback_query.register(cb_edit_desc, F.data.startswith("habit:edit_desc:"))
    router.callback_query.register(cb_edit_emoji, F.data.startswith("habit:edit_emoji:"))
    router.callback_query.register(cb_edit_times, F.data.startswith("habit:edit_times:"))
    router.callback_query.register(cb_edit_days, F.data.startswith("habit:edit_days:"))

    router.callback_query.register(
        cb_edit_time_toggle, EditHabit.times_picker, F.data.startswith("edittime:toggle:")
    )
    router.callback_query.register(
        cb_edit_time_custom, EditHabit.times_picker, F.data == "edittime:custom"
    )
    router.callback_query.register(
        cb_edit_times_done, EditHabit.times_picker, F.data == "edittime:done"
    )
    router.callback_query.register(
        cb_edit_time_back, EditHabit.times, F.data == "edittime:back"
    )

    router.callback_query.register(
        cb_edit_toggle_day, EditHabit.days, F.data.startswith("edit:toggle:")
    )
    router.callback_query.register(cb_edit_days_done, EditHabit.days, F.data == "edit:days_done")
    router.callback_query.register(cb_edit_days_none, EditHabit.days, F.data == "edit:days_none")

    router.message.register(msg_edit_name, EditHabit.name, F.text, not_command)
    router.message.register(msg_edit_description, EditHabit.description, F.text, not_command)
    router.message.register(msg_edit_emoji, EditHabit.emoji, F.text, not_command)
    router.message.register(msg_edit_times, EditHabit.times, F.text, not_command)
    router.message.register(edit_fallback, StateFilter(EditHabit), not_command)
    return router
