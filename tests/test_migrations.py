"""Тесты миграций Alembic и соответствия схемы метаданным моделей."""

from __future__ import annotations

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

from habit_tracker.db import models  # noqa: F401  # регистрация моделей
from habit_tracker.db.base import Base
from habit_tracker.db.migrate import project_root, run_migrations


def _sqlite_url(tmp_path, name: str = "migrations.db") -> str:
    return f"sqlite:///{(tmp_path / name).as_posix()}"


def test_run_migrations_uses_alembic_and_matches_metadata(tmp_path):
    url = _sqlite_url(tmp_path)
    assert run_migrations(url) == "alembic"

    engine = create_engine(url)
    try:
        inspector = inspect(engine)
        tables = set(inspector.get_table_names()) - {"alembic_version"}
        assert tables == set(Base.metadata.tables.keys())
        assert "alembic_version" in inspector.get_table_names()

        for table_name, table in Base.metadata.tables.items():
            columns = {column["name"] for column in inspector.get_columns(table_name)}
            assert columns == {column.name for column in table.columns}, table_name
    finally:
        engine.dispose()


def test_alembic_upgrade_and_downgrade(tmp_path):
    url = _sqlite_url(tmp_path, "roundtrip.db")
    config = Config(str(project_root() / "alembic.ini"))
    config.set_main_option("script_location", str(project_root() / "migrations"))
    config.set_main_option("sqlalchemy.url", url)

    command.upgrade(config, "head")
    engine = create_engine(url)
    try:
        tables = set(inspect(engine).get_table_names())
        assert {"users", "habits", "completions", "notification_logs"} <= tables

        command.downgrade(config, "base")
        tables_after = set(inspect(engine).get_table_names()) - {"alembic_version"}
        assert tables_after == set()
    finally:
        engine.dispose()
