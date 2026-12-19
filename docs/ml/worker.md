# ML-воркер ISFeedBank

[Проверенный результат](worker-result.json) · [Промпт для воспроизведения](worker-prompt.md) · [Контракты REST и снимки моделей](integration.md)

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

Передайте абсолютные пути в `SENTIMENT_ENCODER` и `TOPIC_ENCODER`. На исходной машине без этих переменных скрипт ищет снимки в `src/individual/MLCode/verification/local_runs/open-v6-nine-trace/encoders/{sentiment,topic}`. Переменная `ML_PYTHON` позволяет выбрать готовый интерпретатор по абсолютному пути.

```bash
report="$(mktemp -d)/result.json"
ISFEED_TEST_REPORT="$report" bash scripts/check_ml_pipeline.sh
echo "$report"
```

[Скрипт](../../scripts/check_ml_pipeline.sh) сначала запускает тесты API, DQ, BG и ML. Затем создаёт отдельный RabbitMQ 3.13 со случайным портом на loopback, временную SQLite и Uvicorn. При выходе останавливает свой контейнер. [Живой сценарий](../../src/individual/MLCode/verification/live_worker.py) намеренно завершает первый дочерний процесс перед ACK. Запускайте его через скрипт в изоляции. Отчёт печатается в stdout. Для записи в файл задайте новый путь в `ISFEED_TEST_REPORT`, существующий файл не перезаписывается.

## Что именно проверено 19 декабря 2026 года

Прошли 7 тестов API, 77 DQ, 17 BG и 35 тестов ML и воркера. Отдельно прошёл прогон через настоящий RabbitMQ, Uvicorn и обе локальные модели. Уведомления записаны в память, внешних отправок нет.

| Вход | Результат |
| --- | --- |
| «Спасибо за удобное приложение! Перевод не дошёл. Верните деньги.» при оценке 5 | Три фрагмента. Приложение 108 получило positive, перевод 101 получил negative и тип жалобы 1001. У третьего фрагмента нет темы. Создано одно событие. |
| «Спасибо за удобное приложение!» при оценке 1 | Тема 108 получила positive. Обращений нет. |
| «...» | Пустые фрагменты, назначения и пары. Задание завершено. |

Каждый вход отправлялся дважды. До завершения `/result` вернул 409. После принудительного выхода первого процесса RabbitMQ повторно доставил сообщение `201183697c0844189bd2dc0aef32ce46` с `redelivered=True`. Второй процесс нашёл те же данные и ноль ожидающих событий. Получено одно `case_created`. Компонент BG назначил test-owner и срок в 24 часа, повторное применение события не вызвало второе уведомление. В аналитике 3 отзыва и 1 жалоба. Обе очереди и обе DLQ опустели после закрытия клиентов.

Это проверка обмена данными. Качество модели требует отдельной оценки. Например, на фразе «Перевод прошёл быстро. Комиссию списали дважды.» текущий классификатор ошибочно оценил второй фрагмент как positive. Правила классификатора и веса в этой ветке сохранены.

## Ручной запуск

Используйте выделенный локальный RabbitMQ. В каждом терминале из корня задайте одинаковые переменные и активируйте окружение. Задайте пути к моделям из первого раздела. Укажите один и тот же абсолютный путь к новой базе для API и диспетчера. Демо из DQ с историческим контрактом на этом брокере не запускайте.

```bash
source .venv/bin/activate
export ROOT="$PWD"
export BE="$ROOT/src/individual/BECode/BE_Daev_Sprint3"
export PYTHONPATH="$ROOT/src/individual/DQCode/DQ_Zatsepina_Sprint3"
export ISFEED_DB="$ROOT/.venv/worker-demo.sqlite3"
export ISFEED_API=http://127.0.0.1:8000/api/v1
export RABBITMQ_HOST=127.0.0.1 RABBITMQ_PORT=5672 RABBITMQ_VHOST=/
export RABBITMQ_USER=feedback RABBITMQ_PASSWORD=feedback
export HF_HUB_OFFLINE=1 TOKENIZERS_PARALLELISM=false ML_THREADS=4
```

1. Запустите выделенный брокер и API в первом терминале. Дождитесь готовности брокера.

```bash
docker compose -f "$PYTHONPATH/docker-compose.yml" up -d --wait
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
  -d "{\"review_id\":\"$id\",\"text\":\"Спасибо за удобное приложение! Перевод не дошёл. Верните деньги.\",\"source\":\"api_batch\",\"rating\":5,\"published_at\":\"2026-12-19T13:00:00+03:00\"}"
(cd "$BE" && python dispatch_amqp.py)
curl -fsS "$ISFEED_API/jobs/$id"
```

4. После `completed` прочитайте сохранённые результаты. Событие останется в `cases.events` до чтения потребителем BG. В сквозном тесте эту роль выполняет реальный `CaseEventConsumer` с тестовыми хранилищем и каналом уведомлений.

```bash
for item in fragments assignments result case-events; do
  curl -fsS "$ISFEED_API/jobs/$id/$item" | python -m json.tool --no-ensure-ascii
done
curl -fsS "$ISFEED_API/analytics/dashboard?date_from=2026-12-19&date_to=2026-12-19"
```

Для остановки используйте Ctrl+C в терминалах API и воркера и `docker compose -f "$PYTHONPATH/docker-compose.yml" down` для своего стенда. Том сохраняется.

## Состояния, доставка и границы

- Только `POST /api/v1/labeling-tasks` сохраняет отзыв и запись в `labeling_outbox`. Требуются UUID, текст, источник, целая оценка 1–5 и дата со смещением. У обычных `POST /reviews` и импорта CSV сохраняется прежний сценарий REST. Внешняя копия `BECode/review_api` не содержит AMQP-маршрутов.
- Диспетчер публикует в `reviews.labeling`. Воркер проверяет JSON Schema и сверяет поля с сохранённым отзывом. Из `queued` он вызывает `annotate` и записывает фрагменты. Из `awaiting_topics` читает их, восстанавливает порядок по смещениям, вызывает `infer` и записывает назначения. Числовые ID преобразуются в строки, пропуски остаются `null`.
- При `completed` модели повторно не вызываются. Вместе с назначениями API сохраняет в `case_outbox` одно событие на каждую негативную тему. В этом MVP `direction` содержит строковый ID темы. Идентификатор обращения — UUIDv5 от UUID отзыва и темы. Старые завершённые задания до внедрения журнала автоматически не переиздаются.
- Воркер читает `GET /jobs/{id}/case-events`, публикует каждое событие в `cases.events`, дожидается подтверждения RabbitMQ и вызывает `PUT /jobs/{id}/case-events/{case_id}/published`. Только затем подтверждает входную задачу. Если процесс остановится между публикацией и записью подтверждения, возможен повтор с тем же `case_id`. Обработчик BG должен хранить дедупликацию по этому ключу. В демонстрации она действует в рамках процесса.
- Неверный контракт или несовпадающий текст ведут в DLQ сразу. При исключениях обработки DQ делает до трёх попыток, затем отправляет сообщение в DLQ. Сохранённый этап доступен для восстановления. Оператору нужно устранить причину и повторно подать исходное сообщение из DLQ. Повторный HTTP POST с тем же ID не переотправляет уже опубликованное задание.
- [Тесты сбоев](../../src/individual/MLCode/verification/worker_checks.py) используют временную БД, FastAPI TestClient, DQ в памяти и подмену ML. Они проверяют потерю HTTP-ответов после фиксации, сбой публикации, повтор события с тем же ID до записи отметки, порядок 12 фрагментов, исчерпание попыток и конфликт данных. Аварийный выход до ACK проверяется отдельно на живом стенде.
