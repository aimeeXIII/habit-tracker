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


_NO_TIME_WORDS = {"", "-", "—", "–", "нет", "none", "off", "без напоминаний", "no"}

# Маркеры времени суток: «утра»/«am» — как есть, «вечера»/«pm» — +12 часов.
_AM_WORDS = {"am", "a.m", "a.m.", "утра", "утром", "ночи", "ночью"}
_PM_WORDS = {"pm", "p.m", "p.m.", "вечера", "вечером", "дня", "днем", "днём"}

# Слова-связки между числом и маркером: «9 часов вечера», «9 ч 30», «9:30 минут».
_CLOCK_WORDS = (
    r"(?:am|pm|a\.m\.?|p\.m\.?|утра|утром|вечера|вечером|дня|днем|днём|ночи|ночью|"
    r"час(?:ов|а)?|ч\.?|h|минут(?:ы|а)?|мин\.?)"
)


def _normalize_time_text(raw: str) -> str:
    """Нижний регистр, единые разделители, без предлогов и хвостовой пунктуации."""
    text = (raw or "").strip().lower().replace("ё", "е")
    text = text.replace("：", ":").replace("–", "-").replace("—", "-")
    text = text.rstrip(",;. ")
    text = re.sub(r"^(?:в|во|на|at)\s+", "", text)
    return text


def parse_time(raw: str) -> str:
    """Привести время к формату ЧЧ:ММ.

    Поддерживаются форматы: ``9``, ``09``, ``9:5``, ``9:30``, ``9.30``, ``9-30``,
    ``09 : 30``, ``930``, ``0930``, ``9ч30``, ``9 ч 30``, ``9 часов 30 минут``,
    ``9 утра``, ``9 вечера``, ``9 pm``, ``12 am``, ``в 9 утра``, ``полдень``, ``полночь``.
    """
    original = (raw or "").strip()
    text = _normalize_time_text(original)
    if not text:
        raise ValidationError(
            f"Некорректное время: «{original}». Формат: ЧЧ:ММ, например 09:00"
        )

    meridiem: str | None = None
    match_meridiem = re.search(rf"^(.*?)\s*({_CLOCK_WORDS}\.?)$", text)
    if match_meridiem:
        base, marker = match_meridiem.group(1).strip(), match_meridiem.group(2).rstrip(".")
        if base and marker in (_AM_WORDS | _PM_WORDS):
            meridiem = "am" if marker in _AM_WORDS else "pm"
            text = base
        elif base and marker in {"ч", "h", "час", "часа", "часов"}:
            text = base  # «9 часов» → «9»
        elif base and marker.startswith(("минут", "мин")):
            text = base  # «9:30 минут» → «9:30»
        elif base and marker in {"ч", "h"}:
            text = base

    if text in {"полдень", "noon"}:
        return "12:00"
    if text in {"полночь", "midnight"}:
        return "00:00"

    # «9ч30» / «9 ч 30» / «9 часов 30» → «9:30»; «9ч» / «9 часов» → «9»
    text = re.sub(r"\s*(?:час(?:ов|а)?|ч\.?|h)\s*(?=\d)", ":", text)
    text = re.sub(r"\s*(?:час(?:ов|а)?|ч\.?|h)\s*$", "", text)
    text = re.sub(r"\s*(?:минут(?:ы|а)?|мин\.?)\s*$", "", text)
    # «09 : 30», «9.30», «9-30» → «09:30» / «9:30»
    text = re.sub(r"\s*[:.\-]\s*", ":", text).strip()

    if re.fullmatch(r"\d{1,2}", text):  # «9» → «09:00»
        text = f"{text}:00"
    elif re.fullmatch(r"\d{3,4}", text):  # «930» → «09:30», «0930» → «09:30»
        digits = text.zfill(4)
        text = f"{digits[:2]}:{digits[2:]}"

    match = re.fullmatch(r"(\d{1,2}):(\d{1,2})", text)
    if not match:
        raise ValidationError(
            f"Некорректное время: «{original}». Формат: ЧЧ:ММ, например 09:00"
        )
    hours, minutes = int(match.group(1)), int(match.group(2))
    if meridiem == "am" and hours == 12:
        hours = 0
    elif meridiem == "pm" and hours < 12:
        hours += 12
    if not (0 <= hours <= 23 and 0 <= minutes <= 59):
        raise ValidationError(f"Некорректное время: «{original}». Часы 00–23, минуты 00–59")
    return f"{hours:02d}:{minutes:02d}"


def parse_times(raw: str) -> list[str]:
    """Разобрать список времён напоминаний.

    Разделители — запятая, точка с запятой, перевод строки или пробел:
    ``09:00, 20:00``, ``9 утра, 9 вечера``, ``09:00 20:00``, ``9, 12, 18``.
    «-» — без напоминаний.
    """
    text = _normalize_time_text(raw)
    if text in _NO_TIME_WORDS:
        return []

    results: set[str] = set()
    chunks = [chunk.strip() for chunk in re.split(r"[,;\n]+", text) if chunk.strip()]
    for chunk in chunks:
        try:
            results.add(parse_time(chunk))
            continue
        except ValidationError:
            pass
        # внутри одного чанка может быть несколько времён через пробел:
        # «09:00 20:00», «9 am 9 pm», «9 утра 9 вечера»
        glued = re.sub(rf"(?<=\d)\s+(?={_CLOCK_WORDS}(?=\s|$))", "_", chunk)
        for token in glued.split():
            results.add(parse_time(token.replace("_", " ")))
        if len(results) > MAX_REMINDER_TIMES:
            raise ValidationError(f"Слишком много напоминаний: максимум {MAX_REMINDER_TIMES}")
    if len(results) > MAX_REMINDER_TIMES:
        raise ValidationError(f"Слишком много напоминаний: максимум {MAX_REMINDER_TIMES}")
    return sorted(results)


def validate_reminder_times(times: Iterable[str]) -> list[str]:
    """Проверить и нормализовать список времён напоминаний."""
    result = {parse_time(str(t)) for t in times}
    if len(result) > MAX_REMINDER_TIMES:
        raise ValidationError(f"Слишком много напоминаний: максимум {MAX_REMINDER_TIMES}")
    return sorted(result)
