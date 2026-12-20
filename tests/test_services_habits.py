"""Тесты сервисов пользователей и привычек."""

from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy import func, select

from habit_tracker.db.models import Completion, NotificationLog
from habit_tracker.errors import ConflictError, NotFoundError, ValidationError
from habit_tracker.services import habits as habits_service
from habit_tracker.services import users as users_service

# ── Пользователи ────────────────────────────────────────────────────────────

def test_local_user_created_once(session):
    first = users_service.get_or_create_local_user(session, timezone="UTC")
    second = users_service.get_or_create_local_user(session, timezone="UTC")
    assert first.id == second.id
    assert first.telegram_id is None
    assert first.timezone == "UTC"


def test_telegram_user_created_and_username_updated(session):
    created = users_service.get_or_create_telegram_user(session, 777, "old_name", timezone="UTC")
    assert created.telegram_id == 777
    assert created.username == "old_name"

    again = users_service.get_or_create_telegram_user(session, 777, "new_name")
    assert again.id == created.id
    assert again.username == "new_name"
    assert again.timezone == "UTC"


def test_set_timezone_validates(session, user):
    users_service.set_timezone(session, user, "Asia/Novosibirsk")
    assert user.timezone == "Asia/Novosibirsk"
    with pytest.raises(ValidationError):
        users_service.set_timezone(session, user, "Nowhere/Land")


# ── Создание привычек ───────────────────────────────────────────────────────

def test_create_habit_defaults(session, user):
    habit = habits_service.create_habit(session, user, "  Читать  ", start_date=date(2026, 1, 5))
    assert habit.id is not None
    assert habit.name == "Читать"
    assert habit.emoji == "🎯"
    assert habit.days_of_week == [0, 1, 2, 3, 4, 5, 6]
    assert habit.reminder_times == []
    assert habit.is_active is True
    assert habit.archived_at is None
    assert habit.start_date == date(2026, 1, 5)
    assert habit.description is None


def test_create_habit_custom_fields(session, user):
    habit = habits_service.create_habit(
        session,
        user,
        "Бег",
        description="  Утренняя пробежка  ",
        days_of_week=[4, 0, 2],
        reminder_times=["20:00", "9:00"],
        emoji="🏃",
        start_date=date(2026, 1, 5),
    )
    assert habit.description == "Утренняя пробежка"
    assert habit.days_of_week == [0, 2, 4]
    assert habit.reminder_times == ["09:00", "20:00"]
    assert habit.emoji == "🏃"


def test_create_habit_start_date_defaults_to_user_today(session, user):
    habit = habits_service.create_habit(session, user, "Вода")
    from habit_tracker.utils.time import local_today

    assert habit.start_date == local_today("UTC")
    assert habit.id is not None


def test_create_habit_trims_emoji_and_description(session, user):
    habit = habits_service.create_habit(
        session,
        user,
        "Медитация",
        description="   ",
        emoji="-",
        start_date=date(2026, 1, 5),
    )
    assert habit.emoji == "🎯"
    assert habit.description is None


@pytest.mark.parametrize("name", ["", "   ", "x" * 101])
def test_create_habit_invalid_name(session, user, name):
    with pytest.raises(ValidationError):
        habits_service.create_habit(session, user, name, start_date=date(2026, 1, 5))


def test_create_habit_invalid_fields(session, user):
    with pytest.raises(ValidationError):
        habits_service.create_habit(
            session, user, "X", days_of_week=[], start_date=date(2026, 1, 5)
        )
    with pytest.raises(ValidationError):
        habits_service.create_habit(
            session, user, "X", reminder_times=["25:00"], start_date=date(2026, 1, 5)
        )
    with pytest.raises(ValidationError):
        habits_service.create_habit(
            session, user, "X", description="d" * 501, start_date=date(2026, 1, 5)
        )
    with pytest.raises(ValidationError):
        habits_service.create_habit(
            session, user, "X", emoji="e" * 17, start_date=date(2026, 1, 5)
        )


def test_create_duplicate_active_name_conflict(session, user):
    habits_service.create_habit(session, user, "Читать", start_date=date(2026, 1, 5))
    with pytest.raises(ConflictError):
        habits_service.create_habit(session, user, " читать ", start_date=date(2026, 1, 5))


def test_archived_name_can_be_reused(session, user):
    first = habits_service.create_habit(session, user, "Читать", start_date=date(2026, 1, 5))
    habits_service.set_active(session, first, False)
    second = habits_service.create_habit(session, user, "Читать", start_date=date(2026, 1, 5))
    assert second.id != first.id


# ── Чтение и списки ─────────────────────────────────────────────────────────

def test_get_habit_errors(session, user):
    with pytest.raises(NotFoundError):
        habits_service.get_habit(session, user, 999)

    other = users_service.get_or_create_telegram_user(session, 2002, "other", timezone="UTC")
    foreign = habits_service.create_habit(session, other, "Чужая", start_date=date(2026, 1, 5))
    with pytest.raises(NotFoundError):
        habits_service.get_habit(session, user, foreign.id)


def test_list_habits_filters_and_order(session, user):
    first = habits_service.create_habit(session, user, "Первая", start_date=date(2026, 1, 5))
    second = habits_service.create_habit(session, user, "Вторая", start_date=date(2026, 1, 5))
    habits_service.set_active(session, first, False)

    active = habits_service.list_habits(session, user)
    assert [h.id for h in active] == [second.id]

    all_habits = habits_service.list_habits(session, user, include_archived=True)
    assert [h.id for h in all_habits] == [second.id, first.id]  # активные первыми

    with pytest.raises(NotFoundError):
        habits_service.get_habit(session, user, first.id, include_archived=False)


# ── Обновление, архив, удаление ─────────────────────────────────────────────

def test_update_habit(session, user):
    habit = habits_service.create_habit(
        session,
        user,
        "Читать",
        description="Старое",
        days_of_week=[0, 1],
        reminder_times=["09:00"],
        start_date=date(2026, 1, 5),
    )
    habits_service.update_habit(
        session,
        habit,
        name="Читать книги",
        description="",
        days_of_week=[5, 6],
        reminder_times=["20:15"],
        emoji="📚",
    )
    assert habit.name == "Читать книги"
    assert habit.description is None
    assert habit.days_of_week == [5, 6]
    assert habit.reminder_times == ["20:15"]
    assert habit.emoji == "📚"


def test_update_habit_same_name_allowed(session, user):
    habit = habits_service.create_habit(session, user, "Читать", start_date=date(2026, 1, 5))
    habits_service.update_habit(session, habit, name="Читать")
    assert habit.name == "Читать"


def test_update_habit_conflict_with_other(session, user):
    habits_service.create_habit(session, user, "Читать", start_date=date(2026, 1, 5))
    other = habits_service.create_habit(session, user, "Бег", start_date=date(2026, 1, 5))
    with pytest.raises(ConflictError):
        habits_service.update_habit(session, other, name="ЧИТАТЬ")


def test_update_habit_validates_values(session, user):
    habit = habits_service.create_habit(session, user, "Читать", start_date=date(2026, 1, 5))
    with pytest.raises(ValidationError):
        habits_service.update_habit(session, habit, days_of_week=[])
    with pytest.raises(ValidationError):
        habits_service.update_habit(session, habit, name=" ")


def test_archive_and_restore(session, user):
    habit = habits_service.create_habit(session, user, "Читать", start_date=date(2026, 1, 5))
    habits_service.set_active(session, habit, False)
    assert habit.is_active is False
    assert habit.archived_at is not None

    habits_service.set_active(session, habit, True)
    assert habit.is_active is True
    assert habit.archived_at is None


def test_restore_conflicts_with_new_active_habit(session, user):
    old = habits_service.create_habit(session, user, "Читать", start_date=date(2026, 1, 5))
    habits_service.set_active(session, old, False)
    # пока старая в архиве, пользователь создал новую с тем же названием
    fresh = habits_service.create_habit(session, user, "читать", start_date=date(2026, 1, 5))
    with pytest.raises(ConflictError):
        habits_service.set_active(session, old, True)
    assert old.is_active is False

    # переименовали — восстановление снова возможно
    habits_service.update_habit(session, old, name="Читать (старая)")
    habits_service.set_active(session, old, True)
    assert old.is_active is True
    assert fresh.is_active is True


def test_delete_habit_cascades(session, user):
    habit = habits_service.create_habit(session, user, "Читать", start_date=date(2026, 1, 5))
    session.add(Completion(habit_id=habit.id, completed_on=date(2026, 1, 5)))
    session.add(
        NotificationLog(
            habit_id=habit.id,
            reminder_time="09:00",
            sent_on=date(2026, 1, 5),
            channel="cli",
        )
    )
    session.flush()

    habits_service.delete_habit(session, habit)
    session.flush()

    assert session.scalar(select(func.count()).select_from(Completion)) == 0
    assert session.scalar(select(func.count()).select_from(NotificationLog)) == 0
    assert habits_service.list_habits(session, user, include_archived=True) == []
