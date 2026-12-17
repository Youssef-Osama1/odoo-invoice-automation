import pytest

from app.core import tracing
from app.core.config import Settings


def make_settings(**overrides) -> Settings:
    values = {
        "database_url": "postgresql+psycopg://user:pass@127.0.0.1:5434/app",
        "odoo_url": "http://odoo.example:8069",
        "odoo_db": "company",
        "odoo_api_key": "odoo-key",
        "jwt_secret": "j" * 40,
    }
    return Settings(_env_file=None, **{**values, **overrides})


@pytest.fixture(autouse=True)
def reset_client(monkeypatch):
    monkeypatch.setattr(tracing, "_client", None)
    for key in ("LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY", "ENVIRONMENT"):
        monkeypatch.delenv(key, raising=False)


@pytest.fixture
def created(monkeypatch) -> list[dict]:
    calls: list[dict] = []

    class FakeLangfuse:
        def __init__(self, **kwargs) -> None:
            calls.append(kwargs)

        def flush(self) -> None:
            calls.append({"flushed": True})

    monkeypatch.setattr(tracing, "Langfuse", FakeLangfuse)
    monkeypatch.setattr(
        tracing.Agent, "instrument_all", lambda: calls.append({"instrumented": True})
    )
    return calls


def test_tracing_is_off_without_keys(created):
    assert tracing.setup_tracing(make_settings()) is None
    assert created == []


def test_tracing_is_off_with_only_one_key(created):
    assert tracing.setup_tracing(make_settings(langfuse_public_key="pk-lf-1")) is None
    assert created == []


def test_tracing_starts_langfuse_and_instruments_agents(created):
    settings = make_settings(langfuse_public_key="pk-lf-1", langfuse_secret_key="sk-lf-1")

    client = tracing.setup_tracing(settings)

    assert client is not None
    assert created == [
        {
            "public_key": "pk-lf-1",
            "secret_key": "sk-lf-1",
            "base_url": "https://cloud.langfuse.com",
            "environment": "development",
        },
        {"instrumented": True},
    ]


def test_environment_can_be_overridden(created):
    settings = make_settings(langfuse_public_key="pk", langfuse_secret_key="sk")

    tracing.setup_tracing(settings, environment="eval")

    assert created[0]["environment"] == "eval"


def test_tracing_is_set_up_once(created):
    settings = make_settings(langfuse_public_key="pk", langfuse_secret_key="sk")

    first = tracing.setup_tracing(settings)
    second = tracing.setup_tracing(settings)

    assert first is second
    assert len([call for call in created if "public_key" in call]) == 1


def test_flush_sends_pending_traces(created):
    tracing.setup_tracing(make_settings(langfuse_public_key="pk", langfuse_secret_key="sk"))

    tracing.flush_tracing()

    assert created[-1] == {"flushed": True}


def test_flush_without_tracing_does_nothing(created):
    tracing.flush_tracing()

    assert created == []
