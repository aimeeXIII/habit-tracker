"""REST API Habit Tracker на FastAPI.

Запуск: ``habit-api`` (host/port из ``API_HOST``/``API_PORT``), документация —
``/docs`` (Swagger UI). Пользователь определяется заголовком
``X-User-Telegram-Id`` (без него — локальный пользователь CLI). Если задан
``API_TOKEN``, все запросы (кроме ``/health``) требуют заголовок
``X-API-Key: <токен>``.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import date

from fastapi import Depends, FastAPI, Header, Query, status
from fastapi.responses import JSONResponse

from habit_tracker import __version__
from habit_tracker.api import schemas
from habit_tracker.config import get_settings
from habit_tracker.db.base import Database
from habit_tracker.db.migrate import run_migrations
from habit_tracker.db.models import Habit, User
from habit_tracker.errors import ConflictError, NotFoundError, ValidationError
from habit_tracker.services import completions as completions_service
from habit_tracker.services import habits as habits_service
from habit_tracker.services import stats as stats_service
from habit_tracker.services import users as users_service
from habit_tracker.services.stats import HabitStats, OverviewStats

logger = logging.getLogger(__name__)


# ── Сериализация ────────────────────────────────────────────────────────────

def habit_to_out(habit: Habit) -> schemas.HabitOut:
    return schemas.HabitOut(
        id=habit.id,
        name=habit.name,
        description=habit.description,
        emoji=habit.emoji,
        days_of_week=habit.sorted_days(),
        reminder_times=habit.sorted_times(),
        is_active=habit.is_active,
        start_date=habit.start_date,
        created_at=habit.created_at,
        archived_at=habit.archived_at,
    )


def stats_to_out(item: HabitStats) -> schemas.HabitStatsOut:
    return schemas.HabitStatsOut(
        habit_id=item.habit_id,
        name=item.name,
        emoji=item.emoji,
        description=item.description,
        days_of_week=list(item.days_of_week),
        reminder_times=list(item.reminder_times),
        is_active=item.is_active,
        start_date=item.start_date,
        current_streak=item.current_streak,
        longest_streak=item.longest_streak,
        completion_rate=item.completion_rate,
        total_completions=item.total_completions,
        scheduled_today=item.scheduled_today,
        done_today=item.done_today,
        week_cells=[
            schemas.DayCellOut(day=cell.day, scheduled=cell.scheduled, done=cell.done)
            for cell in item.week_cells
        ],
    )


def overview_to_out(overview: OverviewStats) -> schemas.OverviewOut:
    return schemas.OverviewOut(
        today=overview.today,
        active_habits=overview.active_habits,
        scheduled_today=overview.scheduled_today,
        done_today=overview.done_today,
        week_done=overview.week_done,
        week_scheduled=overview.week_scheduled,
        week_rate=overview.week_rate,
        best_current_streak=overview.best_current_streak,
        best_streak_habit=overview.best_streak_habit,
        habits=[stats_to_out(item) for item in overview.habits],
    )


# ── Приложение ──────────────────────────────────────────────────────────────

def create_app(database_url: str | None = None, api_token: str | None = None) -> FastAPI:
    """Собрать FastAPI-приложение (фабрика удобна для тестов и деплоя)."""
    settings = get_settings()
    database_url = database_url or settings.database_url
    run_migrations(database_url)
    db = Database(database_url)
    token = settings.api_token if api_token is None else api_token

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        yield
        db.dispose()

    app = FastAPI(
        title="Habit Tracker API",
        version=__version__,
        description="REST API поверх сервисного слоя Habit Tracker: привычки, "
        "отметки, статистика.",
        lifespan=lifespan,
    )
    app.state.db = db

    @app.exception_handler(ValidationError)
    async def _validation_error(_request, exc: ValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, content={"detail": str(exc)}
        )

    @app.exception_handler(NotFoundError)
    async def _not_found_error(_request, exc: NotFoundError) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND, content={"detail": str(exc)}
        )

    @app.exception_handler(ConflictError)
    async def _conflict_error(_request, exc: ConflictError) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT, content={"detail": str(exc)}
        )

    def require_token(x_api_key: str | None = Header(default=None, alias="X-API-Key")) -> None:
        if token and x_api_key != token:
            raise _unauthorized()

    def get_user(
        x_user_telegram_id: int | None = Header(default=None, alias="X-User-Telegram-Id"),
    ) -> User:
        with db.session() as session:
            if x_user_telegram_id is not None:
                return users_service.get_or_create_telegram_user(
                    session, x_user_telegram_id, timezone=settings.default_timezone
                )
            return users_service.get_or_create_local_user(
                session, settings.default_timezone
            )

    protected = [Depends(require_token)]

    @app.get("/health", response_model=schemas.HealthOut, tags=["system"])
    def health() -> schemas.HealthOut:
        return schemas.HealthOut(status="ok", version=__version__)

    # ── Привычки ────────────────────────────────────────────────────

    @app.post(
        "/habits",
        response_model=schemas.HabitOut,
        status_code=status.HTTP_201_CREATED,
        tags=["habits"],
        dependencies=protected,
    )
    def create_habit(
        payload: schemas.HabitCreate, user: User = Depends(get_user)
    ) -> schemas.HabitOut:
        with db.session() as session:
            habit = habits_service.create_habit(
                session,
                user,
                payload.name,
                description=payload.description,
                emoji=payload.emoji,
                days_of_week=payload.days_of_week,
                reminder_times=payload.reminder_times,
            )
            return habit_to_out(habit)

    @app.get(
        "/habits",
        response_model=list[schemas.HabitOut],
        tags=["habits"],
        dependencies=protected,
    )
    def list_habits(
        include_archived: bool = Query(default=False),
        user: User = Depends(get_user),
    ) -> list[schemas.HabitOut]:
        with db.session() as session:
            habits = habits_service.list_habits(session, user, include_archived=include_archived)
            return [habit_to_out(habit) for habit in habits]

    @app.get(
        "/habits/{habit_id}",
        response_model=schemas.HabitOut,
        tags=["habits"],
        dependencies=protected,
    )
    def get_habit(habit_id: int, user: User = Depends(get_user)) -> schemas.HabitOut:
        with db.session() as session:
            return habit_to_out(habits_service.get_habit(session, user, habit_id))

    @app.patch(
        "/habits/{habit_id}",
        response_model=schemas.HabitOut,
        tags=["habits"],
        dependencies=protected,
    )
    def update_habit(
        habit_id: int, payload: schemas.HabitUpdate, user: User = Depends(get_user)
    ) -> schemas.HabitOut:
        with db.session() as session:
            habit = habits_service.get_habit(session, user, habit_id)
            data = payload.model_dump(exclude_unset=True)
            kwargs: dict = {}
            if "name" in data:
                kwargs["name"] = data["name"] if data["name"] is not None else ""
            if "description" in data:
                kwargs["description"] = data["description"] or ""
            if "emoji" in data:
                kwargs["emoji"] = data["emoji"] if data["emoji"] is not None else "-"
            if data.get("days_of_week") is not None:
                kwargs["days_of_week"] = data["days_of_week"]
            if data.get("reminder_times") is not None:
                kwargs["reminder_times"] = data["reminder_times"]
            if not kwargs:
                raise ValidationError("Нет полей для изменения")
            habits_service.update_habit(session, habit, **kwargs)
            return habit_to_out(habit)

    @app.post(
        "/habits/{habit_id}/archive",
        response_model=schemas.HabitOut,
        tags=["habits"],
        dependencies=protected,
    )
    def archive_habit(habit_id: int, user: User = Depends(get_user)) -> schemas.HabitOut:
        with db.session() as session:
            habit = habits_service.get_habit(session, user, habit_id)
            habits_service.set_active(session, habit, False)
            return habit_to_out(habit)

    @app.post(
        "/habits/{habit_id}/restore",
        response_model=schemas.HabitOut,
        tags=["habits"],
        dependencies=protected,
    )
    def restore_habit(habit_id: int, user: User = Depends(get_user)) -> schemas.HabitOut:
        with db.session() as session:
            habit = habits_service.get_habit(session, user, habit_id)
            habits_service.set_active(session, habit, True)
            return habit_to_out(habit)

    @app.delete(
        "/habits/{habit_id}",
        status_code=status.HTTP_204_NO_CONTENT,
        tags=["habits"],
        dependencies=protected,
    )
    def delete_habit(habit_id: int, user: User = Depends(get_user)) -> None:
        with db.session() as session:
            habit = habits_service.get_habit(session, user, habit_id)
            habits_service.delete_habit(session, habit)

    # ── Отметки ─────────────────────────────────────────────────────

    @app.post(
        "/habits/{habit_id}/completions",
        response_model=schemas.CompletionOut,
        tags=["completions"],
        dependencies=protected,
    )
    def mark_completion(
        habit_id: int,
        payload: schemas.CompletionIn | None = None,
        user: User = Depends(get_user),
    ) -> schemas.CompletionOut:
        body = payload or schemas.CompletionIn()
        with db.session() as session:
            habit = habits_service.get_habit(session, user, habit_id, include_archived=False)
            completion, created = completions_service.mark_done(
                session, habit, day=body.day, note=body.note
            )
            return schemas.CompletionOut(
                habit_id=habit.id,
                completed_on=completion.completed_on,
                created=created,
                note=completion.note,
            )

    @app.delete(
        "/habits/{habit_id}/completions/{day}",
        response_model=schemas.RemovedOut,
        tags=["completions"],
        dependencies=protected,
    )
    def unmark_completion(
        habit_id: int, day: date, user: User = Depends(get_user)
    ) -> schemas.RemovedOut:
        with db.session() as session:
            habit = habits_service.get_habit(session, user, habit_id)
            removed = completions_service.unmark_done(session, habit, day=day)
            return schemas.RemovedOut(removed=removed)

    # ── Аналитика ───────────────────────────────────────────────────

    @app.get(
        "/habits/{habit_id}/stats",
        response_model=schemas.HabitStatsOut,
        tags=["stats"],
        dependencies=protected,
    )
    def habit_stats(habit_id: int, user: User = Depends(get_user)) -> schemas.HabitStatsOut:
        with db.session() as session:
            habit = habits_service.get_habit(session, user, habit_id)
            return stats_to_out(stats_service.habit_stats(session, habit))

    @app.get(
        "/stats/overview",
        response_model=schemas.OverviewOut,
        tags=["stats"],
        dependencies=protected,
    )
    def stats_overview(user: User = Depends(get_user)) -> schemas.OverviewOut:
        with db.session() as session:
            return overview_to_out(stats_service.overview(session, user))

    @app.get(
        "/today",
        response_model=schemas.TodayOut,
        tags=["stats"],
        dependencies=protected,
    )
    def today(user: User = Depends(get_user)) -> schemas.TodayOut:
        with db.session() as session:
            overview = stats_service.overview(session, user)
            items = [
                stats_to_out(item) for item in overview.habits if item.scheduled_today
            ]
            return schemas.TodayOut(
                today=overview.today,
                done_today=overview.done_today,
                scheduled_today=overview.scheduled_today,
                items=items,
            )

    return app


def _unauthorized() -> Exception:
    from fastapi import HTTPException

    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Неверный или отсутствующий заголовок X-API-Key",
    )


def run() -> None:
    """Точка входа ``habit-api``: запуск uvicorn."""
    import uvicorn

    settings = get_settings()
    app = create_app()
    uvicorn.run(
        app,
        host=settings.api_host,
        port=settings.api_port,
        log_level=settings.log_level.lower(),
    )


if __name__ == "__main__":  # pragma: no cover
    run()
