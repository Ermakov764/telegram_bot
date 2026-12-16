# Карта UI/UX

```mermaid
flowchart TD
  A[Карточка заявки / чат / форма] --> F[Материалы / результаты / чеки]
  F --> U[Очередь загрузок]
  F --> V[Viewer]
  V --> P[Страницы / листы / дерево архива / код / медиа]
  V --> H[Версии / сравнение / история]
  V --> R[Решение / замечание]
  F --> M[Комплект / ZIP / выдача]
  F --> L[Ссылка заказчику]
  ADM[Admin route] --> J[Очередь / диагностика]
  ADM --> S[Политики / лимиты]
  ADM --> T[Аудит / backup / integrity / cache]
```

| Экран | Прототип | Production |
|---|---|---|
| Файлы | фильтры, поиск, выбор, статусы | server pagination, permissions, thumbnails, text/semantic search |
| Загрузки | локальный выбор имён, demo progress, pause/retry | streaming/multipart, checksums, actual progress |
| Viewer PDF/Office/PPT | макеты страниц, zoom, версии | PDF.js, real conversion, text search, pinch/pan |
| Excel | демонстрационные листы/ячейки | server sheet ranges, formula text |
| Изображения/чек | макет чека, поворот, OCR dialog | decoded image, OCR coordinates/confidence |
| Archive | раскрытие дерева, пример entry | safe scan/extraction, lazy tree |
| Текст/код | текст README | real file, syntax, line anchors |
| Media | тестовый встроенный MP4, скорость, pending/error | stream, poster, seek, codec fallback |
| Версии/diff | переключатель и пример сравнения | real PDF/text/cell/code diff |
| Проверка | approve/reject with reason, next file | confirmed server decisions, anchors, skip |
| Комплекты | выбор approved results, draft и неизменяемые снимки демо-манифеста | exact immutable manifests, ZIP, paid-stage validation |
| Ссылки | форма срока и прав, список и отзыв демо-ссылок | actual token, expiry/revoke, copy |
| Корзина | demo restore | retention, reference constraints |
| Admin | демо метрики, jobs, policies, audit, maintenance dialogs | actual metrics, RBAC, backup/restore, quarantine operations |
| Customer/executor | отдельные scoped демо-экраны, разрешённые документы и загрузки | отдельные scoped screens, no manager finance/notes |
| Semantic/OCR/diff/комплектность | формы поиска, OCR dialog, пример diff/отчёта и проверка комплектности | real processors, policy and permission checks |

Прототип является визуальным и интерактивным образцом, не исчерпывает production edge cases. Варианты состояний описаны в техническом задании; не показывать демонстрационные данные в рабочем продукте. Приоритетная задача разработчика — сохранить единый дизайн V2.29, не вводить вторую независимую навигацию в CRM.
