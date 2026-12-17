import json
import logging

import httpx
import pytest
from pydantic import SecretStr

from app.clients.odoo import OdooClient, OdooError
from app.core.config import Settings
from scripts import seed_odoo
from scripts.seed_odoo import COMPANY_NAME, seed_company


class FakeOdoo:
    def __init__(self, company_id: int = 1, fail_write: bool = False) -> None:
        self.company_id = company_id
        self.fail_write = fail_write
        self.calls: list[tuple[str, dict]] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/json/2/")
        body = json.loads(request.content)
        self.calls.append((path, body))
        if path == "res.company/search_read":
            return httpx.Response(200, json=[{"id": self.company_id, "name": "My Company"}])
        if path == "res.company/write":
            if self.fail_write:
                return httpx.Response(403, json={"message": "Access Denied"})
            return httpx.Response(200, json=True)
        return httpx.Response(404, json={"message": f"unexpected {path}"})

    def client(self) -> OdooClient:
        transport = httpx.MockTransport(self.handler)
        return OdooClient(httpx.Client(base_url="http://odoo.test", transport=transport))


def test_company_name_is_genzs():
    assert COMPANY_NAME == "GenZ's"


def test_seed_company_looks_up_one_company():
    fake = FakeOdoo()

    seed_company(fake.client())

    path, body = fake.calls[0]
    assert path == "res.company/search_read"
    assert body["limit"] == 1


def test_seed_company_writes_new_name_to_found_company():
    fake = FakeOdoo(company_id=3)

    seed_company(fake.client())

    assert fake.calls[1] == ("res.company/write", {"ids": [3], "vals": {"name": "GenZ's"}})


def test_seed_company_returns_company_id():
    assert seed_company(FakeOdoo(company_id=3).client()) == 3


def test_seed_company_is_safe_to_run_twice():
    fake = FakeOdoo()
    client = fake.client()

    seed_company(client)
    seed_company(client)

    writes = [body for path, body in fake.calls if path == "res.company/write"]
    assert writes == [{"ids": [1], "vals": {"name": "GenZ's"}}] * 2


def test_seed_company_logs_rename(caplog):
    with caplog.at_level(logging.INFO, logger="scripts.seed_odoo"):
        seed_company(FakeOdoo().client())

    assert "Company 1 renamed to GenZ's" in caplog.text


def test_seed_company_raises_when_write_is_denied():
    with pytest.raises(OdooError, match="Access Denied"):
        seed_company(FakeOdoo(fail_write=True).client())


def make_settings(admin_key: str | None) -> Settings:
    return Settings(
        _env_file=None,
        database_url="postgresql+psycopg://user:pass@127.0.0.1:5434/app",
        odoo_url="http://odoo.test",
        odoo_db="company",
        odoo_api_key="bot-key",
        odoo_admin_api_key=admin_key,
    )


@pytest.fixture
def patched_main(monkeypatch):
    built_with: list[SecretStr | None] = []
    fake = FakeOdoo()

    def fake_build(api_key=None):
        built_with.append(api_key)
        return fake.client()

    monkeypatch.setattr(seed_odoo, "setup_logging", lambda: None)
    monkeypatch.setattr(seed_odoo, "build_odoo_client", fake_build)

    def run(admin_key: str | None):
        monkeypatch.setattr(seed_odoo, "get_settings", lambda: make_settings(admin_key))
        seed_odoo.main()

    return run, built_with, fake


def test_main_stops_when_admin_key_is_missing(patched_main):
    run, built_with, _ = patched_main

    with pytest.raises(SystemExit, match="ODOO_ADMIN_API_KEY is not set"):
        run(None)

    assert built_with == []


def test_main_builds_client_with_admin_key(patched_main):
    run, built_with, _ = patched_main

    run("admin-key")

    assert built_with[0].get_secret_value() == "admin-key"


def test_main_seeds_company(patched_main):
    run, _, fake = patched_main

    run("admin-key")

    assert ("res.company/write", {"ids": [1], "vals": {"name": "GenZ's"}}) in fake.calls
