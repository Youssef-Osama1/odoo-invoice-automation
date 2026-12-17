from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy.orm import Session

from app.models import PoLine, PurchaseOrder, Vendor
from app.models.enums import MatchPolicy
from scripts.seed_odoo import PRODUCTS, PURCHASE_ORDERS, RECEIPTS, VENDORS

ORDER_DATE = datetime(2026, 12, 1, tzinfo=UTC)
TAX_RATE = Decimal("0.14")
PRODUCT_NAMES = {product["default_code"]: product["name"] for product in PRODUCTS}
PO_NAMES = {po["ref"]: f"P{number:05d}" for number, po in enumerate(PURCHASE_ORDERS, start=1)}


def vendor_odoo_id(position: int) -> int:
    return 100 + position


def add_vendors(session: Session) -> dict[str, Vendor]:
    vendors = {}
    for position, values in enumerate(VENDORS, start=1):
        vendor = Vendor(
            odoo_id=vendor_odoo_id(position),
            name=values["name"],
            tax_id=values["vat"],
            iban=values["iban"],
            match_policy=MatchPolicy.NONE if values.get("service") else MatchPolicy.THREE_WAY,
        )
        session.add(vendor)
        vendors[vendor.name] = vendor
    session.flush()
    return vendors


def add_order(session: Session, vendor: Vendor, po: dict, number: int) -> PurchaseOrder:
    received = RECEIPTS.get(po["ref"], {})
    untaxed = sum((Decimal(qty) * Decimal(price) for _, qty, price in po["lines"]), Decimal("0"))
    order = PurchaseOrder(
        odoo_id=1000 + number,
        name=PO_NAMES[po["ref"]],
        vendor=vendor,
        vendor_ref=po["ref"],
        state="purchase",
        order_date=ORDER_DATE,
        amount_untaxed=untaxed,
        amount_tax=untaxed * TAX_RATE,
        amount_total=untaxed * (1 + TAX_RATE),
    )
    for position, (code, qty, price) in enumerate(po["lines"], start=1):
        order.lines.append(
            PoLine(
                odoo_id=10000 + number * 10 + position,
                product_code=code,
                description=f"[{code}] {PRODUCT_NAMES[code]}",
                quantity=Decimal(qty),
                qty_received=Decimal(received.get(code, 0)),
                qty_invoiced=Decimal("0"),
                price_unit=Decimal(price),
            )
        )
    session.add(order)
    return order


def add_reference_data(session: Session) -> None:
    vendors = add_vendors(session)
    for number, po in enumerate(PURCHASE_ORDERS, start=1):
        add_order(session, vendors[po["vendor"]], po, number)
    session.flush()
