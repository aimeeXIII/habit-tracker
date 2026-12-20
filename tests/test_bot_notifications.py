"""Тесты доставки напоминаний Telegram-ботом (без сети)."""

from __future__ import annotations

from datetime import date, datetime

import pytest
from fakes import TEST_TOKEN, FakeSession, callback_data_of
from sqlalchemy import func, select

from habit_tracker.bot.main import create_bot
from habit_tracker.bot.notifications import create_scheduler, dispatch_due_notifications
from habit_tracker.db.base import Database
from habit_tracker.db.models import NotificationLog
from habit_tracker.services import habits as habits_service
from habit_tracker.services import users as users_service

NOW = datetime(2026, 3, 10, 9, 0, 20)  # вторник, 09:00:20 UTC


@pytest.fixture()
def db(tmp_path):
    database = Database(f"sqlite:///{(tmp_path / 'notif.db').as_posix()}")
    database.create_all()
    yield database
    database.dispose()


def seed(db: Database, telegram_id: int = 555, timezone: str = "UTC", **habit_kwargs) -> int:
    with db.session() as session:
        user = users_service.get_or_create_telegram_user(
            session, telegram_id, f"user{telegram_id}", timezone=timezone
        )
        kwargs = {
            "days_of_week": list(range(7)),
            "reminder_times": ["09:00"],
            "start_date": date(2026, 3, 1),
        }
        kwargs.update(habit_kwargs)
        name = kwargs.pop("name", "Читать")
        habit = habits_service.create_habit(session, user, name, **kwargs)
        return habit.id


async def test_dispatch_sends_and_logs(db):
    habit_id = seed(db)
    fake = FakeSession()
    bot = create_bot(TEST_TOKEN, session=fake)

    results = await dispatch_due_notifications(bot, db, now_utc=NOW)
    assert len(results) == 1
    assert results[0].status == "sent"

    sends = [request for request in fake.requests if type(request).__name__ == "SendMessage"]
    assert len(sends) == 1
    sent = sends[0]
    assert sent.chat_id == 555
    assert "Читать" in (sent.text or "")
    assert "Напоминание" in (sent.text or "")
    assert f"notif:done:{habit_id}:2026-03-10" in callback_data_of(sent.reply_markup)

    with db.session() as session:
        log = session.scalars(select(NotificationLog)).one()
        assert log.status == "sent"
        assert log.channel == "telegram"
        assert log.sent_on == date(2026, 3, 10)
    await bot.session.close()


async def test_dispatch_is_idempotent(db):
    seed(db)
    fake = FakeSession()
    bot = create_bot(TEST_TOKEN, session=fake)

    await dispatch_due_notifications(bot, db, now_utc=NOW)
    results = await dispatch_due_notifications(bot, db, now_utc=NOW)
    assert results == []
    sends = [request for request in fake.requests if type(request).__name__ == "SendMessage"]
    assert len(sends) == 1
    await bot.session.close()


async def test_dispatch_failure_recorded_and_isolated(db):
    seed(db, name="Первая")
    seed(db, name="Вторая")
    fake = FakeSession()
    fake.fail = (
        lambda method: type(method).__name__ == "SendMessage"
        and "Первая" in (getattr(method, "text", "") or "")
    )
    bot = create_bot(TEST_TOKEN, session=fake)

    results = await dispatch_due_notifications(bot, db, now_utc=NOW)
    statuses = {result.due.habit_name: result.status for result in results}
    assert statuses == {"Первая": "failed", "Вторая": "sent"}
    failed = next(result for result in results if result.status == "failed")
    assert "FakeSession" in (failed.error or "")

    with db.session() as session:
        by_name = dict(
            session.execute(
                select(NotificationLog.habit_id, NotificationLog.status)
            ).all()
        )
        assert set(by_name.values()) == {"sent", "failed"}
        assert session.scalar(select(func.count()).select_from(NotificationLog)) == 2
    await bot.session.close()


async def test_dispatch_skips_local_user_and_other_time(db):
    # локальный пользователь (CLI) — бот ему ничего не шлёт
    with db.session() as session:
        local = users_service.get_or_create_local_user(session, timezone="UTC")
        habits_service.create_habit(
            session,
            local,
            "Локальная",
            days_of_week=list(range(7)),
            reminder_times=["09:00"],
            start_date=date(2026, 3, 1),
        )
    # телеграм-пользователь, но напоминание в другое время
    seed(db, name="Другое время", reminder_times=["20:00"])

    fake = FakeSession()
    bot = create_bot(TEST_TOKEN, session=fake)
    results = await dispatch_due_notifications(bot, db, now_utc=NOW)
    assert results == []
    assert fake.requests == []
    await bot.session.close()


async def test_scheduler_job_registered(db):
    fake = FakeSession()
    bot = create_bot(TEST_TOKEN, session=fake)
    scheduler = create_scheduler(bot, db, 15)
    job = scheduler.get_job("due-notifications")
    assert job is not None
    assert job.trigger.interval.total_seconds() == 15
    # первый тик — сразу после старта, чтобы не пропустить текущую минуту
    assert job.next_run_time is not None
    assert job.next_run_time.year >= 2026
    await bot.session.close()
