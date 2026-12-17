from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models import Invoice, InvoiceException
from app.models.enums import ExceptionType, InvoiceStatus
from app.services.validation.amounts import check_amounts
from app.services.validation.duplicates import check_duplicates
from app.services.validation.findings import Finding, Tolerances
from app.services.validation.matching import check_purchase_order
from app.services.validation.vendor import check_vendor


def decide(findings: list[Finding]) -> InvoiceStatus:
    return InvoiceStatus.NEEDS_REVIEW if findings else InvoiceStatus.PENDING_APPROVAL


def record(session: Session, invoice: Invoice, findings: list[Finding]) -> None:
    invoice.exceptions.clear()
    session.flush()
    invoice.exceptions.extend(
        InvoiceException(
            type=finding.type, details=finding.details, line_position=finding.line_position
        )
        for finding in findings
    )
    invoice.status = decide(findings)
    invoice.validated_at = func.now()
    session.flush()


def validate_invoice(session: Session, invoice: Invoice, tolerances: Tolerances) -> list[Finding]:
    findings = check_vendor(session, invoice)
    session.flush()
    findings += check_amounts(invoice, tolerances.amount)
    findings += check_duplicates(session, invoice)
    findings += check_purchase_order(session, invoice, tolerances)
    record(session, invoice, findings)
    return findings


def record_extraction_failure(session: Session, invoice: Invoice, reason: str) -> None:
    record(session, invoice, [Finding(ExceptionType.EXTRACTION_FAILED, reason)])
