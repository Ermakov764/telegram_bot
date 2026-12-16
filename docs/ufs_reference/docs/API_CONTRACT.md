# API contract — предлагаемая версия v1

Gateway публичный `/api/manager/...` и отдельные customer/executor routes; внутренний `/internal/v1`. Авторизация на каждом endpoint; внутренний сервис не доступен из браузера. Все path IDs UUID, legacy ID разрешается gateway. JSON timestamps UTC ISO8601. Пагинация cursor, max limit 100. Mutations с Idempotency-Key scoped actor+operation+body hash, conflict 409 при повторе с другим body; business mutations с If-Match. Ниже проектный контракт, не существующие маршруты.

| Method + path (internal/v1) | Вход | Результат |
|---|---|---|
| POST /uploads | scope, name, size, source, optional file_id | 201 upload_id, expiry, chunk size, method |
| PUT /uploads/{id}/parts/{n} | bytes, checksum, content length | 200 part ETag |
| GET /uploads/{id} | — | state, received parts, expiry |
| POST /uploads/{id}/complete | parts, expected checksum | 202 version_id, scan job |
| DELETE /uploads/{id} | — | 204/409 if finalized |
| GET /files | scope, query, filter, cursor | items, next_cursor |
| GET /files/{id} | — | file + current version |
| GET /files/{id}/versions | cursor | versions |
| GET /versions/{id} | — | metadata, capabilities, security, lifecycle |
| GET /versions/{id}/original | Range, If-None-Match | stream 200/206/304/416 |
| POST /versions/{id}/derivatives | kind, params | 200 cached / 202 job_id |
| GET /versions/{id}/derivatives | — | states and descriptors |
| GET /derivatives/{id}/content | Range | authorized stream |
| GET /versions/{id}/sheets | — | sheet IDs/names/dimensions |
| GET /versions/{id}/sheets/{sheet}/cells | row,col,rows,cols | bounded typed cells + cached value/formula text |
| GET /versions/{id}/archive/entries | parent_id, cursor | safe entry IDs/names/types |
| POST /versions/{id}/archive/entries/{entry}/extract | — | 202 job, scanned child descriptor |
| POST /versions/{id}/trash | expected lifecycle version | 200 state |
| POST /versions/{id}/restore | expected lifecycle version | 200 state |
| POST /links | scope, permissions, expiry, quota | 201 link_id, one-time token |
| DELETE /links/{id} | — | 204 revoke |
| POST /manifests | ordered version ids/display names, business_ref | 201 immutable manifest_id/hash |
| GET /manifests/{id} | — | exact items |
| POST /manifests/{id}/zip | options | 202 job or cached derivative |
| POST /diff | version_a, version_b, kind | 202 job |
| GET /search | scope, query, mode, cursor | authorized metadata/text hits |
| GET /jobs/{id} | — | state, progress, attempts, error code |
| GET /admin/jobs | filters, cursor | technical metadata, no content |
| POST /admin/jobs/{id}/retry | reason | 202 job |
| POST /admin/jobs/{id}/cancel | reason | 200/409 |
| POST /admin/jobs/{id}/priority | priority, reason | 200 |
| GET /admin/health | — | handler status, queue, usage |
| GET /admin/policies | — | current config + version |
| PUT /admin/policies | validated changes, If-Match, reason | 200 config version |
| POST /admin/maintenance | kind, scope, dry_run | 202 job |
| GET /admin/audit | filter, cursor | redacted events |

### Version descriptor
```json
{
  "file_id":"a1c8b87d-52ca-4bfc-8bda-57dcd8fa6ee1",
  "version_id":"2d31c7f1-d6b1-42b8-a5b1-df3f75a3d4c0",
  "version_no":3,"name":"Расчёты.xlsx","size_bytes":428512,
  "detected_mime":"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
  "security_status":"clean","preview_status":"ready","lifecycle":"active",
  "preview_kind":"spreadsheet",
  "capabilities":{"preview":true,"download":true,"sheet_navigation":true,"search":true,"compare_versions":false},
  "permissions":{"preview":true,"download":true,"approve":false},
  "derivatives":[{"id":"opaque-id","kind":"sheet_index","state":"ready"}]
}
```
`permissions.approve` определяется gateway/business backend, а не File Service. Не возвращать storage keys, raw tokens, другие scope ids или внутренние пути. Отсутствие capability не является ошибкой. Для media использовать авторизованный поток/Range, для PDF.js запросы Range, для spreadsheet bounded slices (например 100×30, лимит ячеек). Текст постранично/по строкам, ограниченный Unicode. Archive entry IDs не пути файловой системы. HTTP caching private/no-store в зависимости от чувствительности; никогда shared cache оригиналов без ACL.

### Events
`file.upload.completed`, `file.scan.completed`, `file.scan.blocked`, `file.preview.ready`, `file.preview.failed`, `file.version.created`, `file.trash.changed`, `file.job.updated`, `file.link.revoked`, `file.manifest.created`.
```json
{"event_id":"uuid","scope_id":"uuid","aggregate_id":"uuid","sequence":12,"schema_version":1,"type":"file.preview.ready","occurred_at":"2026-12-09T12:00:00Z","correlation_id":"uuid","data":{"version_id":"uuid","kind":"pdf"}}
```
Outbox в одной транзакции с metadata, retry/ack; consumer at-least-once, dedup, scope filtering, cursor expiry→resync. UI обновляет только соответствующую версию, не закрывает редактор, не применяет устаревшие responses. При revoke очистить контент и selection немедленно после получения события и при каждом новом запросе проверять ACL.

### Errors
`FILE_NOT_FOUND`, `ACCESS_REVOKED`, `VERSION_CONFLICT`, `QUOTA_EXCEEDED`, `UPLOAD_EXPIRED`, `CHECKSUM_MISMATCH`, `UNSUPPORTED_FORMAT`, `PASSWORD_PROTECTED`, `SCAN_PENDING`, `SCAN_BLOCKED`, `SCAN_UNAVAILABLE`, `PREVIEW_PENDING`, `PREVIEW_TIMEOUT`, `ARCHIVE_LIMIT`, `JOB_CONFLICT`, `STORAGE_UNAVAILABLE`, `RATE_LIMITED`. 202 для pending, 409 conflict, 413 limits, 415 unsupported, 429 rate, 503 dependency. Error includes retryable and correlation_id. Не раскрывать наличие чужого файла.
