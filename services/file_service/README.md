# Universal File Service

Отдельный микросервис обработки файлов для CRM `telegram_bot`.

- Спецификация: `../../Universal_File_Service_V1/docs/TECHNICAL_SPEC.md`
- Контракт API: `../../Universal_File_Service_V1/docs/API_CONTRACT.md`
- Интеграция с ботом: `../../docs/UFS_INTEGRATION.md`

## Запуск

```bash
export UFS_INTERNAL_AUTH_KEY=dev-internal-key
docker compose -f ../../docker-compose.ufs.yml up -d --build
curl -H "X-File-Service-Token: $UFS_INTERNAL_AUTH_KEY" http://127.0.0.1:8090/internal/v1/health/live
```

Локально без Docker (нужны PostgreSQL, MinIO, ClamAV):

```bash
pip install -r requirements.txt
export UFS_DATABASE_URL=postgresql+psycopg://ufs:ufs@localhost:5433/ufs
uvicorn app.main:app --app-dir services/file_service --host 0.0.0.0 --port 8090
```