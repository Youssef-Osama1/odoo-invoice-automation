from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy.orm import Session

from app.models import Approval, Invoice, User
from app.models.enums import ApprovalDecision, AuditEvent, ExceptionType, InvoiceStatus, UserRole
from app.services.audit import record_event
from app.services.corrections import REVIEWABLE_STATUSES, NotReviewable, has_corrected

BLOCKING_EXCEPTIONS = (
    ExceptionType.UNKNOWN_VENDOR,
    ExceptionType.MISSING_FIELDS,
    ExceptionType.EXTRACTION_FAILED,
    ExceptionType.MISSING_PO,
)
MIN_REASON_LENGTH = 3


class ApprovalError(Exception):
    pass


class ApprovalBlocked(ApprovalError):
    pass


class NotAllowed(ApprovalError):
    pass


class ReasonRequired(ApprovalError):
    pass


@dataclass(frozen=True)
class ApprovalRules:
    manager_threshold: Decimal


def check_reviewable(invoice: Invoice) -> None:
    if invoice.status not in REVIEWABLE_STATUSES:
        raise NotReviewable(f"An invoice in status {invoice.status.value} cannot be decided")


def clean_reason(reason: str | None) -> str | None:
    reason = (reason or "").strip()
    return reason if len(reason) >= MIN_REASON_LENGTH else None


def check_can_approve(
    session: Session, invoice: Invoice, user: User, note: str | None, rules: ApprovalRules
) -> list[ExceptionType]:
    check_reviewable(invoice)
    types = list(dict.fromkeys(exception.type for exception in invoice.exceptions))
    blocking = [kind.value for kind in types if kind in BLOCKING_EXCEPTIONS]
    if blocking:
        raise ApprovalBlocked(f"Fix these first: {', '.join(blocking)}")
    if has_corrected(session, invoice.id, user.id):
        raise NotAllowed("You corrected this invoice, someone else must approve it")
    is_manager = user.role is UserRole.MANAGER
    if invoice.total > rules.manager_threshold and not is_manager:
        raise NotAllowed(f"Invoices above {rules.manager_threshold:,.2f} need a manager's approval")
    if types and not is_manager:
        raise NotAllowed("Only a manager can approve an invoice with open exceptions")
    if types and clean_reason(note) is None:
        raise ReasonRequired("Explain why the open exceptions are accepted")
    return types


def decide(
    session: Session,
    invoice: Invoice,
    user: User,
    decision: ApprovalDecision,
    note: str | None,
) -> Approval:
    approval = Approval(invoice_id=invoice.id, user_id=user.id, decision=decision, note=note)
    session.add(approval)
    invoice.status = (
        InvoiceStatus.APPROVED if decision is ApprovalDecision.APPROVED else InvoiceStatus.REJECTED
    )
    session.flush()
    session.expire(invoice, ["approval"])
    return approval


def approve_invoice(
    session: Session, invoice: Invoice, user: User, note: str | None, rules: ApprovalRules
) -> Approval:
    accepted = check_can_approve(session, invoice, user, note, rules)
    note = clean_reason(note)
    approval = decide(session, invoice, user, ApprovalDecision.APPROVED, note)
    record_event(
        session,
        invoice.id,
        AuditEvent.APPROVED,
        user,
        total=invoice.total,
        note=note,
        accepted_exceptions=[kind.value for kind in accepted],
    )
    return approval


def reject_invoice(session: Session, invoice: Invoice, user: User, reason: str) -> Approval:
    check_reviewable(invoice)
    reason = clean_reason(reason)
    if reason is None:
        raise ReasonRequired("A reason is required to reject an invoice")
    approval = decide(session, invoice, user, ApprovalDecision.REJECTED, reason)
    record_event(session, invoice.id, AuditEvent.REJECTED, user, reason=reason)
    return approval
