from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict

from pydantic import SecretStr

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    log_level: str = "INFO"
    database_url: str
    test_database_url: str | None = None
    odoo_url: str
    odoo_db: str
    odoo_api_key: SecretStr


@lru_cache
def get_settings() -> Settings:
    return Settings()
