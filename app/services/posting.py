import base64
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy.orm import Session

from app.clients.odoo import OdooClient
from app.models import Invoice, InvoiceLine, User
from app.models.enums import ApprovalDecision, AuditEvent, ExceptionType, InvoiceStatus
from app.services.audit import record_event
from app.services.odoo_sync import to_decimal
from app.services.storage import FileStorage

BILL_FIELDS = ["name", "state", "amount_total"]
PO_LINE_FIELDS = ["product_id", "qty_received", "qty_invoiced", "price_unit"]


class PostingBlocked(Exception):
    pass


class NotRetryable(Exception):
    pass


@dataclass(frozen=True)
class Company:
    currency: str
    purchase_tax_id: int | None


def read_company(odoo: OdooClient) -> Company:
    [company] = odoo.search_read(
        "res.company", [], ["currency_id", "account_purchase_tax_id"], limit=1
    )
    tax = company["account_purchase_tax_id"]
    return Company(currency=company["currency_id"][1], purchase_tax_id=tax[0] if tax else None)


def check_currency(invoice: Invoice, company: Company) -> None:
    if invoice.currency and invoice.currency.upper() != company.currency:
        raise PostingBlocked(
            f"Invoice is in {invoice.currency}, Odoo bills are posted in {company.currency}"
        )


def find_existing_bill(odoo: OdooClient, invoice: Invoice) -> dict[str, Any] | None:
    found = odoo.search_read(
        "account.move",
        [
            ("move_type", "=", "in_invoice"),
            ("partner_id", "=", invoice.vendor.odoo_id),
            ("ref", "=", invoice.invoice_number),
            ("state", "!=", "cancel"),
        ],
        BILL_FIELDS,
        limit=1,
    )
    return found[0] if found else None


def read_bill(odoo: OdooClient, bill_id: int) -> dict[str, Any]:
    found = odoo.search_read("account.move", [("id", "=", bill_id)], BILL_FIELDS, limit=1)
    if not found:
        raise PostingBlocked(f"Bill {bill_id} no longer exists in Odoo")
    if found[0]["state"] == "cancel":
        raise PostingBlocked(f"Bill {bill_id} was cancelled in Odoo")
    return found[0]


def quantity_accepted(invoice: Invoice, positions: list[int]) -> bool:
    return any(
        exception.type is ExceptionType.QUANTITY_VARIANCE and exception.line_position in positions
        for exception in invoice.exceptions
    )


def refresh_po_lines(odoo: OdooClient, invoice: Invoice) -> dict[int, dict[str, Any]]:
    po_lines = {line.po_line.odoo_id: line.po_line for line in invoice.lines if line.po_line}
    if not po_lines:
        return {}
    rows = odoo.search_read("purchase.order.line", [("id", "in", sorted(po_lines))], PO_LINE_FIELDS)
    found = {row["id"]: row for row in rows}
    for odoo_id, po_line in po_lines.items():
        row = found.get(odoo_id)
        if row is None:
            raise PostingBlocked(f"PO line '{po_line.description}' no longer exists in Odoo")
        po_line.qty_received = to_decimal(row["qty_received"])
        po_line.qty_invoiced = to_decimal(row["qty_invoiced"])
        po_line.price_unit = to_decimal(row["price_unit"])
    return found


def check_quantities(invoice: Invoice) -> None:
    lines_by_po_line: dict[int, list[InvoiceLine]] = defaultdict(list)
    for line in invoice.lines:
        if line.po_line is not None:
            lines_by_po_line[line.po_line.id].append(line)
    for lines in lines_by_po_line.values():
        po_line = lines[0].po_line
        billed = sum((line.quantity for line in lines), Decimal("0"))
        available = po_line.qty_received - po_line.qty_invoiced
        if billed <= available:
            continue
        if quantity_accepted(invoice, [line.position for line in lines]):
            continue
        raise PostingBlocked(
            f"'{po_line.description}': billing {billed:,.2f}, but Odoo now shows only "
            f"{available:,.2f} received and not yet billed"
        )


def bill_line(
    invoice: Invoice, line: InvoiceLine, po_rows: dict[int, dict[str, Any]], company: Company
) -> dict[str, Any]:
    values: dict[str, Any] = {
        "name": line.description or f"Line {line.position}",
        "quantity": float(line.quantity),
        "price_unit": float(line.unit_price),
    }
    if line.po_line is not None:
        product = po_rows[line.po_line.odoo_id]["product_id"]
        if product:
            values["product_id"] = product[0]
        values["purchase_line_id"] = line.po_line.odoo_id
        return values
    if invoice.gl_account is not None:
        values["account_id"] = invoice.gl_account.odoo_id
    taxed = bool(invoice.tax_amount) and company.purchase_tax_id is not None
    values["tax_ids"] = [[6, 0, [company.purchase_tax_id] if taxed else []]]
    return values


def bill_values(
    invoice: Invoice, po_rows: dict[int, dict[str, Any]], company: Company
) -> dict[str, Any]:
    due = invoice.due_date or invoice.invoice_date
    values: dict[str, Any] = {
        "move_type": "in_invoice",
        "partner_id": invoice.vendor.odoo_id,
        "ref": invoice.invoice_number,
        "invoice_date": invoice.invoice_date.isoformat(),
        "invoice_date_due": due.isoformat(),
        "invoice_line_ids": [
            [0, 0, bill_line(invoice, line, po_rows, company)] for line in invoice.lines
        ],
    }
    if invoice.purchase_order is not None:
        values["invoice_origin"] = invoice.purchase_order.name
    return values


def create_bill(odoo: OdooClient, invoice: Invoice) -> int:
    if invoice.vendor is None:
        raise PostingBlocked("Invoice has no matched vendor")
    company = read_company(odoo)
    check_currency(invoice, company)
    po_rows = refresh_po_lines(odoo, invoice)
    check_quantities(invoice)
    return odoo.create("account.move", bill_values(invoice, po_rows, company))


def attach_pdf(odoo: OdooClient, storage: FileStorage, invoice: Invoice, bill_id: int) -> bool:
    existing = odoo.search_read(
        "ir.attachment",
        [
            ("res_model", "=", "account.move"),
            ("res_id", "=", bill_id),
            ("name", "=", invoice.original_filename),
        ],
        ["id"],
        limit=1,
    )
    if existing:
        return False
    attachment_id = odoo.create(
        "ir.attachment",
        {
            "name": invoice.original_filename,
            "datas": base64.b64encode(storage.read(invoice.file_path)).decode(),
            "res_model": "account.move",
            "res_id": bill_id,
            "mimetype": "application/pdf",
        },
    )
    odoo.call(
        "account.move",
        "message_post",
        ids=[bill_id],
        body=f"Imported from invoice automation, invoice #{invoice.id}",
        attachment_ids=[attachment_id],
    )
    return True


def check_total(bill: dict[str, Any], invoice: Invoice, tolerance: Decimal) -> None:
    odoo_total = to_decimal(bill["amount_total"])
    if abs(odoo_total - invoice.total) > tolerance:
        raise PostingBlocked(
            f"Odoo computed a total of {odoo_total:,.2f} but the invoice says "
            f"{invoice.total:,.2f}; draft bill {invoice.odoo_bill_id} was left in Odoo"
        )


def post_bill(odoo: OdooClient, bill_id: int) -> dict[str, Any]:
    odoo.call("account.move", "action_post", ids=[bill_id])
    bill = read_bill(odoo, bill_id)
    if bill["state"] != "posted":
        raise PostingBlocked(f"Odoo left bill {bill_id} in state {bill['state']}")
    return bill


def mark_posted(session: Session, invoice: Invoice, bill: dict[str, Any], adopted: bool) -> None:
    invoice.status = InvoiceStatus.POSTED
    invoice.odoo_bill_name = bill["name"]
    invoice.posted_at = datetime.now(UTC)
    invoice.error = None
    record_event(
        session,
        invoice.id,
        AuditEvent.POSTED,
        bill_id=bill["id"],
        bill_name=bill["name"],
        odoo_total=to_decimal(bill["amount_total"]),
        adopted_existing_bill=adopted,
    )


def retry_posting(session: Session, invoice: Invoice, user: User) -> None:
    approved = (
        invoice.approval is not None and invoice.approval.decision is ApprovalDecision.APPROVED
    )
    if invoice.status is not InvoiceStatus.FAILED or not approved:
        raise NotRetryable("Only an approved invoice whose posting failed can be posted again")
    record_event(session, invoice.id, AuditEvent.POST_RETRIED, user, previous_error=invoice.error)
    invoice.status = InvoiceStatus.APPROVED
    invoice.post_attempts = 0
    invoice.error = None
