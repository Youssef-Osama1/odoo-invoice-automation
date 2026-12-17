from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.core.config import Settings, get_settings

REQUIRED_ENV = {
    "DATABASE_URL": "postgresql+psycopg://user:pass@127.0.0.1:5434/app",
    "TEST_DATABASE_URL": "postgresql+psycopg://user:pass@127.0.0.1:5434/app_test",
    "ODOO_URL": "http://odoo.example:8069",
    "ODOO_DB": "company",
    "ODOO_API_KEY": "odoo-key",
    "JWT_SECRET": "x" * 40,
}


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    monkeypatch.delenv("LOG_LEVEL", raising=False)
    monkeypatch.delenv("ODOO_ADMIN_API_KEY", raising=False)
    monkeypatch.delenv("STORAGE_DIR", raising=False)
    for key in ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "GOOGLE_REFRESH_TOKEN"):
        monkeypatch.delenv(key, raising=False)
    for key, value in REQUIRED_ENV.items():
        monkeypatch.setenv(key, value)


def test_log_level_defaults_to_info():
    assert Settings(_env_file=None).log_level == "INFO"


def test_env_var_overrides_default(monkeypatch):
    monkeypatch.setenv("LOG_LEVEL", "DEBUG")

    assert Settings(_env_file=None).log_level == "DEBUG"


def test_reads_values_from_env_file(tmp_path, monkeypatch):
    monkeypatch.delenv("DATABASE_URL")
    env_file = tmp_path / ".env"
    env_file.write_text("LOG_LEVEL=WARNING\nDATABASE_URL=postgresql+psycopg://a:b@127.0.0.1/x\n")

    settings = Settings(_env_file=env_file)

    assert settings.log_level == "WARNING"
    assert settings.database_url == "postgresql+psycopg://a:b@127.0.0.1/x"


def test_env_var_wins_over_env_file(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text("LOG_LEVEL=WARNING\n")
    monkeypatch.setenv("LOG_LEVEL", "ERROR")

    assert Settings(_env_file=env_file).log_level == "ERROR"


def test_unknown_keys_in_env_file_are_ignored(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("LOG_LEVEL=INFO\nSOMETHING_ELSE=1\n")

    assert Settings(_env_file=env_file).log_level == "INFO"


def test_reads_database_urls():
    settings = Settings(_env_file=None)

    assert settings.database_url == REQUIRED_ENV["DATABASE_URL"]
    assert settings.test_database_url == REQUIRED_ENV["TEST_DATABASE_URL"]


@pytest.mark.parametrize(
    "missing", ["DATABASE_URL", "ODOO_URL", "ODOO_DB", "ODOO_API_KEY", "JWT_SECRET"]
)
def test_missing_required_setting_fails_fast(monkeypatch, missing):
    monkeypatch.delenv(missing)

    with pytest.raises(ValidationError, match=missing.lower()):
        Settings(_env_file=None)


def test_reads_odoo_values():
    settings = Settings(_env_file=None)

    assert settings.odoo_url == REQUIRED_ENV["ODOO_URL"]
    assert settings.odoo_db == REQUIRED_ENV["ODOO_DB"]
    assert settings.odoo_api_key.get_secret_value() == "odoo-key"


def test_odoo_api_key_is_hidden_when_printed():
    settings = Settings(_env_file=None)
    printed = f"{settings!r} {settings} {settings.odoo_api_key}"

    assert "odoo-key" not in printed


def test_test_database_url_is_optional(monkeypatch):
    monkeypatch.delenv("TEST_DATABASE_URL")

    assert Settings(_env_file=None).test_database_url is None


def test_get_settings_returns_the_same_instance():
    get_settings.cache_clear()

    assert get_settings() is get_settings()

    get_settings.cache_clear()


def test_odoo_admin_api_key_is_optional():
    assert Settings(_env_file=None).odoo_admin_api_key is None


def test_reads_odoo_admin_api_key(monkeypatch):
    monkeypatch.setenv("ODOO_ADMIN_API_KEY", "admin-key")

    assert Settings(_env_file=None).odoo_admin_api_key.get_secret_value() == "admin-key"


def test_odoo_admin_api_key_is_hidden_when_printed(monkeypatch):
    monkeypatch.setenv("ODOO_ADMIN_API_KEY", "admin-key")
    settings = Settings(_env_file=None)
    printed = f"{settings!r} {settings} {settings.odoo_admin_api_key}"

    assert "admin-key" not in printed


def test_storage_dir_has_a_default():
    assert Settings(_env_file=None).storage_dir == Path("storage/invoices")


def test_storage_dir_can_be_set(monkeypatch):
    monkeypatch.setenv("STORAGE_DIR", "/data/invoices")

    assert Settings(_env_file=None).storage_dir == Path("/data/invoices")


def test_max_invoice_bytes_defaults_to_10_mb():
    assert Settings(_env_file=None).max_invoice_bytes == 10 * 1024 * 1024


def test_google_credentials_are_optional():
    settings = Settings(_env_file=None)

    assert settings.google_client_id is None
    assert settings.google_client_secret is None
    assert settings.google_refresh_token is None


def test_google_secrets_are_hidden_when_printed(monkeypatch):
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "client-secret")
    monkeypatch.setenv("GOOGLE_REFRESH_TOKEN", "refresh-token")
    settings = Settings(_env_file=None)
    printed = f"{settings!r} {settings}"

    assert "client-secret" not in printed
    assert "refresh-token" not in printed


def test_poll_interval_defaults_to_a_minute(monkeypatch):
    monkeypatch.delenv("POLL_INTERVAL_SECONDS", raising=False)

    assert Settings(_env_file=None).poll_interval_seconds == 60


def test_queue_settings_have_defaults(monkeypatch):
    for key in ("REDIS_URL", "STUCK_AFTER_MINUTES", "MAX_ATTEMPTS"):
        monkeypatch.delenv(key, raising=False)
    settings = Settings(_env_file=None)

    assert settings.redis_url == "redis://127.0.0.1:6379/0"
    assert settings.stuck_after_minutes == 10
    assert settings.max_attempts == 3


def test_max_invoice_pages_defaults_to_20(monkeypatch):
    monkeypatch.delenv("MAX_INVOICE_PAGES", raising=False)

    assert Settings(_env_file=None).max_invoice_pages == 20


def test_groq_settings(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("EXTRACTION_MODEL", raising=False)
    settings = Settings(_env_file=None)

    assert settings.groq_api_key is None
    assert settings.extraction_model == "openai/gpt-oss-120b"


def test_validation_tolerances_have_defaults():
    settings = Settings(_env_file=None)

    assert settings.price_tolerance_percent == Decimal("2")
    assert settings.amount_tolerance == Decimal("0.05")


def test_jwt_secret_is_hidden_and_must_be_long(monkeypatch):
    settings = Settings(_env_file=None)

    assert "x" * 40 not in repr(settings)
    assert settings.access_token_minutes == 480
    monkeypatch.setenv("JWT_SECRET", "short")
    with pytest.raises(ValidationError, match="jwt_secret"):
        Settings(_env_file=None)
