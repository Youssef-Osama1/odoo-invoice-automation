import logging

from app.clients.odoo import build_odoo_client
from app.core.database import SessionLocal
from app.core.logging import setup_logging
from app.services.odoo_sync import sync_all

logger = logging.getLogger(__name__)


def main() -> None:
    setup_logging()
    odoo = build_odoo_client()
    with SessionLocal() as session:
        counts = sync_all(odoo, session)
        session.commit()
    logger.info("Odoo sync done: %s", counts)


if __name__ == "__main__":
    main()
