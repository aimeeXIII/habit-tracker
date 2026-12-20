"""Чек-лист на сегодня: /today и переключение отметок."""

from __future__ import annotations

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from sqlalchemy.orm import Session

from habit_tracker.bot import views
from habit_tracker.bot.keyboards import today_kb
from habit_tracker.bot.ui import edit_screen, parse_callback_int
from habit_tracker.db.models import User
from habit_tracker.errors import NotFoundError
from habit_tracker.services import completions as completions_service
from habit_tracker.services import habits as habits_service
from habit_tracker.services import stats as stats_service


async def cmd_today(
    message: Message, state: FSMContext, session: Session, user: User
) -> None:
    await state.clear()
    overview = stats_service.overview(session, user)
    await message.answer(views.today_text(overview), reply_markup=today_kb(overview))


async def cb_today(
    callback: CallbackQuery, state: FSMContext, session: Session, user: User
) -> None:
    await state.clear()
    overview = stats_service.overview(session, user)
    await edit_screen(callback, views.today_text(overview), today_kb(overview))
    await callback.answer()


async def cb_today_toggle(callback: CallbackQuery, session: Session, user: User) -> None:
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
    overview = stats_service.overview(session, user)
    await edit_screen(callback, views.today_text(overview), today_kb(overview))
    if now_done:
        item = next((s for s in overview.habits if s.habit_id == habit_id), None)
        streak = item.current_streak if item is not None else 0
        await callback.answer(f"Отлично! 🔥 Серия: {streak}")
    else:
        await callback.answer("Отметка снята")


def build_router() -> Router:
    router = Router(name="today")
    router.message.register(cmd_today, Command("today"))
    router.callback_query.register(cb_today, F.data == "today:show")
    router.callback_query.register(cb_today_toggle, F.data.startswith("today:toggle:"))
    return router
