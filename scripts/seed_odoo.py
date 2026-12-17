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

PRODUCTS = [
    {"default_code": "TEE-OVS", "name": "Oversized T-Shirt", "standard_price": 350},
    {"default_code": "HOOD-BSC", "name": "Basic Hoodie", "standard_price": 750},
    {"default_code": "PANT-CRG", "name": "Cargo Pants", "standard_price": 650},
    {"default_code": "CAP-BSB", "name": "Baseball Cap", "standard_price": 250},
    {"default_code": "BAG-TOT", "name": "Canvas Tote Bag", "standard_price": 300},
    {"default_code": "SOCK-3PK", "name": "Socks 3-Pack", "standard_price": 120},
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


def seed_products(odoo: OdooClient) -> dict[str, int]:
    product_ids: dict[str, int] = {}
    for product in PRODUCTS:
        code = product["default_code"]
        found = odoo.search_read("product.template", [("default_code", "=", code)], ["id"], limit=1)
        if found:
            product_ids[code] = found[0]["id"]
            continue
        vals = {**product, "type": "consu", "is_storable": True, "purchase_method": "receive"}
        created = odoo.call("product.template", "create", vals_list=[vals])
        product_ids[code] = created[0]
        logger.info("Product %s created with id %s", code, created[0])
    return product_ids


def main() -> None:
    setup_logging()
    admin_key = get_settings().odoo_admin_api_key
    if admin_key is None:
        raise SystemExit("ODOO_ADMIN_API_KEY is not set")
    odoo = build_odoo_client(api_key=admin_key)
    seed_company(odoo)
    egypt_id = find_country_id(odoo, "EG")
    seed_vendors(odoo, egypt_id)
    seed_products(odoo)


if __name__ == "__main__":
    main()
