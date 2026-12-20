"""Кнопка «✅ Выполнено» под напоминанием."""

from __future__ import annotations

from contextlib import suppress
from datetime import date
from html import escape

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import CallbackQuery, Message
from sqlalchemy.orm import Session

from habit_tracker.db.models import User
from habit_tracker.errors import NotFoundError, ValidationError
from habit_tracker.services import completions as completions_service
from habit_tracker.services import habits as habits_service
from habit_tracker.services import stats as stats_service


async def cb_reminder_done(callback: CallbackQuery, session: Session, user: User) -> None:
    parts = (callback.data or "").split(":")
    if len(parts) != 4:
        await callback.answer("Некорректная кнопка", show_alert=True)
        return
    try:
        habit_id = int(parts[2])
        day = date.fromisoformat(parts[3])
    except ValueError:
        await callback.answer("Некорректная кнопка", show_alert=True)
        return

    try:
        habit = habits_service.get_habit(session, user, habit_id, include_archived=False)
    except NotFoundError as exc:
        await callback.answer(str(exc), show_alert=True)
        return

    try:
        _, created = completions_service.mark_done(session, habit, day=day)
    except ValidationError as exc:
        await callback.answer(str(exc), show_alert=True)
        return

    item = stats_service.habit_stats(session, habit)
    message = callback.message
    if isinstance(message, Message):
        base = message.html_text or escape(message.text or "")
        if created:
            with suppress(TelegramBadRequest):
                await message.edit_text(f"{base}\n\n✅ <b>Выполнено!</b>")
            await callback.answer(f"Отлично! 🔥 Серия: {item.current_streak}")
        else:
            await callback.answer("Эта привычка уже отмечена ✅")
        return
    await callback.answer("Готово")


def build_router() -> Router:
    router = Router(name="reminders")
    router.callback_query.register(cb_reminder_done, F.data.startswith("notif:done:"))
    return router
