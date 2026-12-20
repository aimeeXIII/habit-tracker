"""Форматирование данных для человека (русский язык).

Чистые функции без зависимостей от интерфейса: используются и CLI, и ботом.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date

from habit_tracker.services.stats import DayCell

WEEKDAYS_SHORT = ("Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс")

MONTHS_GENITIVE = (
    "января", "февраля", "марта", "апреля", "мая", "июня",
    "июля", "августа", "сентября", "октября", "ноября", "декабря",
)

DAYS_FORMS = ("день", "дня", "дней")

ICON_DONE = "✅"
ICON_PENDING = "⬜"
ICON_NONE = "·"


def plural_ru(n: int, forms: tuple[str, str, str]) -> str:
    """Выбрать форму слова для числа: plural_ru(5, ('день', 'дня', 'дней'))."""
    value = abs(n) % 100
    if 10 < value < 20:
        return forms[2]
    last = value % 10
    if 1 < last < 5:
        return forms[1]
    if last == 1:
        return forms[0]
    return forms[2]


def pluralize(n: int, forms: tuple[str, str, str]) -> str:
    return f"{n} {plural_ru(n, forms)}"


def format_date_ru(day: date) -> str:
    """20 декабря."""
    return f"{day.day} {MONTHS_GENITIVE[day.month - 1]}"


def format_days(days: Sequence[int]) -> str:
    """Человеческое описание расписания: «каждый день», «по будням», «Пн, Ср, Пт»."""
    unique = sorted(set(days))
    if not unique:
        return "нет дней"
    if unique == [0, 1, 2, 3, 4, 5, 6]:
        return "каждый день"
    if unique == [0, 1, 2, 3, 4]:
        return "по будням"
    if unique == [5, 6]:
        return "по выходным"
    return ", ".join(WEEKDAYS_SHORT[d] for d in unique)


def format_times(times: Sequence[str]) -> str:
    """Список времён напоминаний или «без напоминаний»."""
    values = list(times)
    return ", ".join(values) if values else "без напоминаний"


def format_schedule(days: Sequence[int], times: Sequence[str]) -> str:
    """Компактная строка расписания: «каждый день · 21:00»."""
    base = format_days(days)
    if times:
        return f"{base} · {', '.join(times)}"
    return base


def cell_icon(cell: DayCell) -> str:
    if cell.done:
        return ICON_DONE
    if cell.scheduled:
        return ICON_PENDING
    return ICON_NONE


def format_strip(cells: Sequence[DayCell], with_weekdays: bool = True) -> str:
    """Строка-«светофор» по дням: ``Пн✅ Вт⬜ Ср· …``.

    День недели и иконка склеены неразрывным пробелом: в мессенджере при переносе
    строки иконка не оторвётся от своего дня.
    """
    parts: list[str] = []
    for cell in cells:
        icon = cell_icon(cell)
        if with_weekdays:
            parts.append(f"{WEEKDAYS_SHORT[cell.day.weekday()]}\u00a0{icon}")
        else:
            parts.append(icon)
    return " ".join(parts)
