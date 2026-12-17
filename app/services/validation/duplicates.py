from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Invoice
from app.models.enums import ExceptionType, InvoiceStatus
from app.services.validation.findings import Finding

IGNORED_STATUSES = (InvoiceStatus.REJECTED, InvoiceStatus.FAILED)


def invoice_number_key(number: str) -> str:
    return "".join(char for char in number.casefold() if char.isalnum())


def lock_vendor(session: Session, vendor_id: int) -> None:
    session.execute(select(func.pg_advisory_xact_lock(vendor_id)))


def find_duplicates(session: Session, invoice: Invoice) -> list[Invoice]:
    key = invoice_number_key(invoice.invoice_number)
    statement = (
        select(Invoice)
        .where(
            Invoice.id != invoice.id,
            Invoice.vendor_id == invoice.vendor_id,
            Invoice.invoice_number.is_not(None),
            Invoice.status.not_in(IGNORED_STATUSES),
        )
        .order_by(Invoice.id)
    )
    others = session.scalars(statement)
    return [other for other in others if invoice_number_key(other.invoice_number) == key]


def check_duplicates(session: Session, invoice: Invoice) -> list[Finding]:
    if invoice.vendor_id is None or not invoice.invoice_number:
        return []
    lock_vendor(session, invoice.vendor_id)
    return [
        Finding(
            ExceptionType.DUPLICATE,
            f"Same vendor and number as invoice {other.id} "
            f"({other.invoice_number}, {other.status.value})",
        )
        for other in find_duplicates(session, invoice)
    ]
