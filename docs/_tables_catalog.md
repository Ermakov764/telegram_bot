## Каталог таблиц (полные определения)

Полные **таблицы полей** для Alembic. Суммы в **копейках** (BIGINT). Связи FK — в колонке «Ограничения»; краткое назначение таблицы — абзац под заголовком. Схемы связей — [выше](#схема-связей-ячейки-и-fk).


## Раздел 1. Пользователи и доступ

#### `users`

Корневая сущность входа: одна строка на человека в Telegram. **Связи:** `active_role_id → roles`; на неё ссылаются профили, заявки (`customer_id`), назначения и аудит.

| Поле | Тип PostgreSQL | Ограничения | Описание |
|------|----------------|-------------|----------|
| `id` | UUID | PK |  |
| `telegram_id` | BIGINT | UNIQUE, NOT NULL | Вход Telegram |
| `username` | VARCHAR(100) | NULL |  |
| `first_name` | VARCHAR(150) | NULL |  |
| `last_name` | VARCHAR(150) | NULL |  |
| `phone` | VARCHAR(30) | NULL |  |
| `public_id` | VARCHAR(20) | UNIQUE | К000123 / И000045 |
| `account_status` | VARCHAR(30) | NOT NULL | active | paused | banned |
| `active_role_id` | UUID | FK → roles |  |
| `created_at` | TIMESTAMPTZ | NOT NULL |  |
| `updated_at` | TIMESTAMPTZ | NOT NULL |  |

#### `roles`

Справочник кодов ролей (`customer`, `executor`, `manager`, …). **Связи:** `user_roles.role_id`, `users.active_role_id`, `role_switch_log`.

| Поле | Тип PostgreSQL | Ограничения | Описание |
|------|----------------|-------------|----------|
| `id` | UUID | PK |  |
| `code` | VARCHAR(30) | UNIQUE, NOT NULL | customer, executor, manager, … |
| `name` | VARCHAR(100) | NOT NULL |  |
| `created_at` | TIMESTAMPTZ | NOT NULL |  |

#### `user_roles`

M:N пользователь ↔ роль; у заказчика только `customer`. **Связи:** `user_id → users`, `role_id → roles`; UNIQUE пара.

| Поле | Тип PostgreSQL | Ограничения | Описание |
|------|----------------|-------------|----------|
| `id` | UUID | PK |  |
| `user_id` | UUID | FK → users, NOT NULL |  |
| `role_id` | UUID | FK → roles, NOT NULL |  |
| `assigned_by` | UUID | FK → users | NULL |
| `assigned_at` | TIMESTAMPTZ | NOT NULL |  |
| `is_active` | BOOLEAN | NOT NULL, DEFAULT true |  |
| — | — | **UNIQUE (user_id, role_id)** |  |

#### `role_switch_log`

Журнал смены активной роли в боте (не путать с `user_roles`). **Связи:** `user_id`, `from_role_id`, `to_role_id → roles`.

| Поле | Тип PostgreSQL | Ограничения | Описание |
|------|----------------|-------------|----------|
| `id` | UUID | PK |  |
| `user_id` | UUID | FK → users, NOT NULL |  |
| `from_role_id` | UUID | FK → roles | NULL |
| `to_role_id` | UUID | FK → roles, NOT NULL |  |
| `created_at` | TIMESTAMPTZ | NOT NULL |  |

#### `customer_profiles`

Расширение заказчика (вуз, направление). **Связи:** 1:1 `user_id → users` (UNIQUE).

| Поле | Тип PostgreSQL | Ограничения | Описание |
|------|----------------|-------------|----------|
| `id` | UUID | PK |  |
| `user_id` | UUID | FK → users, UNIQUE |  |
| `education_institution` | VARCHAR(255) | NULL |  |
| `study_direction` | VARCHAR(255) | NULL |  |
| `completed_orders_count` | INTEGER | NOT NULL, DEFAULT 0 |  |
| `created_at` | TIMESTAMPTZ | NOT NULL |  |

#### `executor_profiles`

Расширение исполнителя: рейтинг, лимит загрузки, анкета JSONB. **Связи:** 1:1 `user_id → users`; допуски в отдельных таблицах.

| Поле | Тип PostgreSQL | Ограничения | Описание |
|------|----------------|-------------|----------|
| `id` | UUID | PK |  |
| `user_id` | UUID | FK → users, UNIQUE |  |
| `competence_level` | SMALLINT | NOT NULL | 1–5 |
| `rating` | NUMERIC(3,2) | NOT NULL, DEFAULT 5.0 |  |
| `availability` | VARCHAR(20) | NOT NULL | available | paused |
| `is_approved` | BOOLEAN | NOT NULL |  |
| `is_manager_executor` | BOOLEAN | NOT NULL | DEFAULT false |
| `max_capacity` | INTEGER | NOT NULL | 12 / 6 |
| `current_load` | INTEGER | NOT NULL | DEFAULT 0 |
| `questionnaire` | JSONB | NULL |  |
| `approved_by` | UUID | FK → users | NULL |
| `approved_at` | TIMESTAMPTZ | NULL |  |
| `last_completed_order_at` | TIMESTAMPTZ | NULL | Фактор T |

#### `executor_disciplines`

В каких дисциплинах исполнитель может брать работу. **Связи:** `executor_id → users`, `discipline_id → disciplines`.

| Поле | Тип PostgreSQL | Ограничения | Описание |
|------|----------------|-------------|----------|
| `id` | UUID | PK |  |
| `executor_id` | UUID | FK → users |  |
| `discipline_id` | UUID | FK → disciplines |  |
| — | — | **UNIQUE (executor_id, discipline_id)** |  |

#### `executor_work_groups`

Допуск по группам работ (1 — лабы; 2 — курсач/ВАК; 3 — диплом). **Связи:** `executor_id → users`.

| Поле | Тип PostgreSQL | Ограничения | Описание |
|------|----------------|-------------|----------|
| `id` | UUID | PK |  |
| `executor_id` | UUID | FK → users |  |
| `work_group` | SMALLINT | NOT NULL | 1 | 2 | 3 |
| `is_approved` | BOOLEAN | NOT NULL |  |

#### `executor_rating_events`

История изменения рейтинга (+/− за заказ). **Связи:** `executor_id → users`; опционально `order_id → orders`.

| Поле | Тип PostgreSQL | Ограничения | Описание |
|------|----------------|-------------|----------|
| `id` | UUID | PK |  |
| `executor_id` | UUID | FK → users |  |
| `order_id` | UUID | FK → orders | NULL |
| `event_type` | VARCHAR(50) | NOT NULL |  |
| `delta` | NUMERIC(3,2) | NOT NULL |  |
| `created_at` | TIMESTAMPTZ | NOT NULL |  |


## Раздел 2. Справочники

#### `work_types`

Виды работ (лаба, курсач, диплом…). **Связи:** `applications`, `order_items`, `price_rules`.

| Поле | Тип PostgreSQL | Ограничения | Описание |
|------|----------------|-------------|----------|
| `id` | UUID | PK |  |
| `code` | VARCHAR(50) | UNIQUE, NOT NULL |  |
| `name` | VARCHAR(200) | NOT NULL |  |
| `requires_parts` | BOOLEAN | NOT NULL |  |
| `max_positions` | SMALLINT | NULL | Лабы: 5 |
| `work_group` | SMALLINT | NOT NULL |  |

#### `disciplines`

Предметная область заявки. **Связи:** `applications.discipline_id`, `executor_disciplines`, `order_items`.

| Поле | Тип PostgreSQL | Ограничения | Описание |
|------|----------------|-------------|----------|
| `id` | UUID | PK |  |
| `name` | VARCHAR(255) | NOT NULL |  |
| `group_code` | VARCHAR(50) | NULL |  |
| `is_active` | BOOLEAN | NOT NULL |  |

#### `price_rules`

Версионируемый тариф: база, комиссия, доля исполнителя. **Связи:** `work_type_id → work_types`; не меняет старые `quotes`/snapshot.

| Поле | Тип PostgreSQL | Ограничения | Описание |
|------|----------------|-------------|----------|
| `id` | UUID | PK |  |
| `work_type_id` | UUID | FK → work_types |  |
| `difficulty_level` | SMALLINT | NULL |  |
| `base_price_min` | BIGINT | NOT NULL | коп. |
| `base_price_max` | BIGINT | NULL | коп. |
| `service_fee_percent` | NUMERIC(5,2) | NOT NULL |  |
| `min_service_fee` | BIGINT | NOT NULL | коп. |
| `executor_payout_percent` | NUMERIC(5,2) | NOT NULL |  |
| `valid_from` | TIMESTAMPTZ | NOT NULL |  |
| `valid_to` | TIMESTAMPTZ | NULL |  |
| `is_active` | BOOLEAN | NOT NULL |  |


## Раздел 3. Заявки, файлы, котировки

#### `applications`

Заявка до первого confirm оплаты; живёт отдельно от заказа. **Связи:** `customer_id → users`, справочники, `quotes`, файлы; **0..1** `orders.application_id`.

| Поле | Тип PostgreSQL | Ограничения | Описание |
|------|----------------|-------------|----------|
| `id` | UUID | PK |  |
| `display_number` | VARCHAR(30) | UNIQUE |  |
| `customer_id` | UUID | FK → users |  |
| `work_type_id` | UUID | FK → work_types |  |
| `discipline_id` | UUID | FK → disciplines | NULL |
| `topic` | TEXT | NOT NULL |  |
| `description` | TEXT | NULL |  |
| `deadline` | TIMESTAMPTZ | NULL |  |
| `status` | VARCHAR(40) | NOT NULL |  |
| `manager_id` | UUID | FK → users | NULL |
| `last_activity_at` | TIMESTAMPTZ | NOT NULL |  |
| `created_at` | TIMESTAMPTZ | NOT NULL |  |
| `updated_at` | TIMESTAMPTZ | NOT NULL |  |

#### `application_status_history`

Неизменяемый журнал статусов заявки. **Связи:** `application_id → applications`, `changed_by → users`.

| Поле | Тип PostgreSQL | Ограничения | Описание |
|------|----------------|-------------|----------|
| `id` | UUID | PK |  |
| `application_id` | UUID | FK → applications |  |
| `old_status` | VARCHAR(40) | NOT NULL |  |
| `new_status` | VARCHAR(40) | NOT NULL |  |
| `changed_by` | UUID | FK → users | NULL |
| `source` | VARCHAR(30) | NOT NULL |  |
| `reason` | TEXT | NULL |  |
| `created_at` | TIMESTAMPTZ | NOT NULL | INSERT-only |

#### `quotes`

Версии расчёта цены до принятия. **Связи:** `application_id → applications`; выбранная котировка — `orders.quote_id`.

| Поле | Тип PostgreSQL | Ограничения | Описание |
|------|----------------|-------------|----------|
| `id` | UUID | PK |  |
| `application_id` | UUID | FK → applications |  |
| `version` | INTEGER | NOT NULL |  |
| `base_price` | BIGINT | NOT NULL |  |
| `discount_amount` | BIGINT | NOT NULL |  |
| `final_price` | BIGINT | NOT NULL |  |
| `service_fee` | BIGINT | NOT NULL |  |
| `executor_payout` | BIGINT | NOT NULL |  |
| `additional_costs` | BIGINT | NOT NULL |  |
| `discount_reason` | VARCHAR(50) | NULL |  |
| `created_by` | UUID | FK → users |  |
| `accepted_at` | TIMESTAMPTZ | NULL |  |
| `created_at` | TIMESTAMPTZ | NOT NULL |  |

#### `files`

Метаданные файла в S3 (`storage_key` UNIQUE). **Связи:** связующие `application_files`, `work_files`; тело вне БД.

| Поле | Тип PostgreSQL | Ограничения | Описание |
|------|----------------|-------------|----------|
| `id` | UUID | PK |  |
| `storage_key` | VARCHAR(500) | UNIQUE, NOT NULL | S3 |
| `original_filename` | VARCHAR(255) | NOT NULL |  |
| `mime_type` | VARCHAR(150) | NOT NULL |  |
| `size_bytes` | BIGINT | NOT NULL |  |
| `checksum_sha256` | VARCHAR(64) | NULL |  |
| `scan_status` | VARCHAR(30) | NOT NULL |  |
| `uploaded_by` | UUID | FK → users |  |
| `created_at` | TIMESTAMPTZ | NOT NULL | retention 90d |
| `deleted_at` | TIMESTAMPTZ | NULL |  |

#### `application_files`

Какие файлы приложены к заявке (ТЗ, методичка…). **Связи:** M:N `applications` ↔ `files`.

| Поле | Тип PostgreSQL | Ограничения | Описание |
|------|----------------|-------------|----------|
| `id` | UUID | PK |  |
| `application_id` | UUID | FK → applications |  |
| `file_id` | UUID | FK → files |  |
| `file_type` | VARCHAR(30) | NOT NULL |  |
| `created_at` | TIMESTAMPTZ | NOT NULL |  |

#### `file_access_logs`

Кто и когда смотрел/скачивал файл. **Связи:** `file_id`, `user_id`; опционально `order_id → orders`.

| Поле | Тип PostgreSQL | Ограничения | Описание |
|------|----------------|-------------|----------|
| `id` | UUID | PK |  |
| `file_id` | UUID | FK → files |  |
| `user_id` | UUID | FK → users |  |
| `order_id` | UUID | FK → orders | NULL |
| `action` | VARCHAR(30) | NOT NULL | view | download |
| `created_at` | TIMESTAMPTZ | NOT NULL |  |


## Раздел 4. Заказы

#### `orders`

Договор после convert; один заказ на заявку (UNIQUE `application_id`). **Связи:** центр: платежи, офферы, работы, snapshot.

| Поле | Тип PostgreSQL | Ограничения | Описание |
|------|----------------|-------------|----------|
| `id` | UUID | PK |  |
| `display_number` | VARCHAR(40) | UNIQUE |  |
| `application_id` | UUID | FK → applications, UNIQUE |  |
| `customer_id` | UUID | FK → users |  |
| `quote_id` | UUID | FK → quotes |  |
| `status` | VARCHAR(40) | NOT NULL |  |
| `executor_id` | UUID | FK → users, NULL | денорм. |
| `total_amount` | BIGINT | NOT NULL | коп. |
| `paid_amount` | BIGINT | NOT NULL | коп. |
| `deadline_customer` | TIMESTAMPTZ | NULL |  |
| `deadline_executor` | TIMESTAMPTZ | NULL |  |
| `is_disputed` | BOOLEAN | NOT NULL |  |
| `is_overdue` | BOOLEAN | NOT NULL |  |
| `block_delivery` | BOOLEAN | NOT NULL |  |
| `created_at` | TIMESTAMPTZ | NOT NULL |  |
| `updated_at` | TIMESTAMPTZ | NOT NULL |  |

#### `order_status_history`

Журнал статусов заказа (INSERT-only). **Связи:** `order_id → orders`, `changed_by → users`.

| Поле | Тип PostgreSQL | Ограничения | Описание |
|------|----------------|-------------|----------|
| `id` | UUID | PK |  |
| `order_id` | UUID | FK → orders |  |
| `old_status` | VARCHAR(40) | NOT NULL |  |
| `new_status` | VARCHAR(40) | NOT NULL |  |
| `changed_by` | UUID | FK → users | NULL |
| `source` | VARCHAR(30) | NOT NULL |  |
| `reason` | TEXT | NULL |  |
| `created_at` | TIMESTAMPTZ | NOT NULL |  |

#### `order_items`

Строки заказа (лабы до `max_positions`). **Связи:** `order_id → orders`, `work_type_id`, `discipline_id`.

| Поле | Тип PostgreSQL | Ограничения | Описание |
|------|----------------|-------------|----------|
| `id` | UUID | PK |  |
| `order_id` | UUID | FK → orders |  |
| `work_type_id` | UUID | FK → work_types |  |
| `discipline_id` | UUID | FK → disciplines | NULL |
| `title` | TEXT | NOT NULL |  |
| `difficulty_level` | SMALLINT | NOT NULL |  |
| `price` | BIGINT | NOT NULL |  |
| `executor_payout` | BIGINT | NOT NULL |  |
| `status` | VARCHAR(40) | NOT NULL |  |
| `deadline` | TIMESTAMPTZ | NULL |  |

#### `order_parts`

Этапы оплаты/сдачи (диплом, ВАК): части графика. **Связи:** `order_id → orders`; `payments.order_part_id`.

| Поле | Тип PostgreSQL | Ограничения | Описание |
|------|----------------|-------------|----------|
| `id` | UUID | PK |  |
| `order_id` | UUID | FK → orders |  |
| `part_number` | INTEGER | NOT NULL |  |
| `title` | VARCHAR(255) | NOT NULL |  |
| `amount` | BIGINT | NOT NULL |  |
| `status` | VARCHAR(40) | NOT NULL |  |
| `deadline` | TIMESTAMPTZ | NULL |  |
| `accepted_at` | TIMESTAMPTZ | NULL |  |
| `closed_at` | TIMESTAMPTZ | NULL |  |


## Раздел 5. Финансы

#### `order_financial_snapshots`

Зафиксированные суммы после первого confirm (immutable). **Связи:** 1:1 `order_id → orders` UNIQUE.

| Поле | Тип PostgreSQL | Ограничения | Описание |
|------|----------------|-------------|----------|
| `id` | UUID | PK |  |
| `order_id` | UUID | FK → orders, UNIQUE |  |
| `base_price` | BIGINT | NOT NULL |  |
| `discount_amount` | BIGINT | NOT NULL |  |
| `final_price` | BIGINT | NOT NULL |  |
| `service_fee` | BIGINT | NOT NULL |  |
| `executor_payout` | BIGINT | NOT NULL |  |
| `additional_costs` | BIGINT | NOT NULL |  |
| `created_at` | TIMESTAMPTZ | NOT NULL | immutable |

#### `payment_schedules`

Версия графика платежей по заказу. **Связи:** `order_id → orders`; дочерние `payments.schedule_id`.

| Поле | Тип PostgreSQL | Ограничения | Описание |
|------|----------------|-------------|----------|
| `id` | UUID | PK |  |
| `order_id` | UUID | FK → orders |  |
| `version` | INTEGER | NOT NULL |  |
| `total_amount` | BIGINT | NOT NULL |  |
| `payments_count` | INTEGER | NOT NULL |  |
| `status` | VARCHAR(30) | NOT NULL |  |
| `accepted_by` | UUID | FK → users | NULL |
| `accepted_at` | TIMESTAMPTZ | NULL |  |
| `created_by` | UUID | FK → users |  |
| `created_at` | TIMESTAMPTZ | NOT NULL |  |

#### `payments`

Ожидаемый/подтверждённый платёж (П1, П2…). **Связи:** `order_id`, `schedule_id`, `order_part_id`; события в `payment_events`.

| Поле | Тип PostgreSQL | Ограничения | Описание |
|------|----------------|-------------|----------|
| `id` | UUID | PK |  |
| `order_id` | UUID | FK → orders |  |
| `order_part_id` | UUID | FK → order_parts | NULL |
| `schedule_id` | UUID | FK → payment_schedules | NULL |
| `sequence_number` | INTEGER | NOT NULL |  |
| `payment_code` | VARCHAR(10) | NULL | П1, П2 |
| `amount_due` | BIGINT | NOT NULL |  |
| `amount_confirmed` | BIGINT | NOT NULL |  |
| `status` | VARCHAR(30) | NOT NULL |  |
| `due_at` | TIMESTAMPTZ | NULL |  |
| `customer_reported_at` | TIMESTAMPTZ | NULL |  |
| `confirmed_by` | UUID | FK → users | NULL |
| `confirmed_at` | TIMESTAMPTZ | NULL |  |
| `idempotency_key` | VARCHAR(255) | UNIQUE | NULL |
| `created_at` | TIMESTAMPTZ | NOT NULL |  |

#### `payment_events`

Append-only лог смен статуса и сумм платежа. **Связи:** `payment_id → payments`, `created_by → users`.

| Поле | Тип PostgreSQL | Ограничения | Описание |
|------|----------------|-------------|----------|
| `id` | UUID | PK |  |
| `payment_id` | UUID | FK → payments |  |
| `event_type` | VARCHAR(40) | NOT NULL |  |
| `old_status` | VARCHAR(30) | NULL |  |
| `new_status` | VARCHAR(30) | NULL |  |
| `amount` | BIGINT | NULL |  |
| `comment` | TEXT | NULL |  |
| `created_by` | UUID | FK → users | NULL |
| `created_at` | TIMESTAMPTZ | NOT NULL |  |

#### `discount_applications`

Факт скидки на этапе заявки или заказа. **Связи:** `application_id` и/или `order_id`, `applied_by → users`.

| Поле | Тип PostgreSQL | Ограничения | Описание |
|------|----------------|-------------|----------|
| `id` | UUID | PK |  |
| `application_id` | UUID | FK → applications | NULL |
| `order_id` | UUID | FK → orders | NULL |
| `reason_code` | VARCHAR(50) | NOT NULL |  |
| `percent` | SMALLINT | NOT NULL | ≤ 5 |
| `applied_by` | UUID | FK → users |  |
| `created_at` | TIMESTAMPTZ | NOT NULL |  |

#### `executor_payouts`

Начисление исполнителю после закрытия заказа. **Связи:** `order_id`, `executor_id`; входит в `payout_batch_items`.

| Поле | Тип PostgreSQL | Ограничения | Описание |
|------|----------------|-------------|----------|
| `id` | UUID | PK |  |
| `order_id` | UUID | FK → orders |  |
| `executor_id` | UUID | FK → users |  |
| `amount` | BIGINT | NOT NULL |  |
| `status` | VARCHAR(30) | NOT NULL |  |
| `created_at` | TIMESTAMPTZ | NOT NULL |  |

#### `payout_batches`

Реестр массовой выплаты (подтверждает суперuser). **Связи:** строки через `payout_batch_items`.

| Поле | Тип PostgreSQL | Ограничения | Описание |
|------|----------------|-------------|----------|
| `id` | UUID | PK |  |
| `status` | VARCHAR(30) | NOT NULL |  |
| `total_amount` | BIGINT | NOT NULL |  |
| `approved_by` | UUID | FK → users | NULL |
| `confirmed_by` | UUID | FK → users | NULL |
| `confirmed_at` | TIMESTAMPTZ | NULL |  |
| `created_at` | TIMESTAMPTZ | NOT NULL |  |

#### `payout_batch_items`

Связь выплаты с пакетом. **Связи:** `batch_id → payout_batches`, `payout_id → executor_payouts` UNIQUE.

| Поле | Тип PostgreSQL | Ограничения | Описание |
|------|----------------|-------------|----------|
| `id` | UUID | PK |  |
| `batch_id` | UUID | FK → payout_batches |  |
| `payout_id` | UUID | FK → executor_payouts, UNIQUE |  |


## Раздел 6. Исполнение

#### `executor_offers`

Приглашение исполнителю откликнуться на заказ. **Связи:** `order_id`, `executor_id → users`; может породить `order_assignments.offer_id`.

| Поле | Тип PostgreSQL | Ограничения | Описание |
|------|----------------|-------------|----------|
| `id` | UUID | PK |  |
| `order_id` | UUID | FK → orders |  |
| `executor_id` | UUID | FK → users |  |
| `score` | NUMERIC(6,3) | NULL |  |
| `score_snapshot` | JSONB | NULL |  |
| `status` | VARCHAR(30) | NOT NULL |  |
| `offered_at` | TIMESTAMPTZ | NOT NULL |  |
| `response_deadline` | TIMESTAMPTZ | NOT NULL |  |
| `responded_at` | TIMESTAMPTZ | NULL |  |
| `reject_reason` | TEXT | NULL |  |

#### `order_assignments`

Кто сейчас ведёт заказ; один активный на заказ (partial UNIQUE). **Связи:** `order_id`, `executor_id`, `offer_id`.

| Поле | Тип PostgreSQL | Ограничения | Описание |
|------|----------------|-------------|----------|
| `id` | UUID | PK |  |
| `order_id` | UUID | FK → orders |  |
| `executor_id` | UUID | FK → users |  |
| `offer_id` | UUID | FK → executor_offers | NULL |
| `assignment_type` | VARCHAR(30) | NOT NULL |  |
| `assigned_by` | UUID | FK → users | NULL |
| `reason` | TEXT | NULL |  |
| `status` | VARCHAR(30) | NOT NULL |  |
| `started_at` | TIMESTAMPTZ | NOT NULL |  |
| `ended_at` | TIMESTAMPTZ | NULL |  |
| — | — | **UNIQUE (order_id) WHERE status='active'** | partial |

#### `work_files`

Версии сданной работы (связь заказ ↔ файл). **Связи:** `order_id`, `order_part_id` при дипломе, `file_id → files`, `executor_id`.

| Поле | Тип PostgreSQL | Ограничения | Описание |
|------|----------------|-------------|----------|
| `id` | UUID | PK |  |
| `order_id` | UUID | FK → orders |  |
| `order_part_id` | UUID | FK → order_parts | NULL если не по частям |
| `file_id` | UUID | FK → files |  |
| `executor_id` | UUID | FK → users |  |
| `version` | INTEGER | NOT NULL |  |
| `comment` | TEXT | NULL |  |
| `status` | VARCHAR(30) | NOT NULL |  |
| `submitted_at` | TIMESTAMPTZ | NOT NULL |  |
| — | — | **UNIQUE (order_id, version) OR (order_part_id, version)** | см. §5.10 |

#### `quality_checks`

Решение менеджера по версии работы. **Связи:** `work_file_id → work_files`, `manager_id → users`.

| Поле | Тип PostgreSQL | Ограничения | Описание |
|------|----------------|-------------|----------|
| `id` | UUID | PK |  |
| `work_file_id` | UUID | FK → work_files |  |
| `manager_id` | UUID | FK → users |  |
| `decision` | VARCHAR(30) | NOT NULL |  |
| `checklist_json` | JSONB | NULL |  |
| `comment` | TEXT | NULL |  |
| `checked_at` | TIMESTAMPTZ | NOT NULL |  |

#### `plagiarism_checks`

Проверка оригинальности и стоимость. **Связи:** `order_id`, `work_file_id`, `report_file_id → files`.

| Поле | Тип PostgreSQL | Ограничения | Описание |
|------|----------------|-------------|----------|
| `id` | UUID | PK |  |
| `order_id` | UUID | FK → orders |  |
| `work_file_id` | UUID | FK → work_files |  |
| `originality_percent` | NUMERIC(5,2) | NULL |  |
| `report_file_id` | UUID | FK → files | NULL |
| `cost` | BIGINT | NOT NULL |  |
| `status` | VARCHAR(30) | NOT NULL |  |
| `checked_by` | UUID | FK → users | NULL |
| `checked_at` | TIMESTAMPTZ | NULL |  |

#### `revisions`

Доработка: брак или платное редактирование. **Связи:** `order_id`, опционально `order_part_id`, исполнитель.

| Поле | Тип PostgreSQL | Ограничения | Описание |
|------|----------------|-------------|----------|
| `id` | UUID | PK |  |
| `order_id` | UUID | FK → orders |  |
| `order_part_id` | UUID | FK → order_parts | NULL |
| `revision_type` | VARCHAR(30) | NOT NULL |  |
| `description` | TEXT | NOT NULL |  |
| `status` | VARCHAR(30) | NOT NULL |  |
| `created_by` | UUID | FK → users |  |
| `assigned_executor_id` | UUID | FK → users | NULL |
| `deadline` | TIMESTAMPTZ | NULL |  |
| `completed_at` | TIMESTAMPTZ | NULL |  |
| `created_at` | TIMESTAMPTZ | NOT NULL |  |


## Раздел 7. Операции и аудит

#### `work_tasks`

Очередь задач менеджера (entity_type + entity_id). **Связи:** `assigned_manager_id → users`; события в `task_events`.

| Поле | Тип PostgreSQL | Ограничения | Описание |
|------|----------------|-------------|----------|
| `id` | UUID | PK |  |
| `task_type` | VARCHAR(40) | NOT NULL |  |
| `entity_type` | VARCHAR(30) | NOT NULL |  |
| `entity_id` | UUID | NOT NULL |  |
| `priority` | SMALLINT | NOT NULL |  |
| `status` | VARCHAR(30) | NOT NULL |  |
| `assigned_manager_id` | UUID | FK → users | NULL |
| `claimed_at` | TIMESTAMPTZ | NULL |  |
| `sla_deadline` | TIMESTAMPTZ | NULL |  |
| `completed_at` | TIMESTAMPTZ | NULL |  |
| `created_at` | TIMESTAMPTZ | NOT NULL |  |

#### `task_events`

История действий по задаче очереди. **Связи:** `task_id → work_tasks`, `actor_id → users`.

| Поле | Тип PostgreSQL | Ограничения | Описание |
|------|----------------|-------------|----------|
| `id` | UUID | PK |  |
| `task_id` | UUID | FK → work_tasks |  |
| `event_type` | VARCHAR(40) | NOT NULL |  |
| `actor_id` | UUID | FK → users | NULL |
| `details` | JSONB | NULL |  |
| `created_at` | TIMESTAMPTZ | NOT NULL |  |

#### `manager_shifts`

Смена менеджера (время ответственности). **Связи:** `manager_id`, `created_by → users`.

| Поле | Тип PostgreSQL | Ограничения | Описание |
|------|----------------|-------------|----------|
| `id` | UUID | PK |  |
| `manager_id` | UUID | FK → users |  |
| `starts_at` | TIMESTAMPTZ | NOT NULL |  |
| `ends_at` | TIMESTAMPTZ | NOT NULL |  |
| `status` | VARCHAR(20) | NOT NULL |  |
| `created_by` | UUID | FK → users |  |

#### `shift_handoffs`

Передача смены между менеджерами. **Связи:** `from/to_manager_id`, `shift_id → manager_shifts`.

| Поле | Тип PostgreSQL | Ограничения | Описание |
|------|----------------|-------------|----------|
| `id` | UUID | PK |  |
| `from_manager_id` | UUID | FK → users |  |
| `to_manager_id` | UUID | FK → users |  |
| `shift_id` | UUID | FK → manager_shifts | NULL |
| `created_at` | TIMESTAMPTZ | NOT NULL |  |

#### `shift_handoff_items`

Какие `work_tasks` переданы в handoff. **Связи:** `handoff_id`, `work_task_id`.

| Поле | Тип PostgreSQL | Ограничения | Описание |
|------|----------------|-------------|----------|
| `id` | UUID | PK |  |
| `handoff_id` | UUID | FK → shift_handoffs |  |
| `work_task_id` | UUID | FK → work_tasks |  |

#### `notification_outbox`

Transactional outbox: Telegram после COMMIT. **Связи:** логическая привязка `entity_type` + `entity_id` (часто `orders`).

| Поле | Тип PostgreSQL | Ограничения | Описание |
|------|----------------|-------------|----------|
| `id` | UUID | PK |  |
| `event_type` | VARCHAR(100) | NOT NULL |  |
| `entity_type` | VARCHAR(30) | NOT NULL |  |
| `entity_id` | UUID | NOT NULL |  |
| `payload` | JSONB | NOT NULL |  |
| `status` | VARCHAR(20) | NOT NULL |  |
| `attempts` | INTEGER | NOT NULL |  |
| `next_attempt_at` | TIMESTAMPTZ | NULL |  |
| `created_at` | TIMESTAMPTZ | NOT NULL |  |
| `sent_at` | TIMESTAMPTZ | NULL |  |

#### `idempotency_keys`

Защита повторных POST (confirm/accept/deliver). **Связи:** опционально `user_id → users`; UNIQUE `key`.

| Поле | Тип PostgreSQL | Ограничения | Описание |
|------|----------------|-------------|----------|
| `id` | UUID | PK |  |
| `key` | VARCHAR(255) | UNIQUE, NOT NULL |  |
| `user_id` | UUID | FK → users | NULL |
| `operation` | VARCHAR(100) | NOT NULL |  |
| `request_hash` | VARCHAR(64) | NOT NULL |  |
| `response_json` | JSONB | NULL |  |
| `created_at` | TIMESTAMPTZ | NOT NULL |  |
| `expires_at` | TIMESTAMPTZ | NOT NULL |  |

#### `audit_log`

Критические изменения сущностей (JSON old/new). **Связи:** `actor_id → users`; полиморф `entity_type` + `entity_id`.

| Поле | Тип PostgreSQL | Ограничения | Описание |
|------|----------------|-------------|----------|
| `id` | UUID | PK |  |
| `actor_id` | UUID | FK → users | NULL |
| `action` | VARCHAR(100) | NOT NULL |  |
| `entity_type` | VARCHAR(50) | NOT NULL |  |
| `entity_id` | UUID | NULL |  |
| `old_values` | JSONB | NULL |  |
| `new_values` | JSONB | NULL |  |
| `reason` | TEXT | NULL |  |
| `created_at` | TIMESTAMPTZ | NOT NULL |  |

#### `login_view_log`

Просмотр username заказчика/исполнителя менеджером. **Связи:** `viewer_id`, `target_user_id`, опционально `order_id`.

| Поле | Тип PostgreSQL | Ограничения | Описание |
|------|----------------|-------------|----------|
| `id` | UUID | PK |  |
| `viewer_id` | UUID | FK → users |  |
| `target_user_id` | UUID | FK → users |  |
| `order_id` | UUID | FK → orders | NULL |
| `created_at` | TIMESTAMPTZ | NOT NULL |  |

#### `system_settings`

Ключ–значение конфигурации (JSON). **Связи:** `updated_by → users`.

| Поле | Тип PostgreSQL | Ограничения | Описание |
|------|----------------|-------------|----------|
| `id` | UUID | PK |  |
| `key` | VARCHAR(100) | UNIQUE, NOT NULL |  |
| `value_json` | JSONB | NOT NULL |  |
| `updated_by` | UUID | FK → users | NULL |
| `updated_at` | TIMESTAMPTZ | NOT NULL |  |

#### `referrals`

Кто кого привёл в бот (реферальная пара). **Связи:** `referrer_id`, `referred_id → users` (referred UNIQUE).

| Поле | Тип PostgreSQL | Ограничения | Описание |
|------|----------------|-------------|----------|
| `id` | UUID | PK |  |
| `referrer_id` | UUID | FK → users |  |
| `referred_id` | UUID | FK → users, UNIQUE |  |
| `created_at` | TIMESTAMPTZ | NOT NULL |  |
