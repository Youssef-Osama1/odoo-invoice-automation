from decimal import Decimal
from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    log_level: str = "INFO"
    database_url: str
    test_database_url: str | None = None
    eval_database_url: str | None = None
    odoo_url: str
    odoo_db: str
    odoo_api_key: SecretStr
    odoo_admin_api_key: SecretStr | None = None
    storage_dir: Path = Path("storage/invoices")
    max_invoice_bytes: int = 10 * 1024 * 1024
    google_client_id: str | None = None
    google_client_secret: SecretStr | None = None
    google_refresh_token: SecretStr | None = None
    poll_interval_seconds: int = 60
    redis_url: str = "redis://127.0.0.1:6379/0"
    stuck_after_minutes: int = 10
    max_attempts: int = 3
    max_invoice_pages: int = 20
    groq_api_key: SecretStr | None = None
    extraction_model: str = "openai/gpt-oss-120b"
    price_tolerance_percent: Decimal = Decimal("2")
    amount_tolerance: Decimal = Decimal("0.05")
    manager_approval_threshold: Decimal = Decimal("20000")
    jwt_secret: SecretStr = Field(min_length=32)
    access_token_minutes: int = 480
    langfuse_public_key: str | None = None
    langfuse_secret_key: SecretStr | None = None
    langfuse_base_url: str = "https://cloud.langfuse.com"
    environment: str = "development"


@lru_cache
def get_settings() -> Settings:
    return Settings()
