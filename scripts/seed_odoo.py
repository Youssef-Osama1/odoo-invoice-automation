import logging

from app.clients.odoo import OdooClient, build_odoo_client
from app.core.config import get_settings
from app.core.logging import setup_logging
from app.services.odoo_sync import SERVICE_VENDOR_TAG

COMPANY_NAME = "GenZ's"

SERVICE_TAG = SERVICE_VENDOR_TAG

VENDORS = [
    {"name": "YONYO", "vat": "000100101", "iban": "EG050000000000000000000100101"},
    {"name": "VOID", "vat": "000100202", "iban": "EG750000000000000000000100102"},
    {"name": "27", "vat": "000100303", "iban": "EG480000000000000000000100103"},
    {"name": "KYMA", "vat": "000100404", "iban": "EG210000000000000000000100104"},
    {"name": "DUKE", "vat": "000100505", "iban": "EG910000000000000000000100105"},
    {"name": "VEGA", "vat": "000100606", "iban": "EG640000000000000000000100106"},
    {
        "name": "Swift Courier",
        "vat": "000100707",
        "iban": "EG370000000000000000000100107",
        "service": True,
    },
    {
        "name": "Mall Management Co.",
        "vat": "000100808",
        "iban": "EG100000000000000000000100108",
        "service": True,
    },
]

PRODUCTS = [
    {"default_code": "TEE-OVS", "name": "Oversized T-Shirt", "standard_price": 350},
    {"default_code": "HOOD-BSC", "name": "Basic Hoodie", "standard_price": 750},
    {"default_code": "PANT-CRG", "name": "Cargo Pants", "standard_price": 650},
    {"default_code": "CAP-BSB", "name": "Baseball Cap", "standard_price": 250},
    {"default_code": "BAG-TOT", "name": "Canvas Tote Bag", "standard_price": 300},
    {"default_code": "SOCK-3PK", "name": "Socks 3-Pack", "standard_price": 120},
]

PURCHASE_ORDERS = [
    {
        "vendor": "YONYO",
        "ref": "YONYO-SO-1001",
        "lines": [("TEE-OVS", 20, 350), ("HOOD-BSC", 10, 750)],
    },
    {"vendor": "VOID", "ref": "VOID-SO-2001", "lines": [("HOOD-BSC", 30, 750)]},
    {"vendor": "27", "ref": "27-SO-3001", "lines": [("SOCK-3PK", 50, 120), ("CAP-BSB", 20, 250)]},
    {"vendor": "KYMA", "ref": "KYMA-SO-4001", "lines": [("PANT-CRG", 25, 650)]},
    {"vendor": "DUKE", "ref": "DUKE-SO-5001", "lines": [("BAG-TOT", 40, 300)]},
    {
        "vendor": "VEGA",
        "ref": "VEGA-SO-6001",
        "lines": [("HOOD-BSC", 40, 750), ("PANT-CRG", 20, 650)],
    },
]

RECEIPTS = {
    "YONYO-SO-1001": {"TEE-OVS": 20, "HOOD-BSC": 10},
    "VOID-SO-2001": {"HOOD-BSC": 25},
    "KYMA-SO-4001": {"PANT-CRG": 25},
    "DUKE-SO-5001": {"BAG-TOT": 40},
    "VEGA-SO-6001": {"HOOD-BSC": 40, "PANT-CRG": 20},
}

logger = logging.getLogger(__name__)


def seed_company(odoo: OdooClient) -> int:
    company = odoo.search_read("res.company", [], ["name"], limit=1)[0]
    odoo.call("res.company", "write", ids=[company["id"]], vals={"name": COMPANY_NAME})
    logger.info("Company %s renamed to %s", company["id"], COMPANY_NAME)
    return company["id"]


def find_country_id(odoo: OdooClient, code: str) -> int:
    return odoo.search_read("res.country", [("code", "=", code)], ["id"], limit=1)[0]["id"]


def seed_service_tag(odoo: OdooClient) -> int:
    found = odoo.search_read("res.partner.category", [("name", "=", SERVICE_TAG)], ["id"], limit=1)
    if found:
        return found[0]["id"]
    tag_id = odoo.call("res.partner.category", "create", vals_list=[{"name": SERVICE_TAG}])[0]
    logger.info("Tag %s created with id %s", SERVICE_TAG, tag_id)
    return tag_id


def seed_vendors(odoo: OdooClient, country_id: int, service_tag_id: int) -> dict[str, int]:
    vendor_ids: dict[str, int] = {}
    for vendor in VENDORS:
        found = odoo.search_read("res.partner", [("vat", "=", vendor["vat"])], ["id"], limit=1)
        if found:
            vendor_ids[vendor["name"]] = found[0]["id"]
            continue
        vals = {
            "name": vendor["name"],
            "vat": vendor["vat"],
            "is_company": True,
            "supplier_rank": 1,
            "country_id": country_id,
        }
        if vendor.get("service"):
            vals["category_id"] = [(6, 0, [service_tag_id])]
        created = odoo.call("res.partner", "create", vals_list=[vals])
        vendor_ids[vendor["name"]] = created[0]
        logger.info("Vendor %s created with id %s", vendor["name"], created[0])
    return vendor_ids


def seed_bank_accounts(odoo: OdooClient, vendor_ids: dict[str, int]) -> None:
    for vendor in VENDORS:
        iban = vendor["iban"]
        found = odoo.search_read("res.partner.bank", [("acc_number", "=", iban)], ["id"], limit=1)
        if found:
            continue
        vals = {"acc_number": iban, "partner_id": vendor_ids[vendor["name"]]}
        odoo.call("res.partner.bank", "create", vals_list=[vals])
        logger.info("Bank account added for %s", vendor["name"])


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


def find_variant_ids(odoo: OdooClient, codes: list[str]) -> dict[str, int]:
    variants = odoo.search_read(
        "product.product", [("default_code", "in", codes)], ["default_code"]
    )
    return {variant["default_code"]: variant["id"] for variant in variants}


def seed_purchase_orders(
    odoo: OdooClient, vendor_ids: dict[str, int], variant_ids: dict[str, int]
) -> dict[str, int]:
    po_ids: dict[str, int] = {}
    for po in PURCHASE_ORDERS:
        found = odoo.search_read(
            "purchase.order", [("partner_ref", "=", po["ref"])], ["state"], limit=1
        )
        if found:
            po_id, state = found[0]["id"], found[0]["state"]
        else:
            lines = [
                (0, 0, {"product_id": variant_ids[code], "product_qty": qty, "price_unit": price})
                for code, qty, price in po["lines"]
            ]
            vals = {
                "partner_id": vendor_ids[po["vendor"]],
                "partner_ref": po["ref"],
                "order_line": lines,
            }
            po_id = odoo.call("purchase.order", "create", vals_list=[vals])[0]
            state = "draft"
            logger.info("Purchase order %s created with id %s", po["ref"], po_id)
        if state == "draft":
            odoo.call("purchase.order", "button_confirm", ids=[po_id])
            logger.info("Purchase order %s confirmed", po["ref"])
        po_ids[po["ref"]] = po_id
    return po_ids


def seed_receipts(odoo: OdooClient, po_ids: dict[str, int], variant_ids: dict[str, int]) -> None:
    codes = {variant_id: code for code, variant_id in variant_ids.items()}
    for ref, received in RECEIPTS.items():
        picking = odoo.search_read(
            "stock.picking", [("purchase_id", "=", po_ids[ref])], ["state"], limit=1
        )[0]
        if picking["state"] == "done":
            continue
        moves = odoo.search_read("stock.move", [("picking_id", "=", picking["id"])], ["product_id"])
        for move in moves:
            code = codes[move["product_id"][0]]
            odoo.call(
                "stock.move",
                "write",
                ids=[move["id"]],
                vals={"quantity": received[code], "picked": True},
            )
        odoo.call(
            "stock.picking",
            "button_validate",
            ids=[picking["id"]],
            context={"skip_backorder": True, "picking_ids_not_to_backorder": [picking["id"]]},
        )
        logger.info("Receipt for %s validated", ref)


def main() -> None:
    setup_logging()
    admin_key = get_settings().odoo_admin_api_key
    if admin_key is None:
        raise SystemExit("ODOO_ADMIN_API_KEY is not set")
    odoo = build_odoo_client(api_key=admin_key)
    seed_company(odoo)
    egypt_id = find_country_id(odoo, "EG")
    service_tag_id = seed_service_tag(odoo)
    vendor_ids = seed_vendors(odoo, egypt_id, service_tag_id)
    seed_bank_accounts(odoo, vendor_ids)
    seed_products(odoo)
    variant_ids = find_variant_ids(odoo, [p["default_code"] for p in PRODUCTS])
    po_ids = seed_purchase_orders(odoo, vendor_ids, variant_ids)
    seed_receipts(odoo, po_ids, variant_ids)


if __name__ == "__main__":
    main()
