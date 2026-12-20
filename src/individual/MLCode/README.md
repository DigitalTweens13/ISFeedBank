# ML-воркер ISFeedBank

Рабочий процесс [ml_worker](ml_worker) получает задания из `reviews.labeling`, выполняет разметку локально и сохраняет результаты через Backend API. При наличии зарегистрированных обращений публикует события в `cases.events`. [Порядок проверки](../../../docs/ml/worker-checks.md) охватывает повторную доставку и контроль назначений.

[Запуск с настоящими моделями и проверка повторной доставки](../../../docs/ml/worker.md) · [Результат прогона](../../../docs/ml/worker-result.json)

## ЛР № 3 (ML): прототип компонента «Назначение кластера»

Компонент `cluster_assigner` воркера разметки (см. `../MLDiagramsCode/ml_l3.puml`) на паттерне «Стратегия».
Диаграмма классов: `../MLDiagramsCode/ml_l4.puml`, отчёт: `docs/reports/lab3/ML_Ershov_lab3_report.docx`.

Запуск из этой папки:

```
python -m pip install -r requirements.txt mypy
python demo.py                    # одна и та же обработка с тремя стратегиями
python -m unittest discover -s tests -v
mypy --strict cluster_assigner demo.py tests
```

Компонент выделения фрагментов и тональности описан в [review_annotation](review_annotation/README.md).

[Запуск пайплайна и подключение к API](../../../docs/ml/integration.md)

[Дневник экспериментов](../../../docs/ml/experiments.md)

`demo.py` показывает лабораторное сравнение стратегий назначения готовых
эмбеддингов. Для автономного прогона используется [verification.inference](verification/inference.py), для заданий RabbitMQ — [ml_worker.models](ml_worker/models.py).
