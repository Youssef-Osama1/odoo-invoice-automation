import re
from collections import defaultdict
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Invoice, InvoiceLine, PoLine, PurchaseOrder
from app.models.enums import ExceptionType, InvoiceStatus, MatchPolicy
from app.services.validation.amounts import amount, money
from app.services.validation.duplicates import invoice_number_key
from app.services.validation.findings import Finding, Tolerances

OPEN_STATUSES = (InvoiceStatus.PENDING_APPROVAL, InvoiceStatus.APPROVED, InvoiceStatus.POSTING)
HUNDRED = Decimal("100")


def text_key(text: str) -> str:
    return "".join(char for char in text.casefold() if char.isalnum())


def product_name(po_line: PoLine) -> str:
    return re.sub(r"^\[[^\]]*\]\s*", "", po_line.description)


def find_order(session: Session, invoice: Invoice) -> PurchaseOrder | None:
    key = invoice_number_key(invoice.po_number)
    orders = session.scalars(
        select(PurchaseOrder).where(PurchaseOrder.vendor_id == invoice.vendor_id)
    )
    for order in orders:
        references = [order.name, order.vendor_ref or ""]
        if key in [invoice_number_key(reference) for reference in references if reference]:
            return order
    return None


def single(candidates: list[PoLine]) -> PoLine | None:
    return candidates[0] if len(candidates) == 1 else None


def find_po_line(order: PurchaseOrder, line: InvoiceLine) -> PoLine | None:
    if not line.description:
        return None
    description = text_key(line.description)
    by_code = [
        po_line
        for po_line in order.lines
        if po_line.product_code and text_key(po_line.product_code) in description
    ]
    if by_code:
        return single(by_code)
    return single(
        [po_line for po_line in order.lines if text_key(product_name(po_line)) in description]
    )


def open_quantity(session: Session, po_line: PoLine, invoice: Invoice) -> Decimal:
    statement = (
        select(func.coalesce(func.sum(InvoiceLine.quantity), 0))
        .join(Invoice)
        .where(
            InvoiceLine.po_line_id == po_line.id,
            Invoice.id != invoice.id,
            Invoice.status.in_(OPEN_STATUSES),
        )
    )
    return Decimal(session.scalar(statement))


def price_finding(line: InvoiceLine, po_line: PoLine, tolerance: Decimal) -> Finding | None:
    if line.unit_price is None or line.unit_price == po_line.price_unit:
        return None
    if po_line.price_unit:
        change = (line.unit_price - po_line.price_unit) / po_line.price_unit * HUNDRED
        if abs(change) <= tolerance:
            return None
        detail = f" ({change:+.2f}%)"
    else:
        detail = ""
    return Finding(
        ExceptionType.PRICE_VARIANCE,
        f"Line {line.position}: unit price {money(line.unit_price)}, "
        f"PO {money(po_line.price_unit)}{detail}",
        line.position,
    )


def quantity_findings(
    session: Session, invoice: Invoice, lines_by_po_line: dict[int, list[InvoiceLine]]
) -> list[Finding]:
    findings = []
    for lines in lines_by_po_line.values():
        po_line = lines[0].po_line
        invoiced = sum((line.quantity for line in lines), Decimal("0"))
        elsewhere = open_quantity(session, po_line, invoice)
        available = po_line.qty_received - po_line.qty_invoiced - elsewhere
        if invoiced <= available:
            continue
        findings.append(
            Finding(
                ExceptionType.QUANTITY_VARIANCE,
                f"{product_name(po_line)}: invoiced {amount(invoiced)}, "
                f"received {amount(po_line.qty_received)}, "
                f"already invoiced {amount(po_line.qty_invoiced)}, "
                f"on other open invoices {amount(elsewhere)}",
                lines[0].position,
            )
        )
    return findings


def unlink(invoice: Invoice) -> None:
    invoice.purchase_order = None
    for line in invoice.lines:
        line.po_line = None


def check_purchase_order(
    session: Session, invoice: Invoice, tolerances: Tolerances
) -> list[Finding]:
    unlink(invoice)
    vendor = invoice.vendor
    if vendor is None or vendor.match_policy is MatchPolicy.NONE:
        return []
    if not invoice.po_number:
        return [Finding(ExceptionType.MISSING_PO, "No PO number on the invoice")]
    order = find_order(session, invoice)
    if order is None:
        return [
            Finding(
                ExceptionType.MISSING_PO,
                f"PO {invoice.po_number} not found for vendor {vendor.name}",
            )
        ]
    invoice.purchase_order = order
    findings = []
    lines_by_po_line: dict[int, list[InvoiceLine]] = defaultdict(list)
    for line in invoice.lines:
        po_line = find_po_line(order, line)
        if po_line is None:
            findings.append(
                Finding(
                    ExceptionType.QUANTITY_VARIANCE,
                    f"Line {line.position} ({line.description or 'no description'}) "
                    f"is not on PO {order.name}",
                    line.position,
                )
            )
            continue
        line.po_line = po_line
        price = price_finding(line, po_line, tolerances.price_percent)
        if price is not None:
            findings.append(price)
        if line.quantity is not None:
            lines_by_po_line[po_line.id].append(line)
    session.flush()
    return [*findings, *quantity_findings(session, invoice, lines_by_po_line)]
