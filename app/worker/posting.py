import logging
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from functools import lru_cache

from sqlalchemy.orm import Session

from app.clients.odoo import OdooClient, build_odoo_client
from app.core.config import get_settings
from app.core.database import SessionLocal
from app.models import Invoice
from app.models.enums import InvoiceStatus
from app.services.invoice_queue import claim_posting, fail_invoice, release_posting_for_retry
from app.services.posting import (
    PostingBlocked,
    attach_pdf,
    check_total,
    create_bill,
    find_existing_bill,
    mark_posted,
    post_bill,
    read_bill,
    refresh_po_lines,
)
from app.services.storage import FileStorage
from app.worker.celery_app import celery_app

logger = logging.getLogger(__name__)

RETRY_DELAY_SECONDS = 30
POSTING = (InvoiceStatus.POSTING,)


@dataclass(frozen=True)
class Poster:
    connect: Callable[[], OdooClient]
    storage: FileStorage
    amount_tolerance: Decimal
    max_attempts: int
    retry: Callable[[int, int], None]


def ensure_bill(session: Session, odoo: OdooClient, invoice: Invoice) -> bool:
    if invoice.vendor is None:
        raise PostingBlocked("Invoice has no matched vendor")
    if invoice.odoo_bill_id is not None:
        return False
    existing = find_existing_bill(odoo, invoice)
    if existing is not None:
        invoice.odoo_bill_id = existing["id"]
        logger.warning(
            "Invoice %s already has bill %s in Odoo, using it", invoice.id, existing["id"]
        )
    else:
        invoice.odoo_bill_id = create_bill(odoo, invoice)
        logger.info("Invoice %s: draft bill %s created", invoice.id, invoice.odoo_bill_id)
    session.commit()
    return existing is not None


def post_to_odoo(session: Session, odoo: OdooClient, poster: Poster, invoice: Invoice) -> None:
    adopted = ensure_bill(session, odoo, invoice)
    bill = read_bill(odoo, invoice.odoo_bill_id)
    if bill["state"] != "posted":
        attach_pdf(odoo, poster.storage, invoice, bill["id"])
        check_total(bill, invoice, poster.amount_tolerance)
        bill = post_bill(odoo, bill["id"])
    mark_posted(session, invoice, bill, adopted)
    session.commit()
    logger.info("Invoice %s posted as %s", invoice.id, bill["name"])


def refresh_after_posting(session: Session, odoo: OdooClient, invoice: Invoice) -> None:
    try:
        refresh_po_lines(odoo, invoice)
        session.commit()
    except Exception:
        session.rollback()
        logger.exception("Invoice %s posted, but its PO lines could not be refreshed", invoice.id)


def handle_posting_failure(
    session: Session, poster: Poster, invoice: Invoice, error: Exception
) -> None:
    session.rollback()
    message = f"{type(error).__name__}: {error}"
    if invoice.post_attempts >= poster.max_attempts:
        fail_invoice(
            session,
            invoice.id,
            f"Gave up posting after {invoice.post_attempts} attempts: {message}",
            POSTING,
        )
        logger.error("Invoice %s could not be posted: %s", invoice.id, message)
        return
    if not release_posting_for_retry(session, invoice.id, message):
        return
    logger.warning("Posting invoice %s will be retried: %s", invoice.id, message)
    try:
        poster.retry(invoice.id, RETRY_DELAY_SECONDS * invoice.post_attempts)
    except Exception:
        logger.exception("Could not queue the posting retry of invoice %s", invoice.id)


def handle_posting(session: Session, poster: Poster, invoice_id: int) -> Invoice | None:
    invoice = claim_posting(session, invoice_id)
    if invoice is None:
        logger.info("Invoice %s is not waiting to be posted, skipping", invoice_id)
        return None
    logger.info("Posting invoice %s, attempt %s", invoice_id, invoice.post_attempts)
    odoo = poster.connect()
    try:
        try:
            post_to_odoo(session, odoo, poster, invoice)
        except PostingBlocked as error:
            session.rollback()
            fail_invoice(session, invoice_id, str(error), POSTING)
            logger.warning("Invoice %s cannot be posted: %s", invoice_id, error)
            return None
        except Exception as error:
            handle_posting_failure(session, poster, invoice, error)
            return None
        refresh_after_posting(session, odoo, invoice)
        return invoice
    finally:
        odoo.close()


@lru_cache
def get_poster() -> Poster:
    settings = get_settings()
    return Poster(
        connect=build_odoo_client,
        storage=FileStorage(settings.storage_dir),
        amount_tolerance=settings.amount_tolerance,
        max_attempts=settings.max_attempts,
        retry=lambda invoice_id, delay: post_invoice.apply_async((invoice_id,), countdown=delay),
    )


@celery_app.task
def post_invoice(invoice_id: int) -> None:
    poster = get_poster()
    with SessionLocal() as session:
        handle_posting(session, poster, invoice_id)
