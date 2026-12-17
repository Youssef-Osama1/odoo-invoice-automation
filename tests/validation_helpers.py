from datetime import UTC, datetime
from decimal import Decimal

from app.models import Invoice, InvoiceLine, PoLine, PurchaseOrder, Vendor
from app.models.enums import InvoiceSource, MatchPolicy
from app.services.validation.findings import Tolerances

TOLERANCES = Tolerances(price_percent=Decimal("2"), amount=Decimal("0.05"))


def add_vendor(session, **overrides) -> Vendor:
    values = {
        "odoo_id": 8,
        "name": "VOID",
        "tax_id": "000100202",
        "match_policy": MatchPolicy.THREE_WAY,
    }
    vendor = Vendor(**{**values, **overrides})
    session.add(vendor)
    session.flush()
    return vendor


def add_order(session, vendor: Vendor, lines: list[dict], **overrides) -> PurchaseOrder:
    values = {
        "odoo_id": vendor.odoo_id * 100,
        "name": "P00002",
        "vendor": vendor,
        "vendor_ref": "VOID-SO-2001",
        "state": "purchase",
        "order_date": datetime(2026, 12, 17, tzinfo=UTC),
        "amount_untaxed": Decimal("0"),
        "amount_tax": Decimal("0"),
        "amount_total": Decimal("0"),
    }
    order = PurchaseOrder(**{**values, **overrides})
    for number, line in enumerate(lines, start=1):
        line_values = {
            "odoo_id": order.odoo_id + number,
            "product_code": "HOOD-BSC",
            "description": "[HOOD-BSC] Basic Hoodie",
            "quantity": Decimal("30"),
            "qty_received": Decimal("25"),
            "qty_invoiced": Decimal("0"),
            "price_unit": Decimal("750"),
        }
        order.lines.append(PoLine(**{**line_values, **line}))
    session.add(order)
    session.flush()
    return order


def make_invoice(lines: list[dict] | None = None, **overrides) -> Invoice:
    file_hash = overrides.pop("file_hash", "a" * 64)
    values = {
        "source": InvoiceSource.UPLOAD,
        "file_hash": file_hash,
        "file_path": f"{file_hash}.pdf",
        "original_filename": "VOID-INV-1001.pdf",
        "vendor_name": "VOID",
        "vendor_tax_id": "000100202",
        "invoice_number": "VOID-INV-1001",
        "invoice_date": datetime(2026, 12, 17, tzinfo=UTC).date(),
        "po_number": "P00002",
        "currency": "EGP",
        "subtotal": Decimal("18750"),
        "tax_amount": Decimal("2625"),
        "total": Decimal("21375"),
    }
    invoice = Invoice(**{**values, **overrides})
    if lines is None:
        lines = [
            {
                "description": "[HOOD-BSC] Basic Hoodie",
                "quantity": Decimal("25"),
                "unit_price": Decimal("750"),
                "line_total": Decimal("18750"),
            }
        ]
    for position, line in enumerate(lines, start=1):
        invoice.lines.append(InvoiceLine(position=position, **line))
    return invoice


def add_invoice(session, lines: list[dict] | None = None, **overrides) -> Invoice:
    invoice = make_invoice(lines, **overrides)
    session.add(invoice)
    session.flush()
    return invoice
