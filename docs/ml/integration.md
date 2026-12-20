# Запуск ML и подключение к API ISFeedBank

Актуальный путь с RabbitMQ, маршрутизацией и назначением описан в [руководстве воркера](worker.md). Ниже сохранён отдельный REST-сценарий с ранней копией API.

ML принимает подготовленные обезличенные отзывы, выделяет фрагменты с тональностью, назначает темы и типы жалоб. Из назначений бэкенд собирает пары «тема, тональность» и проекты обращений.

Для очереди `reviews.labeling` используйте [ML-воркер и сквозной тест](worker.md). Он запускается с API из `BECode/BE_Daev_Sprint3`. В этом варианте действует [контракт нескольких тем на фрагмент](../../src/individual/BECode/BE_Daev_Sprint3/README.md), итоговая тональность фиксируется при записи назначений. [Сравнение с прежней моделью](worker-comparison.md) относится к этому воркеру. Ниже описаны также независимый запуск моделей и прежний REST-сценарий.

## Окружение и модели

Используйте Linux и Python 3.12. Из корня репозитория создайте окружение, установите зависимости и перейдите в каталог ML.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
cd src/individual/MLCode
python -m pip install -r review_annotation/requirements.txt -r review_topics/requirements.txt
```

Одиночный запуск также проверен на Python 3.12.15, PyTorch 2.7.1+cpu и Transformers 5.24.1 из сохранённого окружения экспериментов. Файл зависимостей разметки ограничивает Transformers версией 4.x.

Для воспроизведения команд ниже получите два полных локальных снимка Hugging Face с весами, конфигурацией и токенизатором. Можно использовать копии команды или `hf download <id> --revision <sha> --local-dir <путь>` из CLI Hugging Face.

| Переменная | Модель | Ревизия |
| --- | --- | --- |
| `SENTIMENT_ENCODER` | `deepvk/RuModernBERT-small` | `06d09cc59b2c4f61cb84e398e96e17aeead5b8b8` |
| `TOPIC_ENCODER` | `deepvk/USER2-base` | `94bbff0cc696f26dc93b275fc874657727df0c29` |

Задайте обе переменные абсолютными путями к снимкам. Голова тональности v2 инициализируется из встроенного [seed](../../src/individual/MLCode/review_annotation/seed.json). [Каталог v1](../../src/individual/MLCode/review_topics/catalog_v1.json) поставляется в репозитории и задаёт центроиды, пороги и настройки эмбеддингов. Для локального USER2-base код сверяет SHA-256 файла `model.safetensors` с `weights_sha256` каталога. Для одиночного запуска отдельный CSV не требуется.

## Модули автономного запуска

Минимальный набор для одиночного запуска включает следующие файлы. Пути ML указаны относительно `src/individual/MLCode`.

| Часть | Файлы |
| --- | --- |
| Фрагменты и тональность | `review_annotation/{__init__,model}.py`, `review_annotation/seed.json`, `review_annotation/requirements.txt` |
| Темы и жалобы | `review_topics/{__init__,__main__,clustering,embedding,quality,quality_cli,taxonomy}.py`, `review_topics/catalog_v1.json`, `review_topics/requirements.txt` |
| Назначение кластера | `cluster_assigner/` |
| REST и проверка стыка | `src/individual/BECode/review_api/`, `src/individual/BECode/requirements.txt`, `src/individual/BECode/examples/`, `verification/integration.py` |
| Пакетный запуск и проверка формул | `verification/{__init__,__main__,inference,metrics,test_metrics}.py`, `review_annotation/{acceptance,split}.py` и `review_annotation/split_ids.json` |

Быстрый сквозной сценарий использует строки «Фрагменты и тональность», «Темы и жалобы», «Назначение кластера» и «REST и проверка стыка». Тесты формул запускаются командой `python -m unittest verification.test_metrics -v` из `src/individual/MLCode`. Тесты архивных кандидатов хранятся вместе с исследовательским кодом. История и команды воспроизведения собраны в [дневнике](experiments.md).

## Один обезличенный отзыв

Из `src/individual/MLCode` выполните следующий пример. Он использует тот же классификатор, каталог и сборку результата, что и [пакетный inference](../../src/individual/MLCode/verification/inference.py).

```bash
HF_HUB_OFFLINE=1 python - <<'PY'
import json
import os
from pathlib import Path

import torch

from review_annotation import annotate
from review_annotation.model import RuModernBertSentiment
from review_topics.quality_cli import configured_embedder, infer

torch.set_num_threads(4)
review = {
    "review_id": "smoke-1",
    "text": "Перевод прошёл быстро. Комиссию списали дважды.",
    "published_at": "2026-06-20",
}
catalog = json.loads(Path("review_topics/catalog_v1.json").read_text(encoding="utf-8"))
classify = RuModernBertSentiment(os.environ["SENTIMENT_ENCODER"])
encoder = configured_embedder(catalog, local_encoder=os.environ["TOPIC_ENCODER"])
fragments = annotate(review, classify)
prediction, = infer(catalog, encoder, [review["review_id"]], fragments)
print(json.dumps({"fragments": fragments, "prediction": prediction}, ensure_ascii=False, indent=2))
PY
```

В `fragments` ожидаются два фрагмента с диапазонами `[0, 21)` и `[23, 46)`. Каждый содержит текст, идентификаторы и одну из меток `positive`, `negative`, `neutral`. `prediction` содержит `review_id`, массив фрагментов с координатами, тональностью, `topic_id` и `complaint_id`, а также массив `pairs` с темой и итоговой тональностью. Значения меток и назначений вычисляет модель.

## Контракт и порядок обмена

Пути в этом разделе относительны к `/api/v1`. Источник контракта ранней REST-версии — [Pydantic-модели review_api](../../src/individual/BECode/review_api/contracts.py) и OpenAPI запущенного сервиса на `GET /openapi.json`. [Общий пакет контрактов](../packages/contracts/README.md) описывает также интерфейс продукта и очередь `reviews.labeling`. Состояния общего [OpenAPI](../packages/contracts/openapi/api.v1.yaml) и [событие брокера](../packages/contracts/events/reviews.labeling.v1.json) относятся к общесистемному сценарию. Для локального REST используйте последовательность ниже.

1. `POST /reviews` принимает непустые строки `review_id`, `text`, дату или время ISO 8601 в `published_at` и необязательные `title` (строка), `rating` (число), `url` (строка). Необязательные поля допускают `null`. HTTP 202 возвращает задание `queued`, где `job_id` равен `review_id`. Повтор возвращает сохранённое задание. [Пример входа](../../src/individual/BECode/examples/review.json)
2. Обработчик опрашивает `GET /jobs?status=queued`, получает исходный текст через `GET /jobs/{id}/review` и передаёт результат `annotate` в `PUT /jobs/{id}/fragments`. Тело — массив объектов с `review_id`, глобально уникальным строковым `fragment_id`, целыми `start` и `end`, `text` и `sentiment`. Смещения с нуля в кодовых точках Unicode по правилу `[start, end)`. Для каждого фрагмента должно выполняться `0 <= start < end <= len(text)` относительно исходного отзыва и `fragment.text == review.text[start:end]`. API переводит задание в `awaiting_topics`. [Пример фрагментов](../../src/individual/BECode/examples/fragments.json)
3. Обработчик опрашивает `GET /jobs?status=awaiting_topics` и читает `GET /jobs/{id}/fragments`. Передайте эти фрагменты в `infer`. Из `prediction["fragments"]` оставьте поля `fragment_id`, `topic_id`, `complaint_id` и отправьте ровно одну запись на фрагмент в `PUT /jobs/{id}/assignments`. В REST оба ID назначения — непустые строки либо `null`. Преобразуйте числовые ID каталога в строки на границе API и сохраните `null` для отсутствующего назначения. `topic_id` обозначает тему, включая явное «Прочее» (100 в каталоге v1). `complaint_id` обозначает тип жалобы и допускается лишь для отрицательного фрагмента. Строка `transfers` в примерах — тестовый ID. API переводит задание в `completed`. [Пример назначений](../../src/individual/BECode/examples/assignments.json)
4. `GET /jobs/{id}/result` возвращает `review_id`, массив `pairs` и массив `case_drafts`. Для каждой ненулевой темы действует приоритет `negative > positive > neutral`. Для негативной пары создаётся один проект с `topic_id`, массивом `fragment_ids` и массивом известных `complaint_ids`. До завершения анализа маршрут возвращает 409. [Сборка результата в бэкенде](../../src/individual/BECode/review_api/store.py)

Оба этапа допускают пустой массив, если фрагментов нет. Повтор той же записи идемпотентен. Нарушение порядка этапов или попытка заменить сохранённый результат дают 409. Незавершённое задание можно перевести в `failed` через `PUT /jobs/{id}/failure` с объектом `{"error":"причина"}`. Для постраничного опроса используйте `limit` и `after` с последним `job_id`.

Точка подключения — отдельный процесс, который опрашивает эти маршруты, загружает модели один раз при старте и выполняет шаги 2–3. Сейчас `review_api` хранит задания и результаты и рассчитывает итог при чтении. В режиме RabbitMQ задания выдаёт брокер, а [ML-воркер](worker.md) сохраняет результаты через те же маршруты и публикует события обращений.

## Локальная сквозная проверка REST

Из `src/individual/BECode` в активном окружении запустите сервер с новой временной базой.

```bash
python -m pip install -r requirements.txt
export ISFEED_DB="$(mktemp -d)/reviews.sqlite3"
python -m uvicorn review_api.app:app --host 127.0.0.1 --port 8000
```

Во втором терминале из того же каталога выполните:

```bash
bash examples/run.sh
curl -fsS http://127.0.0.1:8000/api/v1/jobs/example-1/result
```

Сценарий отправляет готовые фрагменты и назначения из JSON. Он проверяет приём отзывов, сохранение этапов и контрольные агрегаты SQLite. Запрос `result` дополнительно читает итоговые пары и проекты обращений. Для проверки CSV и повторной отправки результатов используйте [verification.integration](../../src/individual/MLCode/verification/integration.py) из `src/individual/MLCode` с параметром абсолютного пути к CSV, содержащему хотя бы один отзыв без оценки. Сценарий сам поднимает сервер на свободном порту и создаёт временную базу.
