"""Вспомогательные функции UI-слоя бота."""

from __future__ import annotations

from aiogram.exceptions import TelegramBadRequest
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message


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
