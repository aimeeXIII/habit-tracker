"""Настройки приложения.

Значения читаются из переменных окружения и файла ``.env`` (python-dotenv).
Настройки читаются при каждом вызове :func:`get_settings`, поэтому тесты и CLI
могут менять окружение без перезапуска процесса.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import find_dotenv, load_dotenv

# .env рядом с проектом (вверх по дереву от пакета) и .env в рабочей директории.
# override=False: уже заданные переменные окружения имеют приоритет.
load_dotenv()
load_dotenv(find_dotenv(usecwd=True))

DEFAULT_DATABASE_URL = "sqlite:///./data/habit_tracker.db"
DEFAULT_TIMEZONE = "Europe/Moscow"
DEFAULT_TICK_SECONDS = 20
MIN_TICK_SECONDS = 5
DEFAULT_WEEKLY_DIGEST_TIME = "19:00"
DEFAULT_API_HOST = "127.0.0.1"
DEFAULT_API_PORT = 8000


@dataclass(frozen=True)
class Settings:
    """Конфигурация приложения."""

    database_url: str
    telegram_bot_token: str
    default_timezone: str
    log_level: str
    scheduler_tick_seconds: int
    weekly_digest_time: str = DEFAULT_WEEKLY_DIGEST_TIME
    api_host: str = DEFAULT_API_HOST
    api_port: int = DEFAULT_API_PORT
    api_token: str = ""

    @property
    def has_telegram_token(self) -> bool:
        return bool(self.telegram_bot_token)


def _read_int(name: str, default: int, minimum: int) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    return max(minimum, value)


def get_settings() -> Settings:
    """Собрать настройки из окружения (и .env)."""
    return Settings(
        database_url=os.getenv("DATABASE_URL", "").strip() or DEFAULT_DATABASE_URL,
        telegram_bot_token=os.getenv("TELEGRAM_BOT_TOKEN", "").strip(),
        default_timezone=os.getenv("DEFAULT_TIMEZONE", "").strip() or DEFAULT_TIMEZONE,
        log_level=(os.getenv("LOG_LEVEL", "INFO").strip() or "INFO").upper(),
        scheduler_tick_seconds=_read_int(
            "SCHEDULER_TICK_SECONDS", DEFAULT_TICK_SECONDS, MIN_TICK_SECONDS
        ),
        # Пустая строка или «off» выключает недельные сводки.
        weekly_digest_time=os.getenv("WEEKLY_DIGEST_TIME", DEFAULT_WEEKLY_DIGEST_TIME).strip(),
        api_host=os.getenv("API_HOST", "").strip() or DEFAULT_API_HOST,
        api_port=_read_int("API_PORT", DEFAULT_API_PORT, 1),
        api_token=os.getenv("API_TOKEN", "").strip(),
    )


def sqlite_db_path(database_url: str) -> Path | None:
    """Вернуть путь к файлу SQLite (или None, если БД не файловая SQLite)."""
    from sqlalchemy.engine import make_url

    url = make_url(database_url)
    if not url.drivername.startswith("sqlite"):
        return None
    if not url.database or url.database == ":memory:":
        return None
    return Path(url.database).expanduser()
