from datetime import date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base
from app.models.enums import ExceptionType, InvoiceSource, InvoiceStatus
from app.models.gl_account import GlAccount
from app.models.purchase_order import PoLine, PurchaseOrder
from app.models.vendor import Vendor

if TYPE_CHECKING:
    from app.models.approval import Approval


def stored_as_value(enum_class: type) -> Enum:
    return Enum(
        enum_class,
        native_enum=False,
        values_callable=lambda members: [member.value for member in members],
    )


class Invoice(Base):
    __tablename__ = "invoices"

    id: Mapped[int] = mapped_column(primary_key=True)
    source: Mapped[InvoiceSource] = mapped_column(stored_as_value(InvoiceSource))
    status: Mapped[InvoiceStatus] = mapped_column(
        stored_as_value(InvoiceStatus), default=InvoiceStatus.RECEIVED, index=True
    )
    file_hash: Mapped[str] = mapped_column(String(64), unique=True)
    file_path: Mapped[str] = mapped_column(String(512))
    original_filename: Mapped[str] = mapped_column(String(255))
    sender_email: Mapped[str | None] = mapped_column(String(320))
    gmail_message_id: Mapped[str | None] = mapped_column(String(64), index=True)
    attempts: Mapped[int] = mapped_column(default=0, server_default="0")
    error: Mapped[str | None] = mapped_column(Text)
    markdown: Mapped[str | None] = mapped_column(Text)
    extraction: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    extracted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    vendor_name: Mapped[str | None] = mapped_column(String(255))
    vendor_tax_id: Mapped[str | None] = mapped_column(String(32))
    invoice_number: Mapped[str | None] = mapped_column(String(64))
    invoice_date: Mapped[date | None] = mapped_column(Date)
    due_date: Mapped[date | None] = mapped_column(Date)
    po_number: Mapped[str | None] = mapped_column(String(64))
    currency: Mapped[str | None] = mapped_column(String(3))
    subtotal: Mapped[Decimal | None] = mapped_column(Numeric(14, 4))
    tax_amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 4))
    total: Mapped[Decimal | None] = mapped_column(Numeric(14, 4))
    iban: Mapped[str | None] = mapped_column(String(34))
    vendor_id: Mapped[int | None] = mapped_column(
        ForeignKey("vendors.id", ondelete="SET NULL"), index=True
    )
    purchase_order_id: Mapped[int | None] = mapped_column(
        ForeignKey("purchase_orders.id", ondelete="SET NULL"), index=True
    )
    validated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    gl_account_id: Mapped[int | None] = mapped_column(
        ForeignKey("gl_accounts.id", ondelete="SET NULL")
    )
    post_attempts: Mapped[int] = mapped_column(default=0, server_default="0")
    odoo_bill_id: Mapped[int | None] = mapped_column(unique=True)
    odoo_bill_name: Mapped[str | None] = mapped_column(String(64))
    posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    lines: Mapped[list["InvoiceLine"]] = relationship(
        back_populates="invoice", cascade="all, delete-orphan", order_by="InvoiceLine.position"
    )
    exceptions: Mapped[list["InvoiceException"]] = relationship(
        back_populates="invoice", cascade="all, delete-orphan", order_by="InvoiceException.id"
    )
    vendor: Mapped[Vendor | None] = relationship()
    purchase_order: Mapped[PurchaseOrder | None] = relationship()
    gl_account: Mapped[GlAccount | None] = relationship()
    approval: Mapped["Approval | None"] = relationship(viewonly=True)


class InvoiceLine(Base):
    __tablename__ = "invoice_lines"
    __table_args__ = (UniqueConstraint("invoice_id", "position"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    invoice_id: Mapped[int] = mapped_column(
        ForeignKey("invoices.id", ondelete="CASCADE"), index=True
    )
    position: Mapped[int]
    description: Mapped[str | None] = mapped_column(Text)
    quantity: Mapped[Decimal | None] = mapped_column(Numeric(14, 4))
    unit_price: Mapped[Decimal | None] = mapped_column(Numeric(14, 4))
    line_total: Mapped[Decimal | None] = mapped_column(Numeric(14, 4))
    po_line_id: Mapped[int | None] = mapped_column(
        ForeignKey("po_lines.id", ondelete="SET NULL"), index=True
    )

    invoice: Mapped[Invoice] = relationship(back_populates="lines")
    po_line: Mapped[PoLine | None] = relationship()


class InvoiceException(Base):
    __tablename__ = "invoice_exceptions"

    id: Mapped[int] = mapped_column(primary_key=True)
    invoice_id: Mapped[int] = mapped_column(
        ForeignKey("invoices.id", ondelete="CASCADE"), index=True
    )
    type: Mapped[ExceptionType] = mapped_column(stored_as_value(ExceptionType), index=True)
    details: Mapped[str] = mapped_column(Text)
    line_position: Mapped[int | None]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    invoice: Mapped[Invoice] = relationship(back_populates="exceptions")
