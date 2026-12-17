import logging

from app.worker.tasks import process_invoice

logger = logging.getLogger(__name__)


def enqueue_invoice(invoice_id: int) -> bool:
    try:
        process_invoice.delay(invoice_id)
    except Exception:
        logger.exception("Could not queue invoice %s, the sweeper will queue it", invoice_id)
        return False
    return True
