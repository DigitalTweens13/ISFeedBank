# Python-прослойка RabbitMQ — Зацепина В. В. — Sprint 3

Из `src/individual/DQCode/DQ_Zatsepina_Sprint3` в PowerShell подготовьте Python и отдельный сервер RabbitMQ через Docker Compose. Для штатного стенда используйте [Compose приложения](../../../../deploy/README.md#локальный-стенд-docker-compose).
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m pytest -q
python demo.py
docker compose up -d --wait
python rabbit_cli.py setup
```
Панель http://localhost:15672, локальные демонстрационные credentials feedback/feedback. Порты привязаны к localhost. Остановка: docker compose down. Не использовать reset или down -v на общей инфраструктуре.

## Подключение из другого контейнера Python
Добавить каталог DQ в PYTHONPATH или скопировать пакет message_broker целиком, включая schemas. Для общесистемных контрактов использовать строгий профиль:
```python
from message_broker.rabbitmq import build_rabbit_broker
from message_broker.project_contracts import configure_project_contracts
broker = configure_project_contracts(build_rabbit_broker())
try:
    broker.setup()
    ch = broker.connect('api_backend').channel()
    ch.basic_publish('reviews.labeling', {
        'review_id': '550e8400-e29b-41d4-a716-446655440000',
        'text': 'Обезличенный отзыв', 'source': 'api_batch',
        'rating': 1, 'published_at': '2026-12-19T00:00:00Z'})
finally:
    broker.shutdown()
```
Переменные RABBITMQ_HOST, RABBITMQ_PORT, RABBITMQ_VHOST, RABBITMQ_USER, RABBITMQ_PASSWORD задаются окружением. Воркер `labeling_worker` читает `reviews.labeling`. Клиент `background_worker` читает `cases.events` и `cases.events.dlq`. Для отдельной учётной записи BG см. [права и диагностику](README.md#rev-04-доставка-в-mvp). ACK после фиксации результата, не раньше. Для callback-обработки и повторов см. исходный README. Событие case_created требует UUID case_id/review_id и occurred_at с часовым поясом. Копии схем в DQ создаёт [генератор контрактов](../../../../docs/packages/contracts/README.md#генерация-и-проверка).

Старые demo.py, labeling_worker.py, background_worker.py и rabbit_cli.py используют исторический профиль (case.created, collector, неполные сообщения); это демонстрация, не совместимый с общим контрактом ML/BG адаптер. Не смешивать профили в одних очередях. Для реальной интеграции все участники должны использовать строгий профиль и согласовать топологию. BE использует dispatch_amqp.py.

## Ограничения
Модульные тесты используют модель в памяти и `fake_pika`. В [приёмке MVP](../../../../docs/rev-report.md) проверены настоящий RabbitMQ 3.13 с ML и RabbitMQ 4 с PostgreSQL, включая DLX и потерю ACK. Автономный Docker Compose из каталога DQ использует один RabbitMQ 3.13 с классическими приоритетными очередями и AMQP без TLS. Проектный quorum-кластер, TLS, отдельные серверные учётные записи и совместимость приоритетов требуют отдельного развёртывания. Не подключать к production без согласования параметров очередей. Повторная публикация может дать дубликаты; обработчики должны быть идемпотентными. Celery требует собственного формата задач; данные JSON предназначены для совместимого AMQP-потребителя.
