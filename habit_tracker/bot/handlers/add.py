"""Мастер создания привычки: /add и кнопка «Новая привычка».

Шаги: название → дни недели → время напоминаний (кнопки быстрого выбора
или «Своё время» текстом) → эмодзи → подтверждение.
"""

from __future__ import annotations

from html import escape

from aiogram import F, Router
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message
from sqlalchemy.orm import Session

from habit_tracker.bot import views
from habit_tracker.bot.keyboards import (
    cancel_kb,
    custom_times_kb,
    habit_card_kb,
    wizard_confirm_kb,
    wizard_days_custom_kb,
    wizard_days_preset_kb,
    wizard_times_kb,
)
from habit_tracker.bot.ui import edit_screen, parse_callback_int, time_from_callback
from habit_tracker.db.models import User
from habit_tracker.errors import ConflictError, ValidationError
from habit_tracker.services import habits as habits_service
from habit_tracker.services import stats as stats_service
from habit_tracker.utils.time import MAX_REMINDER_TIMES, parse_times

MAX_EMOJI_LENGTH = 16


class AddHabit(StatesGroup):
    name = State()
    description = State()
    days = State()
    times = State()  # выбор времени кнопками
    times_custom = State()  # ручной ввод времени текстом
    emoji = State()
    confirm = State()


async def cmd_add(message: Message, state: FSMContext) -> None:
    await state.clear()
    await state.set_state(AddHabit.name)
    await message.answer(views.ask_name_text(), reply_markup=cancel_kb())


async def cb_wizard_start(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await state.set_state(AddHabit.name)
    await edit_screen(callback, views.ask_name_text(), cancel_kb())
    await callback.answer()


async def process_name(message: Message, state: FSMContext) -> None:
    name = (message.text or "").strip()
    if not name or len(name) > habits_service.MAX_NAME_LENGTH:
        await message.answer(
            f"⚠️ Название должно быть от 1 до {habits_service.MAX_NAME_LENGTH} символов. "
            "Попробуйте ещё раз:",
            reply_markup=cancel_kb(),
        )
        return
    await state.update_data(name=name)
    await state.set_state(AddHabit.description)
    await message.answer(views.ask_description_text(), reply_markup=cancel_kb())


async def process_description(message: Message, state: FSMContext) -> None:
    raw = (message.text or "").strip()
    if raw in {"-", "—"}:
        description: str | None = None
    elif len(raw) > habits_service.MAX_DESCRIPTION_LENGTH:
        await message.answer(
            f"⚠️ Описание слишком длинное: максимум "
            f"{habits_service.MAX_DESCRIPTION_LENGTH} символов. Попробуйте ещё раз "
            "или отправьте «-», чтобы пропустить:",
            reply_markup=cancel_kb(),
        )
        return
    else:
        description = raw or None
    await state.update_data(description=description)
    await state.set_state(AddHabit.days)
    await message.answer(views.ask_days_text(), reply_markup=wizard_days_preset_kb())


async def _show_times_step(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(AddHabit.times)
    await state.update_data(selected_times=[])
    await edit_screen(callback, views.ask_times_text(), wizard_times_kb(set()))
    await callback.answer()


async def _go_to_emoji(callback: CallbackQuery, state: FSMContext, times: list[str]) -> None:
    await state.update_data(times=times)
    await state.set_state(AddHabit.emoji)
    await edit_screen(callback, views.ask_emoji_text(), cancel_kb())


# ── Шаг 2: дни недели ───────────────────────────────────────────────────────

async def days_all(callback: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(days=list(range(7)))
    await _show_times_step(callback, state)


async def days_weekdays(callback: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(days=[0, 1, 2, 3, 4])
    await _show_times_step(callback, state)


async def days_weekends(callback: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(days=[5, 6])
    await _show_times_step(callback, state)


async def days_custom(callback: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(selected_days=[])
    await edit_screen(callback, views.choose_days_text(), wizard_days_custom_kb(set()))
    await callback.answer()


async def days_toggle(callback: CallbackQuery, state: FSMContext) -> None:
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
    await edit_screen(callback, views.choose_days_text(), wizard_days_custom_kb(selected))
    await callback.answer()


async def days_done(callback: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    selected = sorted(set(data.get("selected_days", [])))
    if not selected:
        await callback.answer("Выберите хотя бы один день", show_alert=True)
        return
    await state.update_data(days=selected)
    await _show_times_step(callback, state)


async def days_none(callback: CallbackQuery) -> None:
    await callback.answer("Выберите хотя бы один день", show_alert=True)


# ── Шаг 3: время напоминаний (кнопки) ───────────────────────────────────────

async def times_toggle(callback: CallbackQuery, state: FSMContext) -> None:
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
    await edit_screen(callback, views.ask_times_text(), wizard_times_kb(selected))
    await callback.answer()


async def times_done(callback: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    selected = sorted(set(data.get("selected_times", [])))
    if not selected:
        await callback.answer(
            "Выберите время на кнопках или нажмите «🚫 Без напоминаний»", show_alert=True
        )
        return
    await _go_to_emoji(callback, state, selected)
    await callback.answer("Принято")


async def times_none(callback: CallbackQuery, state: FSMContext) -> None:
    await _go_to_emoji(callback, state, [])
    await callback.answer("Без напоминаний")


async def times_custom(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(AddHabit.times_custom)
    await edit_screen(callback, views.ask_times_custom_text(), custom_times_kb("wiztime"))
    await callback.answer()


async def times_custom_back(callback: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    selected = set(data.get("selected_times", []))
    await state.set_state(AddHabit.times)
    await edit_screen(callback, views.ask_times_text(), wizard_times_kb(selected))
    await callback.answer()


async def process_times_custom(message: Message, state: FSMContext) -> None:
    try:
        times = parse_times(message.text or "")
    except ValidationError as exc:
        await message.answer(
            f"⚠️ {escape(str(exc))}\n\n{views.ask_times_custom_text()}",
            reply_markup=custom_times_kb("wiztime"),
        )
        return
    await state.update_data(times=times)
    await state.set_state(AddHabit.emoji)
    await message.answer(views.ask_emoji_text(), reply_markup=cancel_kb())


# ── Шаг 4: эмодзи и подтверждение ───────────────────────────────────────────

async def process_emoji(message: Message, state: FSMContext) -> None:
    raw = (message.text or "").strip()
    if raw in {"", "-", "—"}:
        emoji = habits_service.DEFAULT_EMOJI
    else:
        if len(raw) > MAX_EMOJI_LENGTH:
            await message.answer(
                f"⚠️ Эмодзи слишком длинное (максимум {MAX_EMOJI_LENGTH} символов). "
                "Отправьте один эмодзи или «-».",
                reply_markup=cancel_kb(),
            )
            return
        emoji = raw
    await state.update_data(emoji=emoji)
    await state.set_state(AddHabit.confirm)
    data = await state.get_data()
    await message.answer(
        views.wizard_summary_text(
            data["name"], data["days"], data["times"], emoji, data.get("description")
        ),
        reply_markup=wizard_confirm_kb(),
    )


async def wizard_save(
    callback: CallbackQuery, state: FSMContext, session: Session, user: User
) -> None:
    data = await state.get_data()
    try:
        habit = habits_service.create_habit(
            session,
            user,
            data.get("name", ""),
            description=data.get("description"),
            days_of_week=data.get("days"),
            reminder_times=data.get("times"),
            emoji=data.get("emoji"),
        )
    except (ValidationError, ConflictError) as exc:
        # Возвращаем пользователя к шагу с названием; дни/время/эмодзи сохраняем.
        await state.set_state(AddHabit.name)
        await edit_screen(
            callback,
            f"⚠️ {escape(str(exc))}\n\n{views.ask_name_text()}",
            cancel_kb(),
        )
        await callback.answer()
        return

    item = stats_service.habit_stats(session, habit)
    await state.clear()
    await edit_screen(callback, views.habit_created_text(item), habit_card_kb(item))
    await callback.answer("🎉 Привычка создана!")


async def add_fallback(message: Message) -> None:
    await message.answer(
        "🤔 Пожалуйста, воспользуйтесь кнопками выше, отправьте текст "
        "или отмените действие командой /cancel."
    )


def build_router() -> Router:
    router = Router(name="add")
    # Текст, начинающийся с «/», — это команда, а не ввод мастера:
    # такие сообщения должны доходить до соответствующих командных роутеров.
    not_command = ~F.text.startswith("/")

    router.message.register(cmd_add, Command("add"))
    router.callback_query.register(cb_wizard_start, F.data == "wizard:start")

    router.message.register(process_name, AddHabit.name, F.text, not_command)
    router.message.register(process_description, AddHabit.description, F.text, not_command)

    router.callback_query.register(days_all, AddHabit.days, F.data == "wizard:days:all")
    router.callback_query.register(days_weekdays, AddHabit.days, F.data == "wizard:days:weekdays")
    router.callback_query.register(
        days_weekends, AddHabit.days, F.data == "wizard:days:weekends"
    )
    router.callback_query.register(days_custom, AddHabit.days, F.data == "wizard:days:custom")
    router.callback_query.register(
        days_toggle, AddHabit.days, F.data.startswith("wizard:toggle:")
    )
    router.callback_query.register(days_done, AddHabit.days, F.data == "wizard:days:done")
    router.callback_query.register(days_none, AddHabit.days, F.data == "wizard:days:none")

    router.callback_query.register(
        times_toggle, AddHabit.times, F.data.startswith("wiztime:toggle:")
    )
    router.callback_query.register(times_done, AddHabit.times, F.data == "wiztime:done")
    router.callback_query.register(times_none, AddHabit.times, F.data == "wiztime:none")
    router.callback_query.register(times_custom, AddHabit.times, F.data == "wiztime:custom")

    router.callback_query.register(
        times_custom_back, AddHabit.times_custom, F.data == "wiztime:back"
    )
    router.message.register(
        process_times_custom, AddHabit.times_custom, F.text, not_command
    )

    router.message.register(process_emoji, AddHabit.emoji, F.text, not_command)
    router.callback_query.register(wizard_save, AddHabit.confirm, F.data == "wizard:save")

    router.message.register(add_fallback, StateFilter(AddHabit), not_command)
    return router
