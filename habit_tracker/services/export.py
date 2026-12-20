"""Экспорт и импорт данных пользователя.

* JSON — полная резервная копия привычек и отметок (``habit export --format json`` /
  ``habit import FILE``).
* CSV — два файла для таблиц: привычки и отметки (``habit export --format csv``).
"""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from habit_tracker.db.models import User
from habit_tracker.errors import ConflictError, ValidationError
from habit_tracker.services import completions as completions_service
from habit_tracker.services import habits as habits_service
from habit_tracker.utils.time import local_today, utcnow

EXPORT_VERSION = 1
MAX_ROWS = 100_000


@dataclass(frozen=True)
class ImportResult:
    """Итоги импорта JSON-бэкапа."""

    habits_created: int = 0
    habits_skipped: int = 0
    completions_created: int = 0
    completions_skipped: int = 0


def export_user_data(session: Session, user: User) -> dict[str, Any]:
    """Собрать JSON-совместимый снимок всех привычек пользователя (включая архив)."""
    habits = habits_service.list_habits(session, user, include_archived=True)
    items: list[dict[str, Any]] = []
    for habit in habits:
        completions = [
            {"completed_on": item.completed_on.isoformat(), "note": item.note}
            for item in completions_service.list_completions(session, habit.id, limit=MAX_ROWS)
        ]
        items.append(
            {
                "name": habit.name,
                "description": habit.description,
                "emoji": habit.emoji,
                "days_of_week": habit.sorted_days(),
                "reminder_times": habit.sorted_times(),
                "is_active": habit.is_active,
                "start_date": habit.start_date.isoformat(),
                "completions": completions,
            }
        )
    return {
        "version": EXPORT_VERSION,
        "exported_at": utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
        "timezone": user.timezone,
        "habits": items,
    }


def dumps_export(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=2)


def _parse_date(value: Any) -> date:
    if not isinstance(value, str):
        raise ValidationError("Ожидалась дата в формате ГГГГ-ММ-ДД")
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ValidationError(f"Некорректная дата: «{value}»") from exc


def import_user_data(session: Session, user: User, payload: Any) -> ImportResult:
    """Импортировать привычки и отметки из JSON-экспорта в аккаунт пользователя.

    Конфликтующие по имени активные привычки и некорректные записи пропускаются
    и учитываются в счётчиках — импорт не падает целиком из-за одной строки.
    """
    if not isinstance(payload, dict) or payload.get("version") != EXPORT_VERSION:
        raise ValidationError(
            "Некорректный формат файла импорта (ожидается экспорт версии 1)"
        )
    raw_habits = payload.get("habits")
    if not isinstance(raw_habits, list):
        raise ValidationError("В файле импорта нет списка привычек")

    today = local_today(user.timezone)
    habits_created = habits_skipped = 0
    completions_created = completions_skipped = 0
    # Импорт идемпотентен по имени: совпадение с любой существующей привычкой
    # (активной или архивной) считается конфликтом и пропускается.
    existing_names = {
        habit.name.casefold()
        for habit in habits_service.list_habits(session, user, include_archived=True)
    }

    for raw in raw_habits:
        if not isinstance(raw, dict):
            habits_skipped += 1
            continue
        raw_name = str(raw.get("name", "")).strip()
        if raw_name.casefold() in existing_names:
            habits_skipped += 1
            continue
        try:
            start_date = _parse_date(raw["start_date"]) if raw.get("start_date") else today
            habit = habits_service.create_habit(
                session,
                user,
                raw_name,
                description=raw.get("description"),
                days_of_week=raw.get("days_of_week"),
                reminder_times=raw.get("reminder_times") or [],
                emoji=raw.get("emoji"),
                start_date=min(start_date, today),
            )
        except (ValidationError, ConflictError):
            habits_skipped += 1
            continue
        habits_created += 1
        existing_names.add(habit.name.casefold())

        raw_completions = raw.get("completions") or []
        if not isinstance(raw_completions, list):
            raw_completions = []
        for raw_completion in raw_completions:
            if not isinstance(raw_completion, dict):
                completions_skipped += 1
                continue
            try:
                day = _parse_date(raw_completion.get("completed_on"))
                if day > today or day < habit.start_date:
                    completions_skipped += 1
                    continue
                _, was_created = completions_service.mark_done(
                    session,
                    habit,
                    day=day,
                    note=raw_completion.get("note"),
                    today=today,
                )
            except (ValidationError, ValueError, TypeError):
                completions_skipped += 1
                continue
            if was_created:
                completions_created += 1
            else:
                completions_skipped += 1

        if raw.get("is_active") is False:
            habits_service.set_active(session, habit, False)

    session.flush()
    return ImportResult(
        habits_created=habits_created,
        habits_skipped=habits_skipped,
        completions_created=completions_created,
        completions_skipped=completions_skipped,
    )


def write_csv_export(
    session: Session, user: User, habits_path: Path
) -> tuple[Path, Path]:
    """Записать CSV привычек и отметок (UTF-8 с BOM — для Excel).

    Отметки пишутся рядом: ``<имя>.completions.csv``.
    Возвращает пути обоих файлов.
    """
    habits_path = Path(habits_path)
    habits_path.parent.mkdir(parents=True, exist_ok=True)
    completions_path = habits_path.with_name(f"{habits_path.stem}.completions.csv")

    habits = habits_service.list_habits(session, user, include_archived=True)
    with habits_path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            ["name", "emoji", "description", "days_of_week", "reminder_times",
             "is_active", "start_date"]
        )
        for habit in habits:
            writer.writerow(
                [
                    habit.name,
                    habit.emoji,
                    habit.description or "",
                    ",".join(str(day) for day in habit.sorted_days()),
                    ",".join(habit.sorted_times()),
                    "1" if habit.is_active else "0",
                    habit.start_date.isoformat(),
                ]
            )

    with completions_path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.writer(handle)
        writer.writerow(["habit", "completed_on", "note"])
        for habit in habits:
            completions = completions_service.list_completions(
                session, habit.id, limit=MAX_ROWS
            )
            for item in completions:
                writer.writerow(
                    [habit.name, item.completed_on.isoformat(), item.note or ""]
                )
    return habits_path, completions_path
