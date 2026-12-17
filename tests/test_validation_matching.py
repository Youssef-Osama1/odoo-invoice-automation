from decimal import Decimal

import pytest

from app.models.enums import ExceptionType, InvoiceStatus, MatchPolicy
from app.services.validation.findings import Finding
from app.services.validation.matching import check_purchase_order, find_po_line
from tests.validation_helpers import TOLERANCES, add_invoice, add_order, add_vendor

HOODIE = {"odoo_id": 1, "product_code": "HOOD-BSC", "description": "[HOOD-BSC] Basic Hoodie"}
TEE = {
    "odoo_id": 2,
    "product_code": "TEE-OVS",
    "description": "[TEE-OVS] Oversized T-Shirt",
    "quantity": Decimal("20"),
    "qty_received": Decimal("20"),
    "price_unit": Decimal("350"),
}


@pytest.fixture
def void(db_session):
    return add_vendor(db_session)


@pytest.fixture
def order(db_session, void):
    return add_order(db_session, void, [HOODIE, TEE])


def line(description="[HOOD-BSC] Basic Hoodie", quantity="25", unit_price="750"):
    quantity = None if quantity is None else Decimal(quantity)
    unit_price = None if unit_price is None else Decimal(unit_price)
    total = quantity * unit_price if quantity is not None and unit_price is not None else None
    return {
        "description": description,
        "quantity": quantity,
        "unit_price": unit_price,
        "line_total": total,
    }


def invoice_with(db_session, void, lines, digit="a", **overrides):
    return add_invoice(db_session, lines, vendor=void, file_hash=digit * 64, **overrides)


def check(db_session, invoice):
    return check_purchase_order(db_session, invoice, TOLERANCES)


def test_matching_invoice_links_the_order_and_lines(db_session, void, order):
    invoice = invoice_with(db_session, void, [line(), line("Oversized T-Shirt", "20", "350")])

    assert check(db_session, invoice) == []
    assert invoice.purchase_order == order
    assert [item.po_line for item in invoice.lines] == order.lines


def test_po_found_by_vendor_reference(db_session, void, order):
    invoice = invoice_with(db_session, void, [line()], po_number="void so 2001")

    assert check(db_session, invoice) == []
    assert invoice.purchase_order == order


def test_service_vendor_is_not_matched(db_session):
    courier = add_vendor(
        db_session, odoo_id=13, name="Swift Courier", match_policy=MatchPolicy.NONE
    )
    invoice = invoice_with(db_session, courier, [line("Delivery")], po_number=None)

    assert check(db_session, invoice) == []
    assert invoice.purchase_order is None


def test_unknown_vendor_is_left_to_the_vendor_check(db_session):
    invoice = add_invoice(db_session, vendor=None)

    assert check(db_session, invoice) == []


def test_goods_vendor_without_po_number(db_session, void, order):
    invoice = invoice_with(db_session, void, [line()], po_number=None)

    assert check(db_session, invoice) == [
        Finding(ExceptionType.MISSING_PO, "No PO number on the invoice")
    ]


def test_po_of_another_vendor_is_not_found(db_session, void):
    kyma = add_vendor(db_session, odoo_id=9, name="KYMA", tax_id="000100404")
    add_order(db_session, kyma, [HOODIE], name="P00004", vendor_ref="KYMA-SO-4001")
    invoice = invoice_with(db_session, void, [line()], po_number="P00004")

    assert check(db_session, invoice) == [
        Finding(ExceptionType.MISSING_PO, "PO P00004 not found for vendor VOID")
    ]


def test_price_within_tolerance_passes(db_session, void, order):
    invoice = invoice_with(db_session, void, [line(unit_price="765")])

    assert check(db_session, invoice) == []


def test_price_above_tolerance_is_flagged(db_session, void, order):
    invoice = invoice_with(db_session, void, [line(unit_price="855")])

    assert check(db_session, invoice) == [
        Finding(ExceptionType.PRICE_VARIANCE, "Line 1: unit price 855.00, PO 750.00 (+14.00%)", 1)
    ]


def test_price_below_tolerance_is_flagged_too(db_session, void, order):
    invoice = invoice_with(db_session, void, [line(unit_price="700")])

    assert [finding.type for finding in check(db_session, invoice)] == [
        ExceptionType.PRICE_VARIANCE
    ]


def test_more_than_received_is_flagged(db_session, void, order):
    invoice = invoice_with(db_session, void, [line(quantity="30")])

    assert check(db_session, invoice) == [
        Finding(
            ExceptionType.QUANTITY_VARIANCE,
            "Basic Hoodie: invoiced 30, received 25, already invoiced 0, on other open invoices 0",
            1,
        )
    ]


def test_quantity_has_zero_tolerance(db_session, void, order):
    invoice = invoice_with(db_session, void, [line(quantity="25.001", unit_price="750")])

    assert [finding.type for finding in check(db_session, invoice)] == [
        ExceptionType.QUANTITY_VARIANCE
    ]


def test_already_invoiced_quantity_is_subtracted(db_session, void):
    add_order(db_session, void, [{**HOODIE, "qty_invoiced": Decimal("20")}])
    invoice = invoice_with(db_session, void, [line(quantity="10")])

    assert [finding.type for finding in check(db_session, invoice)] == [
        ExceptionType.QUANTITY_VARIANCE
    ]


def test_lines_for_the_same_product_are_added_up(db_session, void, order):
    invoice = invoice_with(db_session, void, [line(quantity="15"), line(quantity="15")])

    findings = check(db_session, invoice)

    assert [finding.type for finding in findings] == [ExceptionType.QUANTITY_VARIANCE]
    assert "invoiced 30" in findings[0].details


def test_open_invoices_on_the_same_po_line_count(db_session, void, order):
    first = invoice_with(
        db_session, void, [line(quantity="20")], "a", status=InvoiceStatus.PENDING_APPROVAL
    )
    check(db_session, first)
    second = invoice_with(db_session, void, [line(quantity="10")], "b", invoice_number="2")

    findings = check(db_session, second)

    assert [finding.type for finding in findings] == [ExceptionType.QUANTITY_VARIANCE]
    assert "on other open invoices 20" in findings[0].details


def test_rejected_invoices_do_not_hold_quantity(db_session, void, order):
    first = invoice_with(
        db_session, void, [line(quantity="20")], "a", status=InvoiceStatus.REJECTED
    )
    check(db_session, first)
    second = invoice_with(db_session, void, [line(quantity="10")], "b", invoice_number="2")

    assert check(db_session, second) == []


def test_line_not_on_the_po_is_flagged(db_session, void, order):
    invoice = invoice_with(db_session, void, [line(), line("Shipping", "1", "100")])

    assert check(db_session, invoice) == [
        Finding(ExceptionType.QUANTITY_VARIANCE, "Line 2 (Shipping) is not on PO P00002", 2)
    ]
    assert invoice.lines[1].po_line is None


def test_nothing_received_yet(db_session, void):
    add_order(db_session, void, [{**HOODIE, "qty_received": Decimal("0")}])
    invoice = invoice_with(db_session, void, [line(quantity="5")])

    assert "received 0" in check(db_session, invoice)[0].details


def test_rerun_clears_old_links(db_session, void, order):
    invoice = invoice_with(db_session, void, [line()])
    check(db_session, invoice)
    invoice.po_number = None

    check(db_session, invoice)

    assert invoice.purchase_order is None
    assert invoice.lines[0].po_line is None


@pytest.mark.parametrize(
    ("description", "expected"),
    [
        ("HOOD-BSC Basic Hoodie", "[HOOD-BSC] Basic Hoodie"),
        ("hood bsc", "[HOOD-BSC] Basic Hoodie"),
        ("Basic Hoodie - Black", "[HOOD-BSC] Basic Hoodie"),
        ("Oversized T-Shirt", "[TEE-OVS] Oversized T-Shirt"),
        ("Heavyweight Hoodie", None),
        (None, None),
    ],
)
def test_find_po_line(db_session, void, order, description, expected):
    invoice = invoice_with(db_session, void, [line(description)])

    po_line = find_po_line(order, invoice.lines[0])

    assert (po_line.description if po_line else None) == expected


def test_two_po_lines_with_the_same_name_match_none(db_session, void):
    order = add_order(
        db_session,
        void,
        [
            {**HOODIE, "product_code": None},
            {**HOODIE, "odoo_id": 2, "product_code": None},
        ],
    )
    invoice = invoice_with(db_session, void, [line("Basic Hoodie")])

    assert find_po_line(order, invoice.lines[0]) is None
