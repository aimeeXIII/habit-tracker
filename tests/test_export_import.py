"""Тесты экспорта/импорта (JSON-бэкап, CSV) — сервис и CLI."""

from __future__ import annotations

import csv
from datetime import date

import pytest
from click.testing import CliRunner

from habit_tracker.cli.main import cli
from habit_tracker.errors import ValidationError
from habit_tracker.services import completions as completions_service
from habit_tracker.services import export as export_service
from habit_tracker.services import habits as habits_service
from habit_tracker.services import users as users_service


def test_export_import_roundtrip(session, user, make_habit):
    reading = make_habit(
        "Читать",
        description="20 минут",
        emoji="📚",
        days_of_week=[0, 2, 4],
        reminder_times=["09:00", "21:00"],
        start_date=date(2026, 1, 5),
    )
    completions_service.mark_done(
        session, reading, day=date(2026, 1, 5), note="старт", today=date(2026, 1, 10)
    )
    completions_service.mark_done(
        session, reading, day=date(2026, 1, 7), today=date(2026, 1, 10)
    )
    archived = make_habit("Архивная", start_date=date(2026, 1, 1))
    habits_service.set_active(session, archived, False)
    session.commit()

    payload = export_service.export_user_data(session, user)
    assert payload["version"] == 1
    assert payload["timezone"] == "UTC"
    assert "exported_at" in payload
    assert [item["name"] for item in payload["habits"]] == ["Читать", "Архивная"]
    assert payload["habits"][1]["is_active"] is False
    assert len(payload["habits"][0]["completions"]) == 2

    # JSON туда-обратно без потерь
    text = export_service.dumps_export(payload)
    assert '"version": 1' in text

    other = users_service.get_or_create_telegram_user(session, 3003, "importer", timezone="UTC")
    session.commit()
    result = export_service.import_user_data(session, other, payload)
    session.commit()

    assert result.habits_created == 2
    assert result.habits_skipped == 0
    assert result.completions_created == 2
    assert result.completions_skipped == 0

    imported = habits_service.list_habits(session, other, include_archived=True)
    assert [habit.name for habit in imported] == ["Читать", "Архивная"]
    first = imported[0]
    assert first.description == "20 минут"
    assert first.emoji == "📚"
    assert first.days_of_week == [0, 2, 4]
    assert first.reminder_times == ["09:00", "21:00"]
    assert first.start_date == date(2026, 1, 5)
    assert imported[1].is_active is False
    assert completions_service.done_dates(session, first.id) == {
        date(2026, 1, 5), date(2026, 1, 7)
    }
    note = completions_service.get_completion(session, first.id, date(2026, 1, 5))
    assert note is not None and note.note == "старт"

    # повторный импорт: привычки конфликтуют по имени и пропускаются
    again = export_service.import_user_data(session, other, payload)
    assert again.habits_created == 0
    assert again.habits_skipped == 2
    assert again.completions_created == 0


def test_import_invalid_payload(session, user):
    with pytest.raises(ValidationError):
        export_service.import_user_data(session, user, ["not a dict"])
    with pytest.raises(ValidationError):
        export_service.import_user_data(session, user, {"version": 99, "habits": []})
    with pytest.raises(ValidationError):
        export_service.import_user_data(session, user, {"version": 1})


def test_import_skips_broken_entries(session, user):
    payload = {
        "version": 1,
        "habits": [
            {
                "name": "Хорошая",
                "start_date": "2026-01-05",
                "days_of_week": [0],
                "reminder_times": [],
                "completions": [
                    {"completed_on": "2026-01-05"},
                    {"completed_on": "bad"},
                    {"completed_on": "2099-01-01"},
                ],
            },
            {"name": "", "start_date": "2026-01-05"},
            "not a dict",
        ],
    }
    result = export_service.import_user_data(session, user, payload)
    assert result.habits_created == 1
    assert result.habits_skipped == 2
    assert result.completions_created == 1
    assert result.completions_skipped == 2


def test_csv_export(session, user, make_habit, tmp_path):
    habit = make_habit(
        "Читать", emoji="📚", description="d", reminder_times=["09:00"],
        start_date=date(2026, 1, 5),
    )
    completions_service.mark_done(
        session, habit, day=date(2026, 1, 5), note="ok", today=date(2026, 1, 10)
    )
    session.commit()

    habits_path, completions_path = export_service.write_csv_export(
        session, user, tmp_path / "out.csv"
    )
    assert habits_path.name == "out.csv"
    assert completions_path.name == "out.completions.csv"

    with habits_path.open(encoding="utf-8-sig", newline="") as handle:
        habit_rows = list(csv.reader(handle))
    assert habit_rows[0][0] == "name"
    assert habit_rows[1][:2] == ["Читать", "📚"]
    assert habit_rows[1][3] == "0,1,2,3,4,5,6"
    assert habit_rows[1][4] == "09:00"

    with completions_path.open(encoding="utf-8-sig", newline="") as handle:
        completion_rows = list(csv.reader(handle))
    assert completion_rows[0] == ["habit", "completed_on", "note"]
    assert completion_rows[1] == ["Читать", "2026-01-05", "ok"]


def test_cli_export_import_roundtrip(tmp_path, monkeypatch):
    db_path = tmp_path / "exp.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path.as_posix()}")
    monkeypatch.setenv("DEFAULT_TIMEZONE", "UTC")
    runner = CliRunner()

    def run(*args: str):
        return runner.invoke(cli, list(args))

    assert run("init").exit_code == 0
    assert run("add", "Читать", "--at", "09:00").exit_code == 0
    assert run("done", "1").exit_code == 0

    backup = tmp_path / "backup.json"
    result = run("export", "--format", "json", "--output", str(backup))
    assert result.exit_code == 0, result.output
    assert "Экспорт JSON" in result.output
    assert backup.exists()

    csv_target = tmp_path / "data.csv"
    result = run("export", "--format", "csv", "--output", str(csv_target))
    assert result.exit_code == 0, result.output
    assert csv_target.exists()
    assert (tmp_path / "data.completions.csv").exists()

    result = run("export")  # JSON в stdout
    assert result.exit_code == 0
    assert '"version": 1' in result.output

    assert run("rm", "1", "--yes").exit_code == 0
    result = run("import", str(backup))
    assert result.exit_code == 0, result.output
    assert "привычек создано 1" in result.output
    assert "отметок добавлено 1" in result.output

    result = run("list")
    assert "Читать" in result.output

    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    result = run("import", str(bad))
    assert result.exit_code != 0
    assert "Не удалось прочитать" in result.output
