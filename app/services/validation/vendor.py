import re

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Invoice, Vendor
from app.models.enums import ExceptionType
from app.services.validation.findings import Finding


def normalize_name(name: str) -> str:
    return "".join(char for char in name.casefold() if char.isalnum())


def only_digits(value: str) -> str:
    return re.sub(r"\D", "", value)


def single(vendors: list[Vendor]) -> Vendor | None:
    return vendors[0] if len(vendors) == 1 else None


def find_by_tax_id(session: Session, tax_id: str) -> Vendor | None:
    digits = only_digits(tax_id)
    if not digits:
        return None
    statement = select(Vendor).where(func.regexp_replace(Vendor.tax_id, r"\D", "", "g") == digits)
    return single(list(session.scalars(statement)))


def find_by_name(session: Session, name: str) -> Vendor | None:
    key = normalize_name(name)
    if not key:
        return None
    vendors = session.scalars(select(Vendor)).all()
    return single([vendor for vendor in vendors if normalize_name(vendor.name) == key])


def find_vendor(session: Session, tax_id: str | None, name: str | None) -> Vendor | None:
    vendor = find_by_tax_id(session, tax_id) if tax_id else None
    if vendor is None and name:
        vendor = find_by_name(session, name)
    return vendor


def check_vendor(session: Session, invoice: Invoice) -> list[Finding]:
    invoice.vendor = find_vendor(session, invoice.vendor_tax_id, invoice.vendor_name)
    if invoice.vendor is not None:
        return []
    if not invoice.vendor_tax_id and not invoice.vendor_name:
        return [Finding(ExceptionType.UNKNOWN_VENDOR, "No vendor name or tax ID on the invoice")]
    return [
        Finding(
            ExceptionType.UNKNOWN_VENDOR,
            f"No vendor with tax ID {invoice.vendor_tax_id or '-'} "
            f"or name {invoice.vendor_name or '-'}",
        )
    ]
