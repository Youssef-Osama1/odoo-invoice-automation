from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models import Invoice, InvoiceLine
from app.schemas.extraction import ExtractedLine, InvoiceExtraction

HEADER_FIELDS = (
    "vendor_name",
    "vendor_tax_id",
    "invoice_number",
    "invoice_date",
    "due_date",
    "po_number",
    "currency",
    "subtotal",
    "tax_amount",
    "total",
    "iban",
)


def save_markdown(session: Session, invoice: Invoice, markdown: str) -> None:
    invoice.markdown = markdown
    session.flush()


def save_extraction(session: Session, invoice: Invoice, extraction: InvoiceExtraction) -> None:
    invoice.extraction = extraction.model_dump(mode="json")
    invoice.extracted_at = func.now()
    for field in HEADER_FIELDS:
        setattr(invoice, field, getattr(extraction, field))
    replace_lines(session, invoice, extraction.lines)


def replace_lines(session: Session, invoice: Invoice, lines: list[ExtractedLine]) -> None:
    invoice.lines.clear()
    session.flush()
    invoice.lines.extend(
        InvoiceLine(
            position=position,
            description=line.description,
            quantity=line.quantity,
            unit_price=line.unit_price,
            line_total=line.line_total,
        )
        for position, line in enumerate(lines, start=1)
    )
    session.flush()
