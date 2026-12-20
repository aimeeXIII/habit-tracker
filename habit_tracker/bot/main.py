"""Точка входа Telegram-бота: ``habit-bot``."""

from __future__ import annotations

import asyncio
import logging
import sys

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.base import BaseSession
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import BotCommand, ErrorEvent

from habit_tracker.bot.handlers import build_router
from habit_tracker.bot.middlewares import AppMiddleware
from habit_tracker.bot.notifications import create_scheduler
from habit_tracker.config import get_settings
from habit_tracker.db.base import Database
from habit_tracker.db.migrate import run_migrations

logger = logging.getLogger("habit_tracker.bot")

BOT_COMMANDS = [
    BotCommand(command="start", description="Приветствие и меню"),
    BotCommand(command="menu", description="Главное меню"),
    BotCommand(command="habits", description="Мои привычки"),
    BotCommand(command="add", description="Новая привычка"),
    BotCommand(command="today", description="Чек-лист на сегодня"),
    BotCommand(command="stats", description="Статистика"),
    BotCommand(command="tz", description="Часовой пояс"),
    BotCommand(command="cancel", description="Отменить действие"),
    BotCommand(command="help", description="Помощь"),
]


def setup_logging(level: str = "INFO") -> None:
    """Настроить логирование приложения и приглушить шумные логгеры библиотек."""
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
    )
    logging.getLogger("aiogram.event").setLevel(logging.WARNING)
    logging.getLogger("apscheduler.executors.default").setLevel(logging.WARNING)


def create_bot(token: str, session: BaseSession | None = None) -> Bot:
    """Создать бота с HTML-разметкой по умолчанию.

    ``session`` можно подменить в тестах (например, фейковой сессией без сети).
    """
    return Bot(
        token=token,
        session=session,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )


async def _on_error(event: ErrorEvent) -> bool:
    logger.error("Ошибка обработки обновления", exc_info=event.exception)
    return True


def create_dispatcher(db: Database) -> Dispatcher:
    """Собрать диспетчер: FSM in-memory, middleware, роутеры, обработчик ошибок."""
    dispatcher = Dispatcher(storage=MemoryStorage())
    middleware = AppMiddleware(db)
    dispatcher.message.outer_middleware(middleware)
    dispatcher.callback_query.outer_middleware(middleware)
    dispatcher.include_router(build_router())
    dispatcher.errors.register(_on_error)
    return dispatcher


async def run_bot() -> None:
    """Полный жизненный цикл бота: миграции, polling, планировщик."""
    settings = get_settings()
    if not settings.has_telegram_token:
        raise RuntimeError(
            "TELEGRAM_BOT_TOKEN не задан. Укажите токен в .env и повторите запуск."
        )

    # Миграции выполняем до настройки логирования: Alembic перенастраивает
    # logging через alembic.ini, и наш уровень/формат должны применяться после.
    method = run_migrations(settings.database_url)
    setup_logging(settings.log_level)
    logger.info("Схема базы данных актуальна (%s)", method)

    db = Database(settings.database_url)
    bot = create_bot(settings.telegram_bot_token)
    dispatcher = create_dispatcher(db)
    scheduler = create_scheduler(bot, db, settings.scheduler_tick_seconds)

    try:
        await bot.set_my_commands(BOT_COMMANDS)
        await bot.delete_webhook(drop_pending_updates=True)
        me = await bot.get_me()
        logger.info(
            "Бот @%s запущен, напоминания проверяются каждые %s с",
            me.username,
            settings.scheduler_tick_seconds,
        )
        scheduler.start()
        await dispatcher.start_polling(bot)
    finally:
        if scheduler.running:
            scheduler.shutdown(wait=False)
        await bot.session.close()
        db.dispose()
        logger.info("Бот остановлен")


def main() -> None:
    try:
        asyncio.run(run_bot())
    except KeyboardInterrupt:
        pass
    except RuntimeError as exc:
        print(f"Ошибка запуска: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc


if __name__ == "__main__":
    main()
