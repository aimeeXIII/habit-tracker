"""ORM-модели Habit Tracker.

Схема спроектирована переносимой на PostgreSQL: только стандартные типы
SQLAlchemy, никаких SQLite-специфичных конструкций, JSON-колонки читаются
одинаково в SQLite и PostgreSQL.
"""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from habit_tracker.db.base import Base
from habit_tracker.utils.time import utcnow


def _all_days() -> list[int]:
    return [0, 1, 2, 3, 4, 5, 6]


class User(Base):
    """Пользователь системы: локальный (CLI) или Telegram-пользователь."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    telegram_id: Mapped[int | None] = mapped_column(
        BigInteger, unique=True, index=True, nullable=True, default=None
    )
    username: Mapped[str | None] = mapped_column(String(64), nullable=True, default=None)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="Europe/Moscow")
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)

    habits: Mapped[list[Habit]] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True
    )

    def __repr__(self) -> str:  # pragma: no cover - отладочное
        return f"User(id={self.id}, telegram_id={self.telegram_id}, timezone={self.timezone!r})"


class Habit(Base):
    """Привычка пользователя с расписанием и напоминаниями."""

    __tablename__ = "habits"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True, default=None)
    emoji: Mapped[str] = mapped_column(String(16), nullable=False, default="🎯")
    # Дни недели: 0=Пн … 6=Вс. JSON-список, отсортированный по возрастанию.
    days_of_week: Mapped[list[int]] = mapped_column(JSON, nullable=False, default=_all_days)
    # Времена напоминаний в формате "ЧЧ:ММ" по часовому поясу пользователя.
    reminder_times: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # Локальная дата пользователя, с которой начинается учёт статистики.
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, default=None)

    user: Mapped[User] = relationship(back_populates="habits")
    completions: Mapped[list[Completion]] = relationship(
        back_populates="habit", cascade="all, delete-orphan", passive_deletes=True
    )
    notification_logs: Mapped[list[NotificationLog]] = relationship(
        back_populates="habit", cascade="all, delete-orphan", passive_deletes=True
    )
    snoozes: Mapped[list[Snooze]] = relationship(
        back_populates="habit", cascade="all, delete-orphan", passive_deletes=True
    )

    def is_scheduled_on(self, day: date) -> bool:
        """Запланирована ли привычка на указанную дату."""
        return day.weekday() in (self.days_of_week or [])

    def sorted_days(self) -> list[int]:
        return sorted(set(self.days_of_week or []))

    def sorted_times(self) -> list[str]:
        return sorted(set(self.reminder_times or []))

    def __repr__(self) -> str:  # pragma: no cover - отладочное
        return f"Habit(id={self.id}, name={self.name!r}, active={self.is_active})"


class Completion(Base):
    """Отметка о выполнении привычки за конкретный день.

    Уникальность (habit_id, completed_on) гарантирует одну отметку на день.
    """

    __tablename__ = "completions"
    __table_args__ = (
        UniqueConstraint("habit_id", "completed_on", name="uq_completions_habit_day"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    habit_id: Mapped[int] = mapped_column(
        ForeignKey("habits.id", ondelete="CASCADE"), nullable=False, index=True
    )
    completed_on: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    completed_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    note: Mapped[str | None] = mapped_column(String(300), nullable=True, default=None)

    habit: Mapped[Habit] = relationship(back_populates="completions")

    def __repr__(self) -> str:  # pragma: no cover - отладочное
        return f"Completion(habit_id={self.habit_id}, completed_on={self.completed_on})"


class NotificationLog(Base):
    """Журнал отправленных напоминаний.

    Уникальность (habit_id, reminder_time, sent_on, channel) обеспечивает
    идемпотентность: одно и то же напоминание не уйдёт дважды.
    """

    __tablename__ = "notification_logs"
    __table_args__ = (
        UniqueConstraint(
            "habit_id", "reminder_time", "sent_on", "channel",
            name="uq_notification_logs_once",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    habit_id: Mapped[int] = mapped_column(
        ForeignKey("habits.id", ondelete="CASCADE"), nullable=False, index=True
    )
    reminder_time: Mapped[str] = mapped_column(String(5), nullable=False)
    sent_on: Mapped[date] = mapped_column(Date, nullable=False)
    channel: Mapped[str] = mapped_column(String(16), nullable=False, default="telegram")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="sent")
    error: Mapped[str | None] = mapped_column(Text, nullable=True, default=None)
    sent_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)

    habit: Mapped[Habit] = relationship(back_populates="notification_logs")

    def __repr__(self) -> str:  # pragma: no cover - отладочное
        return (
            f"NotificationLog(habit_id={self.habit_id}, time={self.reminder_time!r}, "
            f"date={self.sent_on}, channel={self.channel!r}, status={self.status!r})"
        )


class Snooze(Base):
    """Отложенное напоминание («😴 +15 мин» под сообщением)."""

    __tablename__ = "snoozes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    habit_id: Mapped[int] = mapped_column(
        ForeignKey("habits.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # Момент, когда нужно напомнить повторно (naive UTC).
    remind_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, default=None)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)

    habit: Mapped[Habit] = relationship(back_populates="snoozes")

    def __repr__(self) -> str:  # pragma: no cover - отладочное
        return (
            f"Snooze(habit_id={self.habit_id}, remind_at={self.remind_at}, "
            f"sent_at={self.sent_at})"
        )


class WeeklyDigestLog(Base):
    """Журнал недельных сводок: одна сводка на пользователя в воскресенье."""

    __tablename__ = "weekly_digest_logs"
    __table_args__ = (
        UniqueConstraint("user_id", "digest_on", name="uq_weekly_digest_once"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    digest_on: Mapped[date] = mapped_column(Date, nullable=False)
    sent_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)

    def __repr__(self) -> str:  # pragma: no cover - отладочное
        return f"WeeklyDigestLog(user_id={self.user_id}, digest_on={self.digest_on})"
