"""Планировщик Telegram-бота: напоминания (включая отложенные) и недельные сводки."""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from aiogram import Bot
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger

from habit_tracker.bot import views
from habit_tracker.bot.keyboards import reminder_kb, stats_overview_kb
from habit_tracker.config import get_settings
from habit_tracker.db.base import Database
from habit_tracker.db.models import User
from habit_tracker.scheduler import TickResult
from habit_tracker.services import digests as digests_service
from habit_tracker.services import notifications as notifications_service
from habit_tracker.services import stats as stats_service
from habit_tracker.services.notifications import CHANNEL_TELEGRAM
from habit_tracker.utils.time import utcnow

logger = logging.getLogger(__name__)


async def dispatch_due_notifications(
    bot: Bot,
    db: Database,
    now_utc: datetime | None = None,
) -> list[TickResult]:
    """Найти сработавшие напоминания (обычные и отложенные) и отправить их.

    Сбой отправки одного напоминания не прерывает остальные и фиксируется
    в журнале со статусом ``failed`` (при следующем тике в пределах той же
    минуты будет повторная попытка). Отложенное напоминание при сбое остаётся
    неотправленным и повторяется на следующем тике.
    """
    moment = now_utc or utcnow()
    with db.session() as session:
        regular = notifications_service.get_due_notifications(
            session, moment, channels=(CHANNEL_TELEGRAM,)
        )
        snoozed = notifications_service.get_due_snoozes(
            session, moment, channels=(CHANNEL_TELEGRAM,)
        )
    due_list = [*regular, *snoozed]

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
            if due.snooze_id is not None:
                if status == notifications_service.STATUS_SENT:
                    notifications_service.mark_snooze_sent(session, due.snooze_id, moment)
            else:
                notifications_service.record_notification(
                    session, due, status=status, error=error
                )
        results.append(TickResult(due=due, status=status, error=error))
    return results


async def dispatch_weekly_digests(
    bot: Bot,
    db: Database,
    now_utc: datetime | None = None,
    digest_time: str | None = None,
) -> list[int]:
    """Отправить недельные сводки пользователям, которым пора (воскресенье).

    Возвращает список ``user_id``, которым сводка успешно отправлена.
    """
    moment = now_utc or utcnow()
    time_setting = digest_time if digest_time is not None else get_settings().weekly_digest_time
    with db.session() as session:
        targets = [
            (user.id, user.telegram_id)
            for user in digests_service.get_due_digests(session, moment, time_setting)
            if user.telegram_id is not None
        ]

    sent: list[int] = []
    for user_id, telegram_id in targets:
        with db.session() as session:
            user = session.get(User, user_id)
            if user is None:
                continue
            overview = stats_service.overview(session, user)
            text = views.weekly_digest_text(overview)
        try:
            await bot.send_message(
                chat_id=telegram_id, text=text, reply_markup=stats_overview_kb()
            )
        except Exception:  # noqa: BLE001 — сбой одному пользователю не мешает остальным
            logger.exception("Не удалось отправить недельную сводку user_id=%s", user_id)
            continue
        with db.session() as session:
            session_user = session.get(User, user_id)
            if session_user is not None:
                digests_service.record_digest(
                    session,
                    session_user,
                    digests_service.digest_date_for(session_user, moment),
                )
        sent.append(user_id)
    return sent


def create_scheduler(bot: Bot, db: Database, interval_seconds: int) -> AsyncIOScheduler:
    """Создать AsyncIOScheduler: проверка напоминаний и недельных сводок.

    Первый тик выполняется сразу после старта: если бот запустился посреди
    «минуты напоминания» (например, в 09:00:40), напоминание всё равно уйдёт.
    """
    start_now = datetime.now(timezone.utc)
    # misfire_grace_time: между созданием планировщика и его стартом проходит
    # несколько секунд (вызовы Telegram API), поэтому первому тику нужен запас,
    # иначе APScheduler сочтёт его «пропущенным» и отложит проверку на интервал.
    grace = max(10, interval_seconds)
    scheduler = AsyncIOScheduler(timezone="UTC")
    scheduler.add_job(
        dispatch_due_notifications,
        IntervalTrigger(seconds=interval_seconds),
        args=(bot, db),
        max_instances=1,
        coalesce=True,
        misfire_grace_time=grace,
        id="due-notifications",
        next_run_time=start_now,
    )
    scheduler.add_job(
        dispatch_weekly_digests,
        IntervalTrigger(seconds=interval_seconds),
        args=(bot, db),
        max_instances=1,
        coalesce=True,
        misfire_grace_time=grace,
        id="weekly-digests",
        next_run_time=start_now,
    )
    return scheduler
