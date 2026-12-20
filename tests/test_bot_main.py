"""Тесты точки входа бота: команды меню, логирование, защита от запуска без токена."""

from __future__ import annotations

import pytest
from fakes import TEST_TOKEN, FakeSession

from habit_tracker.bot import main as bot_main
from habit_tracker.bot.main import BOT_COMMANDS, create_bot, setup_logging


async def test_run_bot_requires_token(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{(tmp_path / 'bot.db').as_posix()}")
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    with pytest.raises(RuntimeError, match="TELEGRAM_BOT_TOKEN"):
        await bot_main.run_bot()


def test_bot_commands_unique_and_expected():
    commands = [command.command for command in BOT_COMMANDS]
    assert len(commands) == len(set(commands))
    for expected in ("start", "menu", "habits", "add", "today", "stats", "tz", "cancel", "help"):
        assert expected in commands


def test_setup_logging_smoke():
    setup_logging("WARNING")  # не должно бросать исключений


async def test_create_bot_with_fake_session():
    fake = FakeSession()
    bot = create_bot(TEST_TOKEN, session=fake)
    assert bot.id == 123456789
    await bot.session.close()
