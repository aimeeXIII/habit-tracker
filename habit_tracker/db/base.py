"""Движок SQLAlchemy, фабрика сессий и управление транзакциями."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import StaticPool

from habit_tracker.config import get_settings


class Base(DeclarativeBase):
    """Базовый класс декларативных моделей SQLAlchemy."""


def _is_sqlite(url: str) -> bool:
    return make_url(url).drivername.startswith("sqlite")


def _is_memory_sqlite(url: str) -> bool:
    parsed = make_url(url)
    return parsed.drivername.startswith("sqlite") and (
        not parsed.database or parsed.database == ":memory:"
    )


def ensure_sqlite_dir(url: str) -> None:
    """Создать каталог для файла SQLite, если его ещё нет."""
    parsed = make_url(url)
    if parsed.drivername.startswith("sqlite") and parsed.database and parsed.database != ":memory:":
        Path(parsed.database).expanduser().parent.mkdir(parents=True, exist_ok=True)


def make_engine(url: str | None = None) -> Engine:
    """Создать движок SQLAlchemy с настройками под SQLite и PostgreSQL.

    Для SQLite:
    * ``check_same_thread=False`` — движок используется из потоков планировщика
      и event loop'а бота;
    * ``PRAGMA foreign_keys=ON`` — включаем контроль внешних ключей;
    * ``PRAGMA busy_timeout=5000`` и WAL — безопасная параллельная работа
      CLI и бота с одним файлом базы.
    """
    database_url = url or get_settings().database_url
    kwargs: dict = {"pool_pre_ping": True}
    if _is_sqlite(database_url):
        kwargs["connect_args"] = {"check_same_thread": False}
        if _is_memory_sqlite(database_url):
            kwargs["poolclass"] = StaticPool
        else:
            ensure_sqlite_dir(database_url)

    engine = create_engine(database_url, **kwargs)

    if _is_sqlite(database_url):
        memory = _is_memory_sqlite(database_url)

        @event.listens_for(engine, "connect")
        def _sqlite_pragmas(dbapi_connection, _connection_record) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA busy_timeout=5000")
            if not memory:
                cursor.execute("PRAGMA journal_mode=WAL")
            cursor.close()

    return engine


class Database:
    """Движок + фабрика сессий + управление единицами работы."""

    def __init__(self, url: str | None = None) -> None:
        self.url = url or get_settings().database_url
        self.engine = make_engine(self.url)
        self.session_factory = sessionmaker(
            bind=self.engine, autoflush=False, expire_on_commit=False
        )

    def create_all(self) -> None:
        """Создать таблицы по метаданным (без миграций)."""
        from habit_tracker.db import models  # noqa: F401  # регистрация моделей

        Base.metadata.create_all(self.engine)

    @contextmanager
    def session(self) -> Iterator[Session]:
        """Сессия на единицу работы: commit при успехе, rollback при ошибке."""
        session = self.session_factory()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def dispose(self) -> None:
        self.engine.dispose()
