from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    bot_token: str = ""
    bot_username: str = ""
    developer_telegram_ids: str = ""
    """Explicit all-role access for development, ignored in production."""
    manager_telegram_ids: str = ""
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

    # Защита от флуда и Flood control Telegram (исходящие send_*)
    customer_max_attachments_per_album: int = 10
    application_max_draft_attachments: int = 10
    customer_max_sends_per_minute: int = 25
    customer_max_file_mb: int = 20
    customer_api_pace_ms: int = 50
    notification_max_attempts: int = Field(default=8, ge=1, le=100)
    """После исчерпания попыток задание уходит в Dead Letter Queue."""
    notification_max_backoff_seconds: int = Field(default=3600, ge=1, le=86400)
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
    redis_url: str = ""
    """FSM, temporary state and rate limits. Required in production; business data never lives here."""
    crm_service_keys_json: str = ""
    """JSON list of {kid, service, secret, scopes} for service-to-service calls. Never logged."""
    crm_api_base_url: str = ""
    """Required internal CRM API URL for Telegram polling. CRM workers execute handlers locally."""
    service_request_max_skew_seconds: int = Field(default=60, ge=5, le=600)
    crm_session_ttl_seconds: int = Field(default=900, ge=60, le=3600)

    @model_validator(mode="after")
    def _fail_closed_dev_bypass(self) -> "Settings":
        if self.forbid_insecure_defaults and not self.webapp_production:
            raise ValueError(
                "FORBID_INSECURE_DEFAULTS=1 requires WEBAPP_PRODUCTION=1: "
                "dev header impersonation must stay disabled in production."
            )
        if self.webapp_production:
            # Strict mode wins even if WEBAPP_DEV_BYPASS was accidentally left on.
            self.webapp_dev_bypass = False
        return self

    @property
    def dev_bypass_enabled(self) -> bool:
        """Dev header impersonation is allowed only outside strict production mode."""
        return self.webapp_dev_bypass and not self.webapp_production

    def developer_ids(self) -> set[int]:
        if self.webapp_production:
            return set()
        return {int(value.strip()) for value in self.developer_telegram_ids.split(",") if value.strip()}

    def _staff_ids(self, role: str, configured: str) -> set[int]:
        from bot.staff_registry import filter_revoked_ids, staff_ids_for_role

        candidates = staff_ids_for_role(role) | self.developer_ids()
        if not self.crm_staff_from_db:
            candidates |= {int(value.strip()) for value in configured.split(",") if value.strip()}
        return filter_revoked_ids(candidates, role)

    def ufs_admin_ids(self) -> set[int]:
        return self._staff_ids("ufs_admin", self.ufs_admin_telegram_ids)

    def manager_ids(self) -> set[int]:
        return self._staff_ids("manager", self.manager_telegram_ids)

    def executor_ids(self) -> set[int]:
        return self._staff_ids("executor", self.executor_telegram_ids)


settings = Settings()
