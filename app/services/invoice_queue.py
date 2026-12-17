from datetime import timedelta

from sqlalchemy import func, update
from sqlalchemy.orm import Session

from app.models import Invoice
from app.models.enums import AuditEvent, InvoiceStatus
from app.services.audit import record_event

WORKING_STATUSES = (InvoiceStatus.EXTRACTING, InvoiceStatus.VALIDATING)


def claim_invoice(session: Session, invoice_id: int) -> Invoice | None:
    statement = (
        update(Invoice)
        .where(Invoice.id == invoice_id, Invoice.status == InvoiceStatus.RECEIVED)
        .values(status=InvoiceStatus.EXTRACTING, attempts=Invoice.attempts + 1, error=None)
        .returning(Invoice)
    )
    invoice = session.scalar(statement)
    session.commit()
    return invoice


def fail_invoice(
    session: Session,
    invoice_id: int,
    error: str,
    from_statuses: tuple[InvoiceStatus, ...] = WORKING_STATUSES,
) -> None:
    statement = (
        update(Invoice)
        .where(Invoice.id == invoice_id, Invoice.status.in_(from_statuses))
        .values(status=InvoiceStatus.FAILED, error=error)
        .returning(Invoice.id)
    )
    if session.scalar(statement) is not None:
        record_event(session, invoice_id, AuditEvent.FAILED, error=error)
    session.commit()


def fail_exhausted_invoices(
    session: Session, older_than: timedelta, max_attempts: int
) -> list[int]:
    statement = (
        update(Invoice)
        .where(
            Invoice.status.in_(WORKING_STATUSES),
            Invoice.updated_at < func.now() - older_than,
            Invoice.attempts >= max_attempts,
        )
        .values(status=InvoiceStatus.FAILED, error=f"Gave up after {max_attempts} attempts")
        .returning(Invoice.id)
    )
    invoice_ids = list(session.scalars(statement))
    for invoice_id in invoice_ids:
        record_event(
            session, invoice_id, AuditEvent.FAILED, error=f"Gave up after {max_attempts} attempts"
        )
    session.commit()
    return invoice_ids


def release_stuck_invoices(session: Session, older_than: timedelta) -> list[int]:
    statement = (
        update(Invoice)
        .where(
            Invoice.status.in_((InvoiceStatus.RECEIVED, *WORKING_STATUSES)),
            Invoice.updated_at < func.now() - older_than,
        )
        .values(status=InvoiceStatus.RECEIVED, updated_at=func.now())
        .returning(Invoice.id)
    )
    invoice_ids = list(session.scalars(statement))
    session.commit()
    return invoice_ids


def release_for_retry(session: Session, invoice_id: int, error: str) -> bool:
    statement = (
        update(Invoice)
        .where(Invoice.id == invoice_id, Invoice.status.in_(WORKING_STATUSES))
        .values(status=InvoiceStatus.RECEIVED, error=error)
        .returning(Invoice.id)
    )
    released = session.scalar(statement) is not None
    session.commit()
    return released


def claim_posting(session: Session, invoice_id: int) -> Invoice | None:
    statement = (
        update(Invoice)
        .where(Invoice.id == invoice_id, Invoice.status == InvoiceStatus.APPROVED)
        .values(status=InvoiceStatus.POSTING, post_attempts=Invoice.post_attempts + 1, error=None)
        .returning(Invoice)
    )
    invoice = session.scalar(statement)
    session.commit()
    return invoice


def release_posting_for_retry(session: Session, invoice_id: int, error: str) -> bool:
    statement = (
        update(Invoice)
        .where(Invoice.id == invoice_id, Invoice.status == InvoiceStatus.POSTING)
        .values(status=InvoiceStatus.APPROVED, error=error)
        .returning(Invoice.id)
    )
    released = session.scalar(statement) is not None
    session.commit()
    return released


def fail_exhausted_postings(
    session: Session, older_than: timedelta, max_attempts: int
) -> list[int]:
    error = f"Gave up posting after {max_attempts} attempts"
    statement = (
        update(Invoice)
        .where(
            Invoice.status == InvoiceStatus.POSTING,
            Invoice.updated_at < func.now() - older_than,
            Invoice.post_attempts >= max_attempts,
        )
        .values(status=InvoiceStatus.FAILED, error=error)
        .returning(Invoice.id)
    )
    invoice_ids = list(session.scalars(statement))
    for invoice_id in invoice_ids:
        record_event(session, invoice_id, AuditEvent.FAILED, error=error)
    session.commit()
    return invoice_ids


def release_stuck_postings(session: Session, older_than: timedelta) -> list[int]:
    statement = (
        update(Invoice)
        .where(
            Invoice.status.in_((InvoiceStatus.APPROVED, InvoiceStatus.POSTING)),
            Invoice.updated_at < func.now() - older_than,
        )
        .values(status=InvoiceStatus.APPROVED, updated_at=func.now())
        .returning(Invoice.id)
    )
    invoice_ids = list(session.scalars(statement))
    session.commit()
    return invoice_ids
