import pytest

from app.models.enums import ExceptionType, InvoiceStatus
from app.services.validation.duplicates import check_duplicates, invoice_number_key
from app.services.validation.findings import Finding
from tests.validation_helpers import add_invoice, add_vendor


@pytest.fixture
def void(db_session):
    return add_vendor(db_session)


def add(db_session, vendor, number, digit, status=InvoiceStatus.PENDING_APPROVAL):
    return add_invoice(
        db_session, vendor=vendor, invoice_number=number, file_hash=digit * 64, status=status
    )


@pytest.mark.parametrize(
    "number", ["VOID-INV-1001", "void inv 1001", "VOID/INV.1001", "voidinv1001"]
)
def test_invoice_number_key_ignores_spaces_dashes_and_case(number):
    assert invoice_number_key(number) == "voidinv1001"


def test_new_invoice_has_no_duplicate(db_session, void):
    invoice = add(db_session, void, "VOID-INV-1001", "a")

    assert check_duplicates(db_session, invoice) == []


def test_same_vendor_and_number_is_a_duplicate(db_session, void):
    first = add(db_session, void, "VOID-INV-1001", "a")
    second = add(db_session, void, "void inv 1001", "b", InvoiceStatus.VALIDATING)

    assert check_duplicates(db_session, second) == [
        Finding(
            ExceptionType.DUPLICATE,
            f"Same vendor and number as invoice {first.id} (VOID-INV-1001, pending_approval)",
        )
    ]


def test_same_number_from_another_vendor_is_not_a_duplicate(db_session, void):
    other_vendor = add_vendor(db_session, odoo_id=9, name="KYMA", tax_id="000100404")
    add(db_session, other_vendor, "VOID-INV-1001", "a")
    invoice = add(db_session, void, "VOID-INV-1001", "b")

    assert check_duplicates(db_session, invoice) == []


@pytest.mark.parametrize("status", [InvoiceStatus.REJECTED, InvoiceStatus.FAILED])
def test_rejected_or_failed_invoices_do_not_count(db_session, void, status):
    add(db_session, void, "VOID-INV-1001", "a", status)
    invoice = add(db_session, void, "VOID-INV-1001", "b")

    assert check_duplicates(db_session, invoice) == []


def test_posted_invoice_counts(db_session, void):
    add(db_session, void, "VOID-INV-1001", "a", InvoiceStatus.POSTED)
    invoice = add(db_session, void, "VOID-INV-1001", "b")

    assert len(check_duplicates(db_session, invoice)) == 1


def test_without_vendor_or_number_there_is_nothing_to_check(db_session, void):
    add(db_session, void, "VOID-INV-1001", "a")
    no_vendor = add(db_session, None, "VOID-INV-1001", "b")
    no_number = add(db_session, void, None, "c")

    assert check_duplicates(db_session, no_vendor) == []
    assert check_duplicates(db_session, no_number) == []
