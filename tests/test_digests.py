"""Тесты недельных сводок: сервис и отправка ботом."""

from __future__ import annotations

from datetime import date, datetime

import pytest
from fakes import TEST_TOKEN, FakeSession, callback_data_of
from sqlalchemy import func, select

from habit_tracker.bot.main import create_bot
from habit_tracker.bot.notifications import create_scheduler, dispatch_weekly_digests
from habit_tracker.db.base import Database
from habit_tracker.db.models import WeeklyDigestLog
from habit_tracker.services import digests as digests_service
from habit_tracker.services import habits as habits_service
from habit_tracker.services import users as users_service

# 2026-03-15 — воскресенье (2026-03-09 — понедельник).
SUNDAY_1900 = datetime(2026, 3, 15, 19, 0, 15)


# ── Сервис ──────────────────────────────────────────────────────────────────

@pytest.mark.parametrize(
    ("raw", "expected"),
    [("19:00", "19:00"), ("19", "19:00"), ("9 вечера", "21:00"), ("7:30", "07:30")],
)
def test_parse_digest_time(raw, expected):
    assert digests_service.parse_digest_time(raw) == expected


@pytest.mark.parametrize("raw", ["", "off", "none", "нет", "-", "garbage", None])
def test_parse_digest_time_disabled(raw):
    assert digests_service.parse_digest_time(raw) is None


def _make_user(session, telegram_id=555, tz="UTC"):
    user = users_service.get_or_create_telegram_user(session, telegram_id, "u", timezone=tz)
    session.commit()
    return user


def test_due_digest_on_sunday_time(session):
    user = _make_user(session)
    habits_service.create_habit(session, user, "Читать")
    session.commit()

    due = digests_service.get_due_digests(session, SUNDAY_1900, "19:00")
    assert [u.id for u in due] == [user.id]


def test_not_due_other_minute_day_or_disabled(session):
    user = _make_user(session)
    habits_service.create_habit(session, user, "Читать")
    session.commit()

    assert digests_service.get_due_digests(session, datetime(2026, 3, 15, 19, 1), "19:00") == []
    assert digests_service.get_due_digests(session, datetime(2026, 3, 16, 19, 0), "19:00") == []
    assert digests_service.get_due_digests(session, datetime(2026, 3, 14, 19, 0), "19:00") == []
    assert digests_service.get_due_digests(session, SUNDAY_1900, "20:00") == []
    assert digests_service.get_due_digests(session, SUNDAY_1900, "off") == []


def test_skips_users_without_active_habits_and_local_users(session):
    _make_user(session, telegram_id=100)  # пользователь без привычек
    archived_only = _make_user(session, telegram_id=101)
    habit = habits_service.create_habit(session, archived_only, "Старая")
    habits_service.set_active(session, habit, False)
    local = users_service.get_or_create_local_user(session, timezone="UTC")
    habits_service.create_habit(session, local, "Локальная")
    session.commit()

    assert digests_service.get_due_digests(session, SUNDAY_1900, "19:00") == []


def test_digest_respects_user_timezone(session):
    # 19:00 по Москве = 16:00 UTC
    msk_user = _make_user(session, telegram_id=556, tz="Europe/Moscow")
    habits_service.create_habit(session, msk_user, "Читать")
    session.commit()

    assert digests_service.get_due_digests(session, datetime(2026, 3, 15, 16, 0, 10), "19:00") != []
    assert digests_service.get_due_digests(session, datetime(2026, 3, 15, 19, 0, 10), "19:00") == []


def test_record_digest_idempotent(session):
    user = _make_user(session)
    first = digests_service.record_digest(session, user, date(2026, 3, 15))
    second = digests_service.record_digest(session, user, date(2026, 3, 15))
    session.commit()
    assert first.id == second.id
    assert session.scalar(select(func.count()).select_from(WeeklyDigestLog)) == 1

    # после фиксации сводка больше не считается должной
    habits_service.create_habit(session, user, "Читать")
    session.commit()
    assert digests_service.get_due_digests(session, SUNDAY_1900, "19:00") == []


def test_digest_date_for_timezone():
    user = users_service.User(telegram_id=1, timezone="Europe/Moscow")
    # 22:30 UTC воскресенья = 01:30 понедельника по Москве
    assert digests_service.digest_date_for(user, datetime(2026, 3, 15, 22, 30)) == date(2026, 3, 16)


# ── Отправка ботом ──────────────────────────────────────────────────────────

@pytest.fixture()
def db(tmp_path):
    database = Database(f"sqlite:///{(tmp_path / 'digest.db').as_posix()}")
    database.create_all()
    yield database
    database.dispose()


def _seed(db: Database, telegram_id: int = 555) -> int:
    with db.session() as session:
        user = users_service.get_or_create_telegram_user(
            session, telegram_id, f"user{telegram_id}", timezone="UTC"
        )
        habits_service.create_habit(session, user, "Читать", start_date=date(2026, 3, 1))
        return user.id


async def test_dispatch_sends_digest_and_records(db):
    user_id = _seed(db)
    fake = FakeSession()
    bot = create_bot(TEST_TOKEN, session=fake)

    sent = await dispatch_weekly_digests(bot, db, now_utc=SUNDAY_1900, digest_time="19:00")
    assert sent == [user_id]

    sends = [request for request in fake.requests if type(request).__name__ == "SendMessage"]
    assert len(sends) == 1
    assert sends[0].chat_id == 555
    assert "Итоги недели" in (sends[0].text or "")
    assert "Читать" in (sends[0].text or "")
    kb_data = callback_data_of(sends[0].reply_markup)
    assert "today:show" in kb_data
    assert "habits:list" in kb_data

    with db.session() as session:
        log = session.scalars(select(WeeklyDigestLog)).one()
        assert log.user_id == user_id
        assert log.digest_on == date(2026, 3, 15)

    # повторный тик в ту же минуту — сводка не дублируется
    again = await dispatch_weekly_digests(bot, db, now_utc=SUNDAY_1900, digest_time="19:00")
    assert again == []
    await bot.session.close()


async def test_dispatch_skips_at_other_time(db):
    _seed(db)
    fake = FakeSession()
    bot = create_bot(TEST_TOKEN, session=fake)

    sent = await dispatch_weekly_digests(
        bot, db, now_utc=datetime(2026, 3, 15, 19, 1), digest_time="19:00"
    )
    assert sent == []
    assert fake.requests == []
    await bot.session.close()


async def test_dispatch_isolates_failure_and_retries(db):
    first_id = _seed(db, telegram_id=555)
    second_id = _seed(db, telegram_id=556)
    fake = FakeSession()
    fake.fail = (
        lambda method: type(method).__name__ == "SendMessage"
        and getattr(method, "chat_id", None) == 555
    )
    bot = create_bot(TEST_TOKEN, session=fake)

    sent = await dispatch_weekly_digests(bot, db, now_utc=SUNDAY_1900, digest_time="19:00")
    assert sent == [second_id]

    with db.session() as session:
        logged = [log.user_id for log in session.scalars(select(WeeklyDigestLog)).all()]
        assert logged == [second_id]

    # сбойный пользователь не записан — на следующем тике попытка повторяется
    fake.fail = None
    retry = await dispatch_weekly_digests(bot, db, now_utc=SUNDAY_1900, digest_time="19:00")
    assert retry == [first_id]
    await bot.session.close()


async def test_scheduler_registers_digest_job(db):
    fake = FakeSession()
    bot = create_bot(TEST_TOKEN, session=fake)
    scheduler = create_scheduler(bot, db, 20)
    assert scheduler.get_job("due-notifications") is not None
    assert scheduler.get_job("weekly-digests") is not None
    await bot.session.close()
