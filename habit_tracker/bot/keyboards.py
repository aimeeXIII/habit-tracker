"""Инлайн-клавиатуры Telegram-бота."""

from __future__ import annotations

from collections.abc import Sequence

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from habit_tracker.formatting import ICON_DONE, ICON_PENDING, WEEKDAYS_SHORT
from habit_tracker.services.notifications import DueNotification
from habit_tracker.services.stats import HabitStats, OverviewStats

# Название в кнопке обрезаем заранее: у Telegram лимит 64 байта на callback-кнопку,
# а кириллица занимает 2 байта на символ (26 символов + эмодзи уже рискованно).
MAX_BUTTON_NAME = 22


def _btn(text: str, callback_data: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=callback_data)


def _kb(rows: list[list[InlineKeyboardButton]]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _short(name: str, limit: int = MAX_BUTTON_NAME) -> str:
    return name if len(name) <= limit else name[: limit - 1] + "…"


def menu_kb() -> InlineKeyboardMarkup:
    return _kb(
        [
            [_btn("➕ Новая привычка", "wizard:start"), _btn("📋 Мои привычки", "habits:list")],
            [_btn("✅ Сегодня", "today:show"), _btn("📊 Статистика", "stats:overview")],
            [_btn("🌍 Часовой пояс", "tz:menu")],
        ]
    )


def cancel_kb() -> InlineKeyboardMarkup:
    return _kb([[_btn("❌ Отмена", "wizard:cancel")]])


def edit_cancel_kb() -> InlineKeyboardMarkup:
    return _kb([[_btn("❌ Отмена", "edit:cancel")]])


# ── Мастер новой привычки ───────────────────────────────────────────────────

def wizard_days_preset_kb() -> InlineKeyboardMarkup:
    return _kb(
        [
            [_btn("Каждый день", "wizard:days:all")],
            [
                _btn("По будням", "wizard:days:weekdays"),
                _btn("По выходным", "wizard:days:weekends"),
            ],
            [_btn("Выбрать дни…", "wizard:days:custom")],
            [_btn("❌ Отмена", "wizard:cancel")],
        ]
    )


def wizard_days_custom_kb(selected: set[int]) -> InlineKeyboardMarkup:
    def day_btn(day: int) -> InlineKeyboardButton:
        mark = " ✓" if day in selected else ""
        return _btn(f"{WEEKDAYS_SHORT[day]}{mark}", f"wizard:toggle:{day}")

    first_row = [day_btn(day) for day in range(4)]
    second_row = [day_btn(day) for day in range(4, 7)]
    done = (
        _btn("Готово ➡️", "wizard:days:done")
        if selected
        else _btn("Выберите хотя бы один день", "wizard:days:none")
    )
    return _kb([first_row, second_row, [done], [_btn("❌ Отмена", "wizard:cancel")]])


def wizard_confirm_kb() -> InlineKeyboardMarkup:
    return _kb(
        [
            [_btn("💾 Сохранить", "wizard:save")],
            [_btn("❌ Отмена", "wizard:cancel")],
        ]
    )


# ── Списки и карточки привычек ──────────────────────────────────────────────

def habits_list_kb(habits: Sequence[HabitStats]) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for item in habits:
        if item.done_today:
            mark = ICON_DONE
        elif item.scheduled_today:
            mark = ICON_PENDING
        else:
            mark = "·"
        label = f"{mark} {item.emoji} {_short(item.name)}"
        rows.append([_btn(label, f"habit:open:{item.habit_id}")])
    rows.append([_btn("➕ Добавить", "wizard:start"), _btn("🗄 Архив", "habits:archived")])
    rows.append([_btn("⬅️ Меню", "menu:show")])
    return _kb(rows)


def empty_habits_kb() -> InlineKeyboardMarkup:
    return _kb(
        [
            [_btn("➕ Создать привычку", "wizard:start")],
            [_btn("⬅️ Меню", "menu:show")],
        ]
    )


def habit_card_kb(item: HabitStats) -> InlineKeyboardMarkup:
    toggle_text = "↩️ Отменить сегодня" if item.done_today else "✅ Отметить сегодня"
    return _kb(
        [
            [_btn(toggle_text, f"habit:toggle:{item.habit_id}")],
            [
                _btn("📊 Статистика", f"stats:habit:{item.habit_id}"),
                _btn("✏️ Изменить", f"habit:edit:{item.habit_id}"),
            ],
            [
                _btn("🗑 В архив", f"habit:archive:{item.habit_id}"),
                _btn("⬅️ К списку", "habits:list"),
            ],
        ]
    )


def after_archive_kb(habit_id: int) -> InlineKeyboardMarkup:
    return _kb(
        [
            [
                _btn("♻️ Восстановить", f"habit:restore:{habit_id}"),
                _btn("🗄 Архив", "habits:archived"),
            ],
            [_btn("⬅️ К списку", "habits:list")],
        ]
    )


def archived_habit_kb(archived: Sequence[HabitStats]) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for item in archived:
        rows.append(
            [
                _btn(f"♻️ {_short(item.name, 24)}", f"habit:restore:{item.habit_id}"),
                _btn("🗑", f"habit:delete:{item.habit_id}"),
            ]
        )
    rows.append([_btn("⬅️ К привычкам", "habits:list")])
    return _kb(rows)


def back_to_habits_kb() -> InlineKeyboardMarkup:
    return _kb([[_btn("⬅️ К привычкам", "habits:list")]])


def confirm_delete_kb(habit_id: int) -> InlineKeyboardMarkup:
    return _kb(
        [
            [_btn("🗑 Да, удалить навсегда", f"habit:delete_yes:{habit_id}")],
            [_btn("⬅️ Отмена", "habits:archived")],
        ]
    )


# ── Сегодня, статистика, напоминания ────────────────────────────────────────

def today_kb(overview: OverviewStats) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for item in overview.habits:
        if not item.scheduled_today:
            continue
        mark = ICON_DONE if item.done_today else ICON_PENDING
        label = f"{mark} {item.emoji} {_short(item.name)}"
        rows.append([_btn(label, f"today:toggle:{item.habit_id}")])
    rows.append([_btn("📊 Статистика", "stats:overview"), _btn("⬅️ Меню", "menu:show")])
    return _kb(rows)


def stats_overview_kb() -> InlineKeyboardMarkup:
    return _kb(
        [
            [_btn("📋 Привычки", "habits:list"), _btn("✅ Сегодня", "today:show")],
            [_btn("⬅️ Меню", "menu:show")],
        ]
    )


def habit_stats_kb(habit_id: int) -> InlineKeyboardMarkup:
    return _kb(
        [
            [
                _btn("⬅️ К привычке", f"habit:open:{habit_id}"),
                _btn("📊 Все привычки", "stats:overview"),
            ],
        ]
    )


def reminder_kb(due: DueNotification) -> InlineKeyboardMarkup:
    date_part = due.local_date.isoformat()
    return _kb(
        [
            [_btn("✅ Выполнено", f"notif:done:{due.habit_id}:{date_part}")],
            [
                _btn("😴 +15 мин", f"notif:snooze:{due.habit_id}:{date_part}"),
                _btn("⏭ Пропустить сегодня", f"notif:skip:{due.habit_id}:{date_part}"),
            ],
        ]
    )


# ── Редактирование привычки ─────────────────────────────────────────────────

def edit_menu_kb(habit_id: int) -> InlineKeyboardMarkup:
    return _kb(
        [
            [
                _btn("✏️ Название", f"habit:edit_name:{habit_id}"),
                _btn("😀 Эмодзи", f"habit:edit_emoji:{habit_id}"),
            ],
            [
                _btn("📝 Описание", f"habit:edit_desc:{habit_id}"),
                _btn("🕘 Напоминания", f"habit:edit_times:{habit_id}"),
            ],
            [_btn("📅 Дни недели", f"habit:edit_days:{habit_id}")],
            [_btn("⬅️ Назад", f"habit:open:{habit_id}")],
        ]
    )


# ── Выбор времени напоминаний ───────────────────────────────────────────────

QUICK_TIMES = ("08:00", "09:00", "12:00", "18:00", "20:00", "21:00")


def _times_grid(prefix: str, selected: set[str]) -> list[list[InlineKeyboardButton]]:
    """Кнопки-времена: быстрые пресеты + уже выбранные нестандартные времена."""
    ordered = list(QUICK_TIMES) + sorted(t for t in selected if t not in QUICK_TIMES)
    buttons = [
        _btn(f"{time} ✓" if time in selected else time, f"{prefix}:toggle:{time}")
        for time in ordered
    ]
    return [buttons[i : i + 3] for i in range(0, len(buttons), 3)]


def wizard_times_kb(selected: set[str]) -> InlineKeyboardMarkup:
    rows = _times_grid("wiztime", selected)
    rows.append(
        [
            _btn("✏️ Своё время", "wiztime:custom"),
            _btn("🚫 Без напоминаний", "wiztime:none"),
        ]
    )
    done = (
        _btn("Готово ➡️", "wiztime:done")
        if selected
        else _btn("Сначала выберите время", "wiztime:done")
    )
    rows.append([done])
    rows.append([_btn("❌ Отмена", "wizard:cancel")])
    return _kb(rows)


def edit_times_kb(selected: set[str]) -> InlineKeyboardMarkup:
    rows = _times_grid("edittime", selected)
    rows.append([_btn("✏️ Своё время", "edittime:custom")])
    done = (
        _btn("💾 Сохранить", "edittime:done")
        if selected
        else _btn("💾 Без напоминаний", "edittime:done")
    )
    rows.append([done])
    rows.append([_btn("❌ Отмена", "edit:cancel")])
    return _kb(rows)


def custom_times_kb(prefix: str) -> InlineKeyboardMarkup:
    """Клавиатура ручного ввода времени: назад к кнопкам или отмена."""
    cancel_data = "wizard:cancel" if prefix == "wiztime" else "edit:cancel"
    return _kb(
        [
            [_btn("⬅️ К выбору времени", f"{prefix}:back")],
            [_btn("❌ Отмена", cancel_data)],
        ]
    )


def edit_days_kb(selected: set[int]) -> InlineKeyboardMarkup:
    def day_btn(day: int) -> InlineKeyboardButton:
        mark = " ✓" if day in selected else ""
        return _btn(f"{WEEKDAYS_SHORT[day]}{mark}", f"edit:toggle:{day}")

    first_row = [day_btn(day) for day in range(4)]
    second_row = [day_btn(day) for day in range(4, 7)]
    done = (
        _btn("Готово ➡️", "edit:days_done")
        if selected
        else _btn("Выберите хотя бы один день", "edit:days_none")
    )
    return _kb(
        [
            first_row,
            second_row,
            [done],
            [_btn("❌ Отмена", "edit:cancel")],
        ]
    )


# ── Часовой пояс ────────────────────────────────────────────────────────────

TIMEZONE_OPTIONS = (
    "Europe/Kaliningrad",
    "Europe/Moscow",
    "Asia/Yekaterinburg",
    "Asia/Novosibirsk",
    "Asia/Vladivostok",
    "Asia/Kamchatka",
)


def tz_kb() -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    options = list(TIMEZONE_OPTIONS)
    for i in range(0, len(options), 2):
        rows.append([_btn(zone, f"tz:set:{zone}") for zone in options[i : i + 2]])
    rows.append([_btn("✏️ Другой…", "tz:custom")])
    rows.append([_btn("⬅️ Меню", "menu:show")])
    return _kb(rows)

def tz_cancel_kb() -> InlineKeyboardMarkup:
    return _kb([[_btn("⬅️ К списку", "tz:menu"), _btn("⬅️ Меню", "menu:show")]])
