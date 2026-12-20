"""Сервис привычек: создание, чтение, изменение, архивирование, удаление."""

from __future__ import annotations

from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from habit_tracker.db.models import Habit, User
from habit_tracker.errors import ConflictError, NotFoundError, ValidationError
from habit_tracker.utils.time import (
    local_today,
    utcnow,
    validate_days,
    validate_reminder_times,
)

MAX_NAME_LENGTH = 100
MAX_DESCRIPTION_LENGTH = 500
MAX_EMOJI_LENGTH = 16
DEFAULT_EMOJI = "🎯"
ALL_DAYS: list[int] = [0, 1, 2, 3, 4, 5, 6]


def _validate_name(name: str) -> str:
    text = (name or "").strip()
    if not text:
        raise ValidationError("Название привычки не может быть пустым")
    if len(text) > MAX_NAME_LENGTH:
        raise ValidationError(
            f"Название слишком длинное: максимум {MAX_NAME_LENGTH} символов"
        )
    return text


def _validate_description(description: str | None) -> str | None:
    if description is None:
        return None
    text = description.strip()
    if not text:
        return None
    if len(text) > MAX_DESCRIPTION_LENGTH:
        raise ValidationError(
            f"Описание слишком длинное: максимум {MAX_DESCRIPTION_LENGTH} символов"
        )
    return text


def _validate_emoji(emoji: str | None) -> str:
    if emoji is None:
        return DEFAULT_EMOJI
    text = emoji.strip()
    if text in {"", "-", "—"}:
        return DEFAULT_EMOJI
    if len(text) > MAX_EMOJI_LENGTH:
        raise ValidationError(f"Эмодзи слишком длинное: максимум {MAX_EMOJI_LENGTH} символов")
    return text


def _ensure_unique_name(
    session: Session, user_id: int, name: str, exclude_id: int | None = None
) -> None:
    """Проверить уникальность названия среди активных привычек (без учёта регистра).

    Сравнение выполняется в Python через ``casefold``: SQLite-функция ``lower()``
    не работает с кириллицей, а такое решение одинаково ведёт себя в SQLite и PostgreSQL.
    """
    statement = select(Habit).where(Habit.user_id == user_id, Habit.is_active.is_(True))
    if exclude_id is not None:
        statement = statement.where(Habit.id != exclude_id)
    target = name.casefold()
    for existing in session.scalars(statement).all():
        if existing.name.casefold() == target:
            raise ConflictError(f"Привычка «{name}» уже существует")


def create_habit(
    session: Session,
    user: User,
    name: str,
    *,
    description: str | None = None,
    days_of_week: list[int] | None = None,
    reminder_times: list[str] | None = None,
    emoji: str | None = None,
    start_date: date | None = None,
) -> Habit:
    """Создать привычку и вернуть её (id присвоен)."""
    clean_name = _validate_name(name)
    days = validate_days(days_of_week if days_of_week is not None else ALL_DAYS)
    times = validate_reminder_times(reminder_times or [])
    _ensure_unique_name(session, user.id, clean_name)

    habit = Habit(
        user_id=user.id,
        name=clean_name,
        description=_validate_description(description),
        emoji=_validate_emoji(emoji),
        days_of_week=days,
        reminder_times=times,
        is_active=True,
        start_date=start_date or local_today(user.timezone),
    )
    session.add(habit)
    session.flush()
    return habit


def get_habit(
    session: Session, user: User, habit_id: int, *, include_archived: bool = True
) -> Habit:
    """Вернуть привычку пользователя по id или NotFoundError."""
    habit = session.get(Habit, habit_id)
    if habit is None or habit.user_id != user.id:
        raise NotFoundError(f"Привычка #{habit_id} не найдена")
    if not include_archived and not habit.is_active:
        raise NotFoundError(f"Привычка #{habit_id} находится в архиве")
    return habit


def list_habits(
    session: Session, user: User, *, include_archived: bool = False
) -> list[Habit]:
    """Список привычек пользователя (сначала активные, затем архивные)."""
    statement = select(Habit).where(Habit.user_id == user.id)
    if not include_archived:
        statement = statement.where(Habit.is_active.is_(True))
    statement = statement.order_by(Habit.is_active.desc(), Habit.id)
    return list(session.scalars(statement).all())


def update_habit(
    session: Session,
    habit: Habit,
    *,
    name: str | None = None,
    description: str | None = None,
    days_of_week: list[int] | None = None,
    reminder_times: list[str] | None = None,
    emoji: str | None = None,
) -> Habit:
    """Изменить поля привычки.

    ``None`` означает «не менять»; пустая строка в ``description`` очищает описание.
    """
    if name is not None:
        clean_name = _validate_name(name)
        _ensure_unique_name(session, habit.user_id, clean_name, exclude_id=habit.id)
        habit.name = clean_name
    if description is not None:
        habit.description = _validate_description(description)
    if days_of_week is not None:
        habit.days_of_week = validate_days(days_of_week)
    if reminder_times is not None:
        habit.reminder_times = validate_reminder_times(reminder_times)
    if emoji is not None:
        habit.emoji = _validate_emoji(emoji)
    session.flush()
    return habit


def set_active(session: Session, habit: Habit, active: bool) -> Habit:
    """Архивировать (active=False) или восстановить (active=True) привычку.

    При восстановлении проверяется уникальность названия среди активных привычек:
    пока привычка лежала в архиве, пользователь мог создать новую с тем же именем.
    """
    if active:
        _ensure_unique_name(session, habit.user_id, habit.name, exclude_id=habit.id)
        habit.is_active = True
        habit.archived_at = None
    else:
        habit.is_active = False
        habit.archived_at = utcnow()
    session.flush()
    return habit


def delete_habit(session: Session, habit: Habit) -> None:
    """Удалить привычку навсегда вместе с историей (ON DELETE CASCADE)."""
    session.delete(habit)
    session.flush()
