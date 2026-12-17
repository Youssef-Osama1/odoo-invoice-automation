from datetime import date, datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import (
    ApprovalDecision,
    AuditEvent,
    ExceptionType,
    InvoiceSource,
    InvoiceStatus,
)


class InvoiceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    source: InvoiceSource
    status: InvoiceStatus
    original_filename: str
    file_hash: str
    sender_email: str | None
    created_at: datetime


class VendorRef(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str


class InvoiceSummary(BaseModel):
    id: int
    status: InvoiceStatus
    source: InvoiceSource
    original_filename: str
    vendor: VendorRef | None
    vendor_name: str | None
    invoice_number: str | None
    invoice_date: date | None
    total: Decimal | None
    currency: str | None
    exception_count: int
    created_at: datetime


class InvoicePage(BaseModel):
    items: list[InvoiceSummary]
    total: int


class PoLineRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    description: str
    quantity: Decimal
    qty_received: Decimal
    qty_invoiced: Decimal
    price_unit: Decimal


class InvoiceLineRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    position: int
    description: str | None
    quantity: Decimal | None
    unit_price: Decimal | None
    line_total: Decimal | None
    po_line: PoLineRead | None


class ExceptionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    type: ExceptionType
    details: str
    line_position: int | None


class PurchaseOrderRef(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    vendor_ref: str | None


class GlAccountRef(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str
    name: str


class GlAccountRead(GlAccountRef):
    account_type: str


class GlAccountChoice(BaseModel):
    gl_account_id: int | None


class UserRef(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str


class ApprovalRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    decision: ApprovalDecision
    user: UserRef
    note: str | None
    created_at: datetime


class ApproveRequest(BaseModel):
    note: str | None = Field(default=None, max_length=2000)


class RejectRequest(BaseModel):
    reason: str = Field(max_length=2000)


class InvoiceDetail(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    status: InvoiceStatus
    source: InvoiceSource
    original_filename: str
    sender_email: str | None
    attempts: int
    error: str | None
    vendor: VendorRef | None
    purchase_order: PurchaseOrderRef | None
    vendor_name: str | None
    vendor_tax_id: str | None
    invoice_number: str | None
    invoice_date: date | None
    due_date: date | None
    po_number: str | None
    currency: str | None
    subtotal: Decimal | None
    tax_amount: Decimal | None
    total: Decimal | None
    iban: str | None
    lines: list[InvoiceLineRead]
    exceptions: list[ExceptionRead]
    approval: ApprovalRead | None
    gl_account: GlAccountRef | None
    post_attempts: int
    odoo_bill_id: int | None
    odoo_bill_name: str | None
    created_at: datetime
    extracted_at: datetime | None
    validated_at: datetime | None
    posted_at: datetime | None


class AuditEntryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    event: AuditEvent
    user: UserRef | None
    data: dict[str, Any]
    created_at: datetime
