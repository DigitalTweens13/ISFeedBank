# ML-воркер ISFeedBank

[Маршрутизация и метрики](routing-comparison.md) · [Предыдущая доработка ML](worker-comparison.md) · [Проверенный результат](worker-result.json) · [Сквозная проверка](worker-checks.md) · [Контракты REST и снимки моделей](integration.md)

## Прогон целиком

Из корня репозитория на Linux нужны Python 3.12, Docker и два локальных снимка Hugging Face. Для CPU проверены PyTorch 2.7.1+cpu и Transformers 4.57.6. Если снимки уже есть, пропустите загрузку. Веса и SQLite в Git не добавляются.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install torch==2.7.1 --index-url https://download.pytorch.org/whl/cpu
python -m pip install -r src/individual/MLCode/ml_worker/requirements.txt transformers==4.57.6
export SENTIMENT_ENCODER="$HOME/.cache/isfeedbank/sentiment"
export TOPIC_ENCODER="$HOME/.cache/isfeedbank/topic"
hf download deepvk/RuModernBERT-small --revision 06d09cc59b2c4f61cb84e398e96e17aeead5b8b8 --local-dir "$SENTIMENT_ENCODER" --include '*.json' model.safetensors
hf download deepvk/USER2-base --revision 94bbff0cc696f26dc93b275fc874657727df0c29 --local-dir "$TOPIC_ENCODER" --include '*.json' model.safetensors
```

Передайте абсолютные пути в `SENTIMENT_ENCODER` и `TOPIC_ENCODER`. Без этих переменных скрипт ищет локальные снимки вне состава Git в `src/individual/MLCode/verification/local_runs/open-v6-nine-trace/encoders/{sentiment,topic}`. Переменная `ML_PYTHON` позволяет выбрать готовый интерпретатор по абсолютному пути.

```bash
report="$(mktemp -d)/result.json"
ISFEED_TEST_REPORT="$report" bash scripts/check_ml_pipeline.sh
echo "$report"
```

[Скрипт](../../scripts/check_ml_pipeline.sh) сначала запускает тесты API, DQ, BG и ML. Затем создаёт отдельный RabbitMQ 3.13 со случайным портом на loopback, временную SQLite и Uvicorn. При выходе останавливает свой контейнер. [Живой сценарий](../../src/individual/MLCode/verification/live_worker.py) намеренно завершает первый дочерний процесс перед ACK. Запускайте его через скрипт в изоляции. Отчёт печатается в stdout. Для записи в файл задайте новый путь в `ISFEED_TEST_REPORT`, существующий файл не перезаписывается.

### Доступ к обращениям в проверках

[Клиент проверки](../../src/individual/MLCode/verification/live_api.py) запрашивает учебную сессию через `POST /api/v1/demo/session`. Для списка до и после назначения он использует роль `cx_analyst`, для каждой карточки — `head_of_direction` с направлением проверенного события. Заголовок `Authorization: Bearer …` действует только для конкретного запроса и последующего выхода через `DELETE /api/v1/demo/session`. Воркер, запросы заданий, аналитика и отчёт токен не получают.

Из корня репозитория запустите быструю проверку без Docker и моделей. Она использует временную SQLite, тестовый клиент FastAPI, брокер в памяти и синтетический отзыв по двум направлениям. Проверяются в том числе отказ при чужом направлении, неверном JWT и отзыве сессии.

```bash
(cd deploy && . ./env.sh && python -m unittest verification.test_case_access -v)
```

## Контрольные результаты

20 декабря 2026 года сценарий повторён для REV-04 и REV-05. Прошли 26 тестов API, 79 DQ, 17 BG и 62 проверки ML в составе скрипта. Проверку всего пакета и фактических назначений на PostgreSQL описывает [отчёт MVP](../rev-report.md).

### Прогон 19 декабря 2026 года

Прошли 26 тестов API, 77 DQ, 17 BG и 58 тестов ML и воркера. Живой прогон использовал обе модели, RabbitMQ, API, общую временную SQLite и обработчик BG. Уведомления записаны в память.

Каждый из 12 контрольных отзывов отправлялся дважды. До завершения анализа `/result` вернул 409. Всего получено пять обращений и шесть негативных пар без маршрута.

| Вход | Результат |
| --- | --- |
| Не могу погасить ипотеку. Приложение не работает. | Два обращения с разными ID, владельцами и направлениями. |
| Карта заблокирована. / В отделении пришлось ждать два часа. | По одному обращению по картам и отделениям. |
| Сайт не работает. / Не могу погасить потребительский кредит. / Поддержка в чате не отвечает. | Негатив в аналитике по 108, 105 и 109, признак `unrouted_negative=true`. |
| Приложение не работает. Перевод не дошёл. | Обращение по приложению и негатив без маршрута по переводу в одном отзыве. |
| Спасибо за удобное приложение! Перевод не дошёл. Верните деньги. | 108 positive, 101 negative, жалоба 1001. Без обращения. |
| Перевод прошёл быстро. Комиссию списали дважды. | Итог 101 negative, жалоба 1002. Без обращения. |
| Спасибо за удобное приложение! / ... / Удобная карта и выгодный вклад. | Позитив при оценке 1, пустой результат и две положительные темы на одну цитату соответственно. |

После аварии ML-процесса перед ACK RabbitMQ повторно доставил ту же задачу. Два обращения сохранили свои ID. После записи назначения BG закрыли канал без ACK и получили повтор того же события. Повтор не изменил срок, владельца или число уведомлений. Проверены обе рабочие очереди и обе DLQ.

[Сравнение на 150 открытых отзывах](routing-comparison.md) содержит отдельный отчёт о совпадении всех 426 предсказаний, 42 назначениях и 142 негативных парах без маршрута.

## Ручной запуск

Используйте выделенный локальный RabbitMQ. В каждом терминале из корня задайте одинаковые переменные и активируйте окружение. Задайте пути к моделям из первого раздела. Укажите один и тот же абсолютный путь к новой базе для API и диспетчера. Демо из DQ с историческим контрактом на этом брокере не запускайте.

```bash
source .venv/bin/activate
export ROOT="$PWD"
export BE="$ROOT/src/individual/BECode/BE_Daev_Sprint3"
export DQ="$ROOT/src/individual/DQCode/DQ_Zatsepina_Sprint3"
export PYTHONPATH="$DQ:$ROOT/src/individual/BGCode:$ROOT/docs"
export ISFEED_DB="$ROOT/.venv/worker-demo.sqlite3"
export ISFEED_API=http://127.0.0.1:8000/api/v1
export RABBITMQ_HOST=127.0.0.1 RABBITMQ_PORT=5672 RABBITMQ_VHOST=/
export RABBITMQ_USER=feedback RABBITMQ_PASSWORD=feedback
export HF_HUB_OFFLINE=1 TOKENIZERS_PARALLELISM=false ML_THREADS=4
```

1. Запустите выделенный брокер и API в первом терминале. Дождитесь готовности брокера.

```bash
docker compose -f "$DQ/docker-compose.yml" up -d --wait
(cd "$BE" && python -m uvicorn review_api.app:app --host 127.0.0.1 --port 8000)
```

2. Во втором терминале запустите воркер. При старте он загружает обе модели один раз. Для USER2-base сверяется SHA-256 весов с каталогом v1.

```bash
(cd "$ROOT/src/individual/MLCode" && python -m ml_worker)
```

3. В третьем терминале отправьте обезличенный отзыв и запустите диспетчер один раз. Для постоянного потока диспетчер нужно вызывать периодически в одном экземпляре. За запуск он читает до 100 ожидающих записей.

```bash
id="$(python -c 'import uuid; print(uuid.uuid4())')"
curl -fsS -X POST "$ISFEED_API/labeling-tasks" -H 'Content-Type: application/json' \
  -d "{\"review_id\":\"$id\",\"text\":\"Не могу погасить ипотеку. Приложение не работает.\",\"source\":\"api_batch\",\"rating\":5,\"published_at\":\"2026-12-19T13:00:00+03:00\"}"
(cd "$BE" && python dispatch_amqp.py)
curl -fsS "$ISFEED_API/jobs/$id"
```

4. После `completed` прочитайте сохранённые результаты. Дождитесь публикации обоих событий. Команда `consume_cases.py` читает до 100 событий из `cases.events` и до 25 из `cases.events.dlq`, записывает назначения в общую SQLite и имитирует уведомления в памяти. При необходимости повторите команду.

```bash
for item in fragments assignments result case-events; do
  curl -fsS "$ISFEED_API/jobs/$id/$item" | python -m json.tool --no-ensure-ascii
done
(cd "$BE" && python consume_cases.py)
(cd "$ROOT/src/individual/MLCode" && python - "$id" <<'PYTHON'
import json, os, sys
import httpx
from verification.live_api import VerificationAPI

with httpx.Client(base_url=os.environ["ISFEED_API"], trust_env=False) as client:
    print(json.dumps(VerificationAPI(client).cases(review_id=sys.argv[1]), ensure_ascii=False))
PYTHON
)
curl -fsS "$ISFEED_API/analytics/unrouted-negatives?date_from=2026-12-19&date_to=2026-12-19"
curl -fsS "$ISFEED_API/analytics/dashboard?date_from=2026-12-19&date_to=2026-12-19"
```

Для остановки используйте Ctrl+C в терминалах API и воркера и `docker compose -f "$DQ/docker-compose.yml" down` для своего стенда. Том сохраняется.

## Состояния, доставка и границы

- Панель принимает пакет через `POST /api/v1/feedback/batches`. Отзывы и задания `labeling_outbox` фиксируются атомарно. Для одиночного `POST /api/v1/labeling-tasks` требуются UUID, текст, источник, целая оценка 1–5 и дата со смещением. У обычных `POST /reviews` и импорта CSV сохраняется прежний сценарий REST. Внешняя копия `BECode/review_api` не содержит AMQP-маршрутов.
- Диспетчер публикует в `reviews.labeling`. Воркер проверяет JSON Schema и сверяет поля с сохранённым отзывом. Из `queued` он вызывает `Models.predict` и записывает фрагменты, затем назначения. USER2-base кодирует отзыв в контексте. Векторы фрагментов сравниваются с центрами и описаниями тем и тремя эталонами тональности. RuModernBERT-small перепроверяет выбранные цитаты. Дополнительные правила уточняют исход операций и проверяют, относится ли жалоба к самой теме. В частности, упоминание карты как получателя перевода или приложения как канала связи не всегда означает сбой этого продукта.
- Для нескольких тем одной цитаты передаётся по строке на тему с одним `fragment_id`. Пересечения диапазонов допустимы. Отсутствие темы обозначается одной строкой с `topic_id=null`. API сохраняет связи в `fragment_topic` и итог в `review_topic` с приоритетом negative, positive, neutral. Для старой SQLite при открытии выполняется миграция завершённых заданий.
- При восстановлении из `awaiting_topics` воркер читает сохранённые фрагменты. Для фрагментов с меткой `:ctx2:` применяется текущая версия, с `:ctx:` — предыдущая контекстная версия. В обоих случаях воркер заново вычисляет прогноз и передаёт назначения только при полном совпадении фрагментов. Для более ранних ID применяется прежнее назначение тем в порядке смещений. Числовые ID каталога передаются строками.
- При `completed` модели повторно не вызываются. API атомарно сохраняет назначения, решение для каждой негативной темы, подходящие обращения и для AMQP-заданий записи `case_outbox`. В `direction` передаётся код продуктового направления. Для AMQP идентификатор обращения — UUIDv5 от UUID отзыва и темы. [Справочники и поведение при обновлении](../../src/individual/BECode/BE_Daev_Sprint3/README.md).
- Воркер читает `GET /jobs/{id}/case-events`, публикует каждое событие в `cases.events`, дожидается подтверждения RabbitMQ и вызывает `PUT /jobs/{id}/case-events/{case_id}/published`. Только затем подтверждает входную задачу. Если процесс остановится между публикацией и записью подтверждения, возможен повтор с тем же `case_id`. BG записывает назначение и историю одной транзакцией. Отметка публикации не подтверждает назначение. В панели отдельная [фоновая сверка](../../src/individual/BECode/BE_Daev_Sprint3/README.md#восстановление-назначений) находит незавершённые обращения в SQLite или PostgreSQL. Она вызывает тот же обработчик BG без запуска модели и без публикации нового задания. Внешней доставки уведомлений с гарантиями восстановления после сбоя нет.
- Повторы заданий разметки ограничены DQ. В панели обработчик `reviews.labeling.dlq` проверяет совпадение с outbox и фиксирует ошибку незавершённого задания и прогресс пакетов до ACK. Если разметка уже завершена, ошибка публикации не отменяет её. При восстановлении публикаций для `completed` используется результат из API. Повторный POST с тем же ID не переотправляет опубликованную задачу.
- Успешная разметка всего пакета даёт `done`. Приём 202 не гарантирует завершение разметки, а `done` не подтверждает назначение. [BG](../../src/individual/BGCode/README.md) потребляет также `cases.events.dlq`, сверяет регистрацию и назначает по её снимку без повторного inference. Повторять задание ML для исправления назначения не требуется. [Контракт](../packages/contracts/README.md) разделяет клиентские и служебные операции.
- [Тесты сбоев](../../src/individual/MLCode/verification/worker_checks.py) используют временную БД, FastAPI TestClient, DQ в памяти и подмену ML. Они проверяют потерю HTTP-ответов после фиксации, сбой публикации, повтор события с тем же ID до записи отметки, порядок 12 фрагментов, исчерпание попыток и конфликт данных. Аварийный выход до ACK проверяется отдельно на живом стенде.
