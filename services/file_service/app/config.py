from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="UFS_", extra="ignore")

    database_url: str = "postgresql+psycopg://ufs:ufs@localhost:5433/ufs"
    internal_auth_key: str = "change-me-internal"
    s3_endpoint: str = "http://127.0.0.1:9000"
    s3_access_key: str = "ufs"
    s3_secret_key: str = "ufssecret"
    s3_bucket_originals: str = "ufs-originals"
    s3_bucket_quarantine: str = "ufs-quarantine"
    s3_bucket_derivatives: str = "ufs-derivatives"
    s3_region: str = "us-east-1"
    s3_addressing_style: str = "auto"
    s3_create_buckets: bool = True
    clamav_host: str = "clamav"
    clamav_port: int = 3310
    chunk_size_bytes: int = 5 * 1024 * 1024
    file_max_bytes: int = 100 * 1024 * 1024
    scope_quota_bytes: int = 2 * 1024 * 1024 * 1024
    upload_expiry_hours: int = 24
    heavy_workers: int = 2
    job_timeout_sec: int = 120
    job_heartbeat_sec: int = 30
    upload_spool_bytes: int = 32 * 1024 * 1024
    max_scan_inline_bytes: int = 64 * 1024 * 1024
    run_worker: bool = True
    worker_poll_sec: float = 1.0
    ready_requires_clamav: bool = False
    forbid_insecure_defaults: bool = False
    backup_offsite_bucket: str = ""


settings = Settings()
