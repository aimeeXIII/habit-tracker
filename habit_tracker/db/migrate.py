"""Применение миграций схемы.

Если рядом с пакетом есть ``alembic.ini`` и каталог ``migrations/``
(запуск из исходников или Docker-образа), выполняется ``alembic upgrade head``.
Иначе (пакет установлен без исходников) схема создаётся напрямую по метаданным.
"""

from __future__ import annotations

from pathlib import Path

from habit_tracker.config import get_settings
from habit_tracker.db.base import Base, ensure_sqlite_dir, make_engine


def project_root() -> Path:
    return Path(__file__).resolve().parents[2]


def run_migrations(database_url: str | None = None) -> str:
    """Привести схему БД к актуальной версии. Возвращает способ: 'alembic' | 'create_all'."""
    url = database_url or get_settings().database_url
    root = project_root()
    ini_path = root / "alembic.ini"
    migrations_dir = root / "migrations"

    if ini_path.exists() and migrations_dir.exists():
        from alembic import command
        from alembic.config import Config

        ensure_sqlite_dir(url)
        config = Config(str(ini_path))
        config.set_main_option("script_location", str(migrations_dir))
        config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
        # Не даём Alembic перенастраивать logging приложения через alembic.ini:
        # логированием управляет setup_logging() интерфейса (CLI/бота).
        config.attributes["configure_logger"] = False
        command.upgrade(config, "head")
        return "alembic"

    ensure_sqlite_dir(url)
    engine = make_engine(url)
    try:
        from habit_tracker.db import models  # noqa: F401  # регистрация моделей

        Base.metadata.create_all(engine)
    finally:
        engine.dispose()
    return "create_all"
