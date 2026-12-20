"""Сервис пользователей."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from habit_tracker.config import get_settings
from habit_tracker.db.models import User
from habit_tracker.utils.time import validate_timezone

LOCAL_USERNAME = "local"


def _normalize_username(username: str | None) -> str | None:
    if not username:
        return None
    cleaned = username.strip().lstrip("@")[:64]
    return cleaned or None


def get_or_create_local_user(session: Session, timezone: str | None = None) -> User:
    """Вернуть локального пользователя CLI (telegram_id=None), создав при необходимости."""
    user = session.scalars(
        select(User).where(User.telegram_id.is_(None)).order_by(User.id)
    ).first()
    if user is not None:
        return user
    tz = validate_timezone(timezone or get_settings().default_timezone)
    user = User(telegram_id=None, username=LOCAL_USERNAME, timezone=tz)
    session.add(user)
    session.flush()
    return user


def get_or_create_telegram_user(
    session: Session,
    telegram_id: int,
    username: str | None = None,
    timezone: str | None = None,
) -> User:
    """Найти или создать пользователя Telegram по его telegram_id."""
    user = session.scalars(select(User).where(User.telegram_id == telegram_id)).first()
    normalized = _normalize_username(username)
    if user is not None:
        if normalized is not None and user.username != normalized:
            user.username = normalized
            session.flush()
        return user
    tz = validate_timezone(timezone or get_settings().default_timezone)
    user = User(telegram_id=telegram_id, username=normalized, timezone=tz)
    session.add(user)
    session.flush()
    return user


def set_timezone(session: Session, user: User, timezone: str) -> User:
    """Установить часовой пояс пользователя (с проверкой IANA-имени)."""
    user.timezone = validate_timezone(timezone)
    session.flush()
    return user
