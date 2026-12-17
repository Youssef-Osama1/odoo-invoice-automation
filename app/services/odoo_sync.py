import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.clients.odoo import OdooClient
from app.models import Vendor
from app.models.enums import MatchPolicy

SERVICE_VENDOR_TAG = "Service Vendor"

logger = logging.getLogger(__name__)


def odoo_value(value: Any) -> Any:
    return None if value is False else value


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
