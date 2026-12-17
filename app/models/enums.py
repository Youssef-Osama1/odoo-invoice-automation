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
