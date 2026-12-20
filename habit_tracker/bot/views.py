"""Тексты сообщений Telegram-бота (HTML-разметка).

Все пользовательские данные экранируются через :func:`html.escape`, чтобы
имена и описания привычек не ломали разметку Telegram.
"""

from __future__ import annotations

from collections.abc import Sequence
from html import escape

from habit_tracker.formatting import (
    DAYS_FORMS,
    format_date_ru,
    format_days,
    format_strip,
    format_times,
    plural_ru,
)
from habit_tracker.services.notifications import DueNotification
from habit_tracker.services.stats import HabitStats, OverviewStats


def progress_emoji(done: int, total: int, width: int = 12) -> str:
    """Полоса прогресса из квадратиков: 🟩🟩⬜⬜."""
    if total <= 0:
        return ""
    if total <= width:
        filled = max(0, min(total, done))
        return "🟩" * filled + "⬜" * (total - filled)
    scaled = round(width * done / total)
    filled = max(0, min(width, scaled))
    return "🟩" * filled + "⬜" * (width - filled)


def welcome_text(first_name: str = "") -> str:
    name = escape(first_name) if first_name else "друг"
    return (
        f"👋 <b>Привет, {name}!</b>\n\n"
        "Я <b>Habit Tracker</b> — помогу завести полезные привычки, напомню о них "
        "вовремя и покажу статистику.\n\n"
        "<b>Что умею</b>\n"
        "• создавать привычки с расписанием и напоминаниями;\n"
        "• отмечать выполнение в одно касание;\n"
        "• считать серии 🔥 и процент выполнения;\n"
        "• присылать напоминания в нужное время.\n\n"
        "Выберите действие в меню ниже или отправьте /help."
    )


def help_text() -> str:
    return (
        "❓ <b>Помощь</b>\n\n"
        "/start — приветствие и меню\n"
        "/menu — главное меню\n"
        "/habits — список привычек\n"
        "/add — создать привычку (мастер)\n"
        "/today — чек-лист на сегодня\n"
        "/stats — статистика\n"
        "/tz — часовой пояс\n"
        "/cancel — отменить текущее действие\n"
        "/help — эта справка\n\n"
        "💡 Привычку можно отметить в один тап из чек-листа или карточки.\n"
        "Напоминания приходят в заданное время по вашему часовому поясу."
    )


def today_status_text(item: HabitStats) -> str:
    if item.done_today:
        return "✅ выполнено"
    if item.scheduled_today:
        return "⬜ ещё не отмечено"
    return "· не по расписанию"


def habits_list_text(habits: Sequence[HabitStats]) -> str:
    if not habits:
        return (
            "📋 <b>Мои привычки</b>\n\n"
            "Пока нет ни одной привычки. Создайте первую — это займёт минуту!"
        )
    return (
        "📋 <b>Мои привычки</b>\n\n"
        "Нажмите на привычку, чтобы открыть карточку."
    )


def habit_card_text(item: HabitStats) -> str:
    parts = [f"{escape(item.emoji)} <b>{escape(item.name)}</b>"]
    if item.description:
        parts.append(f"<i>{escape(item.description)}</i>")
    parts.append("")
    parts.append(f"📅 Расписание: <b>{escape(format_days(item.days_of_week))}</b>")
    parts.append(f"⏰ Напоминания: {escape(format_times(item.reminder_times))}")
    parts.append("")
    parts.append(
        f"🔥 Серия: <b>{item.current_streak}</b> {plural_ru(item.current_streak, DAYS_FORMS)}"
        f" · рекорд {item.longest_streak}"
    )
    parts.append(
        f"📈 Выполнение: <b>{item.completion_rate}%</b> · отметок: {item.total_completions}"
    )
    parts.append(f"Сегодня: {today_status_text(item)}")
    parts.append("")
    parts.append(f"Последние {len(item.week_cells)} дней:")
    parts.append(escape(format_strip(item.week_cells)))
    return "\n".join(parts)


def habit_created_text(item: HabitStats) -> str:
    return "🎉 <b>Привычка создана!</b>\n\n" + habit_card_text(item)


def today_text(overview: OverviewStats) -> str:
    head = f"📅 <b>Сегодня, {format_date_ru(overview.today)}</b>"
    if overview.scheduled_today == 0:
        text = f"{head}\n\nНа сегодня запланированных привычек нет. Отдыхайте! 🎉"
        if overview.active_habits:
            text += f"\n\n<i>Активных привычек: {overview.active_habits}</i>"
        return text
    bar = progress_emoji(overview.done_today, overview.scheduled_today)
    return (
        f"{head}\n{bar} <b>{overview.done_today} из {overview.scheduled_today}</b>\n\n"
        "Нажмите на привычку, чтобы отметить или снять отметку."
    )


def stats_overview_text(overview: OverviewStats) -> str:
    lines = [
        "📊 <b>Статистика</b>",
        f"<i>{format_date_ru(overview.today)}</i>",
        "",
        f"✅ Сегодня: <b>{overview.done_today}/{overview.scheduled_today}</b>",
        f"📆 За 7 дней: <b>{overview.week_rate}%</b> "
        f"({overview.week_done} из {overview.week_scheduled})",
    ]
    if overview.best_streak_habit:
        lines.append(
            f"🔥 Лучшая серия: <b>{overview.best_current_streak}</b> · "
            f"{escape(overview.best_streak_habit)}"
        )
    lines.append(f"📌 Активных привычек: <b>{overview.active_habits}</b>")
    if overview.habits:
        lines.append("")
        lines.append("<b>По привычкам</b>")
        for item in overview.habits:
            lines.append("")
            lines.append(f"{escape(item.emoji)} <b>{escape(item.name)}</b>")
            lines.append(
                f"   🔥 {item.current_streak} · рекорд {item.longest_streak}"
                f" · {item.completion_rate}%"
            )
            lines.append(f"   {escape(format_strip(item.week_cells))}")
    return "\n".join(lines)


def habit_stats_text(item: HabitStats) -> str:
    return "\n".join(
        [
            f"📊 <b>Статистика: {escape(item.emoji)} {escape(item.name)}</b>",
            "",
            f"🔥 Текущая серия: <b>{item.current_streak}</b> "
            f"{plural_ru(item.current_streak, DAYS_FORMS)}",
            f"🏆 Рекорд: <b>{item.longest_streak}</b> "
            f"{plural_ru(item.longest_streak, DAYS_FORMS)}",
            f"📈 Выполнение: <b>{item.completion_rate}%</b>",
            f"✅ Отметок всего: <b>{item.total_completions}</b>",
            f"🗓 Старт: {format_date_ru(item.start_date)}",
            "",
            "Последние 7 дней:",
            escape(format_strip(item.week_cells)),
        ]
    )


def reminder_text(due: DueNotification) -> str:
    return (
        "⏰ <b>Напоминание</b>\n\n"
        f"{escape(due.emoji)} <b>{escape(due.habit_name)}</b>\n"
        "Пора выполнить привычку!"
    )


# ── Мастер создания привычки ────────────────────────────────────────────────

def ask_name_text() -> str:
    return (
        "➕ <b>Новая привычка</b>\n\n"
        "<b>Шаг 1 из 5.</b> Напишите название привычки (до 100 символов).\n"
        "<i>Например: Читать 20 минут</i>"
    )


def ask_description_text() -> str:
    return (
        "<b>Шаг 2 из 5.</b> Добавьте описание привычки (необязательно, до 500 символов).\n\n"
        "<i>Например: 20 минут перед сном, телефон в другой комнате</i>\n"
        "Отправьте <code>-</code>, чтобы пропустить."
    )


def ask_days_text() -> str:
    return (
        "<b>Шаг 3 из 5.</b> В какие дни недели выполнять привычку?\n\n"
        "Выберите вариант на кнопках ниже."
    )


def choose_days_text() -> str:
    return "<b>Шаг 3 из 5.</b> Отметьте нужные дни недели и нажмите «Готово ➡️»."


def ask_times_text() -> str:
    return (
        "<b>Шаг 4 из 5.</b> Во сколько напоминать?\n\n"
        "Выберите время на кнопках (можно несколько) или нажмите «✏️ Своё время».\n"
        "Без напоминаний — «🚫 Без напоминаний»."
    )


def ask_times_custom_text() -> str:
    return (
        "✏️ <b>Своё время</b>\n\n"
        "Напишите одно или несколько времён через запятую, например: "
        "<code>09:00, 13:00, 18:00</code>.\n"
        "Понимаю форматы: <code>9</code>, <code>9:30</code>, <code>9.30</code>, "
        "<code>930</code>, <code>9ч30</code>, <code>9 утра</code>, "
        "<code>9 вечера</code>, <code>полдень</code>.\n"
        "Без напоминаний — отправьте <code>-</code>."
    )


def ask_emoji_text() -> str:
    return (
        "<b>Шаг 5 из 5.</b> Эмодзи для привычки?\n\n"
        "Отправьте один эмодзи (например, 📚) или <code>-</code>, чтобы оставить 🎯."
    )


def wizard_summary_text(
    name: str,
    days: Sequence[int],
    times: Sequence[str],
    emoji: str,
    description: str | None = None,
) -> str:
    lines = [f"{escape(emoji)} <b>{escape(name)}</b>"]
    if description:
        lines.append(f"<i>{escape(description)}</i>")
    lines.append(f"📅 {escape(format_days(days))}")
    lines.append(f"⏰ {escape(format_times(times))}")
    return "<b>Проверьте привычку</b>\n\n" + "\n".join(lines) + "\n\nСохранить?"


# ── Редактирование привычки ─────────────────────────────────────────────────

def edit_menu_text(item: HabitStats) -> str:
    return f"✏️ <b>Что изменить?</b>\n\n{escape(item.emoji)} <b>{escape(item.name)}</b>"


def ask_edit_name_text() -> str:
    return "✏️ Введите новое название привычки (до 100 символов)."


def ask_edit_emoji_text() -> str:
    return "😀 Отправьте новый эмодзи для привычки (или «-», чтобы вернуть 🎯)."


def ask_edit_description_text() -> str:
    return (
        "📝 Отправьте новое описание привычки (до 500 символов).\n"
        "Чтобы убрать описание — отправьте <code>-</code>."
    )


def edit_times_text() -> str:
    return (
        "🕘 <b>Напоминания</b>\n\n"
        "Отметьте время на кнопках (можно несколько) или нажмите «✏️ Своё время».\n"
        "Снимите все отметки, чтобы оставить привычку без напоминаний."
    )


def choose_edit_days_text() -> str:
    return "📅 Отметьте нужные дни недели и нажмите «Готово ➡️»."


# ── Архив ───────────────────────────────────────────────────────────────────

def archived_text(archived: Sequence[HabitStats]) -> str:
    if not archived:
        return "🗄 <b>Архив</b>\n\nАрхив пуст."
    return "🗄 <b>Архив</b>\n\nВыберите привычку для восстановления или удаления:"


def delete_confirm_text(name: str) -> str:
    return (
        f"⚠️ Удалить привычку «{escape(name)}» навсегда?\n\n"
        "Вся история отметок будет потеряна. Это действие необратимо."
    )


# ── Часовой пояс ────────────────────────────────────────────────────────────

def tz_menu_text(timezone: str) -> str:
    return (
        "🌍 <b>Часовой пояс</b>\n\n"
        f"Текущий: <code>{escape(timezone)}</code>\n\n"
        "Выберите из списка или отправьте IANA-название сообщением "
        "(например, <code>Europe/Samara</code>)."
    )


def tz_ask_custom_text() -> str:
    return (
        "🌍 Отправьте IANA-название часового пояса сообщением.\n"
        "<i>Например: Europe/Samara</i>"
    )


def tz_done_text(timezone: str) -> str:
    return f"✅ Часовой пояс изменён: <code>{escape(timezone)}</code>"


# ── Недельная сводка ────────────────────────────────────────────────────────

def weekly_digest_text(overview: OverviewStats) -> str:
    lines = [
        "🗓 <b>Итоги недели</b>",
        f"<i>{format_date_ru(overview.today)}</i>",
        "",
        f"📆 Выполнено за 7 дней: <b>{overview.week_rate}%</b> "
        f"({overview.week_done} из {overview.week_scheduled})",
        f"📌 Активных привычек: <b>{overview.active_habits}</b>",
    ]
    if overview.best_streak_habit:
        lines.append(
            f"🔥 Лучшая серия: <b>{overview.best_current_streak}</b> · "
            f"{escape(overview.best_streak_habit)}"
        )
    if overview.habits:
        lines.append("")
        lines.append("<b>По привычкам</b>")
        for item in overview.habits:
            lines.append(
                f"{escape(item.emoji)} <b>{escape(item.name)}</b> — "
                f"🔥 {item.current_streak} · рекорд {item.longest_streak} · "
                f"{item.completion_rate}%"
            )
    lines.append("")
    if overview.week_scheduled == 0:
        lines.append("На этой неделе не было запланированных привычек.")
    elif overview.week_rate >= 50:
        lines.append("Так держать! 💪")
    else:
        lines.append("Новая неделя — новый старт! 💪")
    return "\n".join(lines)
