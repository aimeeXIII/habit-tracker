"""CLI Habit Tracker на Click + Rich."""

from __future__ import annotations

import functools
import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, TypeVar

import click
from rich.console import Console
from rich.markup import escape
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from habit_tracker import __version__
from habit_tracker.cli import render
from habit_tracker.cli.watch import run_watch
from habit_tracker.config import Settings, get_settings, sqlite_db_path
from habit_tracker.db.base import Database
from habit_tracker.db.migrate import run_migrations
from habit_tracker.db.models import Completion, User
from habit_tracker.errors import ConflictError, HabitTrackerError, ValidationError
from habit_tracker.services import completions as completions_service
from habit_tracker.services import export as export_service
from habit_tracker.services import habits as habits_service
from habit_tracker.services import stats as stats_service
from habit_tracker.services import users as users_service
from habit_tracker.utils.time import local_today, parse_days, parse_times

console = Console()

F = TypeVar("F", bound=Callable[..., Any])


def cli_errors(func: F) -> F:
    """Превратить доменные ошибки и «нет таблиц» в аккуратные сообщения Click."""

    @functools.wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        try:
            return func(*args, **kwargs)
        except HabitTrackerError as exc:
            raise click.ClickException(str(exc)) from exc
        except OperationalError as exc:
            if "no such table" in str(exc).lower():
                raise click.ClickException(
                    "База данных не инициализирована. Выполните команду: habit init"
                ) from exc
            raise

    return wrapper  # type: ignore[return-value]


@dataclass
class CliContext:
    """Контекст выполнения команд CLI."""

    db: Database
    settings: Settings


def _local_user(session: Session, obj: CliContext) -> User:
    return users_service.get_or_create_local_user(session, obj.settings.default_timezone)


@click.group(
    context_settings={"help_option_names": ["-h", "--help"], "max_content_width": 100}
)
@click.version_option(__version__, "-V", "--version", prog_name="habit-tracker")
@click.pass_context
def cli(ctx: click.Context) -> None:
    """Habit Tracker — учёт привычек, напоминания и аналитика.

    \b
    Типичный сценарий:
      1. habit init
      2. habit add "Читать 20 минут" --days daily --at 21:00
      3. habit today
      4. habit done 1
      5. habit stats
      6. habit watch        # планировщик напоминаний в терминале
    """
    settings = get_settings()
    ctx.obj = CliContext(db=Database(settings.database_url), settings=settings)


@cli.command()
@click.pass_obj
@cli_errors
def init(obj: CliContext) -> None:
    """Инициализировать базу данных (применить миграции)."""
    method = run_migrations(obj.settings.database_url)
    path = sqlite_db_path(obj.settings.database_url)
    where = str(path) if path else obj.settings.database_url
    console.print(f"[green]✓[/green] База данных готова: {escape(where)}")
    console.print(f"[dim]Схема применена: {method}[/dim]")


@cli.command()
@click.argument("name")
@click.option(
    "--days", "-d", default="daily", show_default=True,
    help="Расписание: daily, weekdays, weekends или пн,ср,пт",
)
@click.option(
    "--at", "-t", default="",
    help="Время напоминаний: 09:00,20:00 (понимает: 9, 9ч30, 930, 9 утра, 9 вечера); "
    "по умолчанию без напоминаний",
)
@click.option("--desc", default=None, help="Описание привычки")
@click.option("--emoji", default=None, help="Эмодзи привычки (по умолчанию 🎯)")
@click.pass_obj
@cli_errors
def add(
    obj: CliContext,
    name: str,
    days: str,
    at: str,
    desc: str | None,
    emoji: str | None,
) -> None:
    """Создать привычку."""
    days_of_week = parse_days(days)
    reminder_times = parse_times(at)
    with obj.db.session() as session:
        user = _local_user(session, obj)
        habit = habits_service.create_habit(
            session,
            user,
            name,
            description=desc,
            days_of_week=days_of_week,
            reminder_times=reminder_times,
            emoji=emoji,
        )
        habit_id = habit.id
        stats = stats_service.habit_stats(session, habit)
    console.print(f"[green]✓[/green] Привычка #{habit_id} создана")
    console.print(render.habit_card_panel(stats))


@cli.command("list")
@click.option("--all", "include_archived", is_flag=True, help="Показать и архивные привычки")
@click.pass_obj
@cli_errors
def list_cmd(obj: CliContext, include_archived: bool) -> None:
    """Показать таблицу привычек."""
    with obj.db.session() as session:
        user = _local_user(session, obj)
        habits = habits_service.list_habits(session, user, include_archived=include_archived)
        stats_list = [stats_service.habit_stats(session, habit) for habit in habits]
    if not stats_list:
        console.print(
            '[yellow]Привычек пока нет.[/yellow] Добавьте первую: '
            'habit add "Читать 20 минут" --at 21:00'
        )
        return
    console.print(render.habits_table(stats_list))
    active = sum(1 for item in stats_list if item.is_active)
    summary = f"Всего: {len(stats_list)} · активных: {active}"
    if include_archived and active != len(stats_list):
        summary += f" · в архиве: {len(stats_list) - active}"
    console.print(f"[dim]{summary} · подробнее: habit show ID[/dim]")


@cli.command()
@click.argument("habit_id", type=int)
@click.pass_obj
@cli_errors
def show(obj: CliContext, habit_id: int) -> None:
    """Показать карточку привычки."""
    with obj.db.session() as session:
        user = _local_user(session, obj)
        habit = habits_service.get_habit(session, user, habit_id)
        stats = stats_service.habit_stats(session, habit, week_size=14)
    console.print(render.habit_card_panel(stats))


@cli.command()
@click.argument("habit_ids", nargs=-1, type=int, required=True)
@click.option(
    "--date", "day_value", type=click.DateTime(formats=["%Y-%m-%d"]), default=None,
    help="Дата отметки (ГГГГ-ММ-ДД), по умолчанию сегодня",
)
@click.option("--note", default=None, help="Заметка к отметке")
@click.pass_obj
@cli_errors
def done(
    obj: CliContext,
    habit_ids: tuple[int, ...],
    day_value: datetime | None,
    note: str | None,
) -> None:
    """Отметить выполнение привычки (можно несколько ID сразу)."""
    day = day_value.date() if day_value else None
    with obj.db.session() as session:
        user = _local_user(session, obj)
        for habit_id in habit_ids:
            habit = habits_service.get_habit(session, user, habit_id)
            _, created = completions_service.mark_done(session, habit, day=day, note=note)
            stats = stats_service.habit_stats(session, habit)
            label = f"{escape(stats.emoji)} {escape(stats.name)}"
            if created:
                console.print(
                    f"[green]✅[/green] Отмечено: {label} "
                    f"(серия: [bold]{stats.current_streak}[/bold])"
                )
            else:
                console.print(f"[yellow]ℹ[/yellow] Уже отмечено: {label}")


@cli.command()
@click.argument("habit_ids", nargs=-1, type=int, required=True)
@click.option(
    "--date", "day_value", type=click.DateTime(formats=["%Y-%m-%d"]), default=None,
    help="Дата (ГГГГ-ММ-ДД), по умолчанию сегодня",
)
@click.pass_obj
@cli_errors
def undo(obj: CliContext, habit_ids: tuple[int, ...], day_value: datetime | None) -> None:
    """Снять отметку выполнения."""
    day = day_value.date() if day_value else None
    with obj.db.session() as session:
        user = _local_user(session, obj)
        for habit_id in habit_ids:
            habit = habits_service.get_habit(session, user, habit_id)
            removed = completions_service.unmark_done(session, habit, day=day)
            label = f"{escape(habit.emoji)} {escape(habit.name)}"
            if removed:
                console.print(f"[green]↩[/green] Отметка снята: {label}")
            else:
                console.print(f"[yellow]ℹ[/yellow] Отметки не было: {label}")


@cli.command()
@click.argument("habit_id", type=int)
@click.option("--name", default=None, help="Новое название")
@click.option("--days", "-d", default=None, help="Новое расписание (daily, weekdays, пн,ср…)")
@click.option(
    "--at", "-t", default=None,
    help="Новые времена напоминаний: 09:00,20:00 (пустая строка — убрать)",
)
@click.option("--desc", default=None, help="Новое описание (пустая строка — очистить)")
@click.option("--emoji", default=None, help="Новый эмодзи")
@click.pass_obj
@cli_errors
def edit(
    obj: CliContext,
    habit_id: int,
    name: str | None,
    days: str | None,
    at: str | None,
    desc: str | None,
    emoji: str | None,
) -> None:
    """Изменить привычку."""
    if name is None and days is None and at is None and desc is None and emoji is None:
        raise ValidationError("Укажите, что изменить: --name, --days, --at, --desc или --emoji")
    days_of_week = parse_days(days) if days is not None else None
    reminder_times = parse_times(at) if at is not None else None
    with obj.db.session() as session:
        user = _local_user(session, obj)
        habit = habits_service.get_habit(session, user, habit_id)
        habits_service.update_habit(
            session,
            habit,
            name=name,
            description=desc,
            days_of_week=days_of_week,
            reminder_times=reminder_times,
            emoji=emoji,
        )
        stats = stats_service.habit_stats(session, habit)
    console.print(f"[green]✓[/green] Привычка #{habit_id} обновлена")
    console.print(render.habit_card_panel(stats))


@cli.command()
@click.argument("habit_id", type=int)
@click.pass_obj
@cli_errors
def archive(obj: CliContext, habit_id: int) -> None:
    """Переместить привычку в архив (история сохраняется)."""
    with obj.db.session() as session:
        user = _local_user(session, obj)
        habit = habits_service.get_habit(session, user, habit_id)
        habits_service.set_active(session, habit, False)
        name = habit.name
    console.print(
        f"[green]🗄[/green] Привычка «{escape(name)}» в архиве. "
        f"Восстановить: habit restore {habit_id}"
    )


@cli.command()
@click.argument("habit_id", type=int)
@click.pass_obj
@cli_errors
def restore(obj: CliContext, habit_id: int) -> None:
    """Восстановить привычку из архива."""
    with obj.db.session() as session:
        user = _local_user(session, obj)
        habit = habits_service.get_habit(session, user, habit_id)
        habits_service.set_active(session, habit, True)
        name = habit.name
    console.print(f"[green]♻[/green] Привычка «{escape(name)}» восстановлена")


@cli.command("rm")
@click.argument("habit_id", type=int)
@click.option("--yes", is_flag=True, help="Удалить без подтверждения")
@click.pass_obj
@cli_errors
def rm(obj: CliContext, habit_id: int, yes: bool) -> None:
    """Удалить привычку навсегда вместе со всей историей."""
    with obj.db.session() as session:
        user = _local_user(session, obj)
        name = habits_service.get_habit(session, user, habit_id).name
    if not yes:
        click.confirm(
            f"Удалить привычку «{name}» (#{habit_id}) и всю её историю? Действие необратимо",
            abort=True,
        )
    with obj.db.session() as session:
        user = _local_user(session, obj)
        habit = habits_service.get_habit(session, user, habit_id)
        habits_service.delete_habit(session, habit)
    console.print(f"[green]🗑[/green] Привычка «{escape(name)}» удалена")


@cli.command()
@click.pass_obj
@cli_errors
def today(obj: CliContext) -> None:
    """Чек-лист привычек на сегодня."""
    with obj.db.session() as session:
        user = _local_user(session, obj)
        overview = stats_service.overview(session, user)
    console.print(render.today_panel(overview))


@cli.command()
@click.argument("habit_id", type=int, required=False, default=None)
@click.pass_obj
@cli_errors
def stats(obj: CliContext, habit_id: int | None) -> None:
    """Статистика: сводка по всем привычкам или подробно по одной."""
    single = None
    overview = None
    with obj.db.session() as session:
        user = _local_user(session, obj)
        if habit_id is not None:
            habit = habits_service.get_habit(session, user, habit_id)
            single = stats_service.habit_stats(session, habit, week_size=14)
        else:
            overview = stats_service.overview(session, user)
    if single is not None:
        console.print(render.habit_card_panel(single))
        return
    assert overview is not None
    console.print(render.overview_summary_panel(overview))
    if overview.habits:
        console.print(render.stats_table(overview.habits))
    else:
        console.print("[yellow]Активных привычек нет.[/yellow]")


@cli.command()
@click.option(
    "--interval", type=click.IntRange(1, 3600), default=None,
    help="Период проверки в секундах (по умолчанию из настроек)",
)
@click.pass_obj
def watch(obj: CliContext, interval: int | None) -> None:
    """Наблюдать за временем и печатать напоминания в терминал."""
    run_watch(obj.db, interval or obj.settings.scheduler_tick_seconds, console)


@cli.command()
@click.pass_obj
@cli_errors
def demo(obj: CliContext) -> None:
    """Наполнить базу демонстрационными привычками с историей (для показа)."""
    specs = [
        # (название, эмодзи, дни, времена, глубина истории в днях, смещения пропусков)
        ("Читать 20 минут", "📚", list(range(7)), ["21:00"], 14, {3, 9}),
        ("Бег по утрам", "🏃", [0, 2, 4], ["07:00"], 21, {5, 12}),
        ("Пить воду", "💧", list(range(7)), ["09:00", "13:00", "18:00"], 10, set()),
    ]
    created: list[str] = []
    skipped: list[str] = []
    with obj.db.session() as session:
        user = _local_user(session, obj)
        today_date = local_today(user.timezone)
        for name, emoji, days, times, back_days, missed_offsets in specs:
            start = today_date - timedelta(days=back_days)
            try:
                habit = habits_service.create_habit(
                    session,
                    user,
                    name,
                    days_of_week=days,
                    reminder_times=times,
                    emoji=emoji,
                    start_date=start,
                )
            except ConflictError:
                skipped.append(name)
                continue
            for offset in range(back_days + 1):
                day = start + timedelta(days=offset)
                if day > today_date or day.weekday() not in days or offset in missed_offsets:
                    continue
                session.add(Completion(habit_id=habit.id, completed_on=day))
            session.flush()
            created.append(name)

    if created:
        console.print(
            "[green]✓[/green] Демо-данные добавлены: "
            + ", ".join(escape(name) for name in created)
        )
    if skipped:
        console.print(
            "[yellow]ℹ[/yellow] Уже существуют (пропущено): "
            + ", ".join(escape(name) for name in skipped)
        )
    console.print("[dim]Посмотрите: habit list · habit today · habit stats[/dim]")


@cli.command("export")
@click.option(
    "--format", "fmt", type=click.Choice(["json", "csv"]), default="json", show_default=True,
    help="Формат выгрузки",
)
@click.option(
    "--output", "-o", type=click.Path(dir_okay=False), default=None,
    help="Файл выгрузки (без него JSON печатается в stdout; "
    "для CSV по умолчанию habit-tracker.csv)",
)
@click.pass_obj
@cli_errors
def export_cmd(obj: CliContext, fmt: str, output: str | None) -> None:
    """Выгрузить привычки и отметки: JSON-бэкап или CSV для таблиц."""
    with obj.db.session() as session:
        user = _local_user(session, obj)
        if fmt == "json":
            payload = export_service.export_user_data(session, user)
            text = export_service.dumps_export(payload)
            if output:
                target = Path(output)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(text + "\n", encoding="utf-8")
                console.print(
                    f"[green]✓[/green] Экспорт JSON: {escape(str(target))} "
                    f"({len(payload['habits'])} привычек)"
                )
            else:
                click.echo(text)
        else:
            target = Path(output) if output else Path("habit-tracker.csv")
            habits_path, completions_path = export_service.write_csv_export(
                session, user, target
            )
            console.print(
                f"[green]✓[/green] Экспорт CSV: {escape(str(habits_path))} "
                f"и {escape(str(completions_path))}"
            )


@cli.command("import")
@click.argument("path", type=click.Path(exists=True, dir_okay=False))
@click.pass_obj
@cli_errors
def import_cmd(obj: CliContext, path: str) -> None:
    """Импортировать привычки и отметки из JSON-экспорта."""
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValidationError(f"Не удалось прочитать файл импорта: {exc}") from exc
    with obj.db.session() as session:
        user = _local_user(session, obj)
        result = export_service.import_user_data(session, user, payload)
    console.print(
        f"[green]✓[/green] Импорт завершён: привычек создано {result.habits_created}, "
        f"пропущено {result.habits_skipped}; отметок добавлено "
        f"{result.completions_created}, пропущено {result.completions_skipped}"
    )


if __name__ == "__main__":  # pragma: no cover
    cli()
