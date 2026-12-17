from datetime import UTC, datetime
from decimal import Decimal

import pytest
from sqlalchemy import inspect, select, text
from sqlalchemy.exc import IntegrityError

from app.models import PoLine, PurchaseOrder, Vendor
from app.models.enums import MatchPolicy


@pytest.fixture
def vendor(db_session) -> Vendor:
    vendor = Vendor(odoo_id=8, name="VOID", match_policy=MatchPolicy.THREE_WAY)
    db_session.add(vendor)
    db_session.flush()
    return vendor


def make_order(vendor: Vendor, **overrides) -> PurchaseOrder:
    values = {
        "odoo_id": 2,
        "name": "P00002",
        "vendor": vendor,
        "vendor_ref": "VOID-SO-2001",
        "state": "purchase",
        "order_date": datetime(2026, 12, 17, 13, 36, tzinfo=UTC),
        "amount_untaxed": Decimal("22500.00"),
        "amount_tax": Decimal("3150.00"),
        "amount_total": Decimal("25650.00"),
    }
    return PurchaseOrder(**{**values, **overrides})


def make_line(**overrides) -> PoLine:
    values = {
        "odoo_id": 3,
        "product_code": "HOOD-BSC",
        "description": "[HOOD-BSC] Basic Hoodie",
        "quantity": Decimal("30"),
        "qty_received": Decimal("25"),
        "qty_invoiced": Decimal("0"),
        "price_unit": Decimal("750.00"),
    }
    return PoLine(**{**values, **overrides})


def test_order_with_lines_is_saved(db_session, vendor):
    order = make_order(vendor)
    order.lines.append(make_line())
    db_session.add(order)
    db_session.flush()
    db_session.expire_all()

    saved = db_session.scalars(select(PurchaseOrder)).one()
    assert saved.name == "P00002"
    assert saved.vendor.name == "VOID"
    assert saved.vendor_ref == "VOID-SO-2001"
    assert saved.amount_total == Decimal("25650.00")
    assert [line.product_code for line in saved.lines] == ["HOOD-BSC"]


def test_quantities_and_prices_come_back_as_decimals(db_session, vendor):
    order = make_order(vendor)
    order.lines.append(make_line(quantity=Decimal("2.5"), price_unit=Decimal("10.1")))
    db_session.add(order)
    db_session.flush()
    db_session.expire_all()

    line = db_session.scalars(select(PoLine)).one()
    assert line.quantity == Decimal("2.500")
    assert line.qty_received == Decimal("25.000")
    assert line.price_unit == Decimal("10.10")
    assert isinstance(line.quantity, Decimal)


def test_order_date_keeps_timezone(db_session, vendor):
    db_session.add(make_order(vendor))
    db_session.flush()
    db_session.expire_all()

    order = db_session.scalars(select(PurchaseOrder)).one()
    assert order.order_date == datetime(2026, 12, 17, 13, 36, tzinfo=UTC)


def test_lines_are_ordered_by_id(db_session, vendor):
    order = make_order(vendor)
    order.lines.extend([make_line(odoo_id=1), make_line(odoo_id=2, product_code="TEE-OVS")])
    db_session.add(order)
    db_session.flush()
    db_session.expire_all()

    lines = db_session.scalars(select(PurchaseOrder)).one().lines
    assert [line.odoo_id for line in lines] == [1, 2]


def test_vendor_ref_and_product_code_are_optional(db_session, vendor):
    order = make_order(vendor, vendor_ref=None)
    order.lines.append(make_line(product_code=None))
    db_session.add(order)
    db_session.flush()

    assert order.vendor_ref is None
    assert order.lines[0].product_code is None


@pytest.mark.parametrize("column", ["odoo_id", "name"])
def test_order_unique_columns(db_session, vendor, column):
    db_session.add(make_order(vendor))
    db_session.flush()
    other = {"odoo_id": 99, "name": "P00099"}
    other.pop(column)
    db_session.add(make_order(vendor, **other))

    with pytest.raises(IntegrityError):
        db_session.flush()


def test_line_odoo_id_is_unique(db_session, vendor):
    order = make_order(vendor)
    order.lines.extend([make_line(), make_line()])
    db_session.add(order)

    with pytest.raises(IntegrityError):
        db_session.flush()


def test_order_needs_an_existing_vendor(db_session):
    db_session.add(make_order(None, vendor_id=12345))

    with pytest.raises(IntegrityError):
        db_session.flush()


def test_deleting_order_deletes_its_lines_in_the_database(db_session, vendor):
    order = make_order(vendor)
    order.lines.append(make_line())
    db_session.add(order)
    db_session.flush()

    db_session.execute(text("DELETE FROM purchase_orders"))

    assert db_session.execute(text("SELECT count(*) FROM po_lines")).scalar_one() == 0


def test_removing_line_from_order_deletes_it(db_session, vendor):
    order = make_order(vendor)
    order.lines.append(make_line())
    db_session.add(order)
    db_session.flush()

    order.lines.clear()
    db_session.flush()

    assert db_session.scalars(select(PoLine)).all() == []


@pytest.mark.parametrize(
    ("table", "column"),
    [("purchase_orders", "vendor_id"), ("po_lines", "purchase_order_id")],
)
def test_foreign_keys_are_indexed(db_session, table, column):
    indexes = inspect(db_session.connection()).get_indexes(table)

    assert any(index["column_names"] == [column] for index in indexes)
