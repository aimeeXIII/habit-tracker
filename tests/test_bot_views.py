"""Тесты текстов Telegram-бота: содержимое и экранирование HTML."""

from __future__ import annotations

from datetime import date

from habit_tracker.bot import views
from habit_tracker.services import stats as stats_service
from habit_tracker.services.notifications import DueNotification

MON = date(2026, 1, 5)
SAT = date(2026, 1, 10)


def add_done(session, habit, *days: date) -> None:
    from habit_tracker.services import completions as completions_service

    today = max(days)
    for day in days:
        completions_service.mark_done(session, habit, day=day, today=today)
    session.commit()


def test_welcome_and_help_escape_name():
    text = views.welcome_text("A & <B>")
    assert "A &amp; &lt;B&gt;" in text
    assert "Habit Tracker" in text
    assert "Помощь" in views.help_text()
    assert "/today" in views.help_text()


def test_progress_emoji():
    assert views.progress_emoji(0, 4) == "⬜⬜⬜⬜"
    assert views.progress_emoji(2, 4) == "🟩🟩⬜⬜"
    assert views.progress_emoji(4, 4) == "🟩🟩🟩🟩"
    assert views.progress_emoji(5, 10) == "🟩" * 5 + "⬜" * 5
    assert views.progress_emoji(0, 0) == ""
    # больше 12 — масштабируется до 12 квадратиков
    assert views.progress_emoji(10, 20) == "🟩" * 6 + "⬜" * 6


def test_habits_list_text():
    assert "Пока нет ни одной привычки" in views.habits_list_text([])
    assert "Мои привычки" in views.habits_list_text([])


def test_habit_card_text(session, make_habit):
    habit = make_habit(
        name="Читать",
        emoji="📚",
        description="20 минут перед сном",
        reminder_times=["09:00", "21:00"],
        start_date=date(2026, 1, 1),
    )
    add_done(session, habit, date(2026, 1, 8), date(2026, 1, 9), SAT)
    item = stats_service.habit_stats(session, habit, today=SAT)

    text = views.habit_card_text(item)
    assert "📚" in text
    assert "<b>Читать</b>" in text
    assert "20 минут перед сном" in text
    assert "каждый день" in text
    assert "09:00, 21:00" in text
    assert "Серия: <b>3</b>" in text
    assert "рекорд 3" in text
    assert "Выполнение: <b>" in text
    assert "Сегодня: ✅ выполнено" in text
    assert "Последние 7 дней" in text


def test_habit_card_escapes_user_data(session, make_habit):
    habit = make_habit(
        name="<script>alert(1)</script>",
        description="<i>курсив</i> & <b>жирный</b>",
        emoji="<x>",
        start_date=date(2026, 1, 1),
    )
    item = stats_service.habit_stats(session, habit, today=SAT)
    text = views.habit_card_text(item)

    assert "<script>" not in text
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in text
    assert "<i>курсив</i>" not in text
    assert "&lt;i&gt;курсив&lt;/i&gt;" in text
    assert "&lt;x&gt;" in text


def test_habit_created_and_stats_texts(session, make_habit):
    habit = make_habit(name="Вода", start_date=date(2026, 1, 1))
    add_done(session, habit, SAT)
    item = stats_service.habit_stats(session, habit, today=SAT)

    created = views.habit_created_text(item)
    assert "Привычка создана" in created and "Вода" in created

    detail = views.habit_stats_text(item)
    assert "Статистика:" in detail
    assert "Текущая серия" in detail
    assert "Рекорд" in detail
    assert "Выполнение" in detail
    assert "Последние 7 дней" in detail


def test_today_text_with_scheduled_habit(session, user, make_habit):
    habit = make_habit(name="Читать", start_date=date(2026, 1, 1))
    add_done(session, habit, SAT)
    overview = stats_service.overview(session, user, today=SAT)

    text = views.today_text(overview)
    assert "Сегодня, 10 января" in text
    assert "<b>1 из 1</b>" in text
    assert "🟩" in text


def test_today_text_when_nothing_scheduled(session, user, make_habit):
    make_habit(name="Бег", days_of_week=[0, 1, 2, 3, 4], start_date=MON)
    overview = stats_service.overview(session, user, today=SAT)  # суббота — не по расписанию
    text = views.today_text(overview)
    assert "запланированных привычек нет" in text
    assert "Активных привычек: 1" in text


def test_stats_overview_text(session, user, make_habit):
    habit = make_habit(name="Читать", emoji="📚", start_date=MON)
    add_done(session, habit, date(2026, 1, 9), SAT)
    overview = stats_service.overview(session, user, today=SAT)

    text = views.stats_overview_text(overview)
    assert "Статистика" in text
    assert "Сегодня:" in text
    assert "За 7 дней:" in text
    assert "Лучшая серия" in text
    assert "📚 <b>Читать</b>" in text


def test_stats_overview_text_empty(session, user):
    overview = stats_service.overview(session, user, today=SAT)
    text = views.stats_overview_text(overview)
    assert "Статистика" in text
    assert "По привычкам" not in text


def test_reminder_text_escapes():
    due = DueNotification(
        habit_id=1,
        user_id=2,
        telegram_id=555,
        channel="telegram",
        habit_name="<b>Читать</b>",
        emoji="📚",
        reminder_time="09:00",
        local_date=SAT,
        timezone="UTC",
    )
    text = views.reminder_text(due)
    assert "Напоминание" in text
    assert "&lt;b&gt;Читать&lt;/b&gt;" in text
    assert "Пора выполнить привычку" in text


def test_wizard_and_edit_texts(session, make_habit):
    ask = views.ask_name_text()
    assert "Шаг 1 из 4" in ask
    assert "Шаг 2 из 4" in views.ask_days_text()
    assert "09:00" in views.ask_times_text()
    assert "📚" in views.ask_emoji_text()

    summary = views.wizard_summary_text("<Читать>", [0, 2], ["09:00"], "📚")
    assert "&lt;Читать&gt;" in summary
    assert "Пн, Ср" in summary
    assert "09:00" in summary

    habit = make_habit(name="Читать", start_date=MON)
    item = stats_service.habit_stats(session, habit, today=MON)
    menu_text = views.edit_menu_text(item)
    assert "Что изменить" in menu_text
    assert "Читать" in menu_text
    assert "новое название" in views.ask_edit_name_text().lower()
    assert "09:00" in views.ask_edit_times_text()


def test_archive_delete_tz_texts():
    assert "Архив пуст" in views.archived_text([])
    assert "Архив" in views.archived_text(["x"])
    assert "&lt;x&gt;" in views.delete_confirm_text("<x>")
    assert "Europe/Moscow" in views.tz_menu_text("Europe/Moscow")
    assert "IANA" in views.tz_ask_custom_text()
    assert "Asia/Novosibirsk" in views.tz_done_text("Asia/Novosibirsk")
