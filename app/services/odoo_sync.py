import logging
from collections import defaultdict
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.clients.odoo import OdooClient
from app.models import GlAccount, PoLine, PurchaseOrder, Vendor
from app.models.enums import MatchPolicy

SERVICE_VENDOR_TAG = "Service Vendor"
CONFIRMED_PO_STATES = ["purchase", "done"]
EXPENSE_ACCOUNT_TYPES = ["expense", "expense_direct_cost"]
PO_FIELDS = [
    "name",
    "partner_id",
    "partner_ref",
    "state",
    "date_order",
    "amount_untaxed",
    "amount_tax",
    "amount_total",
]
PO_LINE_FIELDS = [
    "order_id",
    "product_id",
    "name",
    "product_qty",
    "qty_received",
    "qty_invoiced",
    "price_unit",
]

logger = logging.getLogger(__name__)


def odoo_value(value: Any) -> Any:
    return None if value is False else value


def to_decimal(value: float) -> Decimal:
    return Decimal(str(value))


def parse_odoo_datetime(value: str) -> datetime:
    return datetime.fromisoformat(value).replace(tzinfo=UTC)


def find_service_tag_id(odoo: OdooClient) -> int | None:
    found = odoo.search_read(
        "res.partner.category", [("name", "=", SERVICE_VENDOR_TAG)], ["id"], limit=1
    )
    return found[0]["id"] if found else None


def fetch_ibans(odoo: OdooClient, partner_ids: list[int]) -> dict[int, str]:
    accounts = odoo.search_read(
        "res.partner.bank", [("partner_id", "in", partner_ids)], ["partner_id", "acc_number"]
    )
    ibans: dict[int, str] = {}
    for account in accounts:
        ibans.setdefault(account["partner_id"][0], account["acc_number"])
    return ibans


def sync_vendors(odoo: OdooClient, session: Session) -> int:
    partners = odoo.search_read(
        "res.partner", [("supplier_rank", ">", 0)], ["name", "vat", "category_id"]
    )
    service_tag_id = find_service_tag_id(odoo)
    ibans = fetch_ibans(odoo, [partner["id"] for partner in partners])
    existing = {vendor.odoo_id: vendor for vendor in session.scalars(select(Vendor))}
    for partner in partners:
        vendor = existing.get(partner["id"]) or Vendor(odoo_id=partner["id"])
        vendor.name = partner["name"]
        vendor.tax_id = odoo_value(partner["vat"])
        vendor.iban = ibans.get(partner["id"])
        is_service = service_tag_id in partner["category_id"]
        vendor.match_policy = MatchPolicy.NONE if is_service else MatchPolicy.THREE_WAY
        session.add(vendor)
    session.flush()
    logger.info("Synced %s vendors", len(partners))
    return len(partners)


def fetch_product_codes(odoo: OdooClient, product_ids: list[int]) -> dict[int, str | None]:
    products = odoo.search_read("product.product", [("id", "in", product_ids)], ["default_code"])
    return {product["id"]: odoo_value(product["default_code"]) for product in products}


def sync_po_lines(
    order: PurchaseOrder, odoo_lines: list[dict], product_codes: dict[int, str | None]
) -> None:
    existing = {line.odoo_id: line for line in order.lines}
    odoo_ids = {odoo_line["id"] for odoo_line in odoo_lines}
    for line in list(order.lines):
        if line.odoo_id not in odoo_ids:
            order.lines.remove(line)
    for odoo_line in odoo_lines:
        line = existing.get(odoo_line["id"])
        if line is None:
            line = PoLine(odoo_id=odoo_line["id"])
            order.lines.append(line)
        product = odoo_line["product_id"]
        line.product_code = product_codes.get(product[0]) if product else None
        line.description = odoo_line["name"]
        line.quantity = to_decimal(odoo_line["product_qty"])
        line.qty_received = to_decimal(odoo_line["qty_received"])
        line.qty_invoiced = to_decimal(odoo_line["qty_invoiced"])
        line.price_unit = to_decimal(odoo_line["price_unit"])


def sync_purchase_orders(odoo: OdooClient, session: Session) -> int:
    odoo_orders = odoo.search_read(
        "purchase.order",
        [("state", "in", CONFIRMED_PO_STATES)],
        PO_FIELDS,
    )
    odoo_lines = odoo.search_read(
        "purchase.order.line",
        [("order_id", "in", [order["id"] for order in odoo_orders]), ("display_type", "=", False)],
        PO_LINE_FIELDS,
    )
    product_ids = sorted({line["product_id"][0] for line in odoo_lines if line["product_id"]})
    product_codes = fetch_product_codes(odoo, product_ids)
    lines_by_order: dict[int, list[dict]] = defaultdict(list)
    for odoo_line in odoo_lines:
        lines_by_order[odoo_line["order_id"][0]].append(odoo_line)
    vendors = {vendor.odoo_id: vendor for vendor in session.scalars(select(Vendor))}
    existing = {order.odoo_id: order for order in session.scalars(select(PurchaseOrder))}
    synced = 0
    for odoo_order in odoo_orders:
        vendor = vendors.get(odoo_order["partner_id"][0])
        if vendor is None:
            logger.warning(
                "Skipping %s: vendor %s is not synced",
                odoo_order["name"],
                odoo_order["partner_id"][1],
            )
            continue
        order = existing.get(odoo_order["id"]) or PurchaseOrder(odoo_id=odoo_order["id"])
        order.name = odoo_order["name"]
        order.vendor = vendor
        order.vendor_ref = odoo_value(odoo_order["partner_ref"])
        order.state = odoo_order["state"]
        order.order_date = parse_odoo_datetime(odoo_order["date_order"])
        order.amount_untaxed = to_decimal(odoo_order["amount_untaxed"])
        order.amount_tax = to_decimal(odoo_order["amount_tax"])
        order.amount_total = to_decimal(odoo_order["amount_total"])
        sync_po_lines(order, lines_by_order[odoo_order["id"]], product_codes)
        session.add(order)
        synced += 1
    session.flush()
    logger.info("Synced %s purchase orders", synced)
    return synced


def sync_gl_accounts(odoo: OdooClient, session: Session) -> int:
    odoo_accounts = odoo.search_read(
        "account.account",
        [("account_type", "in", EXPENSE_ACCOUNT_TYPES)],
        ["code", "name", "account_type"],
    )
    existing = {account.odoo_id: account for account in session.scalars(select(GlAccount))}
    for odoo_account in odoo_accounts:
        account = existing.get(odoo_account["id"]) or GlAccount(odoo_id=odoo_account["id"])
        account.code = odoo_account["code"]
        account.name = odoo_account["name"]
        account.account_type = odoo_account["account_type"]
        session.add(account)
    session.flush()
    logger.info("Synced %s GL accounts", len(odoo_accounts))
    return len(odoo_accounts)


def sync_all(odoo: OdooClient, session: Session) -> dict[str, int]:
    return {
        "vendors": sync_vendors(odoo, session),
        "purchase_orders": sync_purchase_orders(odoo, session),
        "gl_accounts": sync_gl_accounts(odoo, session),
    }
