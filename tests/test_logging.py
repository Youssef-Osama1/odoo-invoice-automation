import logging

import pytest

from app.core import logging as app_logging
from app.core.config import Settings


def make_settings(log_level: str) -> Settings:
    return Settings(
        _env_file=None,
        log_level=log_level,
        database_url="postgresql+psycopg://user:pass@127.0.0.1:5434/app",
        odoo_url="http://odoo.example:8069",
        odoo_db="company",
        odoo_api_key="odoo-key",
        jwt_secret="j" * 40,
    )


@pytest.fixture
def basic_config_calls(monkeypatch):
    calls = []
    monkeypatch.setattr(logging, "basicConfig", lambda **kwargs: calls.append(kwargs))
    return calls


def test_setup_logging_uses_level_from_settings(monkeypatch, basic_config_calls):
    monkeypatch.setattr(app_logging, "get_settings", lambda: make_settings("DEBUG"))

    app_logging.setup_logging()

    assert len(basic_config_calls) == 1
    assert basic_config_calls[0]["level"] == "DEBUG"


def test_setup_logging_format_has_time_level_and_logger_name(monkeypatch, basic_config_calls):
    monkeypatch.setattr(app_logging, "get_settings", lambda: make_settings("INFO"))

    app_logging.setup_logging()

    log_format = basic_config_calls[0]["format"]
    assert "%(asctime)s" in log_format
    assert "%(levelname)s" in log_format
    assert "%(name)s" in log_format


def test_setup_logging_quiets_httpx_request_logs(monkeypatch, basic_config_calls):
    monkeypatch.setattr(app_logging, "get_settings", lambda: make_settings("DEBUG"))
    httpx_logger = logging.getLogger("httpx")
    monkeypatch.setattr(httpx_logger, "level", logging.NOTSET)

    app_logging.setup_logging()

    assert httpx_logger.level == logging.WARNING
