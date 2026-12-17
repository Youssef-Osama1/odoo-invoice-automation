from decimal import Decimal

from app.models import InvoiceException
from app.models.enums import ExceptionType, InvoiceStatus
from tests.odoo_fakes import InMemoryOdoo
from tests.validation_helpers import add_invoice, add_order, add_vendor

TAX_ID = 2
TAX_RATE = Decimal("0.14")
HOODIE_PRODUCT = [2, "[HOOD-BSC] Basic Hoodie"]


def line_amount(line: dict) -> Decimal:
    base = Decimal(str(line["quantity"])) * Decimal(str(line["price_unit"]))
    taxes = line.get("tax_ids")
    taxed = taxes[0][2] if taxes else bool(line.get("product_id"))
    return base * (1 + TAX_RATE) if taxed else base


class FakeAccounting(InMemoryOdoo):
    def __init__(self, po_lines: list[dict] | None = None) -> None:
        super().__init__(
            {
                "res.company": [
                    {
                        "id": 1,
                        "currency_id": [75, "EGP"],
                        "account_purchase_tax_id": [TAX_ID, "14%"],
                    }
                ],
                "purchase.order.line": po_lines or [],
                "account.move": [],
                "ir.attachment": [],
            }
        )
        self.methods["account.move/create"] = self.create_bill
        self.methods["account.move/action_post"] = self.action_post
        self.methods["account.move/message_post"] = lambda body: [1]

    def create_bill(self, body: dict) -> list[int]:
        [values] = body["vals_list"]
        lines = [command[2] for command in values["invoice_line_ids"]]
        total = sum((line_amount(line) for line in lines), Decimal("0"))
        bill = {**values, "name": False, "state": "draft", "amount_total": float(total)}
        return self.create("account.move", [bill])

    def action_post(self, body: dict) -> bool:
        for bill_id in body["ids"]:
            self.find("account.move", bill_id).update(
                state="posted", name=f"BILL/2026/12/{bill_id:04d}"
            )
        return True

    def bill(self, bill_id: int) -> dict:
        return self.find("account.move", bill_id)


def hoodie_po_line(order, **overrides) -> dict:
    values = {
        "id": order.lines[0].odoo_id,
        "product_id": HOODIE_PRODUCT,
        "qty_received": 25.0,
        "qty_invoiced": 0.0,
        "price_unit": 750.0,
    }
    return {**values, **overrides}


def approved_invoice(session, order, **overrides):
    invoice = add_invoice(session, status=InvoiceStatus.APPROVED, **overrides)
    invoice.vendor = order.vendor
    invoice.purchase_order = order
    for line in invoice.lines:
        line.po_line = order.lines[0]
    session.flush()
    return invoice


def accept_quantity_variance(session, invoice, position: int = 1) -> None:
    invoice.exceptions.append(
        InvoiceException(
            type=ExceptionType.QUANTITY_VARIANCE, details="accepted", line_position=position
        )
    )
    session.flush()


def hoodie_order(session):
    return add_order(session, add_vendor(session), [{}])
