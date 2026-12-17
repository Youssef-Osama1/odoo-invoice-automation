import logging

from app.clients.odoo import OdooClient, build_odoo_client
from app.core.config import get_settings
from app.core.logging import setup_logging

COMPANY_NAME = "GenZ's"

logger = logging.getLogger(__name__)


def seed_company(odoo: OdooClient) -> int:
    company = odoo.search_read("res.company", [], ["name"], limit=1)[0]
    odoo.call("res.company", "write", ids=[company["id"]], vals={"name": COMPANY_NAME})
    logger.info("Company %s renamed to %s", company["id"], COMPANY_NAME)
    return company["id"]


def main() -> None:
    setup_logging()
    admin_key = get_settings().odoo_admin_api_key
    if admin_key is None:
        raise SystemExit("ODOO_ADMIN_API_KEY is not set")
    odoo = build_odoo_client(api_key=admin_key)
    seed_company(odoo)


if __name__ == "__main__":
    main()
