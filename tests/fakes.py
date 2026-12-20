"""Фейковая сессия Telegram Bot API и фабрики обновлений для тестов бота.

Позволяет прогонять реальные хендлеры aiogram через ``Dispatcher.feed_update``
без сетевых вызовов: методы Bot API записываются в ``FakeSession.requests``.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any

from aiogram import Bot
from aiogram.client.session.base import BaseSession
from aiogram.methods import TelegramMethod
from aiogram.types import CallbackQuery, Chat, Message, Update, User

TEST_TOKEN = "123456789:TEST-TOKEN_abcdefghijklmnopqrstuvwxyz"


class FakeSession(BaseSession):
    """Записывает вызовы Bot API и возвращает правдоподобные ответы."""

    def __init__(self) -> None:
        super().__init__()
        self.requests: list[TelegramMethod[Any]] = []
        self._message_id = 1000
        self.fail: Callable[[TelegramMethod[Any]], bool] | None = None

    async def close(self) -> None:  # pragma: no cover - тривиально
        return None

    async def stream_content(self, *args: Any, **kwargs: Any):  # pragma: no cover
        yield b""

    async def make_request(
        self, bot: Bot, method: TelegramMethod[Any], timeout: int | None = None
    ) -> Any:
        self.requests.append(method)
        if self.fail is not None and self.fail(method):
            raise RuntimeError("FakeSession: принудительная ошибка")
        name = type(method).__name__
        if name in {"SendMessage", "EditMessageText"}:
            chat_id = getattr(method, "chat_id", None) or 1
            self._message_id += 1
            return Message(
                message_id=self._message_id,
                date=datetime.now(timezone.utc),
                chat=Chat(id=int(chat_id), type="private"),
                text=getattr(method, "text", None),
            )
        if name == "GetMe":
            return User(id=bot.id, is_bot=True, first_name="Habit", username="habit_test_bot")
        return True


def make_tg_user(user_id: int = 555, username: str = "tester") -> User:
    return User(id=user_id, is_bot=False, first_name="Test", username=username)


def message_update(update_id: int, text: str, user_id: int = 555) -> Update:
    return Update(
        update_id=update_id,
        message=Message(
            message_id=update_id,
            date=datetime.now(timezone.utc),
            chat=Chat(id=user_id, type="private"),
            from_user=make_tg_user(user_id),
            text=text,
        ),
    )


def callback_update(
    update_id: int,
    data: str,
    user_id: int = 555,
    message_text: str | None = None,
    with_message: bool = True,
) -> Update:
    message = None
    if with_message:
        message = Message(
            message_id=update_id,
            date=datetime.now(timezone.utc),
            chat=Chat(id=user_id, type="private"),
            text=message_text,
        )
    return Update(
        update_id=update_id,
        callback_query=CallbackQuery(
            id=f"cb-{update_id}",
            from_user=make_tg_user(user_id),
            chat_instance=str(user_id),
            data=data,
            message=message,
        ),
    )


def method_names(requests: list[TelegramMethod[Any]]) -> list[str]:
    return [type(method).__name__ for method in requests]


def sent_texts(requests: list[TelegramMethod[Any]]) -> list[str]:
    return [
        getattr(method, "text", "") or ""
        for method in requests
        if type(method).__name__ == "SendMessage"
    ]


def edited_texts(requests: list[TelegramMethod[Any]]) -> list[str]:
    return [
        getattr(method, "text", "") or ""
        for method in requests
        if type(method).__name__ == "EditMessageText"
    ]


def callback_answers(requests: list[TelegramMethod[Any]]) -> list[str]:
    return [
        getattr(method, "text", "") or ""
        for method in requests
        if type(method).__name__ == "AnswerCallbackQuery"
    ]


def callback_data_of(markup: Any) -> list[str]:
    """Плоский список callback_data из InlineKeyboardMarkup."""
    if markup is None:
        return []
    result: list[str] = []
    for row in markup.inline_keyboard:
        for button in row:
            if button.callback_data:
                result.append(button.callback_data)
    return result


def button_texts(markup: Any) -> list[str]:
    if markup is None:
        return []
    return [button.text for row in markup.inline_keyboard for button in row]


def last_markup(requests: list[TelegramMethod[Any]], method_name: str) -> Any:
    for method in reversed(requests):
        if type(method).__name__ == method_name:
            return getattr(method, "reply_markup", None)
    return None
