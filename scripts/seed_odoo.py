import logging

from app.clients.odoo import OdooClient, build_odoo_client
from app.core.config import get_settings
from app.core.logging import setup_logging

COMPANY_NAME = "GenZ's"

VENDORS = [
    {"name": "YONYO", "vat": "000100101"},
    {"name": "VOID", "vat": "000100202"},
    {"name": "27", "vat": "000100303"},
    {"name": "KYMA", "vat": "000100404"},
    {"name": "DUKE", "vat": "000100505"},
    {"name": "VEGA", "vat": "000100606"},
]

logger = logging.getLogger(__name__)


def seed_company(odoo: OdooClient) -> int:
    company = odoo.search_read("res.company", [], ["name"], limit=1)[0]
    odoo.call("res.company", "write", ids=[company["id"]], vals={"name": COMPANY_NAME})
    logger.info("Company %s renamed to %s", company["id"], COMPANY_NAME)
    return company["id"]


def find_country_id(odoo: OdooClient, code: str) -> int:
    return odoo.search_read("res.country", [("code", "=", code)], ["id"], limit=1)[0]["id"]


def seed_vendors(odoo: OdooClient, country_id: int) -> dict[str, int]:
    vendor_ids: dict[str, int] = {}
    for vendor in VENDORS:
        found = odoo.search_read("res.partner", [("vat", "=", vendor["vat"])], ["id"], limit=1)
        if found:
            vendor_ids[vendor["name"]] = found[0]["id"]
            continue
        vals = {**vendor, "is_company": True, "supplier_rank": 1, "country_id": country_id}
        created = odoo.call("res.partner", "create", vals_list=[vals])
        vendor_ids[vendor["name"]] = created[0]
        logger.info("Vendor %s created with id %s", vendor["name"], created[0])
    return vendor_ids


def main() -> None:
    setup_logging()
    admin_key = get_settings().odoo_admin_api_key
    if admin_key is None:
        raise SystemExit("ODOO_ADMIN_API_KEY is not set")
    odoo = build_odoo_client(api_key=admin_key)
    seed_company(odoo)
    egypt_id = find_country_id(odoo, "EG")
    seed_vendors(odoo, egypt_id)


if __name__ == "__main__":
    main()
