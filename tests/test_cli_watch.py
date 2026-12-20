"""Тесты CLI-наблюдателя (habit watch) без реального ожидания."""

from __future__ import annotations

from datetime import date
from io import StringIO

from rich.console import Console

from habit_tracker.cli import watch as watch_module
from habit_tracker.cli.watch import render_notification, run_watch
from habit_tracker.db.base import Database
from habit_tracker.services.notifications import DueNotification


def _console() -> tuple[Console, StringIO]:
    buffer = StringIO()
    console = Console(file=buffer, width=110, force_terminal=False, color_system=None)
    return console, buffer


def test_render_notification_prints_panel():
    console, buffer = _console()
    due = DueNotification(
        habit_id=7,
        user_id=1,
        telegram_id=None,
        channel="cli",
        habit_name="Читать <b>",
        emoji="📚",
        reminder_time="09:00",
        local_date=date(2026, 3, 10),
        timezone="UTC",
    )
    render_notification(console, due)
    output = buffer.getvalue()
    assert "Напоминание" in output
    assert "Читать <b>" in output
    assert "habit done 7" in output
    assert "09:00" in output


class _FakeScheduler:
    last_instance: _FakeScheduler | None = None

    def __init__(self, timezone=None) -> None:
        self.timezone = timezone
        self.jobs: list[tuple] = []
        self.started = False
        self.shutdown_called = False
        _FakeScheduler.last_instance = self

    def add_job(self, func, trigger, **kwargs):
        self.jobs.append((func, trigger, kwargs))

    def start(self):
        self.started = True
        raise KeyboardInterrupt

    def shutdown(self, wait=False):
        self.shutdown_called = True


def test_run_watch_lifecycle(tmp_path, monkeypatch):
    monkeypatch.setattr(watch_module, "BlockingScheduler", _FakeScheduler)
    db = Database(f"sqlite:///{(tmp_path / 'watch.db').as_posix()}")
    db.create_all()
    console, buffer = _console()

    run_watch(db, 7, console)

    scheduler = _FakeScheduler.last_instance
    assert scheduler is not None
    assert scheduler.started is True
    assert scheduler.shutdown_called is True
    assert len(scheduler.jobs) == 1

    tick_func, trigger, kwargs = scheduler.jobs[0]
    assert trigger.interval.total_seconds() == 7
    assert kwargs["max_instances"] == 1

    output = buffer.getvalue()
    assert "Наблюдатель запущен" in output
    assert "остановлен" in output

    # тик при пустой базе отрабатывает без ошибок
    tick_func()
    db.dispose()
