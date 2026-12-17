from decimal import Decimal

from app.models.enums import ExceptionType
from app.services.validation.amounts import (
    check_amounts,
    check_lines,
    check_required_fields,
    check_totals,
)
from app.services.validation.findings import Finding
from tests.validation_helpers import make_invoice

TOLERANCE = Decimal("0.05")


def line(quantity="25", unit_price="750", line_total="18750", description="Basic Hoodie"):
    return {
        "description": description,
        "quantity": None if quantity is None else Decimal(quantity),
        "unit_price": None if unit_price is None else Decimal(unit_price),
        "line_total": None if line_total is None else Decimal(line_total),
    }


def test_clean_invoice_has_no_findings():
    assert check_amounts(make_invoice(), TOLERANCE) == []


def test_missing_header_fields_are_listed_together():
    invoice = make_invoice(invoice_number=None, total=None)

    assert check_required_fields(invoice) == [
        Finding(ExceptionType.MISSING_FIELDS, "Missing invoice_number, total")
    ]


def test_invoice_without_lines_is_reported():
    assert check_required_fields(make_invoice(lines=[])) == [
        Finding(ExceptionType.MISSING_FIELDS, "The invoice has no lines")
    ]


def test_line_with_missing_values_is_reported():
    invoice = make_invoice(lines=[line(), line(quantity=None, line_total=None)])

    assert check_required_fields(invoice) == [
        Finding(ExceptionType.MISSING_FIELDS, "Line 2: missing quantity, line_total", 2)
    ]


def test_line_total_that_does_not_match_quantity_times_price():
    invoice = make_invoice(lines=[line(), line(quantity="10", line_total="7000")])

    assert check_lines(invoice, TOLERANCE) == [
        Finding(
            ExceptionType.TOTAL_MISMATCH,
            "Line 2: 10 x 750.00 = 7,500.00, invoice says 7,000.00",
            2,
        )
    ]


def test_rounding_inside_the_tolerance_passes():
    invoice = make_invoice(lines=[line(quantity="3", unit_price="33.333", line_total="100.00")])

    assert check_lines(invoice, TOLERANCE) == []


def test_rounding_just_outside_the_tolerance_fails():
    invoice = make_invoice(lines=[line(quantity="1", unit_price="100", line_total="100.06")])

    assert len(check_lines(invoice, TOLERANCE)) == 1


def test_incomplete_line_is_not_checked_for_math():
    invoice = make_invoice(lines=[line(unit_price=None)])

    assert check_lines(invoice, TOLERANCE) == []


def test_lines_that_do_not_add_up_to_the_subtotal():
    invoice = make_invoice(subtotal=Decimal("19000"), total=Decimal("21625"))

    assert check_totals(invoice, TOLERANCE) == [
        Finding(ExceptionType.TOTAL_MISMATCH, "Lines add up to 18,750.00, subtotal says 19,000.00")
    ]


def test_subtotal_plus_tax_that_does_not_make_the_total():
    invoice = make_invoice(total=Decimal("22000"))

    assert check_totals(invoice, TOLERANCE) == [
        Finding(
            ExceptionType.TOTAL_MISMATCH,
            "Subtotal 18,750.00 + tax 2,625.00 = 21,375.00, total says 22,000.00",
        )
    ]


def test_missing_subtotal_uses_the_sum_of_lines():
    assert check_totals(make_invoice(subtotal=None), TOLERANCE) == []
    assert len(check_totals(make_invoice(subtotal=None, total=Decimal("1")), TOLERANCE)) == 1


def test_missing_tax_counts_as_zero():
    invoice = make_invoice(tax_amount=None, total=Decimal("18750"))

    assert check_totals(invoice, TOLERANCE) == []


def test_nothing_to_compare_without_total():
    assert check_totals(make_invoice(total=None, subtotal=None, lines=[]), TOLERANCE) == []


def test_check_amounts_collects_every_problem():
    invoice = make_invoice(
        invoice_date=None,
        total=Decimal("1"),
        lines=[line(quantity="10", line_total="7000")],
    )

    assert [finding.type for finding in check_amounts(invoice, TOLERANCE)] == [
        ExceptionType.MISSING_FIELDS,
        ExceptionType.TOTAL_MISMATCH,
        ExceptionType.TOTAL_MISMATCH,
        ExceptionType.TOTAL_MISMATCH,
    ]
