"""Доменные исключения Habit Tracker.

Сервисный слой бросает только эти исключения — интерфейсы (CLI и бот)
преобразуют их в понятные пользователю сообщения.
"""

from __future__ import annotations


class HabitTrackerError(Exception):
    """Базовое исключение приложения."""


class ValidationError(HabitTrackerError):
    """Некорректные входные данные."""


class NotFoundError(HabitTrackerError):
    """Объект не найден (или принадлежит другому пользователю)."""


class ConflictError(HabitTrackerError):
    """Конфликт данных, например дублирующееся название привычки."""
