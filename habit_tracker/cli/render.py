"""Отрисовка данных для CLI: таблицы, карточки и панели Rich."""

from __future__ import annotations

from collections.abc import Sequence

from rich import box
from rich.markup import escape
from rich.panel import Panel
from rich.table import Table

from habit_tracker.formatting import (
    DAYS_FORMS,
    ICON_DONE,
    ICON_NONE,
    ICON_PENDING,
    format_date_ru,
    format_days,
    format_schedule,
    format_strip,
    format_times,
    plural_ru,
)
from habit_tracker.services.stats import HabitStats, OverviewStats

BAR_FULL = "█"
BAR_EMPTY = "░"


def progress_bar(done: int, total: int, width: int = 24) -> str:
    """Текстовая полоса прогресса с процентом (Rich markup)."""
    if total <= 0:
        return f"{BAR_EMPTY * width} 0%"
    ratio = min(1.0, max(0.0, done / total))
    filled = round(width * ratio)
    empty = width - filled
    return (
        f"[green]{BAR_FULL * filled}[/green][dim]{BAR_EMPTY * empty}[/dim] "
        f"{round(ratio * 100)}%"
    )


def status_icon(item: HabitStats) -> str:
    if item.done_today:
        return ICON_DONE
    if item.scheduled_today:
        return ICON_PENDING
    return ICON_NONE


def habits_table(
    stats_list: Sequence[HabitStats], *, title: str = "📋 Мои привычки"
) -> Table:
    """Таблица всех привычек пользователя."""
    table = Table(
        title=title,
        title_style="bold cyan",
        header_style="bold magenta",
        box=box.ROUNDED,
    )
    table.add_column("ID", justify="right", style="dim", no_wrap=True, width=3)
    table.add_column("Привычка", no_wrap=True, min_width=10)
    table.add_column("Расписание")
    table.add_column("Сегодня", justify="center", no_wrap=True)
    table.add_column("Серия", justify="right", no_wrap=True)
    table.add_column("Вып.", justify="right", no_wrap=True)

    for item in stats_list:
        name = f"{escape(item.emoji)} {escape(item.name)}"
        if not item.is_active:
            name += " [dim](архив)[/dim]"
        table.add_row(
            str(item.habit_id),
            name,
            escape(format_schedule(item.days_of_week, item.reminder_times)),
            status_icon(item),
            str(item.current_streak),
            f"{item.completion_rate}%",
        )
    return table


def habit_card_panel(item: HabitStats) -> Panel:
    """Подробная карточка привычки."""
    lines: list[str] = []
    if item.description:
        lines.append(f"[italic]{escape(item.description)}[/italic]")
        lines.append("")
    lines.append(f"📅 Расписание: [bold]{escape(format_days(item.days_of_week))}[/bold]")
    lines.append(f"⏰ Напоминания: {escape(format_times(item.reminder_times))}")
    lines.append(f"🗓 Старт: {format_date_ru(item.start_date)}")
    lines.append("")
    lines.append(
        f"🔥 Текущая серия: [bold yellow]{item.current_streak}[/bold yellow] "
        f"{plural_ru(item.current_streak, DAYS_FORMS)}   ·   "
        f"🏆 Рекорд: [bold yellow]{item.longest_streak}[/bold yellow]"
    )
    lines.append(
        f"📈 Выполнение: [bold green]{item.completion_rate}%[/bold green]   ·   "
        f"✅ Отметок всего: {item.total_completions}"
    )
    lines.append("")
    lines.append(f"Последние {len(item.week_cells)} дн.: {format_strip(item.week_cells)}")
    if not item.is_active:
        lines.append("[yellow]Привычка в архиве[/yellow]")
    title = f"{escape(item.emoji)} {escape(item.name)}"
    return Panel(
        "\n".join(lines),
        title=title,
        title_align="left",
        border_style="cyan",
        expand=False,
    )


def today_panel(overview: OverviewStats) -> Panel:
    """Чек-лист на сегодня."""
    header = f"📅 [bold]Сегодня, {format_date_ru(overview.today)}[/bold]"
    if overview.scheduled_today == 0:
        body = [header, "", "На сегодня запланированных привычек нет. 🎉"]
        if overview.active_habits:
            body.append(f"[dim]Активных привычек: {overview.active_habits}[/dim]")
        return Panel("\n".join(body), border_style="cyan", expand=False)

    lines = [
        header,
        "",
        f"{progress_bar(overview.done_today, overview.scheduled_today)}  "
        f"[bold]{overview.done_today} из {overview.scheduled_today}[/bold]",
        "",
    ]
    for item in overview.habits:
        if not item.scheduled_today:
            continue
        mark = ICON_DONE if item.done_today else ICON_PENDING
        lines.append(
            f" {mark}  [bold]#{item.habit_id}[/bold]  {escape(item.emoji)} {escape(item.name)}"
            f"   [dim]🔥 {item.current_streak}[/dim]"
        )
    lines.append("")
    lines.append("[dim]Отметить: habit done ID   ·   Отменить: habit undo ID[/dim]")
    return Panel("\n".join(lines), border_style="cyan", expand=False)


def overview_summary_panel(overview: OverviewStats) -> Panel:
    """Сводка для команды ``habit stats``."""
    lines = [
        f"📅 [bold]Сегодня, {format_date_ru(overview.today)}[/bold]",
        "",
        f"{progress_bar(overview.done_today, overview.scheduled_today)}  "
        f"[bold]{overview.done_today} из {overview.scheduled_today}[/bold] выполнено сегодня",
        f"📆 За 7 дней: [bold]{overview.week_rate}%[/bold] "
        f"({overview.week_done} из {overview.week_scheduled})",
        f"📌 Активных привычек: [bold]{overview.active_habits}[/bold]",
    ]
    if overview.best_streak_habit:
        lines.append(
            f"🔥 Лучшая серия: [bold]{overview.best_current_streak}[/bold] · "
            f"{escape(overview.best_streak_habit)}"
        )
    return Panel(
        "\n".join(lines),
        title="📊 Сводка",
        title_align="left",
        border_style="cyan",
        expand=False,
    )


def stats_table(stats_list: Sequence[HabitStats]) -> Table:
    """Таблица аналитики по привычкам."""
    table = Table(
        title="📊 По привычкам",
        title_style="bold cyan",
        header_style="bold magenta",
        box=box.ROUNDED,
    )
    table.add_column("ID", justify="right", style="dim", no_wrap=True, width=3)
    table.add_column("Привычка", no_wrap=True, min_width=10)
    table.add_column("Серия", justify="right", no_wrap=True)
    table.add_column("Рекорд", justify="right", no_wrap=True)
    table.add_column("Вып.", justify="right", no_wrap=True)
    table.add_column("7 дней", no_wrap=False)
    for item in stats_list:
        table.add_row(
            str(item.habit_id),
            f"{escape(item.emoji)} {escape(item.name)}",
            str(item.current_streak),
            str(item.longest_streak),
            f"{item.completion_rate}%",
            format_strip(item.week_cells, with_weekdays=False),
        )
    return table
