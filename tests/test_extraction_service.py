from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.models import Invoice, InvoiceLine
from app.models.enums import InvoiceSource
from app.schemas.extraction import ExtractedLine, InvoiceExtraction
from app.services.extraction import HEADER_FIELDS, save_extraction, save_markdown

EXTRACTION = InvoiceExtraction(
    vendor_name="VOID",
    vendor_tax_id="000100202",
    invoice_number="VOID-INV-1001",
    invoice_date=date(2026, 12, 17),
    due_date=date(2027, 1, 16),
    po_number="VOID-SO-2001",
    currency="EGP",
    subtotal=Decimal("21375"),
    tax_amount=Decimal("2992.5"),
    total=Decimal("24367.5"),
    iban="EG750000000000000000000100102",
    lines=[
        ExtractedLine(
            description="Heavyweight Hoodie",
            quantity=Decimal("25"),
            unit_price=Decimal("855.005"),
            line_total=Decimal("21375"),
        ),
        ExtractedLine(description="Shipping"),
    ],
)


@pytest.fixture
def invoice(db_session) -> Invoice:
    invoice = Invoice(
        source=InvoiceSource.UPLOAD,
        file_hash="a" * 64,
        file_path=f"{'a' * 64}.pdf",
        original_filename="VOID-INV-1001.pdf",
    )
    db_session.add(invoice)
    db_session.flush()
    return invoice


def reload(session, invoice_id) -> Invoice:
    session.expire_all()
    return session.get(Invoice, invoice_id)


def test_header_fields_match_the_schema():
    assert set(HEADER_FIELDS) == set(InvoiceExtraction.model_fields) - {"lines"}


def test_save_markdown(db_session, invoice):
    save_markdown(db_session, invoice, "# VOID")

    assert reload(db_session, invoice.id).markdown == "# VOID"


def test_header_fields_are_copied_to_columns(db_session, invoice):
    save_extraction(db_session, invoice, EXTRACTION)

    saved = reload(db_session, invoice.id)
    assert saved.vendor_name == "VOID"
    assert saved.vendor_tax_id == "000100202"
    assert saved.invoice_number == "VOID-INV-1001"
    assert saved.invoice_date == date(2026, 12, 17)
    assert saved.due_date == date(2027, 1, 16)
    assert saved.po_number == "VOID-SO-2001"
    assert saved.currency == "EGP"
    assert saved.subtotal == Decimal("21375")
    assert saved.tax_amount == Decimal("2992.5")
    assert saved.total == Decimal("24367.5")
    assert saved.iban == "EG750000000000000000000100102"
    assert saved.extracted_at is not None


def test_raw_output_is_kept_as_json(db_session, invoice):
    save_extraction(db_session, invoice, EXTRACTION)

    raw = reload(db_session, invoice.id).extraction
    assert raw["total"] == "24367.5"
    assert raw["lines"][1] == {
        "description": "Shipping",
        "quantity": None,
        "unit_price": None,
        "line_total": None,
    }


def test_lines_are_saved_in_order_without_rounding(db_session, invoice):
    save_extraction(db_session, invoice, EXTRACTION)

    lines = reload(db_session, invoice.id).lines
    assert [line.position for line in lines] == [1, 2]
    assert lines[0].description == "Heavyweight Hoodie"
    assert lines[0].unit_price == Decimal("855.005")
    assert lines[1].quantity is None


def test_saving_again_replaces_the_lines(db_session, invoice):
    save_extraction(db_session, invoice, EXTRACTION)
    retry = EXTRACTION.model_copy(update={"lines": [ExtractedLine(description="Only line")]})

    save_extraction(db_session, invoice, retry)

    lines = db_session.scalars(select(InvoiceLine)).all()
    assert [line.description for line in lines] == ["Only line"]
    assert lines[0].position == 1


def test_empty_extraction_clears_old_values(db_session, invoice):
    save_extraction(db_session, invoice, EXTRACTION)

    save_extraction(db_session, invoice, InvoiceExtraction())

    saved = reload(db_session, invoice.id)
    assert saved.total is None
    assert saved.lines == []


def test_lines_are_deleted_with_the_invoice(db_session, invoice):
    save_extraction(db_session, invoice, EXTRACTION)

    db_session.delete(invoice)
    db_session.flush()

    assert db_session.scalars(select(InvoiceLine)).all() == []
