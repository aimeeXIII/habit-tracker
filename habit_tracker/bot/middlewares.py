"""Middleware бота: сессия БД и пользователь на каждое обновление."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware
from aiogram.types import TelegramObject

from habit_tracker.config import get_settings
from habit_tracker.db.base import Database
from habit_tracker.services import users as users_service


class AppMiddleware(BaseMiddleware):
    """Открывает сессию БД и подставляет ``session`` и ``user`` в хендлеры."""

    def __init__(self, db: Database) -> None:
        self.db = db

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        from_user = data.get("event_from_user")
        if from_user is None:
            return await handler(event, data)

        with self.db.session() as session:
            user = users_service.get_or_create_telegram_user(
                session,
                from_user.id,
                from_user.username,
                timezone=get_settings().default_timezone,
            )
            data["session"] = session
            data["user"] = user
            return await handler(event, data)
