"""Статистика: /stats, сводка и статистика по одной привычке."""

from __future__ import annotations

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from sqlalchemy.orm import Session

from habit_tracker.bot import views
from habit_tracker.bot.keyboards import habit_stats_kb, stats_overview_kb
from habit_tracker.bot.ui import edit_screen, parse_callback_int
from habit_tracker.db.models import User
from habit_tracker.errors import NotFoundError
from habit_tracker.services import habits as habits_service
from habit_tracker.services import stats as stats_service


async def cmd_stats(
    message: Message, state: FSMContext, session: Session, user: User
) -> None:
    await state.clear()
    overview = stats_service.overview(session, user)
    await message.answer(
        views.stats_overview_text(overview), reply_markup=stats_overview_kb()
    )


async def cb_stats_overview(
    callback: CallbackQuery, state: FSMContext, session: Session, user: User
) -> None:
    await state.clear()
    overview = stats_service.overview(session, user)
    await edit_screen(
        callback, views.stats_overview_text(overview), stats_overview_kb()
    )
    await callback.answer()


async def cb_stats_habit(callback: CallbackQuery, session: Session, user: User) -> None:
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
    await edit_screen(callback, views.habit_stats_text(item), habit_stats_kb(habit.id))
    await callback.answer()


def build_router() -> Router:
    router = Router(name="stats")
    router.message.register(cmd_stats, Command("stats"))
    router.callback_query.register(cb_stats_overview, F.data == "stats:overview")
    router.callback_query.register(cb_stats_habit, F.data.startswith("stats:habit:"))
    return router
