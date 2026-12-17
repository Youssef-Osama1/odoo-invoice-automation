import logging

import pytest

from app.services import odoo_sync
from app.services.odoo_sync import sync_all
from scripts import sync_odoo


class FakeSession:
    def __init__(self) -> None:
        self.commits = 0
        self.closed = False

    def __enter__(self) -> "FakeSession":
        return self

    def __exit__(self, *args) -> None:
        self.closed = True

    def commit(self) -> None:
        self.commits += 1


@pytest.fixture
def order(monkeypatch) -> list[str]:
    calls: list[str] = []
    for name, count in [("vendors", 8), ("purchase_orders", 6), ("gl_accounts", 94)]:

        def fake(odoo, session, name=name, count=count):
            calls.append(name)
            return count

        monkeypatch.setattr(odoo_sync, f"sync_{name}", fake)
    return calls


def test_sync_all_runs_vendors_then_orders_then_accounts(order):
    sync_all(object(), object())

    assert order == ["vendors", "purchase_orders", "gl_accounts"]


def test_sync_all_returns_counts(order):
    assert sync_all(object(), object()) == {
        "vendors": 8,
        "purchase_orders": 6,
        "gl_accounts": 94,
    }


@pytest.fixture
def patched_script(monkeypatch):
    session = FakeSession()
    built_with = []

    def fake_build(api_key=None):
        built_with.append(api_key)
        return "odoo"

    monkeypatch.setattr(sync_odoo, "setup_logging", lambda: None)
    monkeypatch.setattr(sync_odoo, "build_odoo_client", fake_build)
    monkeypatch.setattr(sync_odoo, "SessionLocal", lambda: session)
    return session, built_with


def test_main_uses_the_bot_key(patched_script, monkeypatch):
    _, built_with = patched_script
    monkeypatch.setattr(sync_odoo, "sync_all", lambda odoo, session: {})

    sync_odoo.main()

    assert built_with == [None]


def test_main_commits_once_after_syncing(patched_script, monkeypatch):
    session, _ = patched_script
    seen = []
    monkeypatch.setattr(
        sync_odoo, "sync_all", lambda odoo, s: seen.append((odoo, s, s.commits)) or {}
    )

    sync_odoo.main()

    assert seen == [("odoo", session, 0)]
    assert session.commits == 1
    assert session.closed is True


def test_main_does_not_commit_when_sync_fails(patched_script, monkeypatch):
    session, _ = patched_script

    def failing(odoo, s):
        raise RuntimeError("Odoo is down")

    monkeypatch.setattr(sync_odoo, "sync_all", failing)

    with pytest.raises(RuntimeError, match="Odoo is down"):
        sync_odoo.main()

    assert session.commits == 0
    assert session.closed is True


def test_main_logs_counts(patched_script, monkeypatch, caplog):
    monkeypatch.setattr(sync_odoo, "sync_all", lambda odoo, s: {"vendors": 8})

    with caplog.at_level(logging.INFO, logger="scripts.sync_odoo"):
        sync_odoo.main()

    assert "Odoo sync done: {'vendors': 8}" in caplog.text
