# Responsive UX V2.29 — статус по областям из таблицы релиза

От простого к сложному: что **уже в production-коде**, что **частично**, что остаётся **ручной приёмкой**.

| Область | Статус | Где в коде / проверка |
|--------|--------|------------------------|
| **Модули** (`navigation.js`, `dialog-manager.js`, `form-controller.js`, `viewer.js`…) | **Готово** | `webapp/manager_v2/index.html` — порядок скриптов; логика не дублируется в `app.js` |
| **Серверный черновик quote** (revision / conflict) | **Готово** | `PUT /api/manager/requests/{id}/quote-draft` + `If-Match`; UI: `integration.js` (`saveQuoteDraft`, 409 → обновление снимка); команда `quote.save_draft` |
| **Office / PDF / ZIP / медиа** | **Готово** | `file_preview` v2: визуальный PDF (iframe+blob), текст PDF, xls/xlsx, doc/docx (LO), pptx, csv/txt, листинг zip/rar/7z, audio/video; download с `Range`; см. `FILE_PREVIEW_API.md` |
| **UX-03 — 250+ карточек, серверный поиск/пагинация** | **Готово** | `GET /api/manager/requests` (`manager_panel_list.py`); lite bootstrap + `GET /requests/{id}`; мобильная доска + **десктоп** список/канбан через `navigation.js`; тест `scripts/test_manager_list_api.py` |
| **56 acceptance-сценариев** | **Частично** | Авто: `test_manager_panel_v2.py`, `test_manager_list_api.py`, `test_manager_responsive_e2e.py`, CI `.github/workflows/manager-tests.yml`; опционально production URL: `scripts/test_manager_production_smoke.py` + `MANAGER_PANEL_URL`; остальное — `docs/UX_ACCEPTANCE_CHECKLIST.md` (ручные в Telegram) |

## Что сознательно не «идеальный» V2.29 reference

- **Bootstrap lite** всё ещё строит проекцию строк по всем доступным заявкам менеджера (без messages/files). Для очень больших объёмов следующий шаг — индекс-only bootstrap + только list API (отдельная задача).
- **Playwright на боевом URL** требует секрета/URL и initData или dev-bypass на стенде — скрипт есть, в CI по умолчанию не гоняется.
- **Telegram-only** сценарии (клавиатура, safe area, BackButton) — только ручные прогоны.

Полные формулировки сценариев: `docs/TZ_Responsive_UX.md` §18.2.