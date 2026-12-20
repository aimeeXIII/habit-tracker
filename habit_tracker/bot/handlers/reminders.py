"""Кнопки под напоминанием: «✅ Выполнено», «😴 +15 мин», «⏭ Пропустить сегодня»."""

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
from habit_tracker.services import notifications as notifications_service
from habit_tracker.services import stats as stats_service
from habit_tracker.utils.time import local_now


def _parse_notif_data(callback: CallbackQuery) -> tuple[int, date] | None:
    """Разобрать ``notif:<action>:<habit_id>:<YYYY-MM-DD>``."""
    parts = (callback.data or "").split(":")
    if len(parts) != 4:
        return None
    try:
        return int(parts[2]), date.fromisoformat(parts[3])
    except ValueError:
        return None


async def _edit_reminder_message(message: Message | object, suffix: str) -> None:
    """Дописать статус к тексту напоминания и убрать кнопки."""
    if not isinstance(message, Message):
        return
    base = message.html_text or escape(message.text or "")
    with suppress(TelegramBadRequest):
        await message.edit_text(f"{base}\n\n{suffix}")


async def cb_reminder_done(callback: CallbackQuery, session: Session, user: User) -> None:
    parsed = _parse_notif_data(callback)
    if parsed is None:
        await callback.answer("Некорректная кнопка", show_alert=True)
        return
    habit_id, day = parsed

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
    if created:
        await _edit_reminder_message(callback.message, "✅ <b>Выполнено!</b>")
        await callback.answer(f"Отлично! 🔥 Серия: {item.current_streak}")
    else:
        await callback.answer("Эта привычка уже отмечена ✅")


async def cb_reminder_snooze(
    callback: CallbackQuery, session: Session, user: User
) -> None:
    parsed = _parse_notif_data(callback)
    if parsed is None:
        await callback.answer("Некорректная кнопка", show_alert=True)
        return
    habit_id, day = parsed

    try:
        habit = habits_service.get_habit(session, user, habit_id, include_archived=False)
    except NotFoundError as exc:
        await callback.answer(str(exc), show_alert=True)
        return

    if completions_service.get_completion(session, habit.id, day) is not None:
        await callback.answer("Эта привычка уже отмечена ✅")
        return

    snooze = notifications_service.create_snooze(session, habit)
    remind_local = local_now(user.timezone, snooze.remind_at).strftime("%H:%M")
    await _edit_reminder_message(
        callback.message,
        f"😴 Отложено — напомню в <b>{remind_local}</b>.",
    )
    await callback.answer("Напомню позже")


async def cb_reminder_skip(callback: CallbackQuery, session: Session, user: User) -> None:
    parsed = _parse_notif_data(callback)
    if parsed is None:
        await callback.answer("Некорректная кнопка", show_alert=True)
        return
    habit_id, _day = parsed

    try:
        habit = habits_service.get_habit(session, user, habit_id, include_archived=False)
    except NotFoundError as exc:
        await callback.answer(str(exc), show_alert=True)
        return

    notifications_service.skip_today(session, habit)
    await _edit_reminder_message(
        callback.message, "⏭ Пропущено сегодня — напоминаний больше не будет."
    )
    await callback.answer("Хорошо, сегодня без напоминаний")


def build_router() -> Router:
    router = Router(name="reminders")
    router.callback_query.register(cb_reminder_done, F.data.startswith("notif:done:"))
    router.callback_query.register(cb_reminder_snooze, F.data.startswith("notif:snooze:"))
    router.callback_query.register(cb_reminder_skip, F.data.startswith("notif:skip:"))
    return router
