"""Тесты «😴 Отложить» и «⏭ Пропустить сегодня» (сервисный уровень)."""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import func, select

from habit_tracker.db.models import NotificationLog, Snooze
from habit_tracker.services import completions as completions_service
from habit_tracker.services import habits as habits_service
from habit_tracker.services import notifications as notifications_service
from habit_tracker.services import users as users_service

# 2026-03-10 — вторник.
NOW = datetime(2026, 3, 10, 9, 0, 20)
START = date(2026, 3, 1)


@pytest.fixture()
def tg_user(session):
    user = users_service.get_or_create_telegram_user(session, 555, "tg_user", timezone="UTC")
    session.commit()
    return user


def make_habit(session, user, **kwargs):
    kwargs.setdefault("days_of_week", list(range(7)))
    kwargs.setdefault("reminder_times", ["09:00", "13:00", "18:00"])
    kwargs.setdefault("start_date", START)
    habit = habits_service.create_habit(session, user, kwargs.pop("name", "Вода"), **kwargs)
    session.commit()
    return habit


# ── Пропустить сегодня ──────────────────────────────────────────────────────

def test_skip_today_suppresses_all_remaining_reminders(session, tg_user):
    habit = make_habit(session, tg_user)
    touched = notifications_service.skip_today(session, habit, now_utc=NOW)
    session.commit()
    assert touched == 3

    logs = session.scalars(select(NotificationLog)).all()
    assert len(logs) == 3
    assert {log.status for log in logs} == {"skipped"}
    assert {log.reminder_time for log in logs} == {"09:00", "13:00", "18:00"}

    # больше ни одно напоминание сегодня не сработает
    for hour, minute in ((9, 0), (13, 0), (18, 0)):
        moment = datetime(2026, 3, 10, hour, minute, 10)
        assert notifications_service.get_due_notifications(session, moment) == []

    # на следующий день напоминания снова работают
    next_day = datetime(2026, 3, 11, 9, 0, 10)
    assert len(notifications_service.get_due_notifications(session, next_day)) == 1


def test_skip_today_keeps_already_sent(session, tg_user):
    habit = make_habit(session, tg_user, reminder_times=["09:00", "18:00"])
    due = notifications_service.get_due_notifications(session, NOW)
    assert len(due) == 1
    notifications_service.record_notification(session, due[0], status="sent")
    session.commit()

    touched = notifications_service.skip_today(session, habit, now_utc=NOW)
    session.commit()
    assert touched == 1  # только 18:00

    statuses = dict(
        session.execute(
            select(NotificationLog.reminder_time, NotificationLog.status)
        ).all()
    )
    assert statuses == {"09:00": "sent", "18:00": "skipped"}


def test_skip_today_overrides_failed_attempt(session, tg_user):
    habit = make_habit(session, tg_user, reminder_times=["09:00"])
    due = notifications_service.get_due_notifications(session, NOW)[0]
    notifications_service.record_notification(session, due, status="failed", error="boom")
    session.commit()

    notifications_service.skip_today(session, habit, now_utc=NOW)
    session.commit()
    log = session.scalars(select(NotificationLog)).one()
    assert log.status == "skipped"
    assert log.error is None


def test_skip_today_idempotent(session, tg_user):
    habit = make_habit(session, tg_user, reminder_times=["09:00"])
    notifications_service.skip_today(session, habit, now_utc=NOW)
    notifications_service.skip_today(session, habit, now_utc=NOW)
    session.commit()
    assert session.scalar(select(func.count()).select_from(NotificationLog)) == 1


# ── Отложить (+15 минут) ────────────────────────────────────────────────────

def test_create_snooze_schedules_in_future(session, tg_user):
    habit = make_habit(session, tg_user, reminder_times=["09:00"])
    snooze = notifications_service.create_snooze(session, habit, now_utc=NOW)
    session.commit()
    assert snooze.remind_at == NOW + timedelta(minutes=15)
    assert snooze.sent_at is None

    # сейчас ещё не пора
    assert notifications_service.get_due_snoozes(session, NOW) == []
    # через 15 минут — пора
    due = notifications_service.get_due_snoozes(session, NOW + timedelta(minutes=15))
    assert len(due) == 1
    item = due[0]
    assert item.snooze_id == snooze.id
    assert item.habit_id == habit.id
    assert item.telegram_id == 555
    assert item.channel == "telegram"
    assert item.local_date == date(2026, 3, 10)


def test_snooze_marked_sent_once(session, tg_user):
    habit = make_habit(session, tg_user, reminder_times=["09:00"])
    snooze = notifications_service.create_snooze(session, habit, now_utc=NOW)
    session.commit()

    later = NOW + timedelta(minutes=16)
    notifications_service.mark_snooze_sent(session, snooze.id, now_utc=later)
    session.commit()
    assert session.get(Snooze, snooze.id).sent_at == later
    assert notifications_service.get_due_snoozes(session, later) == []


def test_snooze_skipped_if_done(session, tg_user):
    habit = make_habit(session, tg_user, reminder_times=["09:00"])
    notifications_service.create_snooze(session, habit, now_utc=NOW)
    completions_service.mark_done(session, habit, day=date(2026, 3, 10), today=date(2026, 3, 10))
    session.commit()
    assert notifications_service.get_due_snoozes(session, NOW + timedelta(minutes=20)) == []


def test_snooze_skipped_for_archived_habit(session, tg_user):
    habit = make_habit(session, tg_user, reminder_times=["09:00"])
    notifications_service.create_snooze(session, habit, now_utc=NOW)
    habits_service.set_active(session, habit, False)
    session.commit()
    assert notifications_service.get_due_snoozes(session, NOW + timedelta(minutes=20)) == []


def test_snooze_channel_filter(session, tg_user):
    habit = make_habit(session, tg_user, reminder_times=["09:00"])
    notifications_service.create_snooze(session, habit, now_utc=NOW)
    session.commit()
    later = NOW + timedelta(minutes=16)
    assert notifications_service.get_due_snoozes(session, later, channels=("cli",)) == []
    assert len(notifications_service.get_due_snoozes(session, later, channels=("telegram",))) == 1


def test_snooze_custom_delay(session, tg_user):
    habit = make_habit(session, tg_user, reminder_times=["09:00"])
    snooze = notifications_service.create_snooze(session, habit, minutes=30, now_utc=NOW)
    assert snooze.remind_at == NOW + timedelta(minutes=30)
