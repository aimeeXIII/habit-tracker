"""Планировщик напоминаний Telegram-бота (APScheduler + aiogram)."""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from aiogram import Bot
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger

from habit_tracker.bot import views
from habit_tracker.bot.keyboards import reminder_kb
from habit_tracker.db.base import Database
from habit_tracker.scheduler import TickResult
from habit_tracker.services import notifications as notifications_service
from habit_tracker.services.notifications import CHANNEL_TELEGRAM
from habit_tracker.utils.time import utcnow

logger = logging.getLogger(__name__)


async def dispatch_due_notifications(
    bot: Bot,
    db: Database,
    now_utc: datetime | None = None,
) -> list[TickResult]:
    """Найти сработавшие напоминания и отправить их в Telegram.

    Сбой отправки одного напоминания не прерывает остальные и фиксируется
    в журнале со статусом ``failed`` (при следующем тике в пределах той же
    минуты будет повторная попытка).
    """
    moment = now_utc or utcnow()
    with db.session() as session:
        due_list = notifications_service.get_due_notifications(
            session, moment, channels=(CHANNEL_TELEGRAM,)
        )

    results: list[TickResult] = []
    for due in due_list:
        status = notifications_service.STATUS_SENT
        error: str | None = None
        try:
            if due.telegram_id is None:  # pragma: no cover - защитная ветка
                raise RuntimeError("У напоминания нет telegram_id")
            await bot.send_message(
                chat_id=due.telegram_id,
                text=views.reminder_text(due),
                reply_markup=reminder_kb(due),
            )
        except Exception as exc:  # noqa: BLE001 — изоляция сбоя одного напоминания
            logger.exception("Не удалось отправить напоминание habit_id=%s", due.habit_id)
            status = notifications_service.STATUS_FAILED
            error = f"{type(exc).__name__}: {exc}"
        with db.session() as session:
            notifications_service.record_notification(session, due, status=status, error=error)
        results.append(TickResult(due=due, status=status, error=error))
    return results


def create_scheduler(bot: Bot, db: Database, interval_seconds: int) -> AsyncIOScheduler:
    """Создать AsyncIOScheduler с периодической проверкой напоминаний.

    Первый тик выполняется сразу после старта: если бот запустился посреди
    «минуты напоминания» (например, в 09:00:40), напоминание всё равно уйдёт.
    """
    scheduler = AsyncIOScheduler(timezone="UTC")
    scheduler.add_job(
        dispatch_due_notifications,
        IntervalTrigger(seconds=interval_seconds),
        args=(bot, db),
        max_instances=1,
        coalesce=True,
        id="due-notifications",
        next_run_time=datetime.now(timezone.utc),
    )
    return scheduler
