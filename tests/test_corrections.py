from decimal import Decimal

import pytest

from app.models.enums import AuditEvent, ExceptionType, InvoiceStatus, UserRole
from app.schemas.extraction import InvoiceCorrection
from app.services.audit import invoice_events
from app.services.corrections import NotReviewable, correct_invoice, has_corrected
from app.services.storage import FileStorage
from app.services.users import create_user
from app.services.validation.validate import record_extraction_failure, validate_invoice
from tests.api_helpers import api_client
from tests.validation_helpers import TOLERANCES, add_invoice, add_order, add_vendor

HOODIES = {
    "description": "[HOOD-BSC] Basic Hoodie",
    "quantity": "25",
    "unit_price": "750",
    "line_total": "18750",
}


@pytest.fixture
def clerk(db_session):
    return create_user(db_session, "clerk@genzs.example", "Mona", "password1", UserRole.CLERK)


@pytest.fixture
def order(db_session):
    return add_order(db_session, add_vendor(db_session), [{}])


@pytest.fixture
def wrong_total(db_session, order):
    invoice = add_invoice(db_session, total=Decimal("1"))
    validate_invoice(db_session, invoice, TOLERANCES)
    return invoice


@pytest.fixture
def client(db_session, tmp_path, clerk):
    with api_client(db_session, FileStorage(tmp_path), []) as client:
        yield client.as_user(clerk)


def correct(session, invoice, user, **values):
    return correct_invoice(
        session, invoice, InvoiceCorrection.model_validate(values), user, TOLERANCES
    )


def test_correction_fixes_the_field_and_validates_again(db_session, wrong_total, clerk):
    changes = correct(db_session, wrong_total, clerk, total="21,375.00")

    assert changes == [{"field": "total", "old": Decimal("1"), "new": Decimal("21375.00")}]
    assert wrong_total.total == Decimal("21375")
    assert wrong_total.status is InvoiceStatus.PENDING_APPROVAL
    assert wrong_total.exceptions == []


def test_correction_is_audited_with_old_and_new_values(db_session, wrong_total, clerk):
    correct(db_session, wrong_total, clerk, total="21375")

    entries = invoice_events(db_session, wrong_total.id)
    assert [entry.event for entry in entries] == [
        AuditEvent.VALIDATED,
        AuditEvent.CORRECTED,
        AuditEvent.VALIDATED,
    ]
    assert entries[1].user_id == clerk.id
    assert entries[1].data == {"changes": [{"field": "total", "old": "1", "new": "21375"}]}


def test_fields_not_sent_are_kept(db_session, wrong_total, clerk):
    correct(db_session, wrong_total, clerk, total="21375")

    assert wrong_total.invoice_number == "VOID-INV-1001"
    assert len(wrong_total.lines) == 1


def test_a_field_can_be_cleared(db_session, wrong_total, clerk):
    correct(db_session, wrong_total, clerk, invoice_number=None)

    assert wrong_total.invoice_number is None
    assert ExceptionType.MISSING_FIELDS in [e.type for e in wrong_total.exceptions]


def test_same_values_change_nothing(db_session, wrong_total, clerk):
    assert correct(db_session, wrong_total, clerk, total="1.00", lines=[HOODIES]) == []
    assert len(invoice_events(db_session, wrong_total.id)) == 1
    assert wrong_total.status is InvoiceStatus.NEEDS_REVIEW


def test_lines_are_replaced(db_session, order, clerk):
    invoice = add_invoice(db_session, lines=[])
    validate_invoice(db_session, invoice, TOLERANCES)

    changes = correct(db_session, invoice, clerk, lines=[HOODIES])

    assert [change["field"] for change in changes] == ["lines"]
    assert changes[0]["old"] == []
    assert [line.position for line in invoice.lines] == [1]
    assert invoice.lines[0].po_line_id == order.lines[0].id
    assert invoice.status is InvoiceStatus.PENDING_APPROVAL


def test_extraction_failed_invoice_can_be_typed_in_by_hand(db_session, order, clerk):
    invoice = add_invoice(db_session, lines=[], invoice_number=None, total=None)
    record_extraction_failure(db_session, invoice, "No text found")

    correct(
        db_session,
        invoice,
        clerk,
        invoice_number="VOID-INV-1001",
        total="21375",
        lines=[HOODIES],
    )

    assert invoice.status is InvoiceStatus.PENDING_APPROVAL


@pytest.mark.parametrize(
    "status", [InvoiceStatus.EXTRACTING, InvoiceStatus.APPROVED, InvoiceStatus.POSTED]
)
def test_only_invoices_under_review_can_be_corrected(db_session, clerk, status):
    invoice = add_invoice(db_session, status=status)

    with pytest.raises(NotReviewable, match=status.value):
        correct(db_session, invoice, clerk, total="5")


def test_has_corrected(db_session, wrong_total, clerk):
    manager = create_user(db_session, "boss@genzs.example", "Karim", "password1", UserRole.MANAGER)
    correct(db_session, wrong_total, clerk, total="21375")

    assert has_corrected(db_session, wrong_total.id, clerk.id)
    assert not has_corrected(db_session, wrong_total.id, manager.id)


def test_patch_endpoint(client, wrong_total):
    response = client.patch(f"/api/invoices/{wrong_total.id}", json={"total": "21375"})

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "pending_approval"
    assert body["exceptions"] == []


def test_patch_rejects_unknown_fields(client, wrong_total):
    response = client.patch(f"/api/invoices/{wrong_total.id}", json={"status": "approved"})

    assert response.status_code == 422


def test_patch_rejects_bad_values(client, wrong_total):
    response = client.patch(f"/api/invoices/{wrong_total.id}", json={"invoice_date": "soon"})

    assert response.status_code == 422


def test_patch_on_a_finished_invoice_is_409(client, db_session):
    invoice = add_invoice(db_session, status=InvoiceStatus.POSTED)

    response = client.patch(f"/api/invoices/{invoice.id}", json={"total": "5"})

    assert response.status_code == 409
    assert response.json() == {"detail": "An invoice in status posted cannot be corrected"}


def test_patch_needs_a_login(client, wrong_total):
    client.as_user(None)

    assert client.patch(f"/api/invoices/{wrong_total.id}", json={}).status_code == 401
