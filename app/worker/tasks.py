import logging

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.models import Invoice
from app.services.invoice_queue import claim_invoice, fail_invoice
from app.services.storage import FileStorage, file_hash
from app.worker.celery_app import celery_app

logger = logging.getLogger(__name__)


def stored_file_problem(storage: FileStorage, invoice: Invoice) -> str | None:
    path = storage.path_of(invoice.file_path)
    if not path.is_file():
        return "Stored file is missing"
    if file_hash(path.read_bytes()) != invoice.file_hash:
        return "Stored file does not match its hash"
    return None


def handle_invoice(session: Session, storage: FileStorage, invoice_id: int) -> Invoice | None:
    invoice = claim_invoice(session, invoice_id)
    if invoice is None:
        logger.info("Invoice %s is not waiting to be processed, skipping", invoice_id)
        return None
    logger.info("Claimed invoice %s, attempt %s", invoice_id, invoice.attempts)
    problem = stored_file_problem(storage, invoice)
    if problem is not None:
        fail_invoice(session, invoice_id, problem)
        logger.error("Invoice %s failed: %s", invoice_id, problem)
        return None
    logger.info("Invoice %s file checked, ready for reading", invoice_id)
    return invoice


@celery_app.task
def process_invoice(invoice_id: int) -> None:
    storage = FileStorage(get_settings().storage_dir)
    with SessionLocal() as session:
        handle_invoice(session, storage, invoice_id)
