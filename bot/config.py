from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    bot_token: str = ""
    bot_username: str = ""
    developer_telegram_ids: str = ""
    """Explicit all-role access for development, ignored in production."""
    manager_telegram_ids: str = ""
    manager_shift_start_grace_minutes: int = Field(default=15, ge=1, le=1440)
    executor_telegram_ids: str = ""
    allow_self_assignment: bool = False
    webapp_host: str = "127.0.0.1"
    webapp_port: int = 8787
    webapp_public_url: str = ""
    """Поднимать HTTP API и статику Mini App (даже без публичного HTTPS)."""
    webapp_ngrok_auto: bool = False
    """Если 1: при старте брать HTTPS URL с ngrok :4040 (ручной WEBAPP_PUBLIC_URL не нужен)."""
    webapp_listen: bool = True
    webapp_dev_bypass: bool = False
    """Прод: оставьте 0. Только локальная отладка в браузере без Telegram."""
    webapp_production: bool = False
    """1 = строгий режим: HTTPS WEBAPP_PUBLIC_URL, без dev-bypass, суженный CORS."""
    manager_forum_chat_id: str = ""

    # Защита от флуда и Flood control Telegram (исходящие send_*)
    customer_max_attachments_per_album: int = 10
    application_max_draft_attachments: int = 10
    customer_max_sends_per_minute: int = 25
    customer_max_file_mb: int = 20
    customer_api_pace_ms: int = 50
    # При форуме файлы только в тему; в личку менеджерам — если 1
    customer_mirror_files_to_manager_dm: bool = False
    """Шаблон реквизитов в панели менеджера (форма оплаты)."""
    payment_requisites_template: str = ""

    ufs_enabled: bool = False
    ufs_base_url: str = "http://127.0.0.1:8090"
    ufs_internal_auth_key: str = ""
    ufs_admin_telegram_ids: str = ""
    """Telegram IDs for administrator chat in manager workspace (fallback without CRM staff DB)."""
    admin_telegram_ids: str = ""
    superuser_telegram_id: str = ""
    owner_analytics_secret: str = ""
    """Separate HMAC key for pseudonymous visitor analytics. Never use BOT_TOKEN."""
    """When set, CRM outbox + command journal are mirrored to PostgreSQL (CRM-06/08)."""
    crm_database_url: str = ""
    """Mirror full store.json payload to CRM PostgreSQL on each save."""
    crm_use_pg_store: bool = False
    """When true with crm_use_pg_store, boot loads commercial state from PostgreSQL."""
    crm_store_primary: bool = False
    """Upsert applications/orders/tasks into normalized CRM tables on save."""
    crm_normalized_store: bool = False
    """Load manager/executor/admin IDs from CRM staff table when non-empty."""
    crm_staff_from_db: bool = False
    forbid_insecure_defaults: bool = False

    def developer_ids(self) -> set[int]:
        if self.webapp_production:
            return set()
        return {int(value.strip()) for value in self.developer_telegram_ids.split(",") if value.strip()}

    def ufs_admin_ids(self) -> set[int]:
        from bot.staff_registry import staff_ids_for_role

        db_ids = staff_ids_for_role("ufs_admin")
        if self.crm_staff_from_db:
            return db_ids | self.developer_ids()
        raw = (self.ufs_admin_telegram_ids or "").strip()
        if not raw:
            return self.developer_ids()
        return {int(x.strip()) for x in raw.split(",") if x.strip()} | self.developer_ids()

    def manager_ids(self) -> set[int]:
        from bot.staff_registry import staff_ids_for_role

        db_ids = staff_ids_for_role("manager")
        if self.crm_staff_from_db:
            return db_ids | self.developer_ids()
        if not self.manager_telegram_ids.strip():
            return self.developer_ids()
        return {int(x.strip()) for x in self.manager_telegram_ids.split(",") if x.strip()} | self.developer_ids()

    def executor_ids(self) -> set[int]:
        from bot.staff_registry import staff_ids_for_role

        db_ids = staff_ids_for_role("executor")
        if self.crm_staff_from_db:
            return db_ids | self.developer_ids()
        if not self.executor_telegram_ids.strip():
            return self.developer_ids()
        return {int(x.strip()) for x in self.executor_telegram_ids.split(",") if x.strip()} | self.developer_ids()

    def forum_chat_id(self) -> int | None:
        raw = (self.manager_forum_chat_id or "").strip()
        if not raw:
            return None
        try:
            return int(raw)
        except ValueError:
            return None


settings = Settings()
