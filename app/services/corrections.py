from typing import Any

from pydantic_core import to_jsonable_python
from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from app.models import AuditLog, Invoice, InvoiceLine, User
from app.models.enums import AuditEvent, InvoiceStatus
from app.schemas.extraction import ExtractedLine, InvoiceCorrection
from app.services.audit import record_event
from app.services.extraction import HEADER_FIELDS, replace_lines
from app.services.validation.findings import Tolerances
from app.services.validation.validate import validate_invoice

REVIEWABLE_STATUSES = (InvoiceStatus.NEEDS_REVIEW, InvoiceStatus.PENDING_APPROVAL)
LINE_FIELDS = ("description", "quantity", "unit_price", "line_total")


class NotReviewable(Exception):
    pass


def line_values(line: InvoiceLine | ExtractedLine) -> dict[str, Any]:
    return {field: getattr(line, field) for field in LINE_FIELDS}


def header_changes(invoice: Invoice, correction: InvoiceCorrection) -> list[dict[str, Any]]:
    changes = []
    for field in HEADER_FIELDS:
        if field not in correction.model_fields_set:
            continue
        old, new = getattr(invoice, field), getattr(correction, field)
        if old != new:
            changes.append({"field": field, "old": old, "new": new})
    return changes


def lines_change(invoice: Invoice, correction: InvoiceCorrection) -> dict[str, Any] | None:
    if correction.lines is None:
        return None
    old = [line_values(line) for line in invoice.lines]
    new = [line_values(line) for line in correction.lines]
    if old == new:
        return None
    return {"field": "lines", "old": old, "new": new}


def correct_invoice(
    session: Session,
    invoice: Invoice,
    correction: InvoiceCorrection,
    user: User,
    tolerances: Tolerances,
) -> list[dict[str, Any]]:
    if invoice.status not in REVIEWABLE_STATUSES:
        raise NotReviewable(f"An invoice in status {invoice.status.value} cannot be corrected")
    changes = header_changes(invoice, correction)
    line_change = lines_change(invoice, correction)
    if line_change is not None:
        changes.append(line_change)
    if not changes:
        return []
    for change in changes:
        if change["field"] != "lines":
            setattr(invoice, change["field"], change["new"])
    if line_change is not None:
        replace_lines(session, invoice, correction.lines)
    record_event(
        session, invoice.id, AuditEvent.CORRECTED, user, changes=to_jsonable_python(changes)
    )
    validate_invoice(session, invoice, tolerances)
    return changes


def has_corrected(session: Session, invoice_id: int, user_id: int) -> bool:
    statement = select(
        exists().where(
            AuditLog.invoice_id == invoice_id,
            AuditLog.user_id == user_id,
            AuditLog.event == AuditEvent.CORRECTED,
        )
    )
    return bool(session.scalar(statement))
