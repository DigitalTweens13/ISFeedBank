# Темы и жалобы банковских отзывов

Для тематической приёмки используйте версионированный каталог и CLI из [инструкции по проверке каталога](ACCEPTANCE.md). Сравнение на выборке разработки приведено в [отчёте о качестве](../../../../docs/ml/details/topics.md#quality-report). Команды ниже описывают экспериментальный каталог кластеров и прежний плоский контракт.

Компонент обучает каталог широких тем на размеченных фрагментах. Внутри каждой темы он кластеризует отрицательные фрагменты в конкретные жалобы. Для темы и жалобы сохраняются центроид, число фрагментов и до трёх ближайших цитат из разных отзывов с `review_id` и `fragment_id`. Название для показа берётся из ближайшей цитаты.

`assign` возвращает для каждого фрагмента объект с `fragment_id`, `topic_id` и `complaint_id`. Порог косинусной близости применяется отдельно на каждом уровне. Положительные и нейтральные фрагменты, а также фрагменты вне каталога тем получают `complaint_id: null`. Полный контракт с примером обоих стыков есть в [examples.json](../review_annotation/examples.json).

Из каталога `src/individual/MLCode` в Linux задайте `TRAIN_CSV` и `SOURCE` для обезличенных обучающего и целевого CSV. Промежуточные файлы содержат цитаты, храните их вне репозитория.

```bash
python -m pip install -r review_annotation/requirements.txt -r review_topics/requirements.txt
WORK="$(mktemp -d)"
python -m review_topics annotate-csv "$TRAIN_CSV" > "$WORK/train-fragments.json"
python -m review_topics annotate-csv "$SOURCE" > "$WORK/target-fragments.json"
python -m review_topics fit "$WORK/catalog.json" "$WORK/train-fragments.json" --topics 12
python -m review_topics assign "$WORK/catalog.json" "$WORK/target-fragments.json" > "$WORK/assignments.json"
python -m review_topics discover "$WORK/catalog.json" "$WORK/target-fragments.json" --topics 8 --min-reviews 3
```

`annotate-csv` вызывает компонент `review_annotation`. В обучающем CSV за идентификатор берётся индекс из первого столбца, в целевом — `review_id`. Параметр `--sample` отбирает воспроизводимую выборку отзывов. При указании локального чекпойнта используйте одинаковый `--encoder` для `fit`, `assign` и `discover`. По умолчанию компонент тем использует `deepvk/USER2-base`, а разметчик — `deepvk/RuModernBERT-small`.

Ручной `discover` рассматривает фрагменты, для которых текущий каталог вернул `topic_id: null`. Новую тему можно добавить, если её центроид достаточно далёк от известных тем, а похожие на него фрагменты встречаются в требуемом числе разных отзывов. `--topics` задаёт верхнюю границу числа кандидатов. Команда добавляет новые записи под следующими свободными ID, сохраняя прежние записи тем и жалоб. Повторный запуск проверяет остаток фрагментов вне каталога. Запись каталога атомарна, и операции записи из CLI выполняются под блокировкой. После расширения можно повторить `assign`, чтобы присвоить новые темы.

При встраивании в воркер доступны функции `fit`, `assign`, `discover` и класс `Catalog`. Функции принимают подготовленные эмбеддинги в порядке фрагментов и ключ энкодера. Пример:

```python
from review_topics import Catalog, assign
from review_topics.embedding import Embedder

embed = Embedder()
catalog = Catalog.load("catalog.json")
vectors = embed([fragment["text"] for fragment in fragments])
assignments = assign(catalog, fragments, vectors, embed.key)
```

Сравнение моделей, алгоритмов и примеры выжимок приведены в [отчёте](../../../../docs/ml/details/topics.md#report).
