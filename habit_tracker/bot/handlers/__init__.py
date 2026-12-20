"""Сборка корневого роутера бота.

Каждый модуль создаёт роутер фабрикой ``build_router()`` — это позволяет
собирать независимые диспетчеры (например, в тестах). Порядок подключения
важен: общие команды и отмена обрабатываются первыми, fallback — последним.
"""

from __future__ import annotations

from aiogram import Router

from habit_tracker.bot.handlers import (
    add,
    common,
    edit,
    fallback,
    habits,
    reminders,
    settings,
    stats,
    today,
)


def build_router() -> Router:
    root = Router(name="root")
    root.include_router(common.build_router())
    root.include_router(add.build_router())
    root.include_router(edit.build_router())
    root.include_router(habits.build_router())
    root.include_router(today.build_router())
    root.include_router(stats.build_router())
    root.include_router(settings.build_router())
    root.include_router(reminders.build_router())
    root.include_router(fallback.build_router())
    return root
