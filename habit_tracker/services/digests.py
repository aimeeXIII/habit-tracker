"""Недельные сводки: кому и когда пора отправить итоги недели.

Сводка уходит Telegram-пользователям в воскресенье в ``WEEKLY_DIGEST_TIME``
(по умолчанию 19:00 локального времени пользователя), если у него есть хотя бы
одна активная привычка и сводка за этот день ещё не отправлялась.
"""

from __future__ import annotations

from datetime import date, datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from habit_tracker.db.models import Habit, User, WeeklyDigestLog
from habit_tracker.errors import ValidationError
from habit_tracker.utils.time import local_now, parse_time, utcnow

SUNDAY = 6

DISABLED_VALUES = {"", "off", "none", "нет", "0", "-"}


def parse_digest_time(raw: str | None) -> str | None:
    """Разобрать время сводки; пусто/``off``/мусор → ``None`` (выключено)."""
    text = (raw or "").strip().lower()
    if text in DISABLED_VALUES:
        return None
    try:
        return parse_time(text)
    except ValidationError:
        return None


def _naive_utc(moment: datetime) -> datetime:
    if moment.tzinfo is not None:
        return moment.astimezone(timezone.utc).replace(tzinfo=None)
    return moment


def get_due_digests(session: Session, now_utc: datetime, digest_time: str) -> list[User]:
    """Список пользователей, которым в этот момент пора отправить сводку."""
    target = parse_digest_time(digest_time)
    if target is None:
        return []
    now = _naive_utc(now_utc)
    users = session.scalars(
        select(User).where(User.telegram_id.is_not(None)).order_by(User.id)
    ).all()
    due: list[User] = []
    for user in users:
        local = local_now(user.timezone, now)
        if local.weekday() != SUNDAY or local.strftime("%H:%M") != target:
            continue
        day = local.date()
        has_active = session.scalars(
            select(Habit.id).where(Habit.user_id == user.id, Habit.is_active.is_(True)).limit(1)
        ).first()
        if has_active is None:
            continue
        already = session.scalars(
            select(WeeklyDigestLog.id).where(
                WeeklyDigestLog.user_id == user.id, WeeklyDigestLog.digest_on == day
            )
        ).first()
        if already is not None:
            continue
        due.append(user)
    return due


def record_digest(session: Session, user: User, digest_on: date) -> WeeklyDigestLog:
    """Зафиксировать факт отправки сводки (идемпотентно)."""
    existing = session.scalars(
        select(WeeklyDigestLog).where(
            WeeklyDigestLog.user_id == user.id, WeeklyDigestLog.digest_on == digest_on
        )
    ).first()
    if existing is not None:
        return existing
    log = WeeklyDigestLog(user_id=user.id, digest_on=digest_on)
    session.add(log)
    session.flush()
    return log


def digest_date_for(user: User, now_utc: datetime | None = None) -> date:
    """Локальная дата пользователя, к которой относится сводка."""
    return local_now(user.timezone, _naive_utc(now_utc or utcnow())).date()
