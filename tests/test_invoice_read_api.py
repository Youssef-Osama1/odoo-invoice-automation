from decimal import Decimal

import pytest

from app.models.enums import AuditEvent, InvoiceStatus, UserRole
from app.services.audit import record_event
from app.services.storage import FileStorage
from app.services.users import create_user
from app.services.validation.validate import validate_invoice
from tests.api_helpers import api_client
from tests.validation_helpers import TOLERANCES, add_invoice, add_order, add_vendor

PDF = b"%PDF-1.7\nVOID invoice\n%%EOF"


@pytest.fixture
def storage(tmp_path) -> FileStorage:
    return FileStorage(tmp_path / "invoices")


@pytest.fixture
def clerk(db_session):
    return create_user(db_session, "clerk@genzs.example", "Mona", "password1", UserRole.CLERK)


@pytest.fixture
def client(db_session, storage, clerk):
    with api_client(db_session, storage, []) as client:
        yield client.as_user(clerk)


@pytest.fixture
def order(db_session):
    return add_order(db_session, add_vendor(db_session), [{}])


@pytest.fixture
def validated(db_session, order, storage):
    stored = storage.save(PDF)
    invoice = add_invoice(db_session, file_hash=stored.file_hash, total=Decimal("1"))
    validate_invoice(db_session, invoice, TOLERANCES)
    return invoice


@pytest.mark.parametrize(
    "path", ["/api/invoices", "/api/invoices/1", "/api/invoices/1/file", "/api/invoices/1/audit"]
)
def test_every_invoice_route_needs_a_login(client, path):
    client.as_user(None)

    assert client.get(path).status_code == 401


def test_list_is_newest_first_with_exception_counts(client, db_session, validated):
    clean = add_invoice(db_session, file_hash="b" * 64, invoice_number="VOID-INV-1002")
    validate_invoice(db_session, clean, TOLERANCES)

    body = client.get("/api/invoices").json()

    assert body["total"] == 2
    assert [item["id"] for item in body["items"]] == [clean.id, validated.id]
    assert [item["exception_count"] for item in body["items"]] == [0, 1]
    first = body["items"][0]
    assert first["status"] == "pending_approval"
    assert first["vendor"] == {"id": clean.vendor_id, "name": "VOID"}
    assert first["invoice_number"] == "VOID-INV-1002"
    assert Decimal(first["total"]) == Decimal("21375")


def test_list_filters_by_status_and_pages(client, db_session):
    for digit in "abc":
        add_invoice(db_session, file_hash=digit * 64, status=InvoiceStatus.NEEDS_REVIEW)
    add_invoice(db_session, file_hash="d" * 64, status=InvoiceStatus.POSTED)

    body = client.get("/api/invoices", params={"status": "needs_review", "limit": 2}).json()
    rest = client.get(
        "/api/invoices", params={"status": "needs_review", "limit": 2, "offset": 2}
    ).json()

    assert body["total"] == 3
    assert len(body["items"]) == 2
    assert len(rest["items"]) == 1


@pytest.mark.parametrize("params", [{"status": "nope"}, {"limit": 0}, {"limit": 201}])
def test_list_rejects_bad_parameters(client, params):
    assert client.get("/api/invoices", params=params).status_code == 422


def test_detail_shows_fields_lines_po_and_exceptions(client, validated, order):
    body = client.get(f"/api/invoices/{validated.id}").json()

    assert body["status"] == "needs_review"
    assert body["vendor"] == {"id": order.vendor_id, "name": "VOID"}
    assert body["purchase_order"] == {
        "id": order.id,
        "name": "P00002",
        "vendor_ref": "VOID-SO-2001",
    }
    assert body["invoice_number"] == "VOID-INV-1001"
    [line] = body["lines"]
    assert line["position"] == 1
    assert line["po_line"]["description"] == "[HOOD-BSC] Basic Hoodie"
    assert Decimal(line["po_line"]["qty_received"]) == Decimal("25")
    assert body["exceptions"] == [
        {
            "type": "total_mismatch",
            "details": "Subtotal 18,750.00 + tax 2,625.00 = 21,375.00, total says 1.00",
            "line_position": None,
        }
    ]
    assert "markdown" not in body
    assert "file_path" not in body
    assert body["gl_account"] is None
    assert body["post_attempts"] == 0
    assert body["odoo_bill_id"] is None
    assert body["odoo_bill_name"] is None
    assert body["posted_at"] is None


def test_unknown_invoice_is_404(client):
    response = client.get("/api/invoices/999999")

    assert response.status_code == 404
    assert response.json() == {"detail": "Invoice not found"}


def test_file_is_served_inline_as_pdf(client, validated):
    response = client.get(f"/api/invoices/{validated.id}/file")

    assert response.status_code == 200
    assert response.content == PDF
    assert response.headers["content-type"] == "application/pdf"
    assert response.headers["content-disposition"].startswith("inline")


def test_missing_file_is_404(client, db_session):
    invoice = add_invoice(db_session, file_hash="e" * 64)

    response = client.get(f"/api/invoices/{invoice.id}/file")

    assert response.status_code == 404
    assert response.json() == {"detail": "Invoice file is missing"}


def test_audit_lists_events_with_their_user(client, db_session, validated, clerk):
    record_event(db_session, validated.id, AuditEvent.CORRECTED, clerk, field="total")

    body = client.get(f"/api/invoices/{validated.id}/audit").json()

    assert [entry["event"] for entry in body] == ["validated", "corrected"]
    assert body[0]["user"] is None
    assert body[1]["user"] == {"id": clerk.id, "name": "Mona"}
    assert body[1]["data"] == {"field": "total"}


def test_audit_of_unknown_invoice_is_404(client):
    assert client.get("/api/invoices/999999/audit").status_code == 404
