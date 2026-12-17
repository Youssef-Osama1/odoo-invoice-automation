from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.schemas.extraction import MAX_LINES, ExtractedLine, InvoiceExtraction


def test_every_field_is_optional():
    extraction = InvoiceExtraction()

    assert extraction.vendor_name is None
    assert extraction.total is None
    assert extraction.lines == []


def test_full_invoice_is_parsed():
    extraction = InvoiceExtraction.model_validate(
        {
            "vendor_name": "VOID",
            "vendor_tax_id": "000100202",
            "invoice_number": "VOID-INV-1001",
            "invoice_date": "2026-12-17",
            "due_date": "2027-01-16",
            "po_number": "VOID-SO-2001",
            "currency": "EGP",
            "subtotal": 21375,
            "tax_amount": 2992.5,
            "total": "24,367.50",
            "iban": "EG75 0000 0000 0000 0000 0001 00102",
            "lines": [
                {
                    "description": "Heavyweight Hoodie",
                    "quantity": 25,
                    "unit_price": 855,
                    "line_total": 21375,
                }
            ],
        }
    )

    assert extraction.invoice_date == date(2026, 12, 17)
    assert extraction.total == Decimal("24367.50")
    assert extraction.tax_amount == Decimal("2992.5")
    assert extraction.iban == "EG750000000000000000000100102"
    assert extraction.lines[0].quantity == Decimal("25")


def test_json_numbers_become_exact_decimals():
    extraction = InvoiceExtraction.model_validate_json('{"total": 0.1, "subtotal": 24367.50}')

    assert extraction.total == Decimal("0.1")
    assert extraction.subtotal == Decimal("24367.50")


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("24,367.50", "24367.50"), ("EGP 1,000", "1000"), ("1 500.00 EGP", "1500.00"), ("-50", "-50")],
)
def test_amount_strings_are_cleaned(raw, expected):
    assert InvoiceExtraction(total=raw).total == Decimal(expected)


@pytest.mark.parametrize("raw", ["", "   ", "N/A"])
def test_empty_amounts_become_none(raw):
    assert InvoiceExtraction(total=raw).total is None


def test_tax_id_keeps_only_digits():
    assert InvoiceExtraction(vendor_tax_id="000-100-202").vendor_tax_id == "000100202"
    assert InvoiceExtraction(vendor_tax_id="n/a").vendor_tax_id is None


def test_currency_is_upper_case():
    assert InvoiceExtraction(currency=" egp ").currency == "EGP"


@pytest.mark.parametrize("field", ["vendor_name", "invoice_number", "po_number"])
def test_blank_text_becomes_none(field):
    assert getattr(InvoiceExtraction(**{field: "  "}), field) is None


def test_text_is_stripped():
    assert InvoiceExtraction(invoice_number=" VOID-INV-1001 ").invoice_number == "VOID-INV-1001"


def test_blank_date_becomes_none():
    assert InvoiceExtraction(invoice_date="").invoice_date is None


def test_invalid_date_is_rejected():
    with pytest.raises(ValidationError):
        InvoiceExtraction(invoice_date="17/13/2026")


def test_line_fields_are_cleaned():
    line = ExtractedLine(description="  Hoodie ", quantity="25", unit_price="855.00", line_total="")

    assert line.description == "Hoodie"
    assert line.unit_price == Decimal("855.00")
    assert line.line_total is None


def test_too_many_lines_are_rejected():
    with pytest.raises(ValidationError):
        InvoiceExtraction(lines=[ExtractedLine()] * (MAX_LINES + 1))


def test_schema_has_no_nesting_beyond_lines():
    schema = InvoiceExtraction.model_json_schema()

    assert set(schema["$defs"]) == {"ExtractedLine"}


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("invoice_number", "X" * 65),
        ("vendor_name", "V" * 256),
        ("currency", "EGPX"),
        ("iban", "EG" + "0" * 40),
        ("total", "99999999999"),
    ],
)
def test_values_too_big_for_the_database_are_rejected(field, value):
    with pytest.raises(ValidationError):
        InvoiceExtraction(**{field: value})


def test_line_amount_too_big_is_rejected():
    with pytest.raises(ValidationError):
        ExtractedLine(unit_price="1e12")


def test_scientific_notation_is_read_as_a_number():
    assert InvoiceExtraction(total="2.5e3").total == Decimal("2500")
