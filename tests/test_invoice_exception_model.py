from datetime import UTC, datetime
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.models import Invoice, InvoiceException, InvoiceLine, PoLine, PurchaseOrder, Vendor
from app.models.enums import ExceptionType, InvoiceSource, MatchPolicy


@pytest.fixture
def order(db_session) -> PurchaseOrder:
    vendor = Vendor(odoo_id=8, name="VOID", match_policy=MatchPolicy.THREE_WAY)
    order = PurchaseOrder(
        odoo_id=2,
        name="P00002",
        vendor=vendor,
        state="purchase",
        order_date=datetime(2026, 12, 17, tzinfo=UTC),
        amount_untaxed=Decimal("22500"),
        amount_tax=Decimal("3150"),
        amount_total=Decimal("25650"),
    )
    order.lines.append(
        PoLine(
            odoo_id=3,
            description="[HOOD-BSC] Basic Hoodie",
            quantity=Decimal("30"),
            qty_received=Decimal("25"),
            qty_invoiced=Decimal("0"),
            price_unit=Decimal("750"),
        )
    )
    db_session.add(order)
    db_session.flush()
    return order


@pytest.fixture
def invoice(db_session) -> Invoice:
    invoice = Invoice(
        source=InvoiceSource.UPLOAD,
        file_hash="a" * 64,
        file_path=f"{'a' * 64}.pdf",
        original_filename="VOID-INV-1001.pdf",
    )
    invoice.lines.append(InvoiceLine(position=1, description="Basic Hoodie"))
    db_session.add(invoice)
    db_session.flush()
    return invoice


def test_exception_type_values():
    assert [kind.value for kind in ExceptionType] == [
        "unknown_vendor",
        "total_mismatch",
        "duplicate",
        "missing_po",
        "price_variance",
        "quantity_variance",
        "missing_fields",
        "extraction_failed",
    ]


def test_exceptions_are_saved_in_order(db_session, invoice):
    invoice.exceptions.append(
        InvoiceException(type=ExceptionType.UNKNOWN_VENDOR, details="No vendor")
    )
    invoice.exceptions.append(
        InvoiceException(type=ExceptionType.PRICE_VARIANCE, details="Too high", line_position=1)
    )
    db_session.flush()
    db_session.expire_all()

    saved = db_session.get(Invoice, invoice.id)
    assert [(e.type, e.line_position) for e in saved.exceptions] == [
        (ExceptionType.UNKNOWN_VENDOR, None),
        (ExceptionType.PRICE_VARIANCE, 1),
    ]
    assert saved.exceptions[0].created_at is not None


def test_exceptions_are_deleted_with_the_invoice(db_session, invoice):
    invoice.exceptions.append(InvoiceException(type=ExceptionType.DUPLICATE, details="Seen"))
    db_session.flush()

    db_session.delete(invoice)
    db_session.flush()

    assert db_session.scalars(select(InvoiceException)).all() == []


def test_invoice_links_to_vendor_order_and_po_line(db_session, invoice, order):
    invoice.vendor = order.vendor
    invoice.purchase_order = order
    invoice.lines[0].po_line = order.lines[0]
    db_session.flush()
    db_session.expire_all()

    saved = db_session.get(Invoice, invoice.id)
    assert saved.vendor.name == "VOID"
    assert saved.purchase_order.name == "P00002"
    assert saved.lines[0].po_line.odoo_id == 3


def test_deleting_a_po_line_unlinks_the_invoice_line(db_session, invoice, order):
    invoice.lines[0].po_line = order.lines[0]
    db_session.flush()

    order.lines.clear()
    db_session.flush()
    db_session.expire_all()

    assert db_session.get(Invoice, invoice.id).lines[0].po_line_id is None
