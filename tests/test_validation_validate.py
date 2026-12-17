from decimal import Decimal

import pytest
from sqlalchemy import select

from app.models import Invoice, InvoiceException
from app.models.enums import ExceptionType, InvoiceStatus
from app.services.validation.findings import Finding
from app.services.validation.validate import decide, record_extraction_failure, validate_invoice
from tests.validation_helpers import TOLERANCES, add_invoice, add_order, add_vendor


@pytest.fixture
def order(db_session):
    return add_order(db_session, add_vendor(db_session), [{}])


def reload(session, invoice_id) -> Invoice:
    session.expire_all()
    return session.get(Invoice, invoice_id)


def test_decide():
    assert decide([]) is InvoiceStatus.PENDING_APPROVAL
    assert decide([Finding(ExceptionType.DUPLICATE, "x")]) is InvoiceStatus.NEEDS_REVIEW


def test_clean_invoice_goes_to_approval(db_session, order):
    invoice = add_invoice(db_session, status=InvoiceStatus.VALIDATING)

    assert validate_invoice(db_session, invoice, TOLERANCES) == []

    saved = reload(db_session, invoice.id)
    assert saved.status is InvoiceStatus.PENDING_APPROVAL
    assert saved.vendor_id == order.vendor_id
    assert saved.purchase_order_id == order.id
    assert saved.lines[0].po_line_id == order.lines[0].id
    assert saved.exceptions == []
    assert saved.validated_at is not None


def test_every_problem_is_stored_and_the_invoice_needs_review(db_session, order):
    invoice = add_invoice(
        db_session,
        status=InvoiceStatus.VALIDATING,
        total=Decimal("1"),
        lines=[
            {
                "description": "Basic Hoodie",
                "quantity": Decimal("30"),
                "unit_price": Decimal("855"),
                "line_total": Decimal("18750"),
            }
        ],
    )

    findings = validate_invoice(db_session, invoice, TOLERANCES)

    saved = reload(db_session, invoice.id)
    assert saved.status is InvoiceStatus.NEEDS_REVIEW
    assert [(e.type, e.line_position) for e in saved.exceptions] == [
        (finding.type, finding.line_position) for finding in findings
    ]
    assert {e.type for e in saved.exceptions} == {
        ExceptionType.TOTAL_MISMATCH,
        ExceptionType.PRICE_VARIANCE,
        ExceptionType.QUANTITY_VARIANCE,
    }


def test_unknown_vendor_skips_duplicate_and_po_checks(db_session, order):
    invoice = add_invoice(db_session, vendor_name="Nobody", vendor_tax_id=None)

    findings = validate_invoice(db_session, invoice, TOLERANCES)

    assert [finding.type for finding in findings] == [ExceptionType.UNKNOWN_VENDOR]
    assert invoice.purchase_order is None


def test_second_invoice_with_the_same_number_is_a_duplicate(db_session, order):
    first = add_invoice(db_session)
    validate_invoice(db_session, first, TOLERANCES)
    second = add_invoice(db_session, file_hash="b" * 64, invoice_number="void inv 1001")

    findings = validate_invoice(db_session, second, TOLERANCES)

    assert ExceptionType.DUPLICATE in [finding.type for finding in findings]


def test_validating_again_replaces_old_exceptions(db_session, order):
    invoice = add_invoice(db_session, total=Decimal("1"))
    validate_invoice(db_session, invoice, TOLERANCES)
    invoice.total = Decimal("21375")

    validate_invoice(db_session, invoice, TOLERANCES)

    saved = reload(db_session, invoice.id)
    assert saved.status is InvoiceStatus.PENDING_APPROVAL
    assert db_session.scalars(select(InvoiceException)).all() == []


def test_extraction_failure_needs_review(db_session):
    invoice = add_invoice(db_session, status=InvoiceStatus.EXTRACTING)

    record_extraction_failure(db_session, invoice, "No text found in the file")

    saved = reload(db_session, invoice.id)
    assert saved.status is InvoiceStatus.NEEDS_REVIEW
    assert [(e.type, e.details) for e in saved.exceptions] == [
        (ExceptionType.EXTRACTION_FAILED, "No text found in the file")
    ]
