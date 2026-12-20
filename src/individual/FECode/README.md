# Клиенты ISFeedBank

В [web](web) находятся панель React, тесты и мобильный клиент [web/mobile](web/mobile).
Для сборки и проверки из `src/individual/FECode` используйте Node.js 24 или новее.

```sh
cd web
npm ci --ignore-scripts --no-audit
npm ci --prefix mobile --ignore-scripts --no-audit
npm run build
npm run preview:mobile
npm run check --prefix mobile
npm test
```

[Бэкенд MVP](../BECode/BE_Daev_Sprint3) и [запуск всего приложения](../../../deploy/README.md).

## Работа с API

- Панель отправляет отзывы одним запросом `POST /api/v1/feedback/batches`. После 202 клиент читает состояние по `batch_id`. При 100% возможен `failed`. Статус `done` подтверждает завершение разметки. Назначения проверяются отдельно в реестре обращений.
- Аналитик получает снимок панели и [детали отзыва W05](web/W05/README.md). Фильтрация отчёта и формирование CSV выполняются в браузере.
- Web и мобильный клиент используют сессии, карточки и смену статуса с `expected_version`. Отложенная офлайн-команда требует ответа API. Конфликт 409 требует перечитать карточку.
- [Общие типы TypeScript](../../../docs/packages/contracts/typescript/src/api.ts) генерируются из [общей спецификации](../../../docs/packages/contracts/README.md#генерация-и-проверка).

Команда `npm run preview:mobile` собирает мобильное веб-превью. Для запуска Expo выполните `npm start --prefix mobile` из `web`. [Браузерные проверки](../../../deploy/README.md#проверки-bg-и-ml) охватывают веб-превью. Проверка на устройствах iOS и Android выполняется отдельно.
