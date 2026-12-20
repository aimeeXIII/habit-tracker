"""Общие фикстуры тестов."""

from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from habit_tracker.db import models  # noqa: F401  # регистрация моделей
from habit_tracker.db.base import Base
from habit_tracker.services import habits as habits_service
from habit_tracker.services import users as users_service

# Фиксированная «старая» дата старта, чтобы тесты не зависели от календаря.
DEFAULT_START = date(2025, 1, 1)


@pytest.fixture()
def engine():
    """In-memory SQLite с включёнными внешними ключами и StaticPool."""
    eng = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )

    @event.listens_for(eng, "connect")
    def _enable_fk(dbapi_connection, _record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(eng)
    yield eng
    eng.dispose()


@pytest.fixture()
def session(engine):
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    db_session = factory()
    yield db_session
    db_session.close()


@pytest.fixture()
def user(session):
    """Telegram-пользователь с часовым поясом UTC."""
    usr = users_service.get_or_create_telegram_user(session, 1001, "tester", timezone="UTC")
    session.commit()
    return usr


@pytest.fixture()
def make_habit(session, user):
    """Фабрика привычек с разумными значениями по умолчанию."""

    def _make(name: str = "Читать", **kwargs):
        kwargs.setdefault("days_of_week", list(range(7)))
        kwargs.setdefault("reminder_times", [])
        kwargs.setdefault("start_date", DEFAULT_START)
        habit = habits_service.create_habit(session, user, name, **kwargs)
        session.commit()
        return habit

    return _make
