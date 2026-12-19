## ML-воркер RabbitMQ

[Запуск с настоящими моделями и проверка повторной доставки](../../../docs/ml/worker.md) · [Результат прогона](../../../docs/ml/worker-result.json)

# ЛР № 3 (ML): прототип компонента «Назначение кластера»

Компонент `cluster_assigner` воркера разметки (см. `../MLDiagramsCode/ml_l3.puml`) на паттерне «Стратегия».
Диаграмма классов: `../MLDiagramsCode/ml_l4.puml`, отчёт: `docs/reports/lab3/ML_Ershov_lab3_report.docx`.

Запуск из этой папки:

```
pip install -r requirements.txt   # faiss-cpu можно не ставить, тогда стратегия faiss_centroid пропускается
python demo.py                    # одна и та же обработка с тремя стратегиями
python -m unittest -v
mypy --strict cluster_assigner demo.py tests
```

Компонент выделения фрагментов и тональности описан в [review_annotation](review_annotation/README.md).

[Запуск пайплайна и подключение к API](../../../docs/ml/integration.md)

[Дневник экспериментов](../../../docs/ml/experiments.md)

`demo.py` показывает лабораторное сравнение стратегий назначения готовых
эмбеддингов. Полный inference использует `verification.inference`, а
`ClusterAssigner` также нужен прежнему маршруту назначения тем.
