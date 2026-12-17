import pytest

from app.models.enums import InvoiceStatus, MatchPolicy, UserRole
from app.services.storage import FileStorage
from app.services.users import create_user
from tests.api_helpers import api_client
from tests.validation_helpers import add_invoice, add_order, add_vendor


@pytest.fixture
def clerk(db_session):
    return create_user(db_session, "clerk@genzs.example", "Mona", "password1", UserRole.CLERK)


@pytest.fixture
def client(db_session, tmp_path, clerk):
    with api_client(db_session, FileStorage(tmp_path), []) as client:
        yield client.as_user(clerk)


@pytest.mark.parametrize("path", ["/api/invoices/stats", "/api/vendors"])
def test_dashboard_routes_need_a_login(client, path):
    client.as_user(None)

    assert client.get(path).status_code == 401


def test_stats_count_every_status_with_zeros(client, db_session):
    add_invoice(db_session, file_hash="a" * 64, status=InvoiceStatus.NEEDS_REVIEW)
    add_invoice(db_session, file_hash="b" * 64, status=InvoiceStatus.NEEDS_REVIEW)
    add_invoice(db_session, file_hash="c" * 64, status=InvoiceStatus.POSTED)

    body = client.get("/api/invoices/stats").json()

    assert set(body) == {status.value for status in InvoiceStatus}
    assert body["needs_review"] == 2
    assert body["posted"] == 1
    assert body["received"] == 0


def test_stats_route_is_not_read_as_an_invoice_id(client):
    assert client.get("/api/invoices/stats").status_code == 200


def test_vendors_are_sorted_by_name_with_order_counts(client, db_session):
    void = add_vendor(db_session)
    add_order(db_session, void, [{}])
    add_vendor(
        db_session,
        odoo_id=20,
        name="Mall Management Co.",
        tax_id=None,
        match_policy=MatchPolicy.NONE,
        iban="EG380000000000000000000000001",
    )

    body = client.get("/api/vendors").json()

    assert [vendor["name"] for vendor in body] == ["Mall Management Co.", "VOID"]
    assert body[0]["match_policy"] == "none"
    assert body[0]["purchase_order_count"] == 0
    assert body[0]["iban"] == "EG380000000000000000000000001"
    assert body[1]["purchase_order_count"] == 1
    assert body[1]["tax_id"] == "000100202"


def test_vendors_list_is_empty_before_the_first_sync(client):
    assert client.get("/api/vendors").json() == []
