# Приёмка Universal File Service

Все пункты ниже обязательны для production; это план тестов, не результаты выполнения. Для каждого теста фиксировать environment, commit, данные/fixtures, ожидаемый/фактический результат, логи и статус. Тестовые файлы не должны содержать реальные пользовательские данные. Использовать безвредные fixtures, EICAR только в изолированной тестовой среде. Автоматические smoke tests прототипа отдельно в `test_prototype.py`.

| ID | Сценарий | Критерий |
|---|---|---|
| T01 | Telegram вложение | Один version, source event dedup |
| T02 | Mini App upload | Потоковый hash, без полного RAM buffer |
| T03 | Customer link | Только один scope и разрешённые действия |
| T04 | Upload retry | Один результат при повторном ключе |
| T05 | Тот же ключ, другой body | 409 |
| T06 | Multipart resume | Только недостающие parts; checksum верен |
| T07 | Смена сети | Pause/retry без повторной передачи успешных parts |
| T08 | Закрытие приложения | Resume если исходник доступен, иначе запрос повторного выбора |
| T09 | Abort/expiry | Освобождена квота, удалены части |
| T10 | Две параллельные загрузки сверх квоты | Не превышен лимит |
| T11 | Подмена MIME | Блокировка/unsupported по сигнатуре |
| T12 | EICAR | Quarantine blocked, нет download/preview |
| T13 | ClamAV unavailable | Не становится clean |
| T14 | Пароль Office/archive | Явный статус и безопасное поведение |
| T15 | Архив превышает depth/ratio/count | Ограниченный отказ, процесс жив |
| T16 | Архив с ../, абсолютным путём, symlink | Не пишет за scratch |
| T17 | SVG/HTML active content | Не выполняет код |
| T18 | Office macro/external link | Не исполняется, сеть недоступна |
| T19 | Огромное изображение | Pixel limit |
| T20 | Неподдерживаемый тип | Понятный fallback, права соблюдены |
| T21 | Дубликат в одном scope | Один blob, независимые записи |
| T22 | Дубликат в другом scope | Нет утечки наличия файла |
| T23 | Одновременное создание версий | Уникальные version_no |
| T24 | Имя с Unicode/длинное | Безопасный путь, читаемый UI |
| T25 | Повторный preview | Cache hit, нет нового conversion |
| T26 | Смена processor version | Новая производная, оригинал неизменён |
| T27 | Kill worker | Lease expires, job recovered |
| T28 | Старый worker возвращает результат | Fencing отклоняет stale commit |
| T29 | Retry permanent error | Нет бесконечного цикла |
| T30 | Чек при длинной media queue | Interactive priority, фоновые не голодают |
| T31 | Timeout conversion | Дочерние процессы завершены, scratch cleanup |
| T32 | Сбой DB/S3 между операциями | Reconciliation, нет ложного success |
| T33 | PDF много страниц | Lazy render, поиск, zoom, Range |
| T34 | DOC/DOCX/ODT/RTF с таблицами | Визуальный PDF и оригинал |
| T35 | PPT/PPTX/ODP | Слайды, изображения, навигация |
| T36 | XLS/XLSX/ODS с несколькими листами | Все листы, bounded cells |
| T37 | Excel formula/external link | Не исполнять, cached values обозначены |
| T38 | JPEG/PNG/WebP/HEIC/TIFF/BMP | Ориентация, zoom, thumbnail или явная причина |
| T39 | CSV/TSV с кавычками | Корректные ячейки, без исполнения |
| T40 | TXT/MD/JSON/XML/код | Безопасный текст, поиск, строки |
| T41 | ZIP/RAR/7z/TAR | Дерево и отдельный entry после scan |
| T42 | MP4/MOV/WebM/аудио | Seek, Range, fallback codec |
| T43 | EPUB/FB2 | Главы, поиск, нет active content |
| T44 | OCR чека | Сумма/дата с confidence, без подтверждения платежа |
| T45 | OCR scan | Текст и координаты |
| T46 | Diff Word/PDF | Показано изменение и ограничения |
| T47 | Diff Excel | Изменённые листы/ячейки |
| T48 | Diff code | Строки, добавления/удаления |
| T49 | Search metadata/text | Только authorized scope |
| T50 | Semantic search | ACL до retrieval, удаление индекса при retention |
| T51 | Watermark | Только derivative, original hash unchanged |
| T52 | Проверка комплектности | Пропуски, без auto approval |
| T53 | Замечание page/cell/line | Привязка к immutable version |
| T54 | Открыть старую версию | Не подменяется current |
| T55 | Выдача v3, затем v4 | Старый manifest unchanged |
| T56 | Файл менеджера в выдаче | Доступен в повторной приёмке |
| T57 | Неоплаченный этап | Выдача запрещена backend |
| T58 | Другая заявка/этап | Запрет на inclusion |
| T59 | Исполнитель | Только выбранный approved package |
| T60 | Чек | Не доступен исполнителю |
| T61 | Передача менеджеру | Старый доступ отозван, кэши очищены |
| T62 | Угаданный UUID | Нет доступа к metadata/original/preview |
| T63 | Истекшая/отозванная ссылка | Нейтральная ошибка, нет утечки |
| T64 | Admin route обычным менеджером | 403/404, независимо от UI |
| T65 | Admin ops | Не дают читать содержимое без отдельного права |
| T66 | Trash/restore | Логическая запись, версия сохранена |
| T67 | GC referenced version | Не удаляет |
| T68 | Cache purge | Оригиналы неизменны |
| T69 | Restore backup | DB/object mapping, manifests, checksums сверены |
| T70 | Missing original | Alert, блокировка, восстановление из backup |
| T71 | Range invalid | 416, корректный Content-Range |
| T72 | Download interrupted | Resume/Range, bounded memory |
| T73 | ZIP из выбранных версий | Уникальные безопасные имена, точные хеши |
| T74 | 100+ файлов | Cursor pagination и стабильная selection |
| T75 | Фильтр и скрытый выбранный файл | Явный счётчик, не теряется выбор |
| T76 | Быстрая смена файла | Поздний ответ не подменяет preview |
| T77 | 50 последовательных previews | Освобождены ресурсы после закрытия |
| T78 | 320/360/375/390/430 px | Нет overflow страницы и перекрытий |
| T79 | 540/768/820/1024/1180 px | Tablet/split-view без потери состояния |
| T80 | 1280/1920 px | Desktop Kanban сохранён |
| T81 | Landscape 844×390 | Доступны управление и контент |
| T82 | Клавиатура iOS/Android | Поле/действия видимы, safe area |
| T83 | Увеличение текста 200% | Читаемость, нет clipped controls |
| T84 | BackButton/Escape/крестик | Единый стек, предупреждение dirty state |
| T85 | Viewer из формы | Возврат к заполненной форме/позиции |
| T86 | Новый чат event | Не закрывает macros/file picker |
| T87 | Lite bootstrap | Новые сообщения запрашиваются отдельно |
| T88 | Потеря сети после решения | Запрос статуса, нет повторной операции |
| T89 | Одобрение rejected/409 | Нет success toast, показать конфликт |
| T90 | Повторный клик выдачи | Один бизнес-манифест/операция |
| T91 | Offline и reopen | Явный статус, reauth/resync, безопасные drafts |
| T92 | Поворот и смена размера | Состояние/scroll anchor сохранены |
| T93 | Accessibility keyboard | Focus trap, visible focus, labels |
| T94 | Dark/light/reduced motion | Контраст, нет ненужной анимации |
| T95 | Job admin retry/reprioritize | ACL, audit, dedup |
| T96 | Метрики недоступны | Unknown вместо фиктивных чисел |
| T97 | Нагрузка смешанных форматов | Backend chat/payment latency не деградирует сверх согласованного SLO |
| T98 | Миграция legacy Telegram | Mapping, hash, missing report, no duplicate |
| T99 | Rollback | Новые файлы не теряются |
| T100 | Полный запуск CI | Unit/integration/security/Playwright + image scan + restore evidence |
