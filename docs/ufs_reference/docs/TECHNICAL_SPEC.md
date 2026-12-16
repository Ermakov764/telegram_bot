# Universal File Service V1.0 — техническое задание

Проект: `Ermakov764/telegram_bot`, Manager Mini App V2.29+. База интеграции: `telegram_bot-main(2).zip`, SHA-256 `5d4505b27492c9e959d2374392f67ed13efca3898796e6e86fb67f29e1e74cb1`. Документ задаёт целевую архитектуру, не утверждает её реализацию. Все функции P0–P2 входят в согласованный объём; приоритет определяет очередность, а не исключение функции. Прототип демонстрирует взаимодействия на вымышленных данных, не заменяет работающий backend. Предыдущий аудит CRM остаётся обязательным для нефайловых исправлений; данное ТЗ заменяет его архитектурную рекомендацию о частичном Preview Worker.

## 1. Цель и границы

Единая подсистема для приёма, хранения, обработки, безопасного предпросмотра, поиска, версий, архивов, скачивания и диагностики файлов. Используется заказчиком через ссылку и Telegram, менеджером через CRM, исполнителем через разрешённые комплекты, администратором через закрытый технический интерфейс. Не вводить глобальную клиентскую карточку: каждая заявка независима. Основной backend владеет бизнес-состоянием, правами, назначением, оплатой, замечаниями, решениями менеджера, стадиями и фактом выдачи. File Service владеет физическими объектами, версиями, техническими производными, заданиями, техническими ссылками и аудитом. Запрещено автоматически подтверждать платёж на основании OCR, автоматически выдавать результат после одобрения файла или изменять ранее выданный комплект.

## 2. Архитектура и развёртывание

```mermaid
flowchart TD
  C[Заказчик / исполнитель / CRM] --> B[Backend + Telegram Bot]
  B --> DB[(PostgreSQL: business schema)]
  B --> F[File Service: internal API]
  F --> FD[(PostgreSQL: files schema + jobs)]
  F --> W[Обработчики / ограниченные дочерние процессы]
  W --> AV[ClamAV]
  F --> S[(S3: originals / quarantine / derivatives)]
  W --> S
  F --> E[Outbox событий]
  E --> B
```

Один универсальный сервис, один образ с реестром процессоров. На старте API и worker могут работать в одном контейнере с надзором за процессами и раздельными лимитами; предпочтительнее два процесса/контейнера одного образа при эксплуатации (не отдельный сервис на формат). Не запускать второй экземпляр Telegram polling. PostgreSQL с раздельными ролями и схемами, S3-совместимый storage (MinIO либо проверенная альтернатива), ClamAV отдельным сервисом, reverse proxy HTTPS. Redis/Kafka/Kubernetes/OnlyOffice/Collabora не требуются. Никаких публичных портов БД, S3, ClamAV, внутреннего API. Клиенту — только gateway и при необходимости короткоживущая URL на конкретный объект. Отдельная сеть обработки без интернета для конвертеров: сетевой API процесса и sandbox конвертера не должны иметь одинаковые возможности. Не передавать конвертеру токены БД, S3, Telegram или Docker socket.

Предлагаемый стек: FastAPI, SQLAlchemy, Alembic, PostgreSQL, S3 SDK, LibreOffice headless, PDF.js (frontend), PyMuPDF либо альтернативный PDF-парсер после проверки лицензии, openpyxl, xlrd, Pillow и безопасный HEIC-декодер, FFmpeg/ffprobe, libmagic/python-magic, zipfile/tarfile, rarfile с разрешённым распаковщиком, py7zr, Tesseract (rus+eng), ClamAV, Prometheus-совместимые метрики, pytest, Playwright. Перед выбором фиксировать версии и проверить лицензии (в частности AGPL/коммерческие условия PyMuPDF, MinIO, сборка FFmpeg, RAR, шрифты), поддержку безопасности и CVE; не считать перечисление одобрением лицензии. Формировать SBOM и сканировать образы. Образы закреплять digest, не использовать latest в production.

```text
services/file_service/
  Dockerfile
  app/{main,config,auth,models,db,events}.py
  app/api/{uploads,files,previews,jobs,admin}.py
  app/processors/{registry,pdf,office,spreadsheet,image,archive,media,text,ocr,diff}.py
  app/storage/{interface,s3}.py
  app/workers/{runner,leases,sandbox}.py
  app/security/{mime,scanner,limits}.py
  migrations/  tests/
```

## 3. Модель данных и инварианты (FS-01, P0)

| Сущность | Ключевые поля и ограничения |
|---|---|
| files | UUID PK, scope_id заявки, created_by, created_at, display_name, lifecycle, current_version_id, row_version |
| file_versions | UUID PK, file_id FK, version_no UNIQUE(file_id,version_no), blob_id FK, original_name, detected_mime, source, source_event_id, created_at, uploader; неизменяемая запись |
| file_blobs | UUID PK, scope_id, sha256, size_bytes bigint, storage_key, bucket, checksum, scan_status, scan_engine_version, scanned_at; UNIQUE(scope_id,sha256,size_bytes) для чистых объектов |
| file_derivatives | UUID PK, version_id, kind, processor_version, params_hash, object_key, content_type, status, bytes, error_code; уникальность по версии/виду/версии процессора/параметрам |
| upload_sessions | UUID PK, scope_id, actor_id, expected_bytes, received_bytes, multipart_id, expiry, state, idempotency_key, checksum |
| file_jobs | UUID PK, dedup_key, kind, priority, state, attempts, max_attempts, next_run_at, lease_owner, lease_until, fencing_token, last_error, correlation_id |
| file_links | UUID PK, token_hash, scope_id, permissions, expires_at, revoked_at, usage/quota; секрет не хранить открытым текстом |
| file_references | version_id, ref_type, ref_id, scope_id; защита от удаления, согласование с backend |
| file_manifests | UUID PK, scope_id, business_ref, created_at, manifest_hash; строки manifest_items(version_id, ordinal, display_name, sha256) неизменяемы после freeze |
| file_audit | event_id, actor/service, action, scope_id, entity_id, outcome, timestamp UTC, correlation_id, безопасные технические поля |
| file_outbox | event_id PK, aggregate_id, sequence, payload_version, payload, created_at, delivered_at |

UUID не является секретом. Все запросы требуют авторизации и проверку scope. Имена не используются как пути хранения; нормализовать Unicode, исключить управляющие символы, сохранять расширение для UI, оригинальное имя — метаданные. Хеш SHA-256 вычисляет сервер потоково, не доверять клиентскому хешу. Дедупликация только внутри авторизованного scope, после проверки, не раскрывать наличие чужих объектов. Повторный файл создаёт отдельную логическую запись или версию по явному действию, не перезаписывает историю. Параллельное создание версии защищено уникальным ограничением и блокировкой/optimistic version. Выдача ссылается на version UUID, не на current_version. Смена имени в комплекте не меняет оригинал. Хранить деньги и решения только в business schema. Состояние хранения, загрузки, сканирования, предпросмотра и бизнес-проверки независимы.

## 4. Приём, безопасность, карантин (FS-02, P0)

Источники: Telegram attachment, Mini App multipart, внешняя ссылка, менеджерское добавление. Единый ingestion pipeline: проверить право и резерв квоты атомарно → создать upload_session → передавать ограниченными чанками в quarantine bucket → проверить реальный размер и SHA-256 → определить MIME по сигнатуре и контейнерной структуре → проверить ClamAV → зарегистрировать версию и переместить/скопировать объект в закрытый originals → запланировать лёгкие производные → опубликовать событие. При сбое — состояние error/quarantine, не доступен для скачивания или передачи. При сбое между БД и S3 — reconciliation по session id, а не считать распределённую запись транзакционной. Telegram file_id — метаданные источника, не основной storage. Не отправлять временные служебные документы заказчику ради получения file_id.

```mermaid
stateDiagram-v2
  [*] --> uploading
  uploading --> quarantine: завершена передача
  uploading --> aborted: отмена/expiry
  quarantine --> scanning
  scanning --> clean: проверка пройдена
  scanning --> blocked: вредоносный/запрещённый
  scanning --> scan_error: недоступен сканер
  scan_error --> scanning: повтор
  clean --> processing: производные
  processing --> ready
  processing --> preview_error
  preview_error --> processing: повтор
```

Диаграмма показывает последовательность, но поля состояний независимы. Не выдавать clean, если сканер недоступен или проверка неполная. Зашифрованные архивы и защищённые паролем документы — явный unsupported/quarantine согласно политике, не обходить проверку. SVG/HTML/XML не вставлять как активный контент: SVG растеризовать изолированно; HTML/код показывать экранированным текстом; отключить внешние сущности XML, формулы, макросы и внешние ссылки Office. Запретить исполнение загруженных скриптов, программ и сборку проектов. Ограничить decompression ratio, глубину, число entries, суммарный распакованный объём, размер одного entry, время, symlink/hardlink, абсолютные и ../ пути, дублирующиеся имена и специальные устройства. Проверять каждый извлечённый entry; не распаковывать весь архив для списка. Применять лимиты и к Office ZIP-контейнерам, изображениями с огромным количеством пикселей, PDF со множеством страниц. Content-Disposition attachment для оригиналов потенциально активных типов; nosniff, безопасный CSP и отдельный origin/sandbox для производных. Не отправлять файлы сторонним облачным конвертерам без отдельного согласования.

## 5. Реестр форматов (FS-03, P0/P1)

| Тип | Обработка | UI | Этап |
|---|---|---|---|
| PDF | метаданные, текст, безопасный PDF/растровые страницы, миниатюры | PDF.js, страницы, zoom, поиск | P0 |
| DOC/DOCX/ODT/RTF | LibreOffice → PDF в отдельном профиле | PDF.js; предупреждение о возможных отличиях шрифтов/разметки | P0 |
| PPT/PPTX/ODP | LibreOffice → PDF, миниатюры | сетка слайдов, страницы, fullscreen | P0 |
| XLS/XLSX/ODS | xlrd/openpyxl/ODS parser, листы, диапазоны, cached values; PDF по запросу | readonly grid, листы, frozen headers, адрес ячейки, поиск | P0 |
| JPEG/PNG/WebP/GIF/BMP/TIFF/HEIC | Pillow/проверенный декодер, EXIF orientation, pixel limits, thumbnails | zoom, rotate, кадры/страницы при поддержке | P0/P1 |
| SVG | безопасная растеризация без сети | изображение | P1 |
| TXT/MD/JSON/XML/PY/CPP/JAVA/JS/SQL и др. | ограниченное декодирование, текст, line index, синтаксис без исполнения | поиск, строки, перенос, копирование | P0/P1 |
| CSV/TSV | ограниченный parser, диалект/кодировка, диапазоны | таблица, без выполнения формул | P0 |
| ZIP/RAR/7z/TAR | index, безопасное извлечение конкретного entry | дерево, поиск, открыть/скачать entry | P1 |
| MP4/MOV/WebM/MP3/WAV/OGG/M4A | ffprobe, thumbnail, совместимый transcode только при необходимости | native player, Range, seek, скорость при поддержке | P1 |
| EPUB/FB2 | ограниченный parser, текст/обложка, безопасный reader | главы, поиск | P2 |
| неизвестный | policy + scan | объяснение, скачивание только если разрешено | P0 |

Контракт processor: `supports(detected_type, signature)`, `capabilities()`, `probe(input, limits)`, `process(kind, input, params, limits) -> artifacts + metadata`, `version`. Результат должен быть типизирован, с ограниченными размерами. Реестр не использует исключительно расширение. Рендерер клиента выбирает preview_kind, fallback при неизвестном kind. Формулы Excel не пересчитывать и не выполнять; помечать отсутствие cached value, внешние ссылки не открывать. Рендер Office не является точной гарантией соответствия Microsoft Office; сохранить оригинал и сообщить об ограничениях. Для каждого формата нужны fixtures: обычный, повреждённый, пароль, пределы ресурсов, Unicode.

## 6. Задания, очереди, кэш (FS-04, P0)

PostgreSQL queue: атомарный claim с `FOR UPDATE SKIP LOCKED` в короткой транзакции; не держать транзакцию на весь conversion. lease + heartbeat + fencing token; worker после истечения аренды не может публиковать устаревший результат. Повтор с backoff/jitter, max attempts, permanent errors без бессмысленного retry, dead-letter и ручной повтор с аудитом. Unique dedup_key из scope/version/kind/processor_version/params_hash. Публиковать артефакт атомарно в метаданных после записи в storage; старый артефакт не заменять частичным. Приоритеты: interactive/receipt > normal > background, aging и отдельные слоты для лёгких задач; сканирование обязательно независимо от приоритета. API отвечает 202 + job id, не блокирует HTTP на конвертацию; UI показывает queued/processing/ready/error/unsupported. Прогресс только измеримый, иначе indeterminate. Отмена запроса клиента не обязательно отменяет общий job; отмена job только при наличии права и отсутствии других зависимостей.

Cache key учитывает scope, sha256, вид производной, processor version, параметры, профиль безопасности. Отдельные bucket/prefix для original/quarantine/derivatives/temp. Производные: preview PDF, page images, thumbnail WebP, extracted text, sheet slices, media proxy, archive index, OCR result, diff. TTL/LRU для производных, не оригиналов; при смене политики безопасности инвалидировать доступ и пересканировать. События с UUID, sequence, schema_version, correlation_id, доставка at-least-once, потребитель дедуплицирует, при gap делает resync. Никакой передачи полного файла в bootstrap.

## 7. API и интеграция (FS-05, P0)

Публичный gateway сохраняет Telegram initData проверку, role/ownership и текущий контракт CRM; внутренний File Service принимает только service identity + короткоживущий scope/operation grant, проверяет привязку файла к scope. Не доверять переданным клиентом actor/scope. При отзыве доступа прекратить новые запросы, очистить UI и локальные кэши; для чувствительных объектов proxy с проверкой на каждый запрос, signed URLs только короткого TTL (например 60 с) с пониманием, что ранее выданный URL действует до expiry. Не писать токены в логи. Изменения идемпотентны, `If-Match` для версий бизнес-объектов. Скачивание Range 206/416, Content-Length/Content-Range, ETag, cancellation/backpressure; не загружать весь объект в RAM/Blob. Повторить авторизацию перед финализацией upload и download. API JSON errors `{code,message,retryable,correlation_id,details}` без секретов, 401/403/404/409/413/415/422/429/503. Unauthorized object — единообразный 404 или 403 согласно политике, не раскрывать метаданные.

Подробный контракт: `API_CONTRACT.md`. Бизнес-команды одобрения/выдачи проходят только через основной backend. File Service возвращает технические возможности, gateway пересекает их с правами и статусами. Заказчик видит только опубликованный для него комплект и разрешённые материалы собственной заявки, исполнитель — утверждённые выбранные версии соответствующего назначения/этапа, менеджер — свободные заявки в разрешённом объёме и свои заявки; после передачи доступ прежнего менеджера отзывается. Admin ops не подразумевает чтение оригиналов.

## 8. UI/UX: общие правила

Прототип `../prototype/index.html` — демонстрация дизайна, не production. Встроить файловые экраны в существующую навигацию задач/заявок/заказов/финансов, не добавлять независимый глобальный раздел файлов менеджеру, доступ только из заказа/заявки/чата/формы. Отдельный admin route, проверяемый сервером. В прототипе переключатель ролей предназначен только для показа макетов; удалить в production. Основная палитра dark #111824/#192332/#8eb5ff, светлая #f4f6fa/#fff/#245ba9; semantic green/amber/red с текстом. Радиусы 9–13 px, сетка 4/8/12/16/24, основной шрифт 15–16 px, поля на iOS не менее 16 px, hit targets 44–48 px, контраст WCAG AA, видимый фокус, aria-label для иконок, reduced motion. 320–767 px одна колонка, 768–1023 адаптивная область списка/деталей если помещаются, от 1024 двухпанельный режим, desktop Kanban вне файловой подсистемы не менять. При малой высоте/landscape приоритет контенту. Нет горизонтального скролла всей страницы; допускается внутри таблицы/масштабированного документа. Telegram safeArea/contentSafeArea/viewport, visualViewport, BackButton, Closing Confirmation, focus trap, возврат фокуса, единый requestClose, не блокировать системное увеличение текста. Сохранять позицию реального скролл-контейнера, выбранные файлы по UUID, версию, страницу, масштаб и черновики при вложенной навигации. На телефоне полноэкранный viewer, короткие панели снизу, критические подтверждения с названием версии и действия; при открытой клавиатуре действия остаются доступны. На планшете сравнение рядом, на телефоне переключение версии с сохранением позиции. Никаких невыполнимых кнопок: hide/disable с причиной, статусы подтверждаются сервером. Offline показывает последнее подтверждённое состояние с отметкой, не разрешает необратимые операции; при возвращении проверять права и актуальность.

## 9. UI: файловое пространство и загрузки (FS-06, P0/P1)

Список: имя, расширение, размер, версия, источник, дата, статус безопасности/предпросмотра/бизнес-решения. Длинные имена переносить/сокращать с расширением и доступным полным текстом. Вкладки «Материалы», «Результаты», «Чеки», «Корзина»; чековые данные изолировать от исполнителя. Поиск по имени, затем metadata/text; серверная пагинация и сортировка с устойчивым cursor, пустые/ошибочные состояния, skeleton только на первом запросе. Мультивыбор сохранять при фильтре; явно показывать выбранные за пределами фильтра. Массовое действие проверяет каждый UUID/версию; не скрывать частичные ошибки. ZIP только разрешённых версий, уникальные имена, async job, затем скачивание. История/версии/восстановление/исключение из комплекта — разные операции. Корзина с retention, запрет физического удаления referenced/frozen/legal hold. Ссылки заказчику: создать, срок/квота/права, копировать, отозвать, показать срок и состояние. Внешняя страница без регистрации, не выдаёт чужие файлы, поддерживает загрузку/прогресс/разрешённое скачивание, истекший токен с нейтральным сообщением.

Очередь загрузок: отдельный прогресс каждого файла, pause/abort/retry, завершение/ошибка/проверка различаются. Сначала streaming upload; multipart resume через upload_session с проверкой частей/ETag, резервом квоты и expiry. При возврате после закрытия браузера файл может потребовать повторного выбора; не обещать продолжение в фоне iOS. Параллельность ограничить; при ошибке одного не перезагружать остальные. UI не считает загрузку успешной, пока server finalize не подтверждён. Добавление из чата или формы ТЗ возвращает в исходный экран с выбранными версиями; не закрывать окна при обновлении чата. Новый файл не меняет уже выбранную версию автоматически.

## 10. UI: универсальный просмотрщик (FS-07, P0/P1)

Верх: назад/имя/версия/оригинал/дополнительные действия, статус. Контент: PDF.js без iframe зависимости, lazy pages, масштаб pinch/double tap/кнопки, fit width, поиск, page index, miniatures, выделение/копирование при наличии текста, отмена старых render tasks, освобождение canvas/object URLs и Blob. Изображения: EXIF ориентация, pinch/rotate, fit, pan, предыдущий/следующий. Таблицы: список листов, диапазон строк/столбцов по запросу, виртуализация, readonly, frozen headers, ячейка и formula text без исполнения. Презентации: миниатюры, номера слайдов, landscape. Архив: дерево с безопасными entry IDs, раскрытие и поиск, lazy listing, просмотр одного entry после scan, скачивание только если разрешено. Текст/код: номера строк, перенос, моноширинный шрифт, поиск, копирование, ограничение объёма. Медиа: нативный player, Range, seek, poster, громкость/скорость если поддержаны; при несовместимом кодеке предложить обработку/оригинал, не autoplay. OCR/текстовый fallback обозначать как отдельный режим, не выдавать его за визуальный оригинал. При ошибке: причина, retry, оригинал если разрешено, возврат без потери позиции. При смене файла отменять fetch, проверять generation token, не отображать поздний ответ старой версии. При переходе между экранами сохранять контекст, но очищать ресурсы при отзыве доступа.

## 11. UI: проверка, замечания, версии, выдача (FS-08, P0/P2)

Режим последовательной проверки фиксирует список version_id в порядке, показывает n из m; одобрение, доработка с обязательной причиной, исключение, пропуск без изменения статуса. Перейти дальше только после подтверждения API; при конфликте показать актуальную версию, не переносить решение автоматически. Замечания: `{version_id, anchor_type, anchor_payload, text, author, visibility, created_at}` в основном backend; anchor PDF/page+нормализованный rect, slide, sheet+cell range, text line+hash, archive entry id; замечание не переносится молча на другую версию. При повторной сдаче неизменные версии допускают повторное использование по правилам бизнеса, изменённые требуют проверки. Сравнение: выбор двух версий, side-by-side на desktop/tablet, переключатель на mobile; текстовый diff, XLSX diff по sheet+cell, PDF visual diff с оговоркой про разметку, код diff по строкам, Office текст+PDF; результаты могут быть частичными, явно показывать. Выдача: утверждённые версии только своего этапа, менеджерские дополнения после проверки и явного выбора; манифест фиксируется с SHA, порядок и display names, оригиналы не изменяются. В приёмке/повторном скачивании использовать тот же manifest. Оплата этапа и права проверяются backend перед выдачей. При недоступности File Service не подтверждать выдачу. Повтор доставки через outbox, фиксировать состояние каждого файла и не дублировать уже подтверждённое; неопределённые внешние результаты требуют reconciliation.

## 12. Интеллектуальные функции (FS-09, P2, входят в объём)

OCR: Tesseract rus+eng, page coordinates, confidence, признаки нечитаемого текста; результат хранить как derivative. Чек: извлечь сумму/валюту/дату/идентификатор операции если есть, подсветить исходное место и уровень уверенности, дать менеджеру исправить поля; только подсказка, сверка банка обязательна. Полнотекстовый поиск PostgreSQL FTS с языковыми конфигурациями и фильтром scope/ACL до возврата фрагментов; поиск в разрешённых вложениях архивов, подсветка без HTML-инъекций. Семантический поиск: отдельный эксперимент с локальными embedding, versioned index, scope ACL до retrieval, opt-in для внешних моделей, удалить индексы при retention; не обязателен отдельный vector DB (pgvector при обосновании). Сравнение версий и отчёт изменений — deterministic diff + summary с указанием ограничений, без утверждения качества работы. Проверка комплектности по явно заданным требованиям этапа (обязательные типы/имена/роли/количество), показать пропуски и предупреждения; не одобрять автоматически. Водяные знаки на производных предпросмотра при необходимости, включить policy/version в cache key, не менять оригинал. Комментарии страницы/ячейки/строки доступны в viewer; экспорт отчёта замечаний по версии. EPUB/FB2 и дополнительные форматы подключать реестром.

## 13. Административный UI и мониторинг (FS-10, P1)

Отдельный маршрут с ролью file_admin; запрет доступа менеджерам даже по прямому URL. Дашборд: used/free quota, originals/derivatives/temp, очередь по приоритету и состояниям, age oldest, ошибки по кодам, CPU/RAM, disk, AV signature age, health handlers. Данные не вымышленные: API metrics; недоступно — явный unknown, timestamps. Job list: filter type/status/priority, pagination, detail attempts/lease/last_error/correlation, retry/cancel/reprioritize с правами, аудитом и подтверждением. Quarantine view: метаданные без активного просмотра, rescan, блокировка, удаление только по политике, не выдавать заражённый файл. Policy view: validated limits, изменение через versioned config с аудитом, dry run. Cache purge только derivatives, integrity check verifies hash, backup/restore reports, не позволять менеджеру выполнять maintenance. Логи структурированные без имён файлов/PII/секретов по умолчанию, метрики без высококардинальных file IDs, correlation id для расследований. Alerts: disk threshold, oldest job age, elevated errors, stale AV signatures, backup failure. `/health/live` и `/health/ready` различаются; readiness проверяет критические зависимости с таймаутом. Не считать ClamAV гарантией отсутствия вредоносного содержимого.

## 14. Конфигурация, производительность, лимиты (FS-11, P0)

Стартовые значения для обсуждения и нагрузочного теста, не гарантия вместимости сервера: file max 100 MiB, batch 200 MiB, scope quota 2 GiB, upload expiry 24h, max 1000 archive entries, depth 3, unpacked 512 MiB, ratio 100, max image 40 MP, preview pages 500, conversion timeout 120s, media timeout отдельный, 2 heavy workers × 1024 MiB, 1 fast slot, 30 days trash, derivatives TTL 30 days. Согласовать с Telegram Bot API и текущими лимитами загрузки; endpoint не обещает размер, который не поддерживает конкретный транспорт. Rate limit actor/scope/IP по типу операции, reservation atomic, quota release after abort. CPU/RAM/PID/temporary disk per job, max concurrent conversion, separate LO user profile per job, terminate process group on timeout, no shell interpolation. Worker read-only filesystem, tmpfs/isolated scratch, non-root, cap_drop ALL, no-new-privileges, seccomp/AppArmor, no Docker socket, ограничить сеть. Docker limits aggregate, per-job sandbox отдельно. Потоковое скачивание, Range, bounded buffers, pagination, virtual lists, cancel, thumbnails lazy, client memory budget. Запускать нагрузочные тесты по реальному VPS; target: metadata p95 < 300ms при согласованной нагрузке, cached preview first byte < 1s, не обещать conversion SLA без замеров. Тяжёлые задачи не блокируют чат/платежи.

## 15. Retention, резервирование, восстановление (FS-12, P0)

Резервировать оригиналы, version mapping, manifests, metadata, audit, upload/job/outbox state по политике. Производные и индексы можно перестроить. Согласованный snapshot DB+object storage, manifest of objects/checksums и проверка восстановления, шифрование резервных копий, отдельные credentials/место, RPO/RTO согласовать (предложение RPO 24h/RTO 4h для пилота; для коммерции отдельно). Retention lock/legal hold для выданных комплектов по утверждённым срокам, не хранить личные данные бессрочно; удалить только после проверки references, периода корзины и retention, tombstone и idempotent GC, сверка orphan objects. Не применять S3 lifecycle к originals без бизнес-инвариантов. Восстановление тестировать в изолированном окружении, не перезаписывать production. При потере derivative пересоздать, при потере original — блокировать выдачу, alert, восстановить backup; не подменять другой версией.

## 16. Интеграция с текущим репозиторием (FS-13, P0/P1)

Проверено в указанном архиве: `bot/file_preview.py` содержит build_preview и отдельные обработчики PDF, DOCX, XLSX, XLS, PPTX, DOC, архивов, media; `docs/FILE_PREVIEW_API.md` описывает текстовый DOCX/PPTX/DOC, iframe PDF, HTML-таблицы, архив listing, Blob media. `bot/manager_panel_api.py` имеет POST `/requests/{app_id}/files` (179+), GET `/files/{file_id}/download` (318+), `/files/preview-capabilities` (336+), `/files/{file_id}/preview` (341+), POST `/requests/{app_id}/archive` (364+), commands (126+). Номера относятся только к архиву. Перед изменениями сверять новые коммиты.

| Модуль | Требуемое изменение |
|---|---|
| bot/file_preview.py, xlsx_preview.py | перенести обработку в processors, оставить compatibility facade до миграции; отказаться от текстового Office как основного режима |
| bot/manager_panel_api.py | gateway upload/download/preview/jobs/ZIP, streaming, проверка прав, scope, version, Range, ошибок |
| bot/webapp_files.py, payment_receipt_upload.py | единый ingestion, убрать временные Telegram сообщения, адаптер чтения legacy |
| bot/manager_material_links.py | scoped upload/download links, quotas, expiry/revoke, no token logging |
| bot/upload_safety.py, upload_quota.py | общая policy и атомарные reservations, не ослаблять старые ограничения без решения |
| bot/manager_panel_commands.py, manager_panel_work.py | решения и manifests по immutable version IDs, единый бизнес-слой |
| bot/customer_acceptance.py, handlers/customer.py, executor_notify.py, executor_offers.py | выдача/повторное получение/приёмка по одному манифесту, полный список замечаний, approved stage packages |
| bot/storage.py | миграция mapping к PostgreSQL, не запускать несколько процессов на одном JSON |
| webapp/manager_v2/viewer.js | renderer registry, PDF.js, spreadsheet, images, archive, media, diff/OCR, lifecycle |
| webapp/manager_v2/integration.js, api.js | capabilities/job events, cancellation, progress, cache cleanup, API compatibility, scoped state |
| webapp/manager_v2/responsive.js, navigation.js, viewport.js, dialog-manager.js, form-controller.js | вложенная навигация, focus, keyboard, selection/drafts, не закрывать при фоновых обновлениях |
| scripts/test_manager_file_preview.py, test_manager_panel_v2.py | расширить regression + fixtures и integration с S3/DB/AV |

Миграция: (1) inventory текущих JSON файлов и Telegram file_id, backup/restore rehearsal; (2) новая схема и mapping legacy_id→UUID/version, idempotent import с checksum и журналом ошибок; (3) новые загрузки через File Service за feature flag, legacy read fallback только после ACL; (4) backfill оригиналов из Telegram в пределах API, явно отметить недоступные, сверить количество и хеши где возможно; (5) shadow compare metadata/manifests, не выполнять двойные финансовые команды; (6) cutover на чтение новой схемы с проверкой целостности; (7) старые записи read-only до утверждения, rollback сохраняет новые загрузки через adapter, не теряет файлы. Не удалять legacy до проверенного восстановления. Старые API и Telegram обработчики обязаны использовать те же инварианты. Не включать demo режим в production.

## 17. Порядок реализации и definition of done

P0: инфраструктура, модель, ACL, ingestion/quarantine, очередь, S3, API, immutable versions/manifests, streaming, базовые форматы, мобильный viewer, восстановление, тесты. P1: multipart resume, архивы, медиа, полноценные листы/миниатюры, admin UI, наблюдаемость, поиск, последовательная проверка, адаптивность. P2: OCR/чеки, semantic search, diff, anchors, отчёты, watermarks, комплектность, EPUB/FB2. Все пункты включены по просьбе заказчика; разделять релизы, но не закрывать весь проект до выполнения критериев. На каждую задачу: код, миграция, tests, документация, скриншоты для UX, конфигурация, rollback, CI. Поставить regression по ранее обнаруженным дефектам V2.29.1 (макросы, lite bootstrap, stale responses, черновики, back stack, keyboard). Нельзя считать готовым по наличию кнопки или флага. Полная матрица `../tests/ACCEPTANCE.md`.

## 18. Нерешённые параметры для разработчика/владельца

До production согласовать реальные ресурсы VPS, бюджеты хранения/трафика, retention и юридические требования, допустимые лицензии, S3 поставщика, максимальный размер для каждого транспорта, профили конвертации, RPO/RTO, администраторские права, политику quarantine и доступ к защищённым документам. Эти параметры не препятствуют началу реализации; применять безопасные значения конфигурации и явно маркировать их как предварительные. Docker, API и UI в данном пакете — проектное решение, не развёрнутый микросервис.
