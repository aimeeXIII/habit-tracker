"""Тесты сервиса напоминаний и шага планировщика."""

from __future__ import annotations

from datetime import date, datetime, timezone

import pytest
from sqlalchemy import func, select

from habit_tracker.db.models import NotificationLog
from habit_tracker.scheduler import process_due
from habit_tracker.services import completions as completions_service
from habit_tracker.services import habits as habits_service
from habit_tracker.services import notifications as notifications_service
from habit_tracker.services import users as users_service

# 2026-03-10 — вторник, 2026-03-09 — понедельник.
NOW_TUE_0900 = datetime(2026, 3, 10, 9, 0, 30)
NOW_MON_0900 = datetime(2026, 3, 9, 9, 0, 0)
START = date(2026, 3, 1)


@pytest.fixture()
def tg_user(session):
    user = users_service.get_or_create_telegram_user(session, 555, "tg_user", timezone="UTC")
    session.commit()
    return user


def make_habit(session, user, **kwargs):
    kwargs.setdefault("days_of_week", list(range(7)))
    kwargs.setdefault("reminder_times", ["09:00"])
    kwargs.setdefault("start_date", START)
    name = kwargs.pop("name", "Привычка")
    habit = habits_service.create_habit(session, user, name, **kwargs)
    session.commit()
    return habit


def due_for(session, moment=NOW_TUE_0900, channels=notifications_service.ALL_CHANNELS):
    return notifications_service.get_due_notifications(session, moment, channels=channels)


# ── Поиск сработавших напоминаний ───────────────────────────────────────────

def test_due_notification_found(session, tg_user):
    habit = make_habit(session, tg_user, name="Читать", emoji="📚")
    due = due_for(session)
    assert len(due) == 1
    item = due[0]
    assert item.habit_id == habit.id
    assert item.user_id == tg_user.id
    assert item.telegram_id == 555
    assert item.channel == "telegram"
    assert item.habit_name == "Читать"
    assert item.emoji == "📚"
    assert item.reminder_time == "09:00"
    assert item.local_date == date(2026, 3, 10)
    assert item.timezone == "UTC"


def test_channel_filter(session, tg_user):
    make_habit(session, tg_user)
    assert due_for(session, channels=("cli",)) == []
    assert len(due_for(session, channels=("telegram",))) == 1


def test_wrong_time_not_due(session, tg_user):
    make_habit(session, tg_user)
    assert due_for(session, moment=datetime(2026, 3, 10, 9, 1, 0)) == []
    assert due_for(session, moment=datetime(2026, 3, 10, 8, 59, 0)) == []
    assert due_for(session, moment=datetime(2026, 3, 10, 21, 0, 0)) == []


def test_multiple_reminder_times(session, tg_user):
    make_habit(session, tg_user, reminder_times=["09:00", "20:00"])
    assert len(due_for(session, moment=datetime(2026, 3, 10, 9, 0))) == 1
    assert len(due_for(session, moment=datetime(2026, 3, 10, 20, 0))) == 1
    due_20 = due_for(session, moment=datetime(2026, 3, 10, 20, 0))[0]
    assert due_20.reminder_time == "20:00"


def test_done_today_not_due(session, tg_user):
    habit = make_habit(session, tg_user)
    completions_service.mark_done(session, habit, day=date(2026, 3, 10), today=date(2026, 3, 10))
    session.commit()
    assert due_for(session) == []


def test_done_yesterday_still_due_today(session, tg_user):
    habit = make_habit(session, tg_user)
    completions_service.mark_done(session, habit, day=date(2026, 3, 9), today=date(2026, 3, 10))
    session.commit()
    assert len(due_for(session)) == 1


def test_sent_log_prevents_duplicate(session, tg_user):
    make_habit(session, tg_user)
    due = due_for(session)[0]
    notifications_service.record_notification(session, due, status="sent")
    session.commit()
    assert due_for(session) == []


def test_failed_log_allows_retry(session, tg_user):
    make_habit(session, tg_user)
    due = due_for(session)[0]
    notifications_service.record_notification(session, due, status="failed", error="timeout")
    session.commit()
    assert len(due_for(session)) == 1


def test_inactive_habit_not_due(session, tg_user):
    habit = make_habit(session, tg_user)
    habits_service.set_active(session, habit, False)
    session.commit()
    assert due_for(session) == []


def test_unscheduled_day_not_due(session, tg_user):
    make_habit(session, tg_user, days_of_week=[0])  # только понедельник
    assert due_for(session, moment=NOW_TUE_0900) == []
    assert len(due_for(session, moment=NOW_MON_0900)) == 1


def test_habit_without_reminders_not_due(session, tg_user):
    make_habit(session, tg_user, reminder_times=[])
    assert due_for(session) == []


def test_local_user_goes_to_cli_channel(session):
    local = users_service.get_or_create_local_user(session, timezone="UTC")
    session.commit()
    make_habit(session, local, name="Локальная")
    assert due_for(session, channels=("telegram",)) == []
    due = due_for(session, channels=("cli",))
    assert len(due) == 1
    assert due[0].channel == "cli"
    assert due[0].telegram_id is None


def test_timezone_conversion(session):
    msk_user = users_service.get_or_create_telegram_user(
        session, 556, "msk_user", timezone="Europe/Moscow"
    )
    session.commit()
    make_habit(session, msk_user, reminder_times=["09:00"])
    # 06:00 UTC = 09:00 МСК
    moment = datetime(2026, 3, 10, 6, 0, 10)
    due = due_for(session, moment=moment, channels=("telegram",))
    assert len(due) == 1
    assert due[0].local_date == date(2026, 3, 10)
    assert due[0].reminder_time == "09:00"
    # 09:00 UTC = 12:00 МСК — уже не время напоминания
    assert due_for(session, moment=NOW_TUE_0900, channels=("telegram",)) == []


def test_aware_datetime_accepted(session, tg_user):
    make_habit(session, tg_user)
    aware = datetime(2026, 3, 10, 9, 0, 15, tzinfo=timezone.utc)
    assert len(due_for(session, moment=aware)) == 1


# ── Журнал отправки ─────────────────────────────────────────────────────────

def test_record_notification_idempotent(session, tg_user):
    make_habit(session, tg_user)
    due = due_for(session)[0]

    log = notifications_service.record_notification(session, due, status="sent")
    session.commit()
    assert log.status == "sent"
    assert log.channel == "telegram"
    assert log.reminder_time == "09:00"
    assert log.sent_on == date(2026, 3, 10)

    updated = notifications_service.record_notification(
        session, due, status="failed", error="x" * 2000
    )
    session.commit()
    assert updated.id == log.id
    assert updated.status == "failed"
    assert len(updated.error or "") == notifications_service.MAX_ERROR_LENGTH
    assert session.scalar(select(func.count()).select_from(NotificationLog)) == 1


# ── Шаг планировщика (CLI) ──────────────────────────────────────────────────

def test_process_due_sends_and_logs(session, tg_user):
    make_habit(session, tg_user, name="Первая")
    make_habit(session, tg_user, name="Вторая")
    sender = lambda due: sent.append(due.habit_name)  # noqa: E731
    sent: list[str] = []

    results = process_due(session, NOW_TUE_0900, channel="telegram", sender=sender)
    assert sorted(sent) == ["Вторая", "Первая"]
    assert [r.status for r in results] == ["sent", "sent"]
    assert session.scalar(select(func.count()).select_from(NotificationLog)) == 2

    # повторный тик — напоминания уже отправлены
    assert process_due(session, NOW_TUE_0900, channel="telegram", sender=sender) == []
    assert len(sent) == 2


def test_process_due_isolates_failures(session, tg_user):
    first = make_habit(session, tg_user, name="Сломанная")
    make_habit(session, tg_user, name="Рабочая")
    sent: list[str] = []

    def sender(due):
        if due.habit_id == first.id:
            raise RuntimeError("Telegram недоступен")
        sent.append(due.habit_name)

    results = process_due(session, NOW_TUE_0900, channel="telegram", sender=sender)
    statuses = {r.due.habit_name: r.status for r in results}
    assert statuses == {"Сломанная": "failed", "Рабочая": "sent"}
    assert sent == ["Рабочая"]
    failed = next(r for r in results if r.status == "failed")
    assert "Telegram недоступен" in (failed.error or "")

    statuses_db = set(session.scalars(select(NotificationLog.status)).all())
    assert statuses_db == {"sent", "failed"}


def test_process_due_failed_can_be_retried(session, tg_user):
    make_habit(session, tg_user, name="Повтор")

    def broken(due):
        raise ConnectionError("нет сети")

    results = process_due(session, NOW_TUE_0900, channel="cli", sender=lambda due: None)
    assert results == []  # канал не совпадает: пользователь телеграмный

    first = process_due(session, NOW_TUE_0900, channel="telegram", sender=broken)
    assert first[0].status == "failed"

    second = process_due(session, NOW_TUE_0900, channel="telegram", sender=lambda due: None)
    assert second[0].status == "sent"

    logs = session.scalars(select(NotificationLog)).all()
    assert len(logs) == 1
    assert logs[0].status == "sent"
    assert logs[0].error is None
