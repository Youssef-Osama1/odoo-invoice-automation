import logging
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from sqlalchemy.orm import Session

from app.ai.extractor import build_extractor, extract_invoice
from app.ai.models import groq_model
from app.ai.reader import UnreadableInvoice, build_converter, pdf_to_markdown
from app.core.config import get_settings
from app.core.database import SessionLocal
from app.core.tracing import setup_tracing
from app.models import Invoice
from app.models.enums import AuditEvent, InvoiceStatus
from app.schemas.extraction import InvoiceExtraction
from app.services.audit import record_event
from app.services.extraction import save_extraction, save_markdown
from app.services.invoice_queue import claim_invoice, fail_invoice, release_for_retry
from app.services.storage import FileStorage, file_hash
from app.services.validation.findings import Tolerances
from app.services.validation.validate import record_extraction_failure, validate_invoice
from app.worker.celery_app import celery_app

logger = logging.getLogger(__name__)

RETRY_DELAY_SECONDS = 30


@dataclass(frozen=True)
class Pipeline:
    storage: FileStorage
    read: Callable[[Path], str]
    extract: Callable[[str], InvoiceExtraction]
    max_attempts: int
    retry: Callable[[int, int], None]
    tolerances: Tolerances


def stored_file_problem(storage: FileStorage, invoice: Invoice) -> str | None:
    path = storage.path_of(invoice.file_path)
    if not path.is_file():
        return "Stored file is missing"
    if file_hash(path.read_bytes()) != invoice.file_hash:
        return "Stored file does not match its hash"
    return None


def read_and_extract(session: Session, pipeline: Pipeline, invoice: Invoice) -> None:
    if invoice.markdown is None:
        markdown = pipeline.read(pipeline.storage.path_of(invoice.file_path))
        save_markdown(session, invoice, markdown)
        session.commit()
        logger.info("Invoice %s read, %d characters", invoice.id, len(markdown))
    if invoice.extraction is None:
        extraction = pipeline.extract(invoice.markdown)
        save_extraction(session, invoice, extraction)
        record_event(session, invoice.id, AuditEvent.EXTRACTED, lines=len(extraction.lines))
        logger.info("Invoice %s extracted with %d lines", invoice.id, len(extraction.lines))
    invoice.status = InvoiceStatus.VALIDATING
    session.commit()


def validate(session: Session, pipeline: Pipeline, invoice: Invoice) -> None:
    findings = validate_invoice(session, invoice, pipeline.tolerances)
    session.commit()
    logger.info(
        "Invoice %s validated: %s, exceptions %s",
        invoice.id,
        invoice.status.value,
        [finding.type.value for finding in findings],
    )


def handle_failure(
    session: Session, pipeline: Pipeline, invoice: Invoice, error: Exception
) -> None:
    session.rollback()
    message = f"{type(error).__name__}: {error}"
    if invoice.attempts >= pipeline.max_attempts:
        fail_invoice(session, invoice.id, f"Gave up after {invoice.attempts} attempts: {message}")
        logger.error("Invoice %s failed for good: %s", invoice.id, message)
        return
    if not release_for_retry(session, invoice.id, message):
        return
    logger.warning("Invoice %s will be retried: %s", invoice.id, message)
    try:
        pipeline.retry(invoice.id, RETRY_DELAY_SECONDS * invoice.attempts)
    except Exception:
        logger.exception("Could not queue the retry of invoice %s, the sweeper will", invoice.id)


def handle_invoice(session: Session, pipeline: Pipeline, invoice_id: int) -> Invoice | None:
    invoice = claim_invoice(session, invoice_id)
    if invoice is None:
        logger.info("Invoice %s is not waiting to be processed, skipping", invoice_id)
        return None
    logger.info("Claimed invoice %s, attempt %s", invoice_id, invoice.attempts)
    problem = stored_file_problem(pipeline.storage, invoice)
    if problem is not None:
        fail_invoice(session, invoice_id, problem)
        logger.error("Invoice %s failed: %s", invoice_id, problem)
        return None
    try:
        read_and_extract(session, pipeline, invoice)
        validate(session, pipeline, invoice)
    except UnreadableInvoice as error:
        session.rollback()
        record_extraction_failure(session, invoice, str(error))
        session.commit()
        logger.warning("Invoice %s could not be read: %s", invoice_id, error)
        return invoice
    except Exception as error:
        handle_failure(session, pipeline, invoice, error)
        return None
    return invoice


@lru_cache
def get_pipeline() -> Pipeline:
    settings = get_settings()
    setup_tracing(settings)
    converter = build_converter()
    agent = build_extractor(groq_model(settings, settings.extraction_model))
    return Pipeline(
        storage=FileStorage(settings.storage_dir),
        read=lambda path: pdf_to_markdown(converter, path, settings.max_invoice_pages),
        extract=lambda markdown: extract_invoice(agent, markdown),
        max_attempts=settings.max_attempts,
        retry=lambda invoice_id, delay: process_invoice.apply_async((invoice_id,), countdown=delay),
        tolerances=Tolerances.from_settings(settings),
    )


@celery_app.task
def process_invoice(invoice_id: int) -> None:
    pipeline = get_pipeline()
    with SessionLocal() as session:
        handle_invoice(session, pipeline, invoice_id)
