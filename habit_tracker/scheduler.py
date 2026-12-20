"""Общий шаг планировщика: найти сработавшие напоминания, отправить, записать.

Используется CLI-наблюдателем (``habit watch``). Telegram-бот использует тот же
сервисный слой, но с асинхронной отправкой (см. ``habit_tracker.bot.notifications``).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.orm import Session

from habit_tracker.services import notifications as notifications_service
from habit_tracker.services.notifications import DueNotification


@dataclass(frozen=True)
class TickResult:
    """Итог обработки одного сработавшего напоминания."""

    due: DueNotification
    status: str
    error: str | None = None


def process_due(
    session: Session,
    now_utc: datetime,
    *,
    channel: str,
    sender: Callable[[DueNotification], None],
) -> list[TickResult]:
    """Обработать сработавшие напоминания канала за один тик планировщика.

    Сбой отправки одного напоминания не прерывает обработку остальных:
    ошибка фиксируется в журнале со статусом ``failed``.
    """
    results: list[TickResult] = []
    due_list = notifications_service.get_due_notifications(session, now_utc, channels=(channel,))
    for due in due_list:
        try:
            sender(due)
        except Exception as exc:  # noqa: BLE001 — изоляция сбоя одного напоминания
            status = notifications_service.STATUS_FAILED
            error: str | None = f"{type(exc).__name__}: {exc}"
        else:
            status = notifications_service.STATUS_SENT
            error = None
        notifications_service.record_notification(session, due, status=status, error=error)
        results.append(TickResult(due=due, status=status, error=error))
    session.commit()
    return results
