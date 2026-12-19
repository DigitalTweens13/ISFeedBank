# Backend API — Даев М. А. — Sprint 3

REST-маршруты ML поддерживают пересекающиеся цитаты и несколько тем на фрагмент. Формат одного назначения сохранён. [Примеры, расчёт тональности и миграция SQLite](README.md). Для запуска с Python 3.10+ выполните команды PowerShell из папки модуля.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt pytest httpx
$env:ISFEED_DB = "$PWD\reviews.sqlite3"
python -m pytest -q
python -m uvicorn review_api.app:app --host 127.0.0.1 --port 8000
```
Swagger: http://127.0.0.1:8000/docs. Примеры JSON в examples; исходный README описывает REST и импорт CSV. В Linux можно выполнить `bash examples/run.sh` при запущенном сервере на новой БД. Тесты не требуют сервера.

## Выбор модуля
Запускайте API и диспетчер из этой папки с одним и тем же абсолютным путём `ISFEED_DB`. Внешняя папка `BECode/review_api` содержит отдельную REST-версию без AMQP. [Запуск с ML и проверка доставки](../../../../docs/ml/worker.md).

## Опциональный AMQP-режим
Распаковать DQ рядом с BE, установить зависимости DQ в то же окружение. Запустить RabbitMQ по инструкции DQ. В отдельном PowerShell из BE:
```powershell
$env:PYTHONPATH = "C:\path\to\DQ_Zatsepina_Sprint3"
$env:ISFEED_DB = "C:\path\to\BE_Daev_Sprint3\reviews.sqlite3"
python dispatch_amqp.py
```
Заменить пути на реальные. Перед запуском диспетчера отправить POST /api/v1/labeling-tasks (Swagger):
```json
{"review_id":"550e8400-e29b-41d4-a716-446655440000","text":"Комиссия слишком высокая","source":"api_batch","rating":1,"published_at":"2026-12-19T00:00:00Z"}
```
Входной текст должен быть уже обезличен. Отзыв и outbox сохраняются атомарно; диспетчер публикует через DQ и отмечает запись после успешного вызова. При сбое повторить команду. Один диспетчер; возможна повторная доставка при сбое после публикации, потребитель обязан быть идемпотентным. Старые POST /reviews и CSV не публикуют AMQP. Не запускать одновременно REST polling и AMQP обработку одних задач без координации. Обработчик `MLCode/ml_worker` передаёт фрагменты и назначения в REST. Для AMQP-заданий запись назначений и событий на каждую негативную тему выполняется в одной транзакции. Воркер читает ожидающие события через `GET /api/v1/jobs/{id}/case-events` и после подтверждения RabbitMQ вызывает `PUT /api/v1/jobs/{id}/case-events/{case_id}/published`. Повторный PUT безопасен.

## Ограничения
Это локальный MVP, не production: SQLite, без IAM/JWT, PostgreSQL, Redis, полной статусной модели обращений и автоматического обезличивания. Общий продуктовый OpenAPI не реализован полностью. Не публиковать сервис в интернет. Архитектурный BEApiTest.py не является запускаемым модулем. Схема AMQP требует UUID, целую оценку и дату со смещением; старые REST ID не преобразуются молча. Для проверки новой версии на чистой базе используйте [сквозной тест](../../../../docs/ml/worker.md).
