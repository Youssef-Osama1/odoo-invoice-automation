import logging
import time
from collections.abc import Callable

from sqlalchemy.orm import Session

from app.clients.gmail import GmailClient, pdf_attachments, sender_email
from app.core.config import Settings, get_settings
from app.core.database import SessionLocal
from app.core.logging import setup_logging
from app.models.enums import InvoiceSource
from app.services.intake import IntakeError, receive_invoice
from app.services.storage import FileStorage
from app.worker.enqueue import enqueue_invoice

logger = logging.getLogger(__name__)


def save_message_invoices(
    gmail: GmailClient,
    session: Session,
    storage: FileStorage,
    message_id: str,
    max_bytes: int,
) -> list[int]:
    message = gmail.get_message(message_id)
    sender = sender_email(message)
    attachments = pdf_attachments(message)
    if not attachments:
        logger.info("Message %s from %s has no PDF attachment, skipped", message_id, sender)
        return []
    new_ids: list[int] = []
    for attachment in attachments:
        data = gmail.download(message_id, attachment)
        try:
            result = receive_invoice(
                session,
                storage,
                data,
                attachment.filename,
                InvoiceSource.EMAIL,
                max_bytes,
                sender_email=sender,
                gmail_message_id=message_id,
            )
        except IntakeError as error:
            logger.warning("Skipped %s in message %s: %s", attachment.filename, message_id, error)
            continue
        if result.created:
            new_ids.append(result.invoice.id)
    return new_ids


def poll_once(
    gmail: GmailClient, session: Session, storage: FileStorage, max_bytes: int
) -> list[int]:
    new_ids: list[int] = []
    for message_id in gmail.list_new_message_ids():
        try:
            ids = save_message_invoices(gmail, session, storage, message_id, max_bytes)
            session.commit()
        except Exception:
            session.rollback()
            logger.exception("Could not save message %s, will retry next cycle", message_id)
            continue
        new_ids.extend(ids)
        try:
            gmail.mark_processed(message_id)
        except Exception:
            logger.exception("Could not label message %s, it will be read again", message_id)
    return new_ids


def run_cycle(
    gmail: GmailClient,
    storage: FileStorage,
    settings: Settings,
    enqueue: Callable[[int], bool] = enqueue_invoice,
) -> list[int]:
    try:
        with SessionLocal() as session:
            new_ids = poll_once(gmail, session, storage, settings.max_invoice_bytes)
    except Exception:
        logger.exception("Poll failed, will retry next cycle")
        return []
    for invoice_id in new_ids:
        enqueue(invoice_id)
    if new_ids:
        logger.info("Queued %d new invoices: %s", len(new_ids), new_ids)
    return new_ids


def main() -> None:
    setup_logging()
    settings = get_settings()
    gmail = GmailClient.from_settings(settings)
    gmail.ensure_processed_label()
    storage = FileStorage(settings.storage_dir)
    logger.info("Poller started, checking every %s seconds", settings.poll_interval_seconds)
    try:
        while True:
            run_cycle(gmail, storage, settings)
            time.sleep(settings.poll_interval_seconds)
    except KeyboardInterrupt:
        logger.info("Poller stopped")


if __name__ == "__main__":
    main()
