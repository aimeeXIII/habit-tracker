"""Сервис напоминаний: поиск сработавших и журнал отправки.

Планировщик (CLI watch или бот) раз в ``SCHEDULER_TICK_SECONDS`` секунд
вызывает :func:`get_due_notifications` и отправляет найденные напоминания.
Результат каждой отправки фиксируется в ``notification_logs``, что делает
доставку идемпотентной даже после перезапуска процесса.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from habit_tracker.db.models import Completion, Habit, NotificationLog, User
from habit_tracker.utils.time import local_now, utcnow

CHANNEL_TELEGRAM = "telegram"
CHANNEL_CLI = "cli"
ALL_CHANNELS: tuple[str, ...] = (CHANNEL_TELEGRAM, CHANNEL_CLI)

STATUS_SENT = "sent"
STATUS_FAILED = "failed"

MAX_ERROR_LENGTH = 1000


@dataclass(frozen=True)
class DueNotification:
    """Сработавшее напоминание, готовое к отправке."""

    habit_id: int
    user_id: int
    telegram_id: int | None
    channel: str
    habit_name: str
    emoji: str
    reminder_time: str
    local_date: date
    timezone: str


def user_channel(user: User) -> str:
    """Канал доставки напоминаний: Telegram для TG-пользователей, CLI для локального."""
    return CHANNEL_TELEGRAM if user.telegram_id is not None else CHANNEL_CLI


def _as_naive_utc(moment: datetime) -> datetime:
    if moment.tzinfo is not None:
        moment = moment.astimezone(timezone.utc).replace(tzinfo=None)
    return moment


def get_due_notifications(
    session: Session,
    now_utc: datetime,
    channels: tuple[str, ...] = ALL_CHANNELS,
) -> list[DueNotification]:
    """Найти привычки, по которым сейчас пора отправить напоминание.

    Напоминание считается сработавшим, если одновременно:
    * привычка активна, а её канал доставки входит в ``channels``;
    * локальное время пользователя (ЧЧ:ММ) совпадает с одним из ``reminder_times``;
    * сегодня привычка запланирована (день недели входит в расписание);
    * сегодня она ещё не отмечена выполненной;
    * успешного напоминания на эту дату/время/канал ещё не было.
    Неудачная попытка (status='failed') повторной отправке не мешает.
    """
    now = _as_naive_utc(now_utc)
    habits = session.scalars(
        select(Habit)
        .where(Habit.is_active.is_(True))
        .options(selectinload(Habit.user))
        .order_by(Habit.id)
    ).all()

    due: list[DueNotification] = []
    for habit in habits:
        user = habit.user
        channel = user_channel(user)
        if channel not in channels:
            continue

        local = local_now(user.timezone, now)
        hhmm = local.strftime("%H:%M")
        if hhmm not in (habit.reminder_times or []):
            continue

        day = local.date()
        if not habit.is_scheduled_on(day):
            continue

        done_exists = session.scalars(
            select(Completion.id).where(
                Completion.habit_id == habit.id, Completion.completed_on == day
            )
        ).first()
        if done_exists is not None:
            continue

        sent_exists = session.scalars(
            select(NotificationLog.id).where(
                NotificationLog.habit_id == habit.id,
                NotificationLog.reminder_time == hhmm,
                NotificationLog.sent_on == day,
                NotificationLog.channel == channel,
                NotificationLog.status == STATUS_SENT,
            )
        ).first()
        if sent_exists is not None:
            continue

        due.append(
            DueNotification(
                habit_id=habit.id,
                user_id=user.id,
                telegram_id=user.telegram_id,
                channel=channel,
                habit_name=habit.name,
                emoji=habit.emoji,
                reminder_time=hhmm,
                local_date=day,
                timezone=user.timezone,
            )
        )
    return due


def record_notification(
    session: Session,
    due: DueNotification,
    status: str = STATUS_SENT,
    error: str | None = None,
) -> NotificationLog:
    """Записать результат отправки в журнал (идемпотентно по ключу напоминания)."""
    existing = session.scalars(
        select(NotificationLog).where(
            NotificationLog.habit_id == due.habit_id,
            NotificationLog.reminder_time == due.reminder_time,
            NotificationLog.sent_on == due.local_date,
            NotificationLog.channel == due.channel,
        )
    ).first()

    clean_error = error[:MAX_ERROR_LENGTH] if error else None
    if existing is not None:
        existing.status = status
        existing.error = clean_error
        existing.sent_at = utcnow()
        session.flush()
        return existing

    log = NotificationLog(
        habit_id=due.habit_id,
        reminder_time=due.reminder_time,
        sent_on=due.local_date,
        channel=due.channel,
        status=status,
        error=clean_error,
        sent_at=utcnow(),
    )
    session.add(log)
    session.flush()
    return log
