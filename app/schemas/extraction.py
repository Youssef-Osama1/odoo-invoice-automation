import re
from datetime import date
from decimal import Decimal

from pydantic import BaseModel, Field, field_validator

MAX_LINES = 200


def blank_to_none(value: object) -> object:
    if isinstance(value, str) and not value.strip():
        return None
    return value


def clean_amount(value: object) -> object:
    if isinstance(value, str):
        cleaned = re.sub(r"[^\d.\-]", "", value.replace(",", ""))
        return cleaned or None
    return value


class ExtractedLine(BaseModel):
    description: str | None = None
    quantity: Decimal | None = None
    unit_price: Decimal | None = None
    line_total: Decimal | None = None

    @field_validator("description", mode="before")
    @classmethod
    def strip_description(cls, value: object) -> object:
        return blank_to_none(value.strip() if isinstance(value, str) else value)

    @field_validator("quantity", "unit_price", "line_total", mode="before")
    @classmethod
    def parse_amount(cls, value: object) -> object:
        return clean_amount(blank_to_none(value))


class InvoiceExtraction(BaseModel):
    vendor_name: str | None = None
    vendor_tax_id: str | None = None
    invoice_number: str | None = None
    invoice_date: date | None = None
    due_date: date | None = None
    po_number: str | None = None
    currency: str | None = None
    subtotal: Decimal | None = None
    tax_amount: Decimal | None = None
    total: Decimal | None = None
    iban: str | None = None
    lines: list[ExtractedLine] = Field(default_factory=list, max_length=MAX_LINES)

    @field_validator(
        "vendor_name", "invoice_number", "po_number", "invoice_date", "due_date", mode="before"
    )
    @classmethod
    def strip_text(cls, value: object) -> object:
        return blank_to_none(value.strip() if isinstance(value, str) else value)

    @field_validator("vendor_tax_id", mode="before")
    @classmethod
    def keep_tax_id_digits(cls, value: object) -> object:
        if isinstance(value, str):
            return re.sub(r"\D", "", value) or None
        return value

    @field_validator("iban", mode="before")
    @classmethod
    def compact_iban(cls, value: object) -> object:
        if isinstance(value, str):
            return re.sub(r"\s", "", value).upper() or None
        return value

    @field_validator("currency", mode="before")
    @classmethod
    def upper_currency(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip().upper() or None
        return value

    @field_validator("subtotal", "tax_amount", "total", mode="before")
    @classmethod
    def parse_amount(cls, value: object) -> object:
        return clean_amount(blank_to_none(value))
