import logging

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.models import GlAccount
from app.services.odoo_sync import EXPENSE_ACCOUNT_TYPES, sync_gl_accounts
from tests.odoo_fakes import InMemoryOdoo


def odoo_records() -> dict[str, list[dict]]:
    return {
        "account.account": [
            {
                "id": 88,
                "code": "400001",
                "name": "Cost of Goods Sold",
                "account_type": "expense_direct_cost",
            },
            {"id": 103, "code": "400016", "name": "Office Rent", "account_type": "expense"},
            {"id": 108, "code": "400021", "name": "Courrier", "account_type": "expense"},
            {"id": 5, "code": "100101", "name": "Bank", "account_type": "asset_cash"},
            {"id": 30, "code": "300001", "name": "Sales", "account_type": "income"},
        ]
    }


def accounts_by_code(session) -> dict[str, GlAccount]:
    return {account.code: account for account in session.scalars(select(GlAccount))}


def test_expense_account_types():
    assert EXPENSE_ACCOUNT_TYPES == ["expense", "expense_direct_cost"]


def test_sync_keeps_only_expense_accounts(db_session):
    count = sync_gl_accounts(InMemoryOdoo(odoo_records()).client(), db_session)

    assert count == 3
    assert set(accounts_by_code(db_session)) == {"400001", "400016", "400021"}


def test_sync_asks_odoo_only_for_expense_types(db_session):
    fake = InMemoryOdoo(odoo_records())

    sync_gl_accounts(fake.client(), db_session)

    path, body = fake.calls[0]
    assert path == "account.account/search_read"
    assert body["domain"] == [["account_type", "in", ["expense", "expense_direct_cost"]]]


def test_sync_copies_account_fields(db_session):
    sync_gl_accounts(InMemoryOdoo(odoo_records()).client(), db_session)

    rent = accounts_by_code(db_session)["400016"]
    assert rent.odoo_id == 103
    assert rent.name == "Office Rent"
    assert rent.account_type == "expense"


def test_sync_is_safe_to_run_twice(db_session):
    client = InMemoryOdoo(odoo_records()).client()

    sync_gl_accounts(client, db_session)
    first = {code: account.id for code, account in accounts_by_code(db_session).items()}
    sync_gl_accounts(client, db_session)

    assert {code: account.id for code, account in accounts_by_code(db_session).items()} == first


def test_sync_updates_renamed_account(db_session):
    records = odoo_records()
    sync_gl_accounts(InMemoryOdoo(records).client(), db_session)

    records["account.account"][2]["name"] = "Courier"
    sync_gl_accounts(InMemoryOdoo(records).client(), db_session)

    assert accounts_by_code(db_session)["400021"].name == "Courier"


def test_sync_does_not_commit(db_session, monkeypatch):
    commits = []
    monkeypatch.setattr(db_session, "commit", lambda: commits.append(True))

    sync_gl_accounts(InMemoryOdoo(odoo_records()).client(), db_session)

    assert commits == []


def test_sync_logs_count(db_session, caplog):
    with caplog.at_level(logging.INFO, logger="app.services.odoo_sync"):
        sync_gl_accounts(InMemoryOdoo(odoo_records()).client(), db_session)

    assert "Synced 3 GL accounts" in caplog.text


def test_gl_account_code_is_unique(db_session):
    db_session.add(GlAccount(odoo_id=1, code="400021", name="A", account_type="expense"))
    db_session.add(GlAccount(odoo_id=2, code="400021", name="B", account_type="expense"))

    with pytest.raises(IntegrityError):
        db_session.flush()


def test_gl_account_odoo_id_is_unique(db_session):
    db_session.add(GlAccount(odoo_id=1, code="400021", name="A", account_type="expense"))
    db_session.add(GlAccount(odoo_id=1, code="400022", name="B", account_type="expense"))

    with pytest.raises(IntegrityError):
        db_session.flush()
