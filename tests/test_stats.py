"""Тесты аналитики: серии, процент выполнения, сводка."""

from __future__ import annotations

from datetime import date, timedelta

from habit_tracker.services import completions as completions_service
from habit_tracker.services import habits as habits_service
from habit_tracker.services import stats as stats_service
from habit_tracker.services import users as users_service
from habit_tracker.services.stats import DayCell, build_habit_stats

# Даты-опоры: 2026-01-05 — понедельник, 2026-01-10 — суббота, 2026-01-12 — понедельник.
MON = date(2026, 1, 5)
SAT = date(2026, 1, 10)
NEXT_MON = date(2026, 1, 12)


def add_done(session, habit, *days: date) -> None:
    today = max(days)
    for day in days:
        completions_service.mark_done(session, habit, day=day, today=today)
    session.commit()


# ── Чистые расчёты ──────────────────────────────────────────────────────────

def test_current_streak_simple(make_habit):
    habit = make_habit(start_date=date(2026, 1, 1))
    done = {date(2026, 1, 8), date(2026, 1, 9), date(2026, 1, 10)}
    assert stats_service.current_streak(habit, done, today=date(2026, 1, 10)) == 3
    assert stats_service.longest_streak(habit, done, today=date(2026, 1, 10)) == 3
    assert stats_service.completion_rate(habit, done, today=date(2026, 1, 10)) == 30


def test_current_streak_breaks_on_gap(make_habit):
    habit = make_habit(start_date=date(2026, 1, 1))
    done = {
        date(2026, 1, 1), date(2026, 1, 2), date(2026, 1, 3),
        date(2026, 1, 6), date(2026, 1, 7),
    }
    today = date(2026, 1, 7)
    assert stats_service.current_streak(habit, done, today) == 2
    assert stats_service.longest_streak(habit, done, today) == 3
    assert stats_service.completion_rate(habit, done, today) == 71  # 5 из 7 → 71.43 → 71


def test_current_streak_grace_for_today(make_habit):
    habit = make_habit(start_date=date(2026, 1, 1))
    done = {date(2026, 1, 8), date(2026, 1, 9)}
    today = date(2026, 1, 10)  # сегодня ещё не отмечено — серия не обрывается
    assert stats_service.current_streak(habit, done, today) == 2
    assert stats_service.longest_streak(habit, done, today) == 2
    assert stats_service.completion_rate(habit, done, today) == 20  # 2 из 10


def test_weekday_habit_skips_days_off(make_habit):
    habit = make_habit(days_of_week=[0, 1, 2, 3, 4], start_date=MON)
    done = {date(2026, 1, 9)}  # пятница
    today = NEXT_MON  # понедельник, ещё не отмечен
    assert stats_service.current_streak(habit, done, today) == 1
    assert stats_service.longest_streak(habit, done, today) == 1
    # запланировано: 5 дней первой недели (5–9) + понедельник 12 = 6; выполнено 1
    assert stats_service.completion_rate(habit, done, today) == 17


def test_weekday_habit_streak_continues_across_weekend(make_habit):
    habit = make_habit(days_of_week=[0, 1, 2, 3, 4], start_date=MON)
    done = {date(2026, 1, 9), NEXT_MON}
    assert stats_service.current_streak(habit, done, today=NEXT_MON) == 2
    assert stats_service.longest_streak(habit, done, today=NEXT_MON) == 2


def test_no_completions(make_habit):
    habit = make_habit(start_date=date(2026, 1, 1))
    today = date(2026, 1, 10)
    assert stats_service.current_streak(habit, set(), today) == 0
    assert stats_service.longest_streak(habit, set(), today) == 0
    assert stats_service.completion_rate(habit, set(), today) == 0


def test_days_before_start_are_ignored(make_habit):
    habit = make_habit(start_date=MON)  # старт в понедельник
    done = {date(2025, 12, 31), date(2026, 1, 4)}  # до старта
    assert stats_service.current_streak(habit, done, today=MON) == 0
    assert stats_service.longest_streak(habit, done, today=MON) == 0
    assert stats_service.completion_rate(habit, done, today=MON) == 0


def test_longest_streak_history(make_habit):
    habit = make_habit(start_date=date(2026, 1, 1))
    done = {
        date(2026, 1, 1), date(2026, 1, 2), date(2026, 1, 3),
        date(2026, 1, 4), date(2026, 1, 5),
        date(2026, 1, 9), date(2026, 1, 10),
    }
    today = date(2026, 1, 10)
    assert stats_service.longest_streak(habit, done, today) == 5
    assert stats_service.current_streak(habit, done, today) == 2


def test_completion_rate_started_today(make_habit):
    today = date(2026, 1, 10)
    habit = make_habit(start_date=today)
    assert stats_service.completion_rate(habit, set(), today) == 0
    assert stats_service.completion_rate(habit, {today}, today) == 100


def test_week_cells_window(make_habit):
    habit = make_habit(start_date=date(2026, 1, 8))
    done = {date(2026, 1, 9)}
    cells = stats_service.week_cells(habit, done, today=SAT, days=7)
    assert len(cells) == 7
    assert cells[0].day == date(2026, 1, 4)
    assert cells[-1].day == SAT
    by_day = {cell.day: cell for cell in cells}
    # до старта привычки дни не считаются запланированными
    assert by_day[date(2026, 1, 7)] == DayCell(date(2026, 1, 7), scheduled=False, done=False)
    assert by_day[date(2026, 1, 8)] == DayCell(date(2026, 1, 8), scheduled=True, done=False)
    assert by_day[date(2026, 1, 9)] == DayCell(date(2026, 1, 9), scheduled=True, done=True)
    assert by_day[SAT] == DayCell(SAT, scheduled=True, done=False)


def test_week_cells_weekday_habit(make_habit):
    habit = make_habit(days_of_week=[0, 1, 2, 3, 4], start_date=MON)
    cells = stats_service.week_cells(habit, set(), today=NEXT_MON, days=7)
    scheduled_days = [c.day.weekday() for c in cells if c.scheduled]
    # только будни: вт-пт прошлой недели + понедельник
    assert scheduled_days == [1, 2, 3, 4, 0]
    assert cells[-1].scheduled is True


# ── HabitStats и сводка ─────────────────────────────────────────────────────

def test_build_habit_stats_fields(make_habit):
    habit = make_habit(
        name="Пить воду",
        emoji="💧",
        description="2 литра",
        days_of_week=[0, 2, 4],
        reminder_times=["09:00", "18:00"],
        start_date=MON,
    )
    done = {MON, date(2026, 1, 9), NEXT_MON}  # два понедельника и пятница
    item = build_habit_stats(habit, done, today=NEXT_MON)

    assert item.habit_id == habit.id
    assert item.name == "Пить воду"
    assert item.emoji == "💧"
    assert item.description == "2 литра"
    assert item.days_of_week == (0, 2, 4)
    assert item.reminder_times == ("09:00", "18:00")
    assert item.is_active is True
    assert item.start_date == MON
    assert item.total_completions == 3
    assert item.current_streak == 2  # пт (9-е) и пн (12-е)
    assert item.longest_streak == 2
    assert item.scheduled_today is True
    assert item.done_today is True
    assert len(item.week_cells) == 7


def test_habit_stats_uses_db(session, make_habit):
    habit = make_habit(start_date=date(2026, 1, 1))
    add_done(session, habit, date(2026, 1, 8), date(2026, 1, 9), date(2026, 1, 10))

    item = stats_service.habit_stats(session, habit, today=SAT)
    assert item.current_streak == 3
    assert item.total_completions == 3
    assert item.done_today is True
    assert item.scheduled_today is True


def test_overview(session, user, make_habit):
    daily = make_habit(name="Читать", start_date=MON)
    weekday = make_habit(name="Бег", days_of_week=[0, 1, 2, 3, 4], start_date=MON)
    add_done(
        session,
        daily,
        date(2026, 1, 8), date(2026, 1, 9), SAT,
    )
    add_done(session, weekday, date(2026, 1, 8), date(2026, 1, 9))

    overview = stats_service.overview(session, user, today=SAT)
    assert overview.today == SAT
    assert overview.active_habits == 2
    assert len(overview.habits) == 2
    # в субботу запланирована только daily-привычка, и она выполнена
    assert overview.scheduled_today == 1
    assert overview.done_today == 1
    # окно 7 дней: 4–10 января; до старта (5-е) дни не считаются
    # daily: 6 запланированных (5..10), 3 выполненных
    # weekday: 5 запланированных (5..9), 2 выполненных
    assert overview.week_scheduled == 11
    assert overview.week_done == 5
    assert overview.week_rate == 45
    assert overview.best_current_streak == 3
    assert overview.best_streak_habit == "Читать"

    by_name = {item.name: item for item in overview.habits}
    assert by_name["Читать"].done_today is True
    assert by_name["Бег"].scheduled_today is False
    assert by_name["Бег"].current_streak == 2
    assert daily.id in {item.habit_id for item in overview.habits}


def test_overview_skips_archived_habits(session, user, make_habit):
    active = make_habit(name="Активная", start_date=MON)
    archived = make_habit(name="Архивная", start_date=MON)
    habits_service.set_active(session, archived, False)
    session.commit()

    overview = stats_service.overview(session, user, today=SAT)
    assert overview.active_habits == 1
    assert overview.habits[0].habit_id == active.id


def test_overview_empty(session, user):
    overview = stats_service.overview(session, user, today=SAT)
    assert overview.active_habits == 0
    assert overview.habits == ()
    assert overview.scheduled_today == 0
    assert overview.done_today == 0
    assert overview.week_rate == 0
    assert overview.best_streak_habit is None
    assert overview.best_current_streak == 0


def test_overview_other_user_isolated(session, user, make_habit):
    make_habit(start_date=MON)
    other = users_service.get_or_create_telegram_user(session, 9999, "stranger", timezone="UTC")
    habits_service.create_habit(session, other, "Своя", start_date=MON)
    session.commit()

    overview = stats_service.overview(session, user, today=SAT)
    assert overview.active_habits == 1
    assert overview.habits[0].name == "Читать"


def test_week_size_parameter(make_habit):
    habit = make_habit(start_date=date(2026, 1, 1))
    cells = stats_service.week_cells(habit, set(), today=SAT, days=14)
    assert len(cells) == 14
    assert cells[0].day == SAT - timedelta(days=13)
