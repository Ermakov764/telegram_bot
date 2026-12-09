# SCREEN_MAP — parity production vs эталон

Эталон: `Universal_File_Service_V1/docs/SCREEN_MAP.md`, прототип `Universal_File_Service_V1/prototype/`.  
Production: `webapp/manager_v2/*` + gateway UFS (`bot/file_service_client.py`, `manager_panel_api.py`).

Машинная карта: `Universal_File_Service_V1/tests/screen_map_production.json` (R48).  
Проверка маркеров + UI parity hooks: `python3 scripts/run_screen_map_parity.py`.

## Viewer (`data-screen-map` на `#filePreview`)

| ID | Экран | Production | Parity |
|----|--------|------------|--------|
| S03 | Viewer unified | `integration.js` · `tagPreviewScreen`, `uxPreviewGeneration` | **Да** — единый диалог, stale token |
| S04 | PDF | `renderPdfVisual`, UFS stream / `office_pdf` | **Да** — visual + текст, page_count |
| S05 | Office/PPT | UFS `derivative=office_pdf` → PDF viewer | **Да** (LibreOffice в worker) |
| S06 | Excel | `ufsSheetCells` + вкладки листов + `next_cursor` | **Да** — постраничные строки |
| S07 | Image | UFS thumbnail + zoom (`viewer.js`) | **Да** + OCR `<details>` при derivative OCR |
| S08 | Archive | UFS entries listing | **Да** — дерево-таблица, лимиты |
| S09 | Text | pre / html extract | **Да** |
| S10 | Media | `<video>`/`<audio>` stream Range | **Да** — UFS `preview_kind=media` |

## CRM (встроено в карточку заявки, не отдельная навигация)

| ID | Экран | Где | Parity |
|----|--------|-----|--------|
| S01 | Файлы | `fileRegistry`, `viewer.js` | **Да** — в контексте заявки |
| S02 | Загрузки | `uploadManagerFiles`, UFS multipart | **Да** — прогресс через busy state |
| S11–S16 | Версии, diff, материалы, manifest, ссылки, trash | `ufs_tools.js` + материалы | **Да** для diff/manifest UX; trash/ссылки — API |
| S17–S18 | Admin | `ufs_admin.html` | **Да** — метрики/очередь |
| S19–S22 | Чат, макросы, мастер, оплата | `responsive.js`, `form-controller.js` | **Да** (V2.29) |
| S23 | Semantic search | Диалог «Поиск UFS» в материалах | **Да** — metadata + semantic mode |
| S24 | OCR | UFS job + preview OCR block | **Частично** — показ текста, без координат |
| S25 | Комплектность | Диалог UFS + CRM комплекты | **Да** — проверка требований по категориям |

## Ограничения (честно)

- Нет второй «файловой» навигации — всё из заявки/чата/материалов (требование SCREEN_MAP).
- PDF.js/postрничный zoom в iframe ограничен WebView Telegram; есть toggle текст/visual.
- Физические жесты pinch — через `viewer.js`, не полный PDF.js toolbar.
- Semantic search и полный restore backup — backend готов частично, UI не дублирует прототип-демо.

## Команды

```bash
python3 scripts/run_screen_map_parity.py
# входит в run_remediation_r50.py (блок parity)
```