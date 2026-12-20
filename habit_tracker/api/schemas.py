"""Pydantic-схемы запросов и ответов REST API."""

from __future__ import annotations

from datetime import date, datetime

from pydantic import BaseModel, Field


class HabitCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100, examples=["Читать 20 минут"])
    description: str | None = Field(default=None, max_length=500)
    emoji: str | None = Field(default=None, max_length=16, examples=["📚"])
    days_of_week: list[int] = Field(
        default_factory=lambda: [0, 1, 2, 3, 4, 5, 6],
        description="Дни недели: 0=Пн … 6=Вс",
        examples=[[0, 2, 4]],
    )
    reminder_times: list[str] = Field(
        default_factory=list,
        description="Времена напоминаний «ЧЧ:ММ» (понимаются и форматы вроде «9 утра»)",
        examples=[["09:00", "21:00"]],
    )


class HabitUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=100)
    description: str | None = Field(default=None, max_length=500)
    emoji: str | None = Field(default=None, max_length=16)
    days_of_week: list[int] | None = None
    reminder_times: list[str] | None = None


class HabitOut(BaseModel):
    id: int
    name: str
    description: str | None
    emoji: str
    days_of_week: list[int]
    reminder_times: list[str]
    is_active: bool
    start_date: date
    created_at: datetime
    archived_at: datetime | None


class CompletionIn(BaseModel):
    day: date | None = Field(
        default=None, description="Дата отметки ГГГГ-ММ-ДД; по умолчанию сегодня"
    )
    note: str | None = Field(default=None, max_length=300)


class CompletionOut(BaseModel):
    habit_id: int
    completed_on: date
    created: bool = Field(description="true — отметка создана, false — уже существовала")
    note: str | None


class RemovedOut(BaseModel):
    removed: bool


class DayCellOut(BaseModel):
    day: date
    scheduled: bool
    done: bool


class HabitStatsOut(BaseModel):
    habit_id: int
    name: str
    emoji: str
    description: str | None
    days_of_week: list[int]
    reminder_times: list[str]
    is_active: bool
    start_date: date
    current_streak: int
    longest_streak: int
    completion_rate: int
    total_completions: int
    scheduled_today: bool
    done_today: bool
    week_cells: list[DayCellOut]


class OverviewOut(BaseModel):
    today: date
    active_habits: int
    scheduled_today: int
    done_today: int
    week_done: int
    week_scheduled: int
    week_rate: int
    best_current_streak: int
    best_streak_habit: str | None
    habits: list[HabitStatsOut]


class TodayOut(BaseModel):
    today: date
    done_today: int
    scheduled_today: int
    items: list[HabitStatsOut]


class HealthOut(BaseModel):
    status: str
    version: str
