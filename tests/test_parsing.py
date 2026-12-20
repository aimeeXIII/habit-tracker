"""Тесты разбора расписания, времени и форматирования."""

from __future__ import annotations

from datetime import date, datetime

import pytest

from habit_tracker.errors import ValidationError
from habit_tracker.formatting import (
    DAYS_FORMS,
    cell_icon,
    format_date_ru,
    format_days,
    format_schedule,
    format_strip,
    format_times,
    plural_ru,
    pluralize,
)
from habit_tracker.services.stats import DayCell
from habit_tracker.utils.time import (
    local_now,
    local_today,
    parse_days,
    parse_time,
    parse_times,
    utcnow,
    validate_days,
    validate_reminder_times,
    validate_timezone,
)

# ── parse_days / validate_days ──────────────────────────────────────────────

def test_parse_days_presets():
    assert parse_days("daily") == [0, 1, 2, 3, 4, 5, 6]
    assert parse_days("каждый день") == [0, 1, 2, 3, 4, 5, 6]
    assert parse_days("weekdays") == [0, 1, 2, 3, 4]
    assert parse_days("Будни") == [0, 1, 2, 3, 4]
    assert parse_days("weekends") == [5, 6]
    assert parse_days("выходные") == [5, 6]


def test_parse_days_custom_names_and_case():
    assert parse_days("пн,ср,пт") == [0, 2, 4]
    assert parse_days("Mon, WED, fri") == [0, 2, 4]
    assert parse_days("вс пт пт") == [4, 6]
    assert parse_days("понедельник;воскресенье") == [0, 6]


@pytest.mark.parametrize("raw", ["", "   ", "foo", "пн,bar", "неделя"])
def test_parse_days_invalid(raw):
    with pytest.raises(ValidationError):
        parse_days(raw)


def test_validate_days():
    assert validate_days([6, 0, 6, 1]) == [0, 1, 6]
    with pytest.raises(ValidationError):
        validate_days([])
    with pytest.raises(ValidationError):
        validate_days([7])
    with pytest.raises(ValidationError):
        validate_days([-1])
    with pytest.raises(ValidationError):
        validate_days([True])


# ── parse_time / parse_times ────────────────────────────────────────────────

def test_parse_time_variants():
    assert parse_time("9") == "09:00"
    assert parse_time("09:05") == "09:05"
    assert parse_time("9:5") == "09:05"
    assert parse_time(" 20.30 ") == "20:30"
    assert parse_time("0:00") == "00:00"
    assert parse_time("23:59") == "23:59"


def test_parse_time_tolerates_spaces_around_colon():
    # как часто набирают на телефоне: «09 :00», «09: 00», «09 : 00»
    assert parse_time("09 :00") == "09:00"
    assert parse_time("09: 00") == "09:00"
    assert parse_time(" 9 : 30 ") == "09:30"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("09", "09:00"),
        ("0900", "09:00"),
        ("930", "09:30"),
        ("1230", "12:30"),
        ("2359", "23:59"),
        ("9.30", "09:30"),
        ("9-30", "09:30"),
        ("9ч30", "09:30"),
        ("9 ч 30", "09:30"),
        ("9ч", "09:00"),
        ("9 часов", "09:00"),
        ("9 часов 30 минут", "09:30"),
        ("9:30 минут", "09:30"),
        ("9 утра", "09:00"),
        ("в 9 утра", "09:00"),
        ("9 вечера", "21:00"),
        ("9 вечером", "21:00"),
        ("9:30 вечера", "21:30"),
        ("9 pm", "21:00"),
        ("9 p.m.", "21:00"),
        ("12 am", "00:00"),
        ("12 pm", "12:00"),
        ("12 ночи", "00:00"),
        ("12 дня", "12:00"),
        ("полдень", "12:00"),
        ("в полночь", "00:00"),
        ("21 час", "21:00"),
    ],
)
def test_parse_time_extended_formats(raw, expected):
    assert parse_time(raw) == expected


@pytest.mark.parametrize("raw", ["25:00", "12:60", "abc", ":", "am", "9:", "24:00", "9300"])
def test_parse_time_extended_rejects_garbage(raw):
    with pytest.raises(ValidationError):
        parse_time(raw)


@pytest.mark.parametrize("raw", ["", "24:00", "25:00", "12:60", "abc", "12:345", "-1:00", ":"])
def test_parse_time_invalid(raw):
    with pytest.raises(ValidationError):
        parse_time(raw)


def test_parse_time_error_quotes_original_value():
    with pytest.raises(ValidationError, match="«25 :00»"):
        parse_time("25 :00")


def test_parse_times():
    assert parse_times("-") == []
    assert parse_times("") == []
    assert parse_times("нет") == []
    assert parse_times("без напоминаний") == []
    assert parse_times("20:00, 9:00") == ["09:00", "20:00"]
    assert parse_times("09:00 9:00; 20:00") == ["09:00", "20:00"]


def test_parse_times_tolerates_spaces_around_colon():
    # реальный кейс из Telegram: «09 :00» не должен давать ошибку
    assert parse_times("09 :00") == ["09:00"]
    assert parse_times("09 :00, 20 : 00") == ["09:00", "20:00"]
    assert parse_times("09.00 20.30") == ["09:00", "20:30"]


def test_parse_times_extended_formats():
    assert parse_times("9, 12, 18") == ["09:00", "12:00", "18:00"]
    assert parse_times("9 утра, 9 вечера") == ["09:00", "21:00"]
    assert parse_times("9 am 9 pm") == ["09:00", "21:00"]
    assert parse_times("09:00 20:00") == ["09:00", "20:00"]
    assert parse_times("9ч30, 21ч") == ["09:30", "21:00"]
    assert parse_times("9 утра 9 вечера") == ["09:00", "21:00"]
    assert parse_times("полдень, полночь") == ["00:00", "12:00"]


def test_parse_times_too_many():
    raw = ",".join(f"{hour:02d}:00" for hour in range(13))
    with pytest.raises(ValidationError):
        parse_times(raw)


def test_validate_reminder_times():
    assert validate_reminder_times([]) == []
    assert validate_reminder_times(["9", "20:00", "09:00"]) == ["09:00", "20:00"]
    with pytest.raises(ValidationError):
        validate_reminder_times(["99:99"])


# ── Часовые пояса и время ───────────────────────────────────────────────────

def test_validate_timezone():
    assert validate_timezone("Europe/Moscow") == "Europe/Moscow"
    with pytest.raises(ValidationError):
        validate_timezone("")
    with pytest.raises(ValidationError):
        validate_timezone("Mars/Phobos")


def test_local_time_conversion():
    moment = datetime(2026, 3, 10, 23, 30)  # UTC
    assert local_today("UTC", moment) == date(2026, 3, 10)
    assert local_today("Europe/Moscow", moment) == date(2026, 3, 11)
    local = local_now("Europe/Moscow", moment)
    assert (local.hour, local.minute) == (2, 30)
    assert local.tzinfo is not None


def test_local_time_accepts_aware_datetime():
    aware = datetime(2026, 3, 10, 6, 0, tzinfo=__import__("datetime").timezone.utc)
    local = local_now("Europe/Moscow", aware)
    assert (local.hour, local.minute) == (9, 0)


def test_utcnow_is_naive():
    assert utcnow().tzinfo is None


# ── Форматирование ──────────────────────────────────────────────────────────

@pytest.mark.parametrize(
    ("n", "expected"),
    [(1, "день"), (2, "дня"), (4, "дня"), (5, "дней"), (11, "дней"),
     (12, "дней"), (21, "день"), (22, "дня"), (25, "дней"), (101, "день"), (0, "дней")],
)
def test_plural_ru(n, expected):
    assert plural_ru(n, DAYS_FORMS) == expected


def test_pluralize():
    assert pluralize(3, DAYS_FORMS) == "3 дня"


def test_format_days():
    assert format_days([0, 1, 2, 3, 4, 5, 6]) == "каждый день"
    assert format_days([0, 1, 2, 3, 4]) == "по будням"
    assert format_days([5, 6]) == "по выходным"
    assert format_days([0, 2, 4]) == "Пн, Ср, Пт"
    assert format_days([6]) == "Вс"
    assert format_days([]) == "нет дней"


def test_format_times_and_schedule():
    assert format_times([]) == "без напоминаний"
    assert format_times(["09:00", "20:00"]) == "09:00, 20:00"
    assert format_schedule([0, 1, 2, 3, 4], ["09:00"]) == "по будням · 09:00"
    assert format_schedule([0, 2], []) == "Пн, Ср"


def test_format_date_ru():
    assert format_date_ru(date(2026, 12, 20)) == "20 декабря"
    assert format_date_ru(date(2026, 1, 5)) == "5 января"


def test_day_cell_icons_and_strip():
    cells = [
        DayCell(day=date(2026, 1, 5), scheduled=True, done=True),   # Пн
        DayCell(day=date(2026, 1, 6), scheduled=True, done=False),  # Вт
        DayCell(day=date(2026, 1, 7), scheduled=False, done=False), # Ср
    ]
    assert [cell_icon(c) for c in cells] == ["✅", "⬜", "·"]
    # день недели и иконка склеены неразрывным пробелом (не разрываются при переносе)
    assert format_strip(cells) == "Пн\u00a0✅ Вт\u00a0⬜ Ср\u00a0·"
    assert format_strip(cells, with_weekdays=False) == "✅ ⬜ ·"
