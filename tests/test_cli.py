"""Тесты CLI (Click + Rich) через CliRunner с временной базой данных."""

from __future__ import annotations

import pytest
from click.testing import CliRunner

from habit_tracker import __version__
from habit_tracker.cli.main import cli


@pytest.fixture()
def cli_env(tmp_path, monkeypatch):
    db_path = tmp_path / "cli-test.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path.as_posix()}")
    monkeypatch.setenv("DEFAULT_TIMEZONE", "UTC")
    monkeypatch.setenv("LOG_LEVEL", "WARNING")
    return db_path


def invoke(*args: str, input_text: str | None = None):
    runner = CliRunner()
    return runner.invoke(cli, list(args), input=input_text)


def test_version(cli_env):
    result = invoke("--version")
    assert result.exit_code == 0
    assert __version__ in result.output


def test_requires_initialized_db(cli_env):
    result = invoke("list")
    assert result.exit_code != 0
    assert "habit init" in result.output


def test_init_creates_database(cli_env):
    result = invoke("init")
    assert result.exit_code == 0, result.output
    assert "База данных готова" in result.output
    assert cli_env.exists()


def test_full_lifecycle(cli_env):
    assert invoke("init").exit_code == 0

    result = invoke("list")
    assert result.exit_code == 0
    assert "Привычек пока нет" in result.output

    result = invoke(
        "add", "Читать 20 минут", "--days", "daily", "--at", "09:00", "--desc", "Перед сном"
    )
    assert result.exit_code == 0, result.output
    assert "Привычка #1 создана" in result.output
    assert "Читать 20 минут" in result.output

    result = invoke("add", "Бег", "-d", "weekdays", "-t", "07:30", "--emoji", "🏃")
    assert result.exit_code == 0, result.output
    assert "Привычка #2 создана" in result.output

    result = invoke("list")
    assert "Читать 20 минут" in result.output
    assert "Бег" in result.output
    assert "09:00" in result.output
    assert "07:30" in result.output

    result = invoke("today")
    assert result.exit_code == 0
    assert "Сегодня" in result.output
    assert "Читать 20 минут" in result.output

    result = invoke("done", "1")
    assert result.exit_code == 0, result.output
    assert "Отмечено" in result.output
    assert "Читать 20 минут" in result.output

    result = invoke("done", "1")
    assert result.exit_code == 0
    assert "Уже отмечено" in result.output

    result = invoke("done", "1", "--date", "2020-01-01")
    assert result.exit_code != 0
    assert "раньше начала" in result.output

    result = invoke("show", "1")
    assert result.exit_code == 0
    assert "Текущая серия" in result.output
    assert "Рекорд" in result.output
    assert "Читать 20 минут" in result.output

    result = invoke("stats")
    assert result.exit_code == 0
    assert "Сводка" in result.output
    assert "Читать 20 минут" in result.output

    result = invoke("stats", "1")
    assert result.exit_code == 0
    assert "Рекорд" in result.output
    assert "Читать 20 минут" in result.output

    result = invoke("edit", "1", "--name", "Читать книги", "--at", "20:00")
    assert result.exit_code == 0, result.output
    assert "обновлена" in result.output
    assert "Читать книги" in result.output
    assert "20:00" in result.output

    result = invoke("undo", "1")
    assert result.exit_code == 0
    assert "Отметка снята" in result.output

    result = invoke("undo", "1")
    assert result.exit_code == 0
    assert "Отметки не было" in result.output

    result = invoke("archive", "1")
    assert result.exit_code == 0
    assert "в архиве" in result.output

    result = invoke("list")
    assert "Читать книги" not in result.output
    assert "Бег" in result.output

    result = invoke("list", "--all")
    assert "Читать книги" in result.output
    assert "архив" in result.output

    result = invoke("restore", "1")
    assert result.exit_code == 0
    assert "восстановлена" in result.output

    result = invoke("rm", "1", "--yes")
    assert result.exit_code == 0
    assert "удалена" in result.output

    result = invoke("rm", "2", "--yes")
    assert result.exit_code == 0

    result = invoke("list")
    assert "Привычек пока нет" in result.output


def test_validation_errors(cli_env):
    assert invoke("init").exit_code == 0

    result = invoke("add", "X", "--days", "nonsense")
    assert result.exit_code != 0
    assert "день недели" in result.output

    result = invoke("add", "X", "--at", "25:00")
    assert result.exit_code != 0
    assert "Некорректное время" in result.output

    result = invoke("add", "Читать")
    assert result.exit_code == 0, result.output

    result = invoke("add", "читать")
    assert result.exit_code != 0
    assert "уже существует" in result.output

    result = invoke("show", "999")
    assert result.exit_code != 0
    assert "не найдена" in result.output

    result = invoke("done", "999")
    assert result.exit_code != 0

    result = invoke("edit", "1")
    assert result.exit_code != 0
    assert "Укажите, что изменить" in result.output


def test_rm_requires_confirmation(cli_env):
    assert invoke("init").exit_code == 0
    assert invoke("add", "Читать").exit_code == 0

    result = invoke("rm", "1", input_text="n\n")
    assert result.exit_code != 0
    result = invoke("list")
    assert "Читать" in result.output

    result = invoke("rm", "1", input_text="y\n")
    assert result.exit_code == 0, result.output
    assert "удалена" in result.output


def test_demo(cli_env):
    assert invoke("init").exit_code == 0

    result = invoke("demo")
    assert result.exit_code == 0, result.output
    assert "Демо-данные добавлены" in result.output

    result = invoke("list")
    for name in ("Читать 20 минут", "Бег по утрам", "Пить воду"):
        assert name in result.output

    result = invoke("today")
    assert "Сегодня" in result.output

    result = invoke("stats")
    assert "Сводка" in result.output
    assert "Лучшая серия" in result.output

    # повторный запуск не дублирует привычки
    result = invoke("demo")
    assert result.exit_code == 0
    assert "пропущено" in result.output
