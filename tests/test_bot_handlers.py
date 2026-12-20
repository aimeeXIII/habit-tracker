"""Сквозные тесты хендлеров Telegram-бота через реальный Dispatcher.

Telegram Bot API подменён ``FakeSession``: сетевых вызовов нет, но проходят
настоящие роутеры, фильтры, FSM-состояния и middleware.
"""

from __future__ import annotations

import pytest
from fakes import (
    TEST_TOKEN,
    FakeSession,
    button_texts,
    callback_answers,
    callback_data_of,
    callback_update,
    edited_texts,
    last_markup,
    message_update,
    sent_texts,
)
from sqlalchemy import func, select

from habit_tracker.bot.main import create_bot, create_dispatcher
from habit_tracker.db.base import Database
from habit_tracker.db.models import Completion, Habit, NotificationLog, Snooze, User
from habit_tracker.services import habits as habits_service
from habit_tracker.utils.time import local_today

USER_ID = 555


class BotApp:
    """Обёртка над ботом для тестов: отправка сообщений и нажатий + запись вызовов API."""

    def __init__(self, bot, dp, db: Database, fake: FakeSession) -> None:
        self.bot = bot
        self.dp = dp
        self.db = db
        self.fake = fake
        self._update_id = 0

    async def send(self, text: str, user_id: int = USER_ID):
        self._update_id += 1
        start = len(self.fake.requests)
        await self.dp.feed_update(self.bot, message_update(self._update_id, text, user_id))
        return self.fake.requests[start:]

    async def click(self, data: str, user_id: int = USER_ID, message_text: str | None = None):
        self._update_id += 1
        start = len(self.fake.requests)
        await self.dp.feed_update(
            self.bot, callback_update(self._update_id, data, user_id, message_text)
        )
        return self.fake.requests[start:]

    def create_habit(self, name: str, **kwargs) -> int:
        with self.db.session() as session:
            user = session.scalars(select(User).where(User.telegram_id == USER_ID)).one()
            habit = habits_service.create_habit(session, user, name, **kwargs)
            return habit.id


@pytest.fixture()
async def app(tmp_path):
    db = Database(f"sqlite:///{(tmp_path / 'bot.db').as_posix()}")
    db.create_all()
    fake = FakeSession()
    bot = create_bot(TEST_TOKEN, session=fake)
    dp = create_dispatcher(db)
    application = BotApp(bot, dp, db, fake)
    yield application
    await bot.session.close()
    db.dispose()


async def wizard_quick_times(app: BotApp, *times: str):
    """Шаг «время» мастера: отметить быстрые кнопки и нажать «Готово ➡️»."""
    for value in times:
        await app.click(f"wiztime:toggle:{value}")
    return await app.click("wiztime:done")


async def test_start_creates_user_and_shows_menu(app):
    requests = await app.send("/start")
    texts = " ".join(sent_texts(requests))
    assert "Привет" in texts
    markup = last_markup(requests, "SendMessage")
    data = callback_data_of(markup)
    for expected in ("wizard:start", "habits:list", "today:show", "stats:overview", "tz:menu"):
        assert expected in data

    with app.db.session() as session:
        user = session.scalars(select(User).where(User.telegram_id == USER_ID)).one()
        assert user.username == "tester"


async def test_help_and_menu_commands(app):
    await app.send("/start")
    requests = await app.send("/help")
    assert "/today" in " ".join(sent_texts(requests))
    requests = await app.send("/menu")
    assert "Главное меню" in " ".join(sent_texts(requests))
    requests = await app.click("menu:show")
    assert "Главное меню" in " ".join(edited_texts(requests))


async def test_add_wizard_creates_habit(app):
    await app.send("/start")
    requests = await app.send("/add")
    assert "Шаг 1 из 5" in " ".join(sent_texts(requests))

    requests = await app.send("Читать 20 минут")
    assert "Шаг 2 из 5" in " ".join(sent_texts(requests))

    requests = await app.send("20 минут перед сном")
    assert "Шаг 3 из 5" in " ".join(sent_texts(requests))
    assert "wizard:days:all" in callback_data_of(last_markup(requests, "SendMessage"))

    requests = await app.click("wizard:days:all")
    assert "Шаг 4 из 5" in " ".join(edited_texts(requests))
    picker = callback_data_of(last_markup(requests, "EditMessageText"))
    for expected in (
        "wiztime:toggle:09:00",
        "wiztime:toggle:21:00",
        "wiztime:custom",
        "wiztime:none",
        "wiztime:done",
    ):
        assert expected in picker

    # быстрые кнопки: отмечаем 09:00 и 20:00
    await app.click("wiztime:toggle:09:00")
    requests = await app.click("wiztime:toggle:20:00")
    assert "wiztime:toggle:20:00" in callback_data_of(last_markup(requests, "EditMessageText"))
    requests = await app.click("wiztime:done")
    assert "Шаг 5 из 5" in " ".join(edited_texts(requests))

    requests = await app.send("-")
    summary = " ".join(sent_texts(requests))
    assert "Проверьте привычку" in summary
    assert "Читать 20 минут" in summary
    assert "20 минут перед сном" in summary
    assert "09:00, 20:00" in summary
    assert "wizard:save" in callback_data_of(last_markup(requests, "SendMessage"))

    requests = await app.click("wizard:save")
    edited = " ".join(edited_texts(requests))
    assert "Привычка создана" in edited
    assert "Читать 20 минут" in edited
    assert any("создана" in answer for answer in callback_answers(requests))

    with app.db.session() as session:
        habit = session.scalars(select(Habit)).one()
        assert habit.name == "Читать 20 минут"
        assert habit.description == "20 минут перед сном"
        assert habit.days_of_week == [0, 1, 2, 3, 4, 5, 6]
        assert habit.reminder_times == ["09:00", "20:00"]
        assert habit.emoji == "🎯"


async def test_add_wizard_custom_days_and_emoji(app):
    await app.send("/start")
    await app.send("/add")
    await app.send("Пить воду")
    await app.send("-")  # описание пропускаем

    requests = await app.click("wizard:days:custom")
    assert "wizard:toggle:0" in callback_data_of(last_markup(requests, "EditMessageText"))

    await app.click("wizard:toggle:0")
    await app.click("wizard:toggle:2")
    requests = await app.click("wizard:days:done")
    assert "Шаг 4 из 5" in " ".join(edited_texts(requests))

    requests = await app.click("wiztime:none")  # без напоминаний
    assert "Шаг 5 из 5" in " ".join(edited_texts(requests))
    await app.send("💧")
    requests = await app.click("wizard:save")
    assert "Привычка создана" in " ".join(edited_texts(requests))

    with app.db.session() as session:
        habit = session.scalars(select(Habit)).one()
        assert habit.days_of_week == [0, 2]
        assert habit.reminder_times == []
        assert habit.emoji == "💧"


async def test_add_wizard_validation_and_cancel(app):
    await app.send("/start")
    await app.send("/add")

    requests = await app.send("   ")
    assert "Название должно быть" in " ".join(sent_texts(requests))

    await app.send("Читать")
    # слишком длинное описание — ошибка, состояние не меняется
    requests = await app.send("x" * 501)
    assert "Описание слишком длинное" in " ".join(sent_texts(requests))
    requests = await app.send("-")  # пропускаем описание
    assert "Шаг 3 из 5" in " ".join(sent_texts(requests))

    await app.click("wizard:days:all")

    # «Готово» без выбранного времени — подсказка, состояние не меняется
    requests = await app.click("wiztime:done")
    assert any("Выберите время" in answer for answer in callback_answers(requests))

    # «Своё время»: сначала некорректный ввод, затем возврат к кнопкам
    await app.click("wiztime:custom")
    requests = await app.send("25:00")
    assert "Некорректное время" in " ".join(sent_texts(requests))
    requests = await app.click("wiztime:back")
    assert "Шаг 4 из 5" in " ".join(edited_texts(requests))

    await app.click("wiztime:none")
    await app.send("-")  # эмодзи по умолчанию → экран подтверждения
    requests = await app.click("wizard:cancel")
    assert "отменено" in " ".join(edited_texts(requests))

    with app.db.session() as session:
        assert session.scalar(select(func.count()).select_from(Habit)) == 0

    # состояние очищено — обычное сообщение уходит в fallback
    requests = await app.send("привет")
    assert "Не понял" in " ".join(sent_texts(requests))


async def test_add_wizard_duplicate_name_returns_to_name_step(app):
    await app.send("/start")

    async def create_via_wizard(name: str):
        await app.send("/add")
        await app.send(name)
        await app.send("-")  # описание пропускаем
        await app.click("wizard:days:all")
        await wizard_quick_times(app, "09:00")
        await app.send("-")
        return await app.click("wizard:save")

    await create_via_wizard("Читать")
    requests = await create_via_wizard("читать")
    edited = " ".join(edited_texts(requests))
    assert "уже существует" in edited
    assert "Шаг 1 из 5" in edited  # вернулись к вводу названия

    requests = await app.send("Читать 2")
    assert "Шаг 2 из 5" in " ".join(sent_texts(requests))
    await app.click("wizard:cancel")

    with app.db.session() as session:
        assert session.scalar(select(func.count()).select_from(Habit)) == 1


async def test_habits_list_empty_and_filled(app):
    await app.send("/start")
    requests = await app.send("/habits")
    assert "Пока нет ни одной привычки" in " ".join(sent_texts(requests))
    assert "wizard:start" in callback_data_of(last_markup(requests, "SendMessage"))

    habit_id = app.create_habit("Читать 20 минут")
    requests = await app.click("habits:list")
    markup = last_markup(requests, "EditMessageText")
    assert f"habit:open:{habit_id}" in callback_data_of(markup)
    assert "habits:archived" in callback_data_of(markup)
    assert "wizard:start" in callback_data_of(markup)


async def test_today_toggle_and_habit_card(app):
    await app.send("/start")
    habit_id = app.create_habit("Читать 20 минут")

    requests = await app.send("/today")
    markup = last_markup(requests, "SendMessage")
    assert f"today:toggle:{habit_id}" in callback_data_of(markup)
    assert any(text.startswith("⬜") for text in button_texts(markup))

    requests = await app.click(f"today:toggle:{habit_id}")
    assert "1 из 1" in " ".join(edited_texts(requests))
    assert any("Серия: 1" in answer for answer in callback_answers(requests))
    with app.db.session() as session:
        assert session.scalar(select(func.count()).select_from(Completion)) == 1

    requests = await app.click(f"today:toggle:{habit_id}")
    assert "0 из 1" in " ".join(edited_texts(requests))
    assert any("снята" in answer.lower() for answer in callback_answers(requests))
    with app.db.session() as session:
        assert session.scalar(select(func.count()).select_from(Completion)) == 0

    requests = await app.click(f"habit:open:{habit_id}")
    edited = " ".join(edited_texts(requests))
    assert "Читать 20 минут" in edited
    assert "Серия:" in edited

    requests = await app.click(f"habit:toggle:{habit_id}")
    edited = " ".join(edited_texts(requests))
    assert "Сегодня: ✅ выполнено" in edited
    assert any("Серия" in answer for answer in callback_answers(requests))

    requests = await app.click(f"habit:toggle:{habit_id}")
    assert "Сегодня: ⬜ ещё не отмечено" in " ".join(edited_texts(requests))


async def test_archive_restore_delete(app):
    await app.send("/start")
    habit_id = app.create_habit("Временная")

    requests = await app.click(f"habit:open:{habit_id}")
    assert f"habit:archive:{habit_id}" in callback_data_of(last_markup(requests, "EditMessageText"))

    requests = await app.click(f"habit:archive:{habit_id}")
    assert "в архив" in " ".join(edited_texts(requests)).lower()
    with app.db.session() as session:
        assert session.get(Habit, habit_id).is_active is False

    requests = await app.click("habits:archived")
    markup = last_markup(requests, "EditMessageText")
    data = callback_data_of(markup)
    assert f"habit:restore:{habit_id}" in data
    assert f"habit:delete:{habit_id}" in data

    requests = await app.click(f"habit:restore:{habit_id}")
    restored = " ".join(edited_texts(requests))
    assert "Временная" in restored
    assert "Серия:" in restored
    with app.db.session() as session:
        assert session.get(Habit, habit_id).is_active is True

    await app.click(f"habit:archive:{habit_id}")
    requests = await app.click(f"habit:delete:{habit_id}")
    assert "навсегда" in " ".join(edited_texts(requests))

    requests = await app.click(f"habit:delete_yes:{habit_id}")
    assert "удалена" in " ".join(edited_texts(requests))
    with app.db.session() as session:
        assert session.get(Habit, habit_id) is None


async def test_stats_screens(app):
    await app.send("/start")
    habit_id = app.create_habit("Читать")

    requests = await app.send("/stats")
    text = " ".join(sent_texts(requests))
    assert "Статистика" in text
    assert "Читать" in text

    requests = await app.click("stats:overview")
    assert "Статистика" in " ".join(edited_texts(requests))

    requests = await app.click(f"stats:habit:{habit_id}")
    text = " ".join(edited_texts(requests))
    assert "Статистика:" in text
    assert "Читать" in text
    assert f"habit:open:{habit_id}" in callback_data_of(last_markup(requests, "EditMessageText"))


async def test_edit_habit_flow(app):
    await app.send("/start")
    habit_id = app.create_habit("Старое имя")

    requests = await app.click(f"habit:edit:{habit_id}")
    assert "Что изменить" in " ".join(edited_texts(requests))

    # название
    await app.click(f"habit:edit_name:{habit_id}")
    requests = await app.send("Новое имя")
    text = " ".join(sent_texts(requests))
    assert "Сохранено" in text
    assert "Новое имя" in text
    with app.db.session() as session:
        assert session.get(Habit, habit_id).name == "Новое имя"

    # напоминания: выбор кнопками
    requests = await app.click(f"habit:edit_times:{habit_id}")
    edited = " ".join(edited_texts(requests))
    assert "Напоминания" in edited
    picker = callback_data_of(last_markup(requests, "EditMessageText"))
    for expected in ("edittime:toggle:09:00", "edittime:custom", "edittime:done"):
        assert expected in picker
    await app.click("edittime:toggle:09:00")
    requests = await app.click("edittime:done")
    assert "Сохранено" in " ".join(edited_texts(requests))
    with app.db.session() as session:
        assert session.get(Habit, habit_id).reminder_times == ["09:00"]

    # «Своё время»: сначала ошибка, затем корректный ввод в разных форматах
    await app.click(f"habit:edit_times:{habit_id}")
    await app.click("edittime:custom")
    requests = await app.send("99:99")
    assert "Некорректное время" in " ".join(sent_texts(requests))
    requests = await app.send("7:30, 9 вечера")
    assert "Сохранено" in " ".join(sent_texts(requests))
    with app.db.session() as session:
        assert session.get(Habit, habit_id).reminder_times == ["07:30", "21:00"]

    # дни недели: убираем воскресенье (6)
    requests = await app.click(f"habit:edit_days:{habit_id}")
    assert "edit:toggle:6" in callback_data_of(last_markup(requests, "EditMessageText"))
    await app.click("edit:toggle:6")
    requests = await app.click("edit:days_done")
    assert "Сохранено" in " ".join(edited_texts(requests))
    with app.db.session() as session:
        assert session.get(Habit, habit_id).days_of_week == [0, 1, 2, 3, 4, 5]

    # отмена редактирования возвращает в меню
    await app.click(f"habit:edit_name:{habit_id}")
    requests = await app.click("edit:cancel")
    assert "отменено" in " ".join(edited_texts(requests))


async def test_timezone_flow(app):
    await app.send("/start")
    requests = await app.send("/tz")
    assert "Europe/Moscow" in " ".join(sent_texts(requests))
    markup = last_markup(requests, "SendMessage")
    assert "tz:set:Europe/Moscow" in callback_data_of(markup)
    assert "tz:custom" in callback_data_of(markup)

    requests = await app.click("tz:set:Asia/Yekaterinburg")
    assert "изменён" in " ".join(edited_texts(requests))
    with app.db.session() as session:
        user = session.scalars(select(User).where(User.telegram_id == USER_ID)).one()
        assert user.timezone == "Asia/Yekaterinburg"

    await app.click("tz:custom")
    requests = await app.send("Mars/Base")
    assert "Неизвестный часовой пояс" in " ".join(sent_texts(requests))

    requests = await app.send("Asia/Novosibirsk")
    assert "изменён" in " ".join(sent_texts(requests))
    with app.db.session() as session:
        user = session.scalars(select(User).where(User.telegram_id == USER_ID)).one()
        assert user.timezone == "Asia/Novosibirsk"


async def test_reminder_done_callback(app):
    await app.send("/start")
    habit_id = app.create_habit("Вода")
    with app.db.session() as session:
        user = session.scalars(select(User).where(User.telegram_id == USER_ID)).one()
        today = local_today(user.timezone)

    requests = await app.click(
        f"notif:done:{habit_id}:{today.isoformat()}",
        message_text="⏰ Напоминание\n\n🎯 Вода\nПора выполнить привычку!",
    )
    assert "Выполнено!" in " ".join(edited_texts(requests))
    assert any("Серия: 1" in answer for answer in callback_answers(requests))
    with app.db.session() as session:
        assert session.scalar(select(func.count()).select_from(Completion)) == 1

    # повторное нажатие
    requests = await app.click(f"notif:done:{habit_id}:{today.isoformat()}", message_text="x")
    assert any("уже отмечена" in answer for answer in callback_answers(requests))

    # битые данные кнопки
    requests = await app.click("notif:done:abc")
    assert any("Некорректная" in answer for answer in callback_answers(requests))

    # привычка в архиве
    archived_id = app.create_habit("Архивная")
    with app.db.session() as session:
        habits_service.set_active(session, session.get(Habit, archived_id), False)
    requests = await app.click(f"notif:done:{archived_id}:{today.isoformat()}")
    assert any("архиве" in answer for answer in callback_answers(requests))


async def test_fallbacks(app):
    await app.send("/start")
    requests = await app.send("/unknown")
    assert "Не знаю такой команды" in " ".join(sent_texts(requests))

    requests = await app.send("просто текст")
    assert "Не понял" in " ".join(sent_texts(requests))
    assert "wizard:start" in callback_data_of(last_markup(requests, "SendMessage"))

    requests = await app.click("some:stale:button")
    assert any("устарела" in answer for answer in callback_answers(requests))


async def test_callback_edge_cases(app):
    await app.send("/start")
    cases = [
        ("habit:open:9999", "не найдена"),
        ("habit:toggle:abc", "Некорректная"),
        ("habit:archive:9999", "не найдена"),
        ("habit:restore:9999", "не найдена"),
        ("habit:delete:9999", "не найдена"),
        ("habit:delete_yes:9999", "не найдена"),
        ("habit:edit:9999", "не найдена"),
        ("stats:habit:9999", "не найдена"),
        ("today:toggle:9999", "не найдена"),
        ("notif:done:9999:2026-01-01", "не найдена"),
        ("tz:set:Invalid/Zone", "Неизвестный часовой пояс"),
    ]
    for data, expected in cases:
        requests = await app.click(data)
        assert any(expected in answer for answer in callback_answers(requests)), data


async def test_archived_habit_protected_from_toggle_and_edit(app):
    await app.send("/start")
    habit_id = app.create_habit("Архивная")
    with app.db.session() as session:
        habits_service.set_active(session, session.get(Habit, habit_id), False)

    for data in (
        f"habit:toggle:{habit_id}",
        f"habit:edit:{habit_id}",
        f"habit:edit_name:{habit_id}",
        f"today:toggle:{habit_id}",
    ):
        requests = await app.click(data)
        assert any("архиве" in answer for answer in callback_answers(requests)), data


async def test_edit_name_conflict_keeps_state(app):
    await app.send("/start")
    first_id = app.create_habit("Первая")
    app.create_habit("Вторая")

    await app.click(f"habit:edit_name:{first_id}")
    requests = await app.send("вторая")
    assert "уже существует" in " ".join(sent_texts(requests))

    # состояние не сброшено — можно сразу ввести другое имя
    requests = await app.send("Третья")
    assert "Сохранено" in " ".join(sent_texts(requests))
    with app.db.session() as session:
        assert session.get(Habit, first_id).name == "Третья"


async def test_edit_days_empty_selection_alert(app):
    await app.send("/start")
    habit_id = app.create_habit("Привычка")

    await app.click(f"habit:edit_days:{habit_id}")
    for day in range(7):
        await app.click(f"edit:toggle:{day}")

    requests = await app.click("edit:days_done")
    assert any("хотя бы один" in answer for answer in callback_answers(requests))
    requests = await app.click("edit:days_none")
    assert any("хотя бы один" in answer for answer in callback_answers(requests))

    await app.click("edit:toggle:1")
    requests = await app.click("edit:days_done")
    assert "Сохранено" in " ".join(edited_texts(requests))
    with app.db.session() as session:
        assert session.get(Habit, habit_id).days_of_week == [1]


async def test_wizard_custom_days_none_alert_and_non_text_fallback(app):
    await app.send("/start")
    await app.send("/add")
    requests = await app.send("   ")
    assert "Название должно быть" in " ".join(sent_texts(requests))

    await app.send("Привычка")
    await app.send("-")  # описание пропускаем
    await app.click("wizard:days:custom")
    requests = await app.click("wizard:days:none")
    assert any("хотя бы один" in answer for answer in callback_answers(requests))

    # текстовое сообщение на шаге кнопок — подсказка, состояние сохраняется
    requests = await app.send("каждый день")
    assert "кнопками" in " ".join(sent_texts(requests))

    requests = await app.send("/cancel")
    assert "отменено" in " ".join(sent_texts(requests)).lower()


async def test_callback_without_message_sends_new_message(app):
    await app.send("/start")
    app._update_id += 1
    start = len(app.fake.requests)
    await app.dp.feed_update(
        app.bot, callback_update(app._update_id, "habits:list", USER_ID, with_message=False)
    )
    requests = app.fake.requests[start:]
    assert any("Мои привычки" in text for text in sent_texts(requests))


async def test_edit_times_clears_reminders(app):
    await app.send("/start")
    habit_id = app.create_habit("Привычка", reminder_times=["09:00"])
    requests = await app.click(f"habit:edit_times:{habit_id}")
    # текущее время 09:00 предвыбрано — снимаем отметку и сохраняем
    assert any("✓" in button for button in _markup_button_texts(requests))
    await app.click("edittime:toggle:09:00")
    requests = await app.click("edittime:done")
    assert "Сохранено" in " ".join(edited_texts(requests))
    with app.db.session() as session:
        assert session.get(Habit, habit_id).reminder_times == []


def _markup_button_texts(requests) -> list[str]:
    for method in reversed(requests):
        markup = getattr(method, "reply_markup", None)
        if markup is not None:
            return button_texts(markup)
    return []


async def test_times_with_spaces_accepted(app):
    """Кейс из реального чата: пользователь ввёл «09 :00» в «Своё время»."""
    await app.send("/start")
    await app.send("/add")
    await app.send("Пить воду")
    await app.send("-")
    await app.click("wizard:days:all")
    await app.click("wiztime:custom")

    requests = await app.send("09 :00, 20: 00")
    assert "Шаг 5 из 5" in " ".join(sent_texts(requests))  # время принято

    await app.send("-")
    requests = await app.click("wizard:save")
    assert "Привычка создана" in " ".join(edited_texts(requests))
    with app.db.session() as session:
        habit = session.scalars(select(Habit)).one()
        assert habit.reminder_times == ["09:00", "20:00"]


async def test_times_custom_formats_via_wizard(app):
    """«Своё время» понимает разные форматы: «9 утра, 9 вечера» и т.п."""
    await app.send("/start")
    await app.send("/add")
    await app.send("Зарядка")
    await app.send("-")
    await app.click("wizard:days:all")
    await app.click("wiztime:custom")

    requests = await app.send("9 утра, 9 вечера")
    assert "Шаг 5 из 5" in " ".join(sent_texts(requests))
    requests = await app.send("🧘")
    summary = " ".join(sent_texts(requests))
    assert "09:00" in summary and "21:00" in summary
    requests = await app.click("wizard:save")
    assert "Привычка создана" in " ".join(edited_texts(requests))
    with app.db.session() as session:
        habit = session.scalars(select(Habit)).one()
        assert habit.reminder_times == ["09:00", "21:00"]


async def test_edit_emoji_flow(app):
    await app.send("/start")
    habit_id = app.create_habit("Привычка")

    requests = await app.click(f"habit:edit:{habit_id}")
    assert f"habit:edit_emoji:{habit_id}" in callback_data_of(
        last_markup(requests, "EditMessageText")
    )

    await app.click(f"habit:edit_emoji:{habit_id}")
    requests = await app.send("🧘")
    text = " ".join(sent_texts(requests))
    assert "Сохранено" in text and "🧘" in text
    with app.db.session() as session:
        assert session.get(Habit, habit_id).emoji == "🧘"

    # «-» возвращает эмодзи по умолчанию
    await app.click(f"habit:edit_emoji:{habit_id}")
    requests = await app.send("-")
    assert "Сохранено" in " ".join(sent_texts(requests))
    with app.db.session() as session:
        assert session.get(Habit, habit_id).emoji == "🎯"


async def test_commands_work_during_wizard(app):
    """Команды не должны «съедаться» мастером как текст."""
    await app.send("/start")
    await app.send("/add")  # состояние: ожидаем название

    # /today во время мастера открывает чек-лист и сбрасывает мастер
    requests = await app.send("/today")
    assert "Сегодня" in " ".join(sent_texts(requests))
    with app.db.session() as session:
        assert session.scalar(select(func.count()).select_from(Habit)) == 0

    # теперь обычный текст уходит в fallback, а не в мастер
    requests = await app.send("просто текст")
    assert "Не понял" in " ".join(sent_texts(requests))

    # неизвестная команда во время мастера — «не знаю такой команды»
    await app.send("/add")
    requests = await app.send("/unknown")
    assert "Не знаю такой команды" in " ".join(sent_texts(requests))
    with app.db.session() as session:
        assert session.scalar(select(func.count()).select_from(Habit)) == 0

    # /cancel из мастера
    await app.send("/add")
    requests = await app.send("/cancel")
    assert "отменено" in " ".join(sent_texts(requests)).lower()


async def test_commands_work_during_edit_state(app):
    await app.send("/start")
    habit_id = app.create_habit("Привычка")
    await app.click(f"habit:edit_name:{habit_id}")

    requests = await app.send("/habits")
    assert "Мои привычки" in " ".join(sent_texts(requests))
    assert f"habit:open:{habit_id}" in callback_data_of(last_markup(requests, "SendMessage"))

    # состояние сброшено — имя не изменилось
    with app.db.session() as session:
        assert session.get(Habit, habit_id).name == "Привычка"


async def test_restore_conflict_alert(app):
    await app.send("/start")
    old_id = app.create_habit("Читать")
    with app.db.session() as session:
        habits_service.set_active(session, session.get(Habit, old_id), False)
    app.create_habit("читать")  # новая активная с тем же названием

    requests = await app.click(f"habit:restore:{old_id}")
    assert any("уже существует" in answer for answer in callback_answers(requests))
    with app.db.session() as session:
        assert session.get(Habit, old_id).is_active is False


async def test_edit_description_flow(app):
    await app.send("/start")
    habit_id = app.create_habit("Привычка")

    requests = await app.click(f"habit:edit:{habit_id}")
    assert f"habit:edit_desc:{habit_id}" in callback_data_of(
        last_markup(requests, "EditMessageText")
    )

    await app.click(f"habit:edit_desc:{habit_id}")
    requests = await app.send("Пить 2 литра воды")
    text = " ".join(sent_texts(requests))
    assert "Сохранено" in text
    assert "Пить 2 литра воды" in text
    with app.db.session() as session:
        assert session.get(Habit, habit_id).description == "Пить 2 литра воды"

    # слишком длинное описание — ошибка, состояние не сбрасывается
    await app.click(f"habit:edit_desc:{habit_id}")
    requests = await app.send("x" * 501)
    assert "Описание слишком длинное" in " ".join(sent_texts(requests))

    # «-» очищает описание
    requests = await app.send("-")
    assert "Сохранено" in " ".join(sent_texts(requests))
    with app.db.session() as session:
        assert session.get(Habit, habit_id).description is None


async def test_reminder_snooze_and_skip_buttons(app):
    await app.send("/start")
    habit_id = app.create_habit("Вода", reminder_times=["09:00", "13:00"])
    with app.db.session() as session:
        user = session.scalars(select(User).where(User.telegram_id == USER_ID)).one()
        today = local_today(user.timezone)
    message_text = "⏰ Напоминание\n\n💧 Вода\nПора выполнить привычку!"

    # 😴 +15 мин
    requests = await app.click(
        f"notif:snooze:{habit_id}:{today.isoformat()}", message_text=message_text
    )
    edited = " ".join(edited_texts(requests))
    assert "Отложено" in edited and "напомню в" in edited
    assert any("Напомню позже" in answer for answer in callback_answers(requests))
    with app.db.session() as session:
        snoozes = session.scalars(select(Snooze)).all()
        assert len(snoozes) == 1
        assert snoozes[0].habit_id == habit_id
        assert snoozes[0].sent_at is None

    # ⏭ Пропустить сегодня
    requests = await app.click(
        f"notif:skip:{habit_id}:{today.isoformat()}", message_text=message_text
    )
    assert "Пропущено сегодня" in " ".join(edited_texts(requests))
    assert any("без напоминаний" in answer for answer in callback_answers(requests))
    with app.db.session() as session:
        logs = session.scalars(select(NotificationLog)).all()
        assert {log.status for log in logs} == {"skipped"}
        assert {log.reminder_time for log in logs} == {"09:00", "13:00"}

    # битые кнопки
    requests = await app.click("notif:snooze:abc")
    assert any("Некорректная" in answer for answer in callback_answers(requests))
    requests = await app.click("notif:skip:1:not-a-date")
    assert any("Некорректная" in answer for answer in callback_answers(requests))


async def test_reminder_snooze_when_already_done(app):
    await app.send("/start")
    habit_id = app.create_habit("Вода")
    with app.db.session() as session:
        user = session.scalars(select(User).where(User.telegram_id == USER_ID)).one()
        today = local_today(user.timezone)

    await app.click(f"notif:done:{habit_id}:{today.isoformat()}", message_text="x")
    requests = await app.click(
        f"notif:snooze:{habit_id}:{today.isoformat()}", message_text="x"
    )
    assert any("уже отмечена" in answer for answer in callback_answers(requests))


async def test_reminder_keyboard_has_all_actions(app):
    await app.send("/start")
    habit_id = app.create_habit("Вода", reminder_times=["09:00"])
    with app.db.session() as session:
        user = session.scalars(select(User).where(User.telegram_id == USER_ID)).one()
        today = local_today(user.timezone)

    requests = await app.click(f"habit:open:{habit_id}")
    card_data = callback_data_of(last_markup(requests, "EditMessageText"))
    assert f"habit:toggle:{habit_id}" in card_data

    from habit_tracker.bot.keyboards import reminder_kb
    from habit_tracker.services.notifications import DueNotification

    due = DueNotification(
        habit_id=habit_id,
        user_id=user.id,
        telegram_id=USER_ID,
        channel="telegram",
        habit_name="Вода",
        emoji="💧",
        reminder_time="09:00",
        local_date=today,
        timezone="UTC",
    )
    data = callback_data_of(reminder_kb(due))
    assert f"notif:done:{habit_id}:{today.isoformat()}" in data
    assert f"notif:snooze:{habit_id}:{today.isoformat()}" in data
    assert f"notif:skip:{habit_id}:{today.isoformat()}" in data
