"""Вспомогательные функции UI-слоя бота."""

from __future__ import annotations

from aiogram.exceptions import TelegramBadRequest
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message

from habit_tracker.errors import ValidationError
from habit_tracker.utils.time import parse_time


async def edit_screen(
    callback: CallbackQuery,
    text: str,
    keyboard: InlineKeyboardMarkup | None = None,
) -> None:
    """Отредактировать сообщение, из которого нажата кнопка.

    Если сообщение недоступно для редактирования (устарело/не текст) —
    отправляет новое сообщение в личный чат с пользователем.
    """
    message = callback.message
    if isinstance(message, Message):
        try:
            await message.edit_text(text, reply_markup=keyboard)
        except TelegramBadRequest as exc:
            if "message is not modified" not in str(exc).lower():
                await message.answer(text, reply_markup=keyboard)
        return
    if callback.bot is not None and callback.from_user is not None:
        await callback.bot.send_message(callback.from_user.id, text, reply_markup=keyboard)


def parse_callback_int(raw: str | None) -> int | None:
    """Безопасно распарсить целое из callback-данных."""
    if raw is None:
        return None
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


def time_from_callback(data: str | None) -> str | None:
    """Извлечь и провалидировать время из ``callback_data`` вида ``prefix:action:09:00``."""
    if not data:
        return None
    parts = data.split(":", 2)
    if len(parts) != 3:
        return None
    try:
        return parse_time(parts[2])
    except ValidationError:
        return None
