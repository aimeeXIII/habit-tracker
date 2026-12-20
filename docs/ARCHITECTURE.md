# Архитектура Habit Tracker

Документ описывает слои приложения, потоки данных и принятые проектные решения.

## Принципы

1. **Одно ядро — два интерфейса.** Бизнес-логика живёт в `habit_tracker/services/` и
   ничего не знает о Click, Rich, aiogram или Telegram. CLI и бот лишь вызывают сервисы
   и форматируют результат.
2. **Сервисы бросают доменные исключения** (`ValidationError`, `NotFoundError`,
   `ConflictError` из `habit_tracker/errors.py`) — интерфейсы превращают их в понятные
   сообщения пользователю.
3. **Явная работа с временем.** В БД — «наивный» UTC для меток времени и локальные даты
   пользователя для календарных дней. Вся конвертация — в `utils/time.py`.
4. **Идемпотентность по построению.** Уникальные ограничения в БД и журнал отправки
   напоминаний исключают дубли отметок и повторные уведомления.
5. **Тестируемость без сети.** Планировщик и бот отдают отправку через колбэк/фейковую
   сессию — сквозные тесты проходят реальный `Dispatcher`, но не ходят в Telegram.

## Слои

| Слой | Модули | Ответственность |
|------|--------|-----------------|
| Конфигурация | `config.py` | чтение окружения/`.env`, типизированный `Settings` |
| Данные | `db/base.py`, `db/models.py`, `db/migrate.py`, `migrations/` | движок, сессии, ORM-модели, миграции Alembic |
| Домен | `services/users.py`, `habits.py`, `completions.py`, `stats.py`, `notifications.py` | валидация, правила, запросы, расчёты |
| Время | `utils/time.py` | UTC ↔ локальное время, разбор расписания |
| Планировщик | `scheduler.py` (CLI-тик), `bot/notifications.py` (асинхронный тик бота) | поиск сработавших напоминаний, доставка, журнал |
| Форматирование | `formatting.py` (общее), `cli/render.py`, `bot/views.py` | русскоязычные тексты, таблицы Rich, HTML-сообщения |
| Интерфейсы | `cli/` (Click + Rich), `bot/` (aiogram 3) | команды, кнопки, FSM-мастер, middleware |

Зависимости направлены только «сверху вниз»: интерфейсы → сервисы → модели. Обратных
импортов из сервисов в CLI/бота нет (это проверяется в том числе структурой пакетов).

## Поток команды CLI

```text
habit done 1
  └─ Click: парсинг аргументов, контекст CliContext(db, settings)
      └─ Database.session() — единица работы (commit/rollback)
          ├─ users.get_or_create_local_user()  (telegram_id IS NULL)
          ├─ habits.get_habit(user, 1)         (проверка владельца)
          ├─ completions.mark_done(habit)      (валидация даты, UNIQUE)
          └─ stats.habit_stats(habit)          (серия, % выполнения)
      └─ cli/render — панель Rich в stdout
```

Ошибки `HabitTrackerError` и `OperationalError("no such table")` декоратор `cli_errors`
превращает в `click.ClickException` с человекочитаемым текстом и кодом возврата 1.

## Поток обновления Telegram-бота

```text
Telegram → Dispatcher (aiogram 3)
  └─ outer middleware AppMiddleware (message и callback_query)
      ├─ Database.session()
      ├─ users.get_or_create_telegram_user(from_user.id, username)
      └─ data["session"], data["user"] → хендлер
          ├─ common (команды, отмена) → add (FSM-мастер) → edit (FSM) →
          │  habits → today → stats → settings → reminders → fallback
          ├─ сервисы → ORM-изменения
          └─ views + keyboards → message.answer / callback.message.edit_text
      └─ commit при успешном завершении, rollback при исключении
```

- `Dispatcher` создаётся на каждый запуск; каждый модуль хендлеров отдаёт роутер
  фабрикой `build_router()` — это позволяет собирать независимые диспетчеры в тестах.
- FSM-состояния (`AddHabit`, `EditHabit`, `SettingsFlow`) хранятся в `MemoryStorage`:
  мастер-диалоги короткие, переживать рестарт им не обязательно.
- `bot/ui.py::edit_screen` безопасно редактирует сообщение под кнопкой: игнорирует
  «message is not modified», а если сообщение недоступно — отправляет новое.
- Пользовательский ввод (имена, описания, эмодзи) всегда экранируется `html.escape`.
- Глобальный обработчик ошибок `Dispatcher.errors` логирует исключение и не роняет polling.

## Поток напоминания

```text
APScheduler (каждые SCHEDULER_TICK_SECONDS)
  ├─ CLI: BlockingScheduler → scheduler.process_due(session, now_utc, channel="cli", sender)
  └─ Bot: AsyncIOScheduler  → bot.notifications.dispatch_due_notifications(bot, db, now_utc)
        ├─ notifications.get_due_notifications(session, now_utc, channels=(...))
        │     активна ∧ канал совпадает ∧ ЧЧ:ММ локального времени в reminder_times
        │     ∧ день недели в расписании ∧ нет отметки за сегодня ∧ нет sent-лога
        ├─ отправка: CLI — панель Rich + bell; бот — bot.send_message с кнопкой «Выполнено»
        ├─ notifications.record_notification(session, due, status, error)
        └─ TickResult(due, status, error) — для логов и тестов
```

Кнопка под напоминанием несёт `notif:done:<habit_id>:<YYYY-MM-DD>` — дата фиксируется
в callback-данных, поэтому отметка всегда попадает в тот день, за который пришло
напоминание. Повторное нажатие и архивная привычка обрабатываются отдельными ветками.

## Ключевые решения

| Решение | Почему |
|---------|--------|
| Синхронный SQLAlchemy и в боте | SQLite-запросы занимают доли миллисекунды; синхронный слой проще, одинаков для CLI и бота и легко тестируется. Переход на async-сессии — изолированное изменение слоя данных. |
| Наивный UTC в БД | SQLite не хранит tzinfo; единое соглашение исключает расхождения. Конвертация — только в `utils/time.py`. |
| Локальные даты (`completed_on`, `start_date`, `sent_on`) | «День» привычки — это день календаря пользователя в его часовом поясе, а не UTC-сутки. |
| JSON-колонки для дней и времён | Простой переносимый тип (SQLite → PostgreSQL), не нужны дочерние таблицы; списки всегда заменяются целиком, без in-place мутаций. |
| Уникальность названия проверяется в Python (`casefold`) | SQLite `lower()` не работает с кириллицей; `casefold` одинаково ведёт себя в обеих СУБД. |
| Журнал напоминаний с уникальным ключом | Идемпотентность после рестарта; `failed`-запись не блокирует повтор в пределах минуты, `sent` — блокирует навсегда. |
| Канал доставки выводится из пользователя | Telegram-пользователь (`telegram_id IS NOT NULL`) получает напоминания в боте, локальный — в `habit watch`; пересечений нет. |
| Сервисы делают `flush`, коммит — на границе единицы работы | `Database.session()` коммитит при успехе и откатывает при исключении; хендлеры и команды не управляют транзакциями вручную. |
| `start_date` — колонка привычки | Статистика не зависит от момента создания записи и переживает смену часового пояса без пересчёта истории. |
| Alembic + запасной `create_all` | В исходниках/Docker схема обновляется миграциями (`alembic upgrade head`), а при установке без каталога `migrations/` схема создаётся по метаданным. |

## Как расширять

**Новое поле привычки:** модель `Habit` → миграция (`alembic revision --autogenerate`)
→ валидация/присвоение в `services/habits.py` → отображение в `views.py`/`render.py` →
тесты.

**Новая команда CLI:** функция с `@cli.command()` в `cli/main.py`, декораторы
`@click.pass_obj` → `@cli_errors`; бизнес-логику держать в сервисах.

**Новый экран/кнопка бота:** функция-хендлер в нужном модуле `bot/handlers/` и
`router.message.register` / `router.callback_query.register` в `build_router()`;
разметку и клавиатуру — в `views.py` и `keyboards.py`.

**Новое напоминание-условие:** изменить `get_due_notifications` и покрыть сценарий
в `tests/test_notifications.py` (учитывая идемпотентность и часовые пояса).
