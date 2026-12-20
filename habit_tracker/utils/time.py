"""Работа со временем, часовыми поясами и разбором расписания привычек.

Соглашение по времени:
* в базе данных все метки времени хранятся как «наивный» UTC (datetime без tzinfo);
* даты выполнения (``completed_on``) и ``start_date`` — это локальные даты
  пользователя в его часовом поясе (``User.timezone``).
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from habit_tracker.errors import ValidationError

UTC = timezone.utc

MAX_REMINDER_TIMES = 12

WEEKDAY_ALIASES: dict[str, int] = {
    "пн": 0, "понедельник": 0, "mon": 0, "monday": 0,
    "вт": 1, "вторник": 1, "tue": 1, "tues": 1, "tuesday": 1,
    "ср": 2, "среда": 2, "wed": 2, "wednesday": 2,
    "чт": 3, "четверг": 3, "thu": 3, "thur": 3, "thurs": 3, "thursday": 3,
    "пт": 4, "пятница": 4, "fri": 4, "friday": 4,
    "сб": 5, "суббота": 5, "sat": 5, "saturday": 5,
    "вс": 6, "воскресенье": 6, "sun": 6, "sunday": 6,
}

DAYS_PRESETS: dict[str, list[int]] = {
    "daily": [0, 1, 2, 3, 4, 5, 6],
    "everyday": [0, 1, 2, 3, 4, 5, 6],
    "all": [0, 1, 2, 3, 4, 5, 6],
    "каждый день": [0, 1, 2, 3, 4, 5, 6],
    "ежедневно": [0, 1, 2, 3, 4, 5, 6],
    "weekdays": [0, 1, 2, 3, 4],
    "будни": [0, 1, 2, 3, 4],
    "по будням": [0, 1, 2, 3, 4],
    "weekends": [5, 6],
    "выходные": [5, 6],
    "по выходным": [5, 6],
}


def utcnow() -> datetime:
    """Текущее время UTC без tzinfo (формат хранения в БД)."""
    return datetime.now(UTC).replace(tzinfo=None)


def validate_timezone(name: str) -> str:
    """Проверить IANA-имя часового пояса и вернуть его нормализованным."""
    candidate = (name or "").strip()
    if not candidate:
        raise ValidationError("Часовой пояс не может быть пустым. Пример: Europe/Moscow")
    try:
        ZoneInfo(candidate)
    except (ZoneInfoNotFoundError, ValueError, KeyError) as exc:
        raise ValidationError(
            f"Неизвестный часовой пояс: «{candidate}». Пример корректного: Europe/Moscow"
        ) from exc
    return candidate


def local_now(tz_name: str, now_utc: datetime | None = None) -> datetime:
    """Перевести UTC-момент в локальное время пользователя."""
    now = now_utc if now_utc is not None else utcnow()
    if now.tzinfo is None:
        now = now.replace(tzinfo=UTC)
    return now.astimezone(ZoneInfo(tz_name))


def local_today(tz_name: str, now_utc: datetime | None = None) -> date:
    """Локальная дата пользователя для UTC-момента."""
    return local_now(tz_name, now_utc).date()


def validate_days(days: Iterable[int]) -> list[int]:
    """Проверить список дней недели (0=Пн … 6=Вс): не пуст, значения 0..6."""
    result: list[int] = []
    for raw in days:
        if isinstance(raw, bool) or not isinstance(raw, int) or not 0 <= raw <= 6:
            raise ValidationError(
                f"Некорректный день недели: {raw!r}. Допустимы числа от 0 (Пн) до 6 (Вс)"
            )
        result.append(raw)
    if not result:
        raise ValidationError("Нужно выбрать хотя бы один день недели")
    return sorted(set(result))


def parse_days(raw: str) -> list[int]:
    """Разобрать расписание из строки: ``daily``, ``weekdays``, ``пн,ср,пт``."""
    text = (raw or "").strip().lower().replace("ё", "е")
    if not text:
        raise ValidationError("Укажите дни недели, например: daily или пн,ср,пт")
    if text in DAYS_PRESETS:
        return list(DAYS_PRESETS[text])
    tokens = [t for t in re.split(r"[\s,;]+", text) if t]
    days: list[int] = []
    for token in tokens:
        if token not in WEEKDAY_ALIASES:
            raise ValidationError(
                f"Не удалось распознать день недели: «{token}». Пример: пн,ср,пт"
            )
        days.append(WEEKDAY_ALIASES[token])
    return validate_days(days)


def parse_time(raw: str) -> str:
    """Привести время к формату ЧЧ:ММ. Принимает ``9``, ``9:5``? нет — ``9:00``, ``09:00``."""
    text = (raw or "").strip().replace(".", ":")
    if re.fullmatch(r"\d{1,2}", text):  # «9» → «09:00»
        text = f"{text}:00"
    match = re.fullmatch(r"(\d{1,2}):(\d{1,2})", text)
    if not match:
        raise ValidationError(f"Некорректное время: «{raw}». Формат: ЧЧ:ММ, например 09:00")
    hours, minutes = int(match.group(1)), int(match.group(2))
    if not (0 <= hours <= 23 and 0 <= minutes <= 59):
        raise ValidationError(f"Некорректное время: «{raw}». Часы 00–23, минуты 00–59")
    return f"{hours:02d}:{minutes:02d}"


def parse_times(raw: str) -> list[str]:
    """Разобрать список времён напоминаний: ``09:00, 20:00``; «-» — без напоминаний."""
    text = (raw or "").strip().lower()
    if text in {"", "-", "—", "нет", "none", "off", "без напоминаний"}:
        return []
    tokens = [t for t in re.split(r"[\s,;]+", text) if t]
    if len(tokens) > MAX_REMINDER_TIMES:
        raise ValidationError(f"Слишком много напоминаний: максимум {MAX_REMINDER_TIMES}")
    return sorted({parse_time(t) for t in tokens})


def validate_reminder_times(times: Iterable[str]) -> list[str]:
    """Проверить и нормализовать список времён напоминаний."""
    result = {parse_time(str(t)) for t in times}
    if len(result) > MAX_REMINDER_TIMES:
        raise ValidationError(f"Слишком много напоминаний: максимум {MAX_REMINDER_TIMES}")
    return sorted(result)
