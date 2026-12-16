"""Only transport credentials and runtime options belong to this process."""
import json
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict
from .protocol import INGRESS_SCOPE


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    telegram_health_host: str = "127.0.0.1"
    telegram_health_port: int = 8788
    bot_token: str = ""
    crm_api_base_url: str = ""
    crm_service_keys_json: str = "[]"
    telegram_service_lock_path: Path = Path("data/telegram-service.lock")

    def ingress_key(self) -> dict:
        keys = json.loads(self.crm_service_keys_json)
        key = next((key for key in keys if key.get("service") == "telegram-service"
                    and INGRESS_SCOPE in key.get("scopes", [])), None)
        if key is None or len(key.get("secret", "").encode()) < 32:
            raise ValueError("Configure a telegram-service ingress key with a secret of at least 32 bytes")
        if not self.bot_token or not self.crm_api_base_url.startswith(("http://", "https://")):
            raise ValueError("BOT_TOKEN and CRM_API_BASE_URL are required")
        return key


settings = Settings()
