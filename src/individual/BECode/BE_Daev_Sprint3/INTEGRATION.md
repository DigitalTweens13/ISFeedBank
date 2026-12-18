# Backend API — Даев М. А. — Sprint 3

Сохранён существующий REST-контракт ML. Python 3.10+; PowerShell из папки модуля:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt pytest httpx
$env:ISFEED_DB = "$PWD\reviews.sqlite3"
python -m pytest -q
python -m uvicorn review_api.app:app --host 127.0.0.1 --port 8000
```
Swagger: http://127.0.0.1:8000/docs. Примеры JSON в examples; исходный README описывает REST и импорт CSV. В Linux можно выполнить `bash examples/run.sh` при запущенном сервере на новой БД. Тесты не требуют сервера.

## Встраивание
Скопировать review_api, examples, tests, dispatch_amqp.py, requirements.txt и INTEGRATION.md в src/individual/BECode; существующий BEApiTest.py не заменять (это фрагмент с отсутствующими зависимостями). Сохранить исходные маршруты ML. Для REST использовать docs/ml/integration.md общего репозитория.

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
Входной текст должен быть уже обезличен. Отзыв и outbox сохраняются атомарно; диспетчер публикует через DQ и отмечает запись после успешного вызова. При сбое повторить команду. Один диспетчер; возможна повторная доставка при сбое после публикации, потребитель обязан быть идемпотентным. Старые POST /reviews и CSV не публикуют AMQP. Не запускать одновременно REST polling и AMQP обработку одних задач без координации. Для ML по AMQP требуется адаптер потребителя, который передаёт фрагменты и назначения в существующие REST-маршруты; он не входит в BE.

## Ограничения
Это локальный MVP, не production: SQLite, без IAM/JWT, PostgreSQL, Redis, полной статусной модели обращений и автоматического обезличивания. Общий продуктовый OpenAPI не реализован полностью. Не публиковать сервис в интернет. Архитектурный BEApiTest.py не является запускаемым модулем. Схема AMQP требует UUID, целую оценку и дату со смещением; старые REST ID не преобразуются молча. Проверки выполнены на локальном TestClient; реальный RabbitMQ не проверен.
