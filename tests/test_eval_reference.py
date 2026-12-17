from decimal import Decimal

from sqlalchemy import func, select

from app.models import Invoice, PoLine, PurchaseOrder, Vendor
from app.models.enums import MatchPolicy
from evals.database import isolated_case, reference_session
from evals.reference import PO_NAMES, add_reference_data
from tests.validation_helpers import make_invoice


def order_named(session, name: str) -> PurchaseOrder:
    return session.scalars(select(PurchaseOrder).where(PurchaseOrder.name == name)).one()


def test_reference_data_has_every_seed_vendor(db_session):
    add_reference_data(db_session)

    vendors = {vendor.name: vendor for vendor in db_session.scalars(select(Vendor))}

    assert len(vendors) == 8
    assert vendors["VOID"].tax_id == "000100202"
    assert vendors["Swift Courier"].match_policy is MatchPolicy.NONE
    assert vendors["YONYO"].match_policy is MatchPolicy.THREE_WAY


def test_purchase_orders_are_named_like_odoo(db_session):
    add_reference_data(db_session)

    assert PO_NAMES["YONYO-SO-1001"] == "P00001"
    assert order_named(db_session, "P00006").vendor_ref == "VEGA-SO-6001"


def test_received_quantities_follow_the_seed_receipts(db_session):
    add_reference_data(db_session)

    void_line = order_named(db_session, "P00002").lines[0]
    assert void_line.quantity == Decimal("30")
    assert void_line.qty_received == Decimal("25")
    assert void_line.qty_invoiced == Decimal("0")
    assert all(line.qty_received == 0 for line in order_named(db_session, "P00003").lines)


def test_po_lines_carry_odoo_style_descriptions(db_session):
    add_reference_data(db_session)

    line = order_named(db_session, "P00004").lines[0]
    assert line.description == "[PANT-CRG] Cargo Pants"
    assert line.price_unit == Decimal("650")


def test_reference_session_rolls_everything_back(test_engine, migrations):
    with reference_session(test_engine) as session:
        assert session.scalar(select(func.count()).select_from(PoLine)) == 9

    with test_engine.connect() as connection:
        assert connection.scalar(select(func.count()).select_from(Vendor)) == 0


def test_isolated_case_undoes_its_own_rows(test_engine, migrations):
    with reference_session(test_engine) as session:
        with isolated_case(session):
            session.add(make_invoice())
            session.flush()
            assert session.scalar(select(func.count()).select_from(Invoice)) == 1

        assert session.scalar(select(func.count()).select_from(Invoice)) == 0
        assert session.scalar(select(func.count()).select_from(Vendor)) == 8
