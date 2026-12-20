"""Fallback-роутер: неизвестные команды, сообщения и устаревшие кнопки."""

from __future__ import annotations

from aiogram import F, Router
from aiogram.types import CallbackQuery, Message

from habit_tracker.bot.keyboards import menu_kb


async def unknown_command(message: Message) -> None:
    await message.answer("🤔 Не знаю такой команды. Список команд: /help")


async def unknown_message(message: Message) -> None:
    await message.answer(
        "🤔 Не понял сообщение. Отправьте /help или выберите действие в /menu.",
        reply_markup=menu_kb(),
    )


async def unknown_callback(callback: CallbackQuery) -> None:
    await callback.answer("Кнопка устарела. Откройте меню заново: /menu", show_alert=True)


def build_router() -> Router:
    router = Router(name="fallback")
    router.message.register(unknown_command, F.text.startswith("/"))
    router.message.register(unknown_message)
    router.callback_query.register(unknown_callback)
    return router
