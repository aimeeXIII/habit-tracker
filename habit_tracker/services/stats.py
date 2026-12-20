"""Аналитика привычек: серии, процент выполнения, сводные показатели.

Правила расчёта (зафиксированы и покрыты тестами):

* Учитываются только запланированные дни (``days_of_week``) начиная с
  ``start_date`` привычки и по сегодняшний локальный день пользователя.
* ``current_streak`` — число подряд выполненных запланированных дней.
  Сегодняшний день даёт «льготу»: если он запланирован, но ещё не отмечен,
  серия не обрывается до конца дня.
* ``longest_streak`` — самая длинная серия за всю историю привычки.
* ``completion_rate`` — процент выполненных запланированных дней за всё время
  существования привычки (0–100, округление до целого).
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from habit_tracker.db.models import Completion, Habit, User
from habit_tracker.services import completions as completions_service
from habit_tracker.services import habits as habits_service
from habit_tracker.utils.time import local_today

DEFAULT_WEEK_SIZE = 7


@dataclass(frozen=True)
class DayCell:
    """Состояние привычки за один день (для «светофорной» полосы)."""

    day: date
    scheduled: bool
    done: bool


@dataclass(frozen=True)
class HabitStats:
    """Полная карточка привычки: свойства + рассчитанная аналитика."""

    habit_id: int
    name: str
    emoji: str
    description: str | None
    days_of_week: tuple[int, ...]
    reminder_times: tuple[str, ...]
    is_active: bool
    start_date: date
    current_streak: int
    longest_streak: int
    completion_rate: int
    total_completions: int
    scheduled_today: bool
    done_today: bool
    week_cells: tuple[DayCell, ...]


@dataclass(frozen=True)
class OverviewStats:
    """Сводка по всем активным привычкам пользователя."""

    today: date
    active_habits: int
    scheduled_today: int
    done_today: int
    week_done: int
    week_scheduled: int
    week_rate: int
    best_current_streak: int
    best_streak_habit: str | None
    habits: tuple[HabitStats, ...]


def _date_range(start: date, end: date):
    day = start
    while day <= end:
        yield day
        day += timedelta(days=1)


def current_streak(habit: Habit, done: set[date], today: date) -> int:
    """Текущая серия выполненных запланированных дней подряд."""
    day = today
    if habit.is_scheduled_on(day) and day not in done:
        day -= timedelta(days=1)  # сегодня ещё не закончилось — серию не обрываем
    streak = 0
    while day >= habit.start_date:
        if habit.is_scheduled_on(day):
            if day in done:
                streak += 1
            else:
                break
        day -= timedelta(days=1)
    return streak


def longest_streak(habit: Habit, done: set[date], today: date) -> int:
    """Самая длинная серия за всю историю привычки."""
    best = 0
    run = 0
    for day in _date_range(habit.start_date, today):
        if not habit.is_scheduled_on(day):
            continue
        if day in done:
            run += 1
            best = max(best, run)
        else:
            run = 0
    return best


def completion_rate(habit: Habit, done: set[date], today: date) -> int:
    """Процент выполненных запланированных дней, 0–100."""
    scheduled = 0
    completed = 0
    for day in _date_range(habit.start_date, today):
        if habit.is_scheduled_on(day):
            scheduled += 1
            if day in done:
                completed += 1
    return round(completed * 100 / scheduled) if scheduled else 0


def week_cells(
    habit: Habit, done: set[date], today: date, days: int = DEFAULT_WEEK_SIZE
) -> tuple[DayCell, ...]:
    """Полоса дней, заканчивающаяся сегодняшним днём."""
    start = today - timedelta(days=days - 1)
    return tuple(
        DayCell(
            day=day,
            scheduled=day >= habit.start_date and habit.is_scheduled_on(day),
            done=day in done,
        )
        for day in _date_range(start, today)
    )


def build_habit_stats(
    habit: Habit,
    done: set[date],
    today: date,
    week_size: int = DEFAULT_WEEK_SIZE,
) -> HabitStats:
    """Собрать HabitStats из ORM-объекта и множества дат выполнения."""
    return HabitStats(
        habit_id=habit.id,
        name=habit.name,
        emoji=habit.emoji,
        description=habit.description,
        days_of_week=tuple(habit.sorted_days()),
        reminder_times=tuple(habit.sorted_times()),
        is_active=habit.is_active,
        start_date=habit.start_date,
        current_streak=current_streak(habit, done, today),
        longest_streak=longest_streak(habit, done, today),
        completion_rate=completion_rate(habit, done, today),
        total_completions=len(done),
        scheduled_today=habit.is_scheduled_on(today),
        done_today=today in done,
        week_cells=week_cells(habit, done, today, days=week_size),
    )


def habit_stats(
    session: Session,
    habit: Habit,
    today: date | None = None,
    week_size: int = DEFAULT_WEEK_SIZE,
) -> HabitStats:
    """Аналитика по одной привычке."""
    current = today or local_today(habit.user.timezone)
    done = completions_service.done_dates(session, habit.id)
    return build_habit_stats(habit, done, current, week_size=week_size)


def overview(
    session: Session,
    user: User,
    today: date | None = None,
    week_size: int = DEFAULT_WEEK_SIZE,
) -> OverviewStats:
    """Сводная аналитика по активным привычкам пользователя."""
    current = today or local_today(user.timezone)
    habits = habits_service.list_habits(session, user)

    rows = session.execute(
        select(Completion.habit_id, Completion.completed_on)
        .join(Habit, Habit.id == Completion.habit_id)
        .where(Habit.user_id == user.id, Habit.is_active.is_(True))
    ).all()
    done_by_habit: dict[int, set[date]] = defaultdict(set)
    for habit_id, day in rows:
        done_by_habit[habit_id].add(day)

    stats = tuple(
        build_habit_stats(habit, done_by_habit.get(habit.id, set()), current, week_size=week_size)
        for habit in habits
    )

    scheduled_today = sum(1 for item in stats if item.scheduled_today)
    done_today = sum(1 for item in stats if item.scheduled_today and item.done_today)
    week_done = sum(1 for item in stats for cell in item.week_cells if cell.scheduled and cell.done)
    week_scheduled = sum(1 for item in stats for cell in item.week_cells if cell.scheduled)

    best = max(stats, key=lambda item: item.current_streak, default=None)
    best_streak = best.current_streak if best is not None else 0
    best_name = best.name if best is not None and best_streak > 0 else None

    return OverviewStats(
        today=current,
        active_habits=len(stats),
        scheduled_today=scheduled_today,
        done_today=done_today,
        week_done=week_done,
        week_scheduled=week_scheduled,
        week_rate=round(week_done * 100 / week_scheduled) if week_scheduled else 0,
        best_current_streak=best_streak,
        best_streak_habit=best_name,
        habits=stats,
    )
