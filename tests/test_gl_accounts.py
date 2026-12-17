import pytest

from app.models import GlAccount
from app.models.enums import AuditEvent, InvoiceStatus, UserRole
from app.services.audit import invoice_events
from app.services.corrections import NotReviewable, has_corrected
from app.services.gl_accounts import UnknownGlAccount, list_gl_accounts, set_gl_account
from app.services.storage import FileStorage
from app.services.users import create_user
from tests.api_helpers import api_client
from tests.validation_helpers import add_invoice


@pytest.fixture
def clerk(db_session):
    return create_user(db_session, "clerk@genzs.example", "Mona", "password1", UserRole.CLERK)


@pytest.fixture
def accounts(db_session):
    rent = GlAccount(odoo_id=120, code="400200", name="Rent", account_type="expense")
    freight = GlAccount(odoo_id=121, code="400150", name="Freight", account_type="expense")
    db_session.add_all([rent, freight])
    db_session.flush()
    return {"rent": rent, "freight": freight}


@pytest.fixture
def invoice(db_session):
    return add_invoice(db_session, status=InvoiceStatus.NEEDS_REVIEW)


@pytest.fixture
def client(db_session, tmp_path, clerk):
    with api_client(db_session, FileStorage(tmp_path), []) as client:
        yield client.as_user(clerk)


def test_accounts_are_listed_by_code(db_session, accounts):
    assert [account.code for account in list_gl_accounts(db_session)] == ["400150", "400200"]


def test_setting_an_account_is_audited_with_old_and_new_codes(db_session, invoice, accounts, clerk):
    assert set_gl_account(db_session, invoice, accounts["rent"].id, clerk) is True
    assert set_gl_account(db_session, invoice, accounts["freight"].id, clerk) is True

    assert invoice.gl_account is accounts["freight"]
    events = [e for e in invoice_events(db_session, invoice.id)]
    assert [e.event for e in events] == [AuditEvent.GL_ACCOUNT_SET] * 2
    assert events[1].data == {"old": "400200", "new": "400150"}
    assert events[1].user_id == clerk.id


def test_setting_the_same_account_again_records_nothing(db_session, invoice, accounts, clerk):
    set_gl_account(db_session, invoice, accounts["rent"].id, clerk)

    assert set_gl_account(db_session, invoice, accounts["rent"].id, clerk) is False
    assert len(invoice_events(db_session, invoice.id)) == 1


def test_account_can_be_cleared(db_session, invoice, accounts, clerk):
    set_gl_account(db_session, invoice, accounts["rent"].id, clerk)

    set_gl_account(db_session, invoice, None, clerk)

    assert invoice.gl_account is None
    assert invoice_events(db_session, invoice.id)[-1].data == {"old": "400200", "new": None}


def test_choosing_an_account_is_not_a_correction(db_session, invoice, accounts, clerk):
    set_gl_account(db_session, invoice, accounts["rent"].id, clerk)

    assert has_corrected(db_session, invoice.id, clerk.id) is False


def test_unknown_account_is_refused(db_session, invoice, clerk):
    with pytest.raises(UnknownGlAccount):
        set_gl_account(db_session, invoice, 999_999, clerk)


@pytest.mark.parametrize(
    "status", [InvoiceStatus.APPROVED, InvoiceStatus.POSTED, InvoiceStatus.REJECTED]
)
def test_account_is_locked_once_decided(db_session, accounts, clerk, status):
    invoice = add_invoice(db_session, status=status)

    with pytest.raises(NotReviewable):
        set_gl_account(db_session, invoice, accounts["rent"].id, clerk)


def test_api_sets_the_account(client, invoice, accounts):
    response = client.put(
        f"/api/invoices/{invoice.id}/gl-account", json={"gl_account_id": accounts["rent"].id}
    )

    assert response.status_code == 200
    assert response.json()["gl_account"] == {
        "id": accounts["rent"].id,
        "code": "400200",
        "name": "Rent",
    }


def test_api_unknown_account_is_422(client, invoice):
    response = client.put(f"/api/invoices/{invoice.id}/gl-account", json={"gl_account_id": 5})

    assert response.status_code == 422


def test_api_decided_invoice_is_409(client, db_session, accounts):
    invoice = add_invoice(db_session, status=InvoiceStatus.APPROVED)

    response = client.put(
        f"/api/invoices/{invoice.id}/gl-account", json={"gl_account_id": accounts["rent"].id}
    )

    assert response.status_code == 409


def test_api_lists_accounts_for_any_user(client, accounts):
    body = client.get("/api/odoo/gl-accounts").json()

    assert [account["code"] for account in body] == ["400150", "400200"]
    assert body[0]["account_type"] == "expense"


def test_api_needs_a_login(client, invoice):
    client.as_user(None)

    assert client.get("/api/odoo/gl-accounts").status_code == 401
    assert (
        client.put(
            f"/api/invoices/{invoice.id}/gl-account", json={"gl_account_id": None}
        ).status_code
        == 401
    )
