"""Тесты сервиса отметок о выполнении."""

from __future__ import annotations

from datetime import date

import pytest

from habit_tracker.errors import ValidationError
from habit_tracker.services import completions as completions_service
from habit_tracker.utils.time import local_today


def test_mark_done_creates_and_is_idempotent(session, make_habit):
    habit = make_habit(start_date=date(2026, 1, 1))
    day = date(2026, 1, 10)

    completion, created = completions_service.mark_done(session, habit, day=day, note="  молодец  ")
    assert created is True
    assert completion.completed_on == day
    assert completion.note == "молодец"

    again, created_again = completions_service.mark_done(session, habit, day=day)
    assert created_again is False
    assert again.id == completion.id


def test_mark_done_empty_note_becomes_none(session, make_habit):
    habit = make_habit()
    completion, _ = completions_service.mark_done(session, habit, day=date(2026, 1, 10), note="   ")
    assert completion.note is None


def test_mark_done_rejects_future_and_before_start(session, make_habit):
    habit = make_habit(start_date=date(2026, 1, 10))
    today = date(2026, 1, 15)

    with pytest.raises(ValidationError):
        completions_service.mark_done(session, habit, day=date(2026, 1, 16), today=today)
    with pytest.raises(ValidationError):
        completions_service.mark_done(session, habit, day=date(2026, 1, 9), today=today)


def test_mark_done_rejects_long_note(session, make_habit):
    habit = make_habit()
    with pytest.raises(ValidationError):
        completions_service.mark_done(session, habit, day=date(2026, 1, 10), note="x" * 301)


def test_mark_done_allows_off_schedule_day(session, make_habit):
    # Привычка только по понедельникам (0), отмечаем в среду (2)
    habit = make_habit(days_of_week=[0])
    completion, created = completions_service.mark_done(session, habit, day=date(2026, 1, 7))
    assert created is True
    assert completion.completed_on == date(2026, 1, 7)


def test_unmark_done(session, make_habit):
    habit = make_habit()
    day = date(2026, 1, 10)
    completions_service.mark_done(session, habit, day=day)

    assert completions_service.unmark_done(session, habit, day=day) is True
    assert completions_service.unmark_done(session, habit, day=day) is False
    assert completions_service.get_completion(session, habit.id, day) is None


def test_toggle_done(session, make_habit):
    habit = make_habit()
    day = date(2026, 1, 10)

    now_done, completion = completions_service.toggle_done(session, habit, day=day)
    assert now_done is True
    assert completion is not None

    now_done, completion = completions_service.toggle_done(session, habit, day=day)
    assert now_done is False
    assert completion is None
    assert completions_service.get_completion(session, habit.id, day) is None


def test_mark_done_default_day_is_user_today(session, make_habit):
    habit = make_habit(start_date=date(2025, 1, 1))
    completion, created = completions_service.mark_done(session, habit)
    assert created is True
    assert completion.completed_on == local_today("UTC")


def test_done_dates_and_range(session, make_habit):
    habit = make_habit()
    for day in (date(2026, 1, 1), date(2026, 1, 5), date(2026, 1, 10)):
        completions_service.mark_done(session, habit, day=day)

    all_dates = completions_service.done_dates(session, habit.id)
    assert all_dates == {date(2026, 1, 1), date(2026, 1, 5), date(2026, 1, 10)}

    ranged = completions_service.done_dates(
        session, habit.id, start=date(2026, 1, 2), end=date(2026, 1, 9)
    )
    assert ranged == {date(2026, 1, 5)}


def test_list_completions_order_and_limit(session, make_habit):
    habit = make_habit()
    for day in (date(2026, 1, 1), date(2026, 1, 3), date(2026, 1, 2)):
        completions_service.mark_done(session, habit, day=day)

    recent = completions_service.list_completions(session, habit.id, limit=2)
    assert [c.completed_on for c in recent] == [date(2026, 1, 3), date(2026, 1, 2)]
