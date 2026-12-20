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
    assert "Шаг 1 из 5" in ask
    description = views.ask_description_text()
    assert "Шаг 2 из 5" in description
    assert "пропустить" in description.lower()
    assert "Шаг 3 из 5" in views.ask_days_text()
    assert "Шаг 3 из 5" in views.choose_days_text()
    ask_times = views.ask_times_text()
    assert "Шаг 4 из 5" in ask_times
    assert "кнопк" in ask_times.lower()
    custom_times = views.ask_times_custom_text()
    assert "09:00" in custom_times
    assert "9 утра" in custom_times
    assert "930" in custom_times
    emoji_prompt = views.ask_emoji_text()
    assert "Шаг 5 из 5" in emoji_prompt
    assert "📚" in emoji_prompt

    summary = views.wizard_summary_text("<Читать>", [0, 2], ["09:00"], "📚")
    assert "&lt;Читать&gt;" in summary
    assert "Пн, Ср" in summary
    assert "09:00" in summary
    assert "Сохранить?" in summary

    summary_with_desc = views.wizard_summary_text(
        "Читать", [0], ["09:00"], "📚", description="<курсив>"
    )
    assert "&lt;курсив&gt;" in summary_with_desc

    habit = make_habit(name="Читать", start_date=MON)
    item = stats_service.habit_stats(session, habit, today=MON)
    menu_text = views.edit_menu_text(item)
    assert "Что изменить" in menu_text
    assert "Читать" in menu_text
    assert "новое название" in views.ask_edit_name_text().lower()
    assert "эмодзи" in views.ask_edit_emoji_text().lower()
    assert "описание" in views.ask_edit_description_text().lower()
    assert "Напоминания" in views.edit_times_text()


def test_weekly_digest_text(session, user, make_habit):
    habit = make_habit(name="Читать", emoji="📚", start_date=date(2026, 1, 5))
    from habit_tracker.services import completions as completions_service

    completions_service.mark_done(
        session, habit, day=date(2026, 1, 9), today=date(2026, 1, 10)
    )
    session.commit()
    overview = stats_service.overview(session, user, today=SAT)

    text = views.weekly_digest_text(overview)
    assert "Итоги недели" in text
    assert "Выполнено за 7 дней" in text
    assert "📚 <b>Читать</b>" in text
    assert "Так держать" in text or "новый старт" in text


def test_weekly_digest_text_empty(session, user):
    overview = stats_service.overview(session, user, today=SAT)
    text = views.weekly_digest_text(overview)
    assert "Итоги недели" in text
    assert "не было запланированных" in text


def test_times_keyboards():
    from habit_tracker.bot import keyboards

    wizard_kb = keyboards.wizard_times_kb({"09:00"})
    data = callback_data_of_markup(wizard_kb)
    assert "wiztime:toggle:09:00" in data
    assert "wiztime:toggle:21:00" in data
    assert "wiztime:custom" in data
    assert "wiztime:none" in data
    assert "wiztime:done" in data
    labels = [button.text for row in wizard_kb.inline_keyboard for button in row]
    assert "09:00 ✓" in labels  # выбранное время помечено
    assert "Готово ➡️" in labels

    empty_kb = keyboards.wizard_times_kb(set())
    labels_empty = [button.text for row in empty_kb.inline_keyboard for button in row]
    assert "Готово ➡️" not in labels_empty
    assert "Сначала выберите время" in labels_empty

    edit_kb = keyboards.edit_times_kb(set())
    data_edit = callback_data_of_markup(edit_kb)
    assert "edittime:toggle:09:00" in data_edit
    assert "edittime:custom" in data_edit
    assert "edittime:done" in data_edit
    labels_edit = [button.text for row in edit_kb.inline_keyboard for button in row]
    assert "💾 Без напоминаний" in labels_edit

    edit_selected = keyboards.edit_times_kb({"07:30"})
    labels_selected = [button.text for row in edit_selected.inline_keyboard for button in row]
    assert "07:30 ✓" in labels_selected  # нестандартное время тоже показывается кнопкой
    assert "💾 Сохранить" in labels_selected
    assert "edittime:toggle:07:30" in callback_data_of_markup(edit_selected)

    custom_kb = keyboards.custom_times_kb("wiztime")
    assert "wiztime:back" in callback_data_of_markup(custom_kb)


def callback_data_of_markup(markup) -> list[str]:
    return [
        button.callback_data
        for row in markup.inline_keyboard
        for button in row
        if button.callback_data
    ]


def test_archive_delete_tz_texts():
    assert "Архив пуст" in views.archived_text([])
    assert "Архив" in views.archived_text(["x"])
    assert "&lt;x&gt;" in views.delete_confirm_text("<x>")
    assert "Europe/Moscow" in views.tz_menu_text("Europe/Moscow")
    assert "IANA" in views.tz_ask_custom_text()
    assert "Asia/Novosibirsk" in views.tz_done_text("Asia/Novosibirsk")
