# Развёртывание: reference, не готовый Compose

Целевой набор: backend/bot (существующий), file-service (API+worker либо две роли одного образа), postgres, S3 storage, clamav, reverse proxy. Перед запуском собрать Dockerfile по реальным зависимостям, согласовать лицензии и закрепить digest. Не публиковать внутренние порты. Пример концептуальной конфигурации ниже намеренно не обещает, что `docker compose up` работает без реализации сервиса.

```yaml
services:
  file-service:
    build: ./services/file_service
    user: '10001:10001'
    read_only: true
    cap_drop: [ALL]
    security_opt: ['no-new-privileges:true']
    pids_limit: 128
    mem_limit: 3g
    cpus: 2.0
    tmpfs:
      - /tmp:size=768m,mode=1777
    networks: [internal]
    environment:
      FILE_MAX_MIB: '100'
      HEAVY_WORKERS: '2'
      JOB_MEMORY_MIB: '1024'
      JOB_TIMEOUT_SEC: '120'
    secrets: [file_db_dsn, s3_credentials, internal_auth_key]
    restart: unless-stopped
networks:
  internal:
    internal: true
secrets:
  file_db_dsn:
    file: ./secrets/file_db_dsn
  s3_credentials:
    file: ./secrets/s3_credentials
  internal_auth_key:
    file: ./secrets/internal_auth_key
```

Пример содержит только файловый сервис; остальные сервисы, proxy, сети, healthcheck, volumes, DB/S3 permissions и secrets добавить после реализации. API container должен обращаться к DB/S3/AV по сети, поэтому для недоверенного converter требуется отдельный sandbox/network namespace без исходящих соединений, не только Docker `internal`. Не передавать секреты дочерним процессам; ограничить writable path per job, запретить макросы, использовать аргументы subprocess без shell. Для LO: уникальный профиль `-env:UserInstallation=file:///...`, `--headless --convert-to pdf --outdir ...`, строгий timeout и проверка результата. Это пример параметров, не проверенная команда для всех форматов. Установить шрифты с разрешёнными лицензиями, фиксировать версии и проверять fidelity. FFmpeg ограничить protocols, duration, resolution, threads; не разрешать network URL. Антивирусные сигнатуры обновлять контролируемым каналом, отслеживать давность. Отдельно ограничить tmp disk, archive expansion и объём S3.

Лимиты проверить на VPS. 2 worker × 1 GiB не означает 2 GiB на весь стек. PostgreSQL, S3, AV, API, ОС, кэш и конвертация имеют собственные расходы. Начать с 1 heavy slot при ограниченной RAM. Метрики и алерты включить до production. CI: lint, unit, integration (DB/S3/AV), security fixtures, Playwright, build/scan image, миграция и restore rehearsal. Секреты не помещать в zip, git, Docker image или frontend. Резервное копирование и откат описаны в основном ТЗ.
