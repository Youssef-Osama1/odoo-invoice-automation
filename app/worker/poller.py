import logging
import time
from collections.abc import Callable
from datetime import timedelta

from sqlalchemy.orm import Session

from app.clients.gmail import GmailClient, pdf_attachments, sender_email
from app.core.config import Settings, get_settings
from app.core.database import SessionLocal
from app.core.logging import setup_logging
from app.models.enums import InvoiceSource
from app.services.intake import IntakeError, receive_invoice
from app.services.invoice_queue import (
    fail_exhausted_invoices,
    fail_exhausted_postings,
    release_stuck_invoices,
    release_stuck_postings,
)
from app.services.storage import FileStorage
from app.worker.enqueue import enqueue_invoice, enqueue_posting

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


def sweep(session: Session, settings: Settings) -> list[int]:
    stuck_after = timedelta(minutes=settings.stuck_after_minutes)
    failed_ids = fail_exhausted_invoices(session, stuck_after, settings.max_attempts)
    if failed_ids:
        logger.error(
            "Gave up on %d invoices after %d attempts: %s",
            len(failed_ids),
            settings.max_attempts,
            failed_ids,
        )
    stuck_ids = release_stuck_invoices(session, stuck_after)
    if stuck_ids:
        logger.warning("Requeued %d stuck invoices: %s", len(stuck_ids), stuck_ids)
    return stuck_ids


def sweep_postings(session: Session, settings: Settings) -> list[int]:
    stuck_after = timedelta(minutes=settings.stuck_after_minutes)
    failed_ids = fail_exhausted_postings(session, stuck_after, settings.max_attempts)
    if failed_ids:
        logger.error("Gave up posting %d invoices: %s", len(failed_ids), failed_ids)
    stuck_ids = release_stuck_postings(session, stuck_after)
    if stuck_ids:
        logger.warning("Requeued posting of %d invoices: %s", len(stuck_ids), stuck_ids)
    return stuck_ids


def run_cycle(
    gmail: GmailClient,
    storage: FileStorage,
    settings: Settings,
    enqueue: Callable[[int], bool] = enqueue_invoice,
    enqueue_post: Callable[[int], bool] = enqueue_posting,
) -> list[int]:
    stuck_ids: list[int] = []
    new_ids: list[int] = []
    posting_ids: list[int] = []
    with SessionLocal() as session:
        try:
            stuck_ids = sweep(session, settings)
        except Exception:
            session.rollback()
            logger.exception("Sweep failed, will retry next cycle")
        try:
            posting_ids = sweep_postings(session, settings)
        except Exception:
            session.rollback()
            logger.exception("Posting sweep failed, will retry next cycle")
        try:
            new_ids = poll_once(gmail, session, storage, settings.max_invoice_bytes)
        except Exception:
            session.rollback()
            logger.exception("Poll failed, will retry next cycle")
    for invoice_id in stuck_ids + new_ids:
        enqueue(invoice_id)
    for invoice_id in posting_ids:
        enqueue_post(invoice_id)
    if new_ids:
        logger.info("Queued %d new invoices: %s", len(new_ids), new_ids)
    return stuck_ids + new_ids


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
