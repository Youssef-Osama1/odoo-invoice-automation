from decimal import Decimal

from app.models import Invoice, InvoiceLine
from app.models.enums import ExceptionType
from app.services.validation.findings import Finding

REQUIRED_HEADER_FIELDS = ("invoice_number", "invoice_date", "total")
REQUIRED_LINE_FIELDS = ("quantity", "unit_price", "line_total")
CENT = Decimal("0.01")


def money(value: Decimal) -> str:
    return f"{value:,.2f}"


def amount(value: Decimal) -> str:
    return f"{value.normalize():f}"


def line_is_complete(line: InvoiceLine) -> bool:
    return all(getattr(line, field) is not None for field in REQUIRED_LINE_FIELDS)


def check_required_fields(invoice: Invoice) -> list[Finding]:
    findings = []
    missing = [field for field in REQUIRED_HEADER_FIELDS if getattr(invoice, field) is None]
    if missing:
        findings.append(Finding(ExceptionType.MISSING_FIELDS, f"Missing {', '.join(missing)}"))
    if not invoice.lines:
        findings.append(Finding(ExceptionType.MISSING_FIELDS, "The invoice has no lines"))
    for line in invoice.lines:
        missing = [field for field in REQUIRED_LINE_FIELDS if getattr(line, field) is None]
        if missing:
            findings.append(
                Finding(
                    ExceptionType.MISSING_FIELDS,
                    f"Line {line.position}: missing {', '.join(missing)}",
                    line.position,
                )
            )
    return findings


def differs(expected: Decimal, stated: Decimal, tolerance: Decimal) -> bool:
    return abs(expected - stated) > tolerance


def check_lines(invoice: Invoice, tolerance: Decimal) -> list[Finding]:
    findings = []
    for line in invoice.lines:
        if not line_is_complete(line):
            continue
        expected = (line.quantity * line.unit_price).quantize(CENT)
        if differs(expected, line.line_total, tolerance):
            findings.append(
                Finding(
                    ExceptionType.TOTAL_MISMATCH,
                    f"Line {line.position}: {amount(line.quantity)} x {money(line.unit_price)}"
                    f" = {money(expected)}, invoice says {money(line.line_total)}",
                    line.position,
                )
            )
    return findings


def lines_sum(invoice: Invoice) -> Decimal | None:
    if not invoice.lines or any(line.line_total is None for line in invoice.lines):
        return None
    return sum((line.line_total for line in invoice.lines), Decimal("0"))


def check_totals(invoice: Invoice, tolerance: Decimal) -> list[Finding]:
    findings = []
    summed = lines_sum(invoice)
    if summed is not None and invoice.subtotal is not None:
        if differs(summed, invoice.subtotal, tolerance):
            findings.append(
                Finding(
                    ExceptionType.TOTAL_MISMATCH,
                    f"Lines add up to {money(summed)}, subtotal says {money(invoice.subtotal)}",
                )
            )
    base = invoice.subtotal if invoice.subtotal is not None else summed
    if base is not None and invoice.total is not None:
        expected = base + (invoice.tax_amount or Decimal("0"))
        if differs(expected, invoice.total, tolerance):
            findings.append(
                Finding(
                    ExceptionType.TOTAL_MISMATCH,
                    f"Subtotal {money(base)} + tax {money(invoice.tax_amount or Decimal('0'))}"
                    f" = {money(expected)}, total says {money(invoice.total)}",
                )
            )
    return findings


def check_amounts(invoice: Invoice, tolerance: Decimal) -> list[Finding]:
    return [
        *check_required_fields(invoice),
        *check_lines(invoice, tolerance),
        *check_totals(invoice, tolerance),
    ]
