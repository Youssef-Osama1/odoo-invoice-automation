from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.models import AuditLog
from app.models.enums import AuditEvent, InvoiceSource, InvoiceStatus, UserRole
from app.services.audit import invoice_events, record_event
from app.services.intake import receive_invoice
from app.services.invoice_queue import fail_exhausted_invoices, fail_invoice
from app.services.storage import FileStorage
from app.services.users import create_user
from app.services.validation.validate import record_extraction_failure, validate_invoice
from tests.validation_helpers import TOLERANCES, add_invoice, add_order, add_vendor

PDF = b"%PDF-1.7\nVOID invoice\n%%EOF"


@pytest.fixture
def invoice(db_session):
    return add_invoice(db_session)


@pytest.fixture
def clerk(db_session):
    return create_user(db_session, "clerk@genzs.example", "Mona", "password1", UserRole.CLERK)


def events(session, invoice_id):
    return [(entry.event, entry.data) for entry in invoice_events(session, invoice_id)]


def test_audit_event_values():
    assert [event.value for event in AuditEvent] == [
        "received",
        "extracted",
        "extraction_failed",
        "validated",
        "failed",
        "corrected",
        "gl_account_set",
        "approved",
        "rejected",
        "posted",
        "post_retried",
    ]


def test_record_event_stores_user_and_json_safe_data(db_session, invoice, clerk):
    entry = record_event(
        db_session,
        invoice.id,
        AuditEvent.CORRECTED,
        clerk,
        field="total",
        old=Decimal("1.50"),
        new=Decimal("2"),
        when=date(2026, 12, 17),
    )

    db_session.expire_all()
    saved = db_session.get(AuditLog, entry.id)
    assert saved.user.email == "clerk@genzs.example"
    assert saved.data == {"field": "total", "old": "1.50", "new": "2", "when": "2026-12-17"}
    assert saved.created_at is not None


def test_system_events_have_no_user(db_session, invoice):
    assert record_event(db_session, invoice.id, AuditEvent.EXTRACTED).user_id is None


@pytest.mark.parametrize(
    "statement",
    ["UPDATE audit_log SET data = '{}'", "DELETE FROM audit_log", "TRUNCATE audit_log"],
)
def test_audit_log_is_append_only(db_session, invoice, statement):
    record_event(db_session, invoice.id, AuditEvent.EXTRACTED)

    with pytest.raises(DBAPIError, match="audit_log is append only"):
        with db_session.begin_nested():
            db_session.execute(text(statement))

    assert len(invoice_events(db_session, invoice.id)) == 1


def test_events_are_listed_in_order(db_session, invoice):
    record_event(db_session, invoice.id, AuditEvent.EXTRACTED)
    record_event(db_session, invoice.id, AuditEvent.VALIDATED)
    other = add_invoice(db_session, file_hash="b" * 64)
    record_event(db_session, other.id, AuditEvent.FAILED)

    assert [entry.event for entry in invoice_events(db_session, invoice.id)] == [
        AuditEvent.EXTRACTED,
        AuditEvent.VALIDATED,
    ]


def test_receiving_a_new_file_is_recorded_with_the_uploader(db_session, tmp_path, clerk):
    result = receive_invoice(
        db_session,
        FileStorage(tmp_path),
        PDF,
        "VOID.pdf",
        InvoiceSource.UPLOAD,
        1024,
        user=clerk,
    )

    [entry] = invoice_events(db_session, result.invoice.id)
    assert entry.event is AuditEvent.RECEIVED
    assert entry.user_id == clerk.id
    assert entry.data == {"source": "upload", "filename": "VOID.pdf", "sender_email": None}


def test_receiving_the_same_file_again_is_not_recorded(db_session, tmp_path):
    storage = FileStorage(tmp_path)
    first = receive_invoice(db_session, storage, PDF, "a.pdf", InvoiceSource.EMAIL, 1024)
    receive_invoice(db_session, storage, PDF, "b.pdf", InvoiceSource.EMAIL, 1024)

    assert len(invoice_events(db_session, first.invoice.id)) == 1


def test_validation_is_recorded_with_its_exceptions(db_session):
    add_order(db_session, add_vendor(db_session), [{}])
    invoice = add_invoice(db_session, total=Decimal("1"))

    validate_invoice(db_session, invoice, TOLERANCES)

    [(event, data)] = events(db_session, invoice.id)
    assert event is AuditEvent.VALIDATED
    assert data["status"] == "needs_review"
    assert [item["type"] for item in data["exceptions"]] == ["total_mismatch"]


def test_extraction_failure_is_recorded(db_session, invoice):
    record_extraction_failure(db_session, invoice, "No text found in the file")

    assert events(db_session, invoice.id) == [
        (AuditEvent.EXTRACTION_FAILED, {"reason": "No text found in the file"})
    ]


def test_failing_an_invoice_is_recorded_once(db_session):
    invoice = add_invoice(db_session, status=InvoiceStatus.EXTRACTING)
    db_session.commit()

    fail_invoice(db_session, invoice.id, "Stored file is missing")
    fail_invoice(db_session, invoice.id, "Stored file is missing")

    assert events(db_session, invoice.id) == [
        (AuditEvent.FAILED, {"error": "Stored file is missing"})
    ]


def test_giving_up_is_recorded(db_session):
    invoice = add_invoice(db_session, status=InvoiceStatus.EXTRACTING, attempts=3)
    db_session.execute(
        text("UPDATE invoices SET updated_at = now() - interval '1 hour' WHERE id = :id"),
        {"id": invoice.id},
    )

    assert fail_exhausted_invoices(db_session, timedelta(minutes=10), 3) == [invoice.id]
    assert events(db_session, invoice.id) == [
        (AuditEvent.FAILED, {"error": "Gave up after 3 attempts"})
    ]
