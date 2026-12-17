from enum import StrEnum


class MatchPolicy(StrEnum):
    THREE_WAY = "three_way"
    NONE = "none"


class InvoiceSource(StrEnum):
    EMAIL = "email"
    UPLOAD = "upload"


class InvoiceStatus(StrEnum):
    RECEIVED = "received"
    EXTRACTING = "extracting"
    VALIDATING = "validating"
    NEEDS_REVIEW = "needs_review"
    PENDING_APPROVAL = "pending_approval"
    APPROVED = "approved"
    REJECTED = "rejected"
    POSTING = "posting"
    POSTED = "posted"
    FAILED = "failed"


class ExceptionType(StrEnum):
    UNKNOWN_VENDOR = "unknown_vendor"
    TOTAL_MISMATCH = "total_mismatch"
    DUPLICATE = "duplicate"
    MISSING_PO = "missing_po"
    PRICE_VARIANCE = "price_variance"
    QUANTITY_VARIANCE = "quantity_variance"
    MISSING_FIELDS = "missing_fields"
    EXTRACTION_FAILED = "extraction_failed"


class UserRole(StrEnum):
    CLERK = "clerk"
    MANAGER = "manager"


class AuditEvent(StrEnum):
    RECEIVED = "received"
    EXTRACTED = "extracted"
    EXTRACTION_FAILED = "extraction_failed"
    VALIDATED = "validated"
    FAILED = "failed"
    CORRECTED = "corrected"
    GL_ACCOUNT_SET = "gl_account_set"
    APPROVED = "approved"
    REJECTED = "rejected"
    POSTED = "posted"
    POST_RETRIED = "post_retried"


class ApprovalDecision(StrEnum):
    APPROVED = "approved"
    REJECTED = "rejected"
