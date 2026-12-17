import logging
from dataclasses import dataclass
from pathlib import PurePosixPath

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models import Invoice, User
from app.models.enums import AuditEvent, InvoiceSource, InvoiceStatus
from app.services.audit import record_event
from app.services.storage import FileStorage

logger = logging.getLogger(__name__)

PDF_MAGIC = b"%PDF-"
DEFAULT_FILENAME = "invoice.pdf"
MAX_FILENAME_LENGTH = 255


class IntakeError(Exception):
    pass


class EmptyFile(IntakeError):
    pass


class FileTooLarge(IntakeError):
    pass


class NotAPdf(IntakeError):
    pass


@dataclass(frozen=True)
class IntakeResult:
    invoice: Invoice
    created: bool


def check_pdf(data: bytes, max_bytes: int) -> None:
    if not data:
        raise EmptyFile("The file is empty")
    if len(data) > max_bytes:
        raise FileTooLarge(f"The file is larger than {max_bytes} bytes")
    if not data.startswith(PDF_MAGIC):
        raise NotAPdf("The file is not a PDF")


def clean_filename(filename: str | None) -> str:
    name = PurePosixPath((filename or "").replace("\\", "/")).name.strip()
    return name[-MAX_FILENAME_LENGTH:] or DEFAULT_FILENAME


def receive_invoice(
    session: Session,
    storage: FileStorage,
    data: bytes,
    filename: str | None,
    source: InvoiceSource,
    max_bytes: int,
    sender_email: str | None = None,
    gmail_message_id: str | None = None,
    user: User | None = None,
) -> IntakeResult:
    check_pdf(data, max_bytes)
    stored = storage.save(data)
    statement = (
        insert(Invoice)
        .values(
            source=source,
            status=InvoiceStatus.RECEIVED,
            file_hash=stored.file_hash,
            file_path=stored.file_path,
            original_filename=clean_filename(filename),
            sender_email=sender_email,
            gmail_message_id=gmail_message_id,
        )
        .on_conflict_do_nothing(index_elements=[Invoice.file_hash])
        .returning(Invoice.id)
    )
    invoice_id = session.scalar(statement)
    if invoice_id is None:
        existing = session.scalars(
            select(Invoice).where(Invoice.file_hash == stored.file_hash)
        ).one()
        logger.info("Invoice file already received as invoice %s", existing.id)
        return IntakeResult(invoice=existing, created=False)
    record_event(
        session,
        invoice_id,
        AuditEvent.RECEIVED,
        user,
        source=source.value,
        filename=clean_filename(filename),
        sender_email=sender_email,
    )
    logger.info("Received invoice %s from %s", invoice_id, source.value)
    return IntakeResult(invoice=session.get(Invoice, invoice_id), created=True)
