from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.models import Invoice, InvoiceException
from app.models.enums import InvoiceStatus


def list_invoices(
    session: Session, status: InvoiceStatus | None, limit: int, offset: int
) -> tuple[list[tuple[Invoice, int]], int]:
    exception_count = (
        select(func.count(InvoiceException.id))
        .where(InvoiceException.invoice_id == Invoice.id)
        .correlate(Invoice)
        .scalar_subquery()
    )
    filters = [Invoice.status == status] if status is not None else []
    statement = (
        select(Invoice, exception_count)
        .where(*filters)
        .options(selectinload(Invoice.vendor))
        .order_by(Invoice.id.desc())
        .limit(limit)
        .offset(offset)
    )
    rows = [(invoice, count) for invoice, count in session.execute(statement)]
    total = session.scalar(select(func.count(Invoice.id)).where(*filters))
    return rows, total


def count_by_status(session: Session) -> dict[InvoiceStatus, int]:
    counts = dict.fromkeys(InvoiceStatus, 0)
    statement = select(Invoice.status, func.count(Invoice.id)).group_by(Invoice.status)
    for status, count in session.execute(statement):
        counts[status] = count
    return counts
