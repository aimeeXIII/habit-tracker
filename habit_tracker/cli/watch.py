"""CLI-наблюдатель: фоновая проверка времени и печать напоминаний в терминал."""

from __future__ import annotations

from datetime import datetime, timezone

from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.interval import IntervalTrigger
from rich.console import Console
from rich.markup import escape
from rich.panel import Panel

from habit_tracker.db.base import Database
from habit_tracker.scheduler import process_due
from habit_tracker.services.notifications import CHANNEL_CLI, DueNotification
from habit_tracker.utils.time import utcnow


def render_notification(console: Console, due: DueNotification) -> None:
    """Показать напоминание в терминале (со звуковым сигналом)."""
    console.bell()
    body = (
        f"[bold]{escape(due.emoji)} {escape(due.habit_name)}[/bold]\n"
        f"Пора выполнить привычку! (напоминание на {due.reminder_time})\n\n"
        f"Отметить: [bold cyan]habit done {due.habit_id}[/bold cyan]"
    )
    console.print(
        Panel(body, title="⏰ Напоминание", border_style="yellow", expand=False)
    )


def run_watch(db: Database, interval: int, console: Console) -> None:
    """Запустить планировщик APScheduler и блокироваться до Ctrl+C."""

    def tick() -> None:
        try:
            with db.session() as session:
                process_due(
                    session,
                    utcnow(),
                    channel=CHANNEL_CLI,
                    sender=lambda due: render_notification(console, due),
                )
        except Exception:  # noqa: BLE001 — наблюдатель не должен падать от разового сбоя
            console.print_exception()

    console.print(
        Panel(
            f"👀 Наблюдатель запущен: проверка каждые {interval} с.\n"
            "Напоминания появятся здесь. Выход — Ctrl+C.",
            border_style="green",
            expand=False,
        )
    )
    scheduler = BlockingScheduler(timezone=timezone.utc)
    scheduler.add_job(
        tick,
        IntervalTrigger(seconds=interval),
        max_instances=1,
        coalesce=True,
        next_run_time=datetime.now(timezone.utc),
    )
    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        pass
    finally:
        scheduler.shutdown(wait=False)
        console.print("[dim]Наблюдатель остановлен.[/dim]")
