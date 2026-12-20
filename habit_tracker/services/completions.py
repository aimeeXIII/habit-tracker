"""Сервис отметок о выполнении привычек."""

from __future__ import annotations

from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from habit_tracker.db.models import Completion, Habit
from habit_tracker.errors import ValidationError
from habit_tracker.utils.time import local_today

MAX_NOTE_LENGTH = 300


def _resolve_day(habit: Habit, day: date | None, today: date | None) -> date:
    """Проверить, что дата отметки допустима (не в будущем и не раньше старта)."""
    current = today or local_today(habit.user.timezone)
    target = day or current
    if target > current:
        raise ValidationError("Нельзя отметить будущую дату")
    if target < habit.start_date:
        raise ValidationError(
            f"Дата раньше начала привычки ({habit.start_date:%d.%m.%Y})"
        )
    return target


def get_completion(session: Session, habit_id: int, day: date) -> Completion | None:
    return session.scalars(
        select(Completion).where(
            Completion.habit_id == habit_id, Completion.completed_on == day
        )
    ).first()


def mark_done(
    session: Session,
    habit: Habit,
    day: date | None = None,
    note: str | None = None,
    today: date | None = None,
) -> tuple[Completion, bool]:
    """Отметить выполнение. Возвращает (отметка, была_ли_создана_сейчас)."""
    target = _resolve_day(habit, day, today)
    existing = get_completion(session, habit.id, target)
    if existing is not None:
        return existing, False

    clean_note = (note or "").strip() or None
    if clean_note is not None and len(clean_note) > MAX_NOTE_LENGTH:
        raise ValidationError(f"Заметка слишком длинная: максимум {MAX_NOTE_LENGTH} символов")

    completion = Completion(habit_id=habit.id, completed_on=target, note=clean_note)
    session.add(completion)
    session.flush()
    return completion, True


def unmark_done(
    session: Session,
    habit: Habit,
    day: date | None = None,
    today: date | None = None,
) -> bool:
    """Снять отметку. Возвращает True, если отметка существовала."""
    target = _resolve_day(habit, day, today)
    existing = get_completion(session, habit.id, target)
    if existing is None:
        return False
    session.delete(existing)
    session.flush()
    return True


def toggle_done(
    session: Session,
    habit: Habit,
    day: date | None = None,
    today: date | None = None,
) -> tuple[bool, Completion | None]:
    """Переключить отметку за день. Возвращает (отмечено_ли_теперь, отметка)."""
    target = _resolve_day(habit, day, today)
    existing = get_completion(session, habit.id, target)
    if existing is not None:
        session.delete(existing)
        session.flush()
        return False, None
    completion, _ = mark_done(session, habit, day=target, today=today)
    return True, completion


def done_dates(
    session: Session,
    habit_id: int,
    start: date | None = None,
    end: date | None = None,
) -> set[date]:
    """Множество дат, за которые есть отметки (опционально — в диапазоне)."""
    statement = select(Completion.completed_on).where(Completion.habit_id == habit_id)
    if start is not None:
        statement = statement.where(Completion.completed_on >= start)
    if end is not None:
        statement = statement.where(Completion.completed_on <= end)
    return set(session.scalars(statement).all())


def list_completions(session: Session, habit_id: int, limit: int = 10) -> list[Completion]:
    """Последние отметки привычки (от новых к старым)."""
    statement = (
        select(Completion)
        .where(Completion.habit_id == habit_id)
        .order_by(Completion.completed_on.desc())
        .limit(limit)
    )
    return list(session.scalars(statement).all())
