import logging
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.models import PoLine, PurchaseOrder, Vendor
from app.models.enums import MatchPolicy
from app.services.odoo_sync import (
    fetch_product_codes,
    parse_odoo_datetime,
    sync_purchase_orders,
    to_decimal,
)
from tests.odoo_fakes import InMemoryOdoo


def odoo_order(order_id: int, name: str, partner: list, state: str = "purchase", **extra) -> dict:
    return {
        "id": order_id,
        "name": name,
        "partner_id": partner,
        "partner_ref": f"{partner[1]}-SO-{order_id}",
        "state": state,
        "date_order": "2026-12-17 11:36:04",
        "amount_untaxed": 22500.0,
        "amount_tax": 3150.0,
        "amount_total": 25650.0,
        **extra,
    }


def odoo_line(line_id: int, order: list, product: list | bool, **extra) -> dict:
    return {
        "id": line_id,
        "order_id": order,
        "product_id": product,
        "name": "[HOOD-BSC] Basic Hoodie",
        "product_qty": 30.0,
        "qty_received": 25.0,
        "qty_invoiced": 0.0,
        "price_unit": 750.0,
        "display_type": False,
        **extra,
    }


def odoo_records() -> dict[str, list[dict]]:
    void = [8, "VOID"]
    return {
        "purchase.order": [
            odoo_order(2, "P00002", void),
            odoo_order(3, "P00003", [9, "27"], partner_ref=False),
            odoo_order(7, "P00007", void, state="draft"),
            odoo_order(8, "P00008", void, state="cancel"),
            odoo_order(9, "P00009", [99, "Ghost"]),
        ],
        "purchase.order.line": [
            odoo_line(3, [2, "P00002"], [2, "[HOOD-BSC] Basic Hoodie"]),
            odoo_line(4, [3, "P00003"], [6, "Socks"], product_qty=50.0, qty_received=0.0),
            odoo_line(5, [3, "P00003"], False, name="Delivery notes", display_type="line_note"),
            odoo_line(6, [3, "P00003"], [40, "Misc"], name="Misc item"),
        ],
        "product.product": [
            {"id": 2, "default_code": "HOOD-BSC"},
            {"id": 6, "default_code": "SOCK-3PK"},
            {"id": 40, "default_code": False},
        ],
    }


@pytest.fixture
def vendors(db_session) -> dict[int, Vendor]:
    rows = {
        8: Vendor(odoo_id=8, name="VOID", match_policy=MatchPolicy.THREE_WAY),
        9: Vendor(odoo_id=9, name="27", match_policy=MatchPolicy.THREE_WAY),
    }
    db_session.add_all(rows.values())
    db_session.flush()
    return rows


def orders_by_name(session) -> dict[str, PurchaseOrder]:
    return {order.name: order for order in session.scalars(select(PurchaseOrder))}


def local_ids(session) -> dict[int, tuple[int, list[int]]]:
    return {
        order.odoo_id: (order.id, [line.id for line in order.lines])
        for order in orders_by_name(session).values()
    }


def test_to_decimal_avoids_float_noise():
    assert to_decimal(0.1) == Decimal("0.1")
    assert to_decimal(25650.0) == Decimal("25650.0")


def test_parse_odoo_datetime_reads_utc():
    assert parse_odoo_datetime("2026-12-17 11:36:04") == datetime(
        2026, 12, 17, 11, 36, 4, tzinfo=UTC
    )


def test_fetch_product_codes_maps_missing_code_to_none():
    codes = fetch_product_codes(InMemoryOdoo(odoo_records()).client(), [2, 40])

    assert codes == {2: "HOOD-BSC", 40: None}


def test_sync_skips_draft_and_cancelled_orders(db_session, vendors):
    sync_purchase_orders(InMemoryOdoo(odoo_records()).client(), db_session)

    assert set(orders_by_name(db_session)) == {"P00002", "P00003"}


def test_sync_asks_odoo_only_for_confirmed_orders(db_session, vendors):
    fake = InMemoryOdoo(odoo_records())

    sync_purchase_orders(fake.client(), db_session)

    path, body = fake.calls[0]
    assert path == "purchase.order/search_read"
    assert body["domain"] == [["state", "in", ["purchase", "done"]]]


def test_sync_skips_order_of_unsynced_vendor_with_warning(db_session, vendors, caplog):
    with caplog.at_level(logging.WARNING, logger="app.services.odoo_sync"):
        count = sync_purchase_orders(InMemoryOdoo(odoo_records()).client(), db_session)

    assert count == 2
    assert "P00009" not in orders_by_name(db_session)
    assert "Skipping P00009: vendor Ghost is not synced" in caplog.text


def test_sync_copies_order_header(db_session, vendors):
    sync_purchase_orders(InMemoryOdoo(odoo_records()).client(), db_session)

    order = orders_by_name(db_session)["P00002"]
    assert order.odoo_id == 2
    assert order.vendor is vendors[8]
    assert order.vendor_ref == "VOID-SO-2"
    assert order.state == "purchase"
    assert order.order_date == datetime(2026, 12, 17, 11, 36, 4, tzinfo=UTC)
    assert order.amount_untaxed == Decimal("22500")
    assert order.amount_tax == Decimal("3150")
    assert order.amount_total == Decimal("25650")


def test_sync_stores_missing_vendor_ref_as_none(db_session, vendors):
    sync_purchase_orders(InMemoryOdoo(odoo_records()).client(), db_session)

    assert orders_by_name(db_session)["P00003"].vendor_ref is None


def test_sync_copies_line_quantities_and_price(db_session, vendors):
    sync_purchase_orders(InMemoryOdoo(odoo_records()).client(), db_session)

    line = orders_by_name(db_session)["P00002"].lines[0]
    assert line.odoo_id == 3
    assert line.product_code == "HOOD-BSC"
    assert line.description == "[HOOD-BSC] Basic Hoodie"
    assert line.quantity == Decimal("30")
    assert line.qty_received == Decimal("25")
    assert line.qty_invoiced == Decimal("0")
    assert line.price_unit == Decimal("750")


def test_sync_skips_section_and_note_lines(db_session, vendors):
    sync_purchase_orders(InMemoryOdoo(odoo_records()).client(), db_session)

    descriptions = [line.description for line in orders_by_name(db_session)["P00003"].lines]
    assert "Delivery notes" not in descriptions
    assert len(descriptions) == 2


def test_sync_stores_product_without_code_as_none(db_session, vendors):
    sync_purchase_orders(InMemoryOdoo(odoo_records()).client(), db_session)

    misc = next(line for line in orders_by_name(db_session)["P00003"].lines if line.odoo_id == 6)
    assert misc.product_code is None


def test_sync_fetches_product_codes_in_one_call(db_session, vendors):
    fake = InMemoryOdoo(odoo_records())

    sync_purchase_orders(fake.client(), db_session)

    product_calls = [body for path, body in fake.calls if path == "product.product/search_read"]
    assert len(product_calls) == 1


def test_sync_is_safe_to_run_twice(db_session, vendors):
    client = InMemoryOdoo(odoo_records()).client()

    sync_purchase_orders(client, db_session)
    first = local_ids(db_session)
    sync_purchase_orders(client, db_session)

    second = local_ids(db_session)
    assert second == first
    assert len(db_session.scalars(select(PoLine)).all()) == 3


def test_sync_updates_received_quantity_after_new_delivery(db_session, vendors):
    records = odoo_records()
    sync_purchase_orders(InMemoryOdoo(records).client(), db_session)

    records["purchase.order.line"][0]["qty_received"] = 30.0
    records["purchase.order.line"][0]["qty_invoiced"] = 25.0
    sync_purchase_orders(InMemoryOdoo(records).client(), db_session)

    line = orders_by_name(db_session)["P00002"].lines[0]
    assert line.qty_received == Decimal("30")
    assert line.qty_invoiced == Decimal("25")


def test_sync_removes_line_deleted_in_odoo(db_session, vendors):
    records = odoo_records()
    sync_purchase_orders(InMemoryOdoo(records).client(), db_session)

    records["purchase.order.line"] = [
        line for line in records["purchase.order.line"] if line["id"] != 6
    ]
    sync_purchase_orders(InMemoryOdoo(records).client(), db_session)

    assert [line.odoo_id for line in orders_by_name(db_session)["P00003"].lines] == [4]


def test_sync_adds_line_added_in_odoo(db_session, vendors):
    records = odoo_records()
    sync_purchase_orders(InMemoryOdoo(records).client(), db_session)

    records["purchase.order.line"].append(odoo_line(10, [2, "P00002"], [2, "Hoodie"]))
    sync_purchase_orders(InMemoryOdoo(records).client(), db_session)

    assert [line.odoo_id for line in orders_by_name(db_session)["P00002"].lines] == [3, 10]


def test_sync_does_not_commit(db_session, vendors, monkeypatch):
    commits = []
    monkeypatch.setattr(db_session, "commit", lambda: commits.append(True))

    sync_purchase_orders(InMemoryOdoo(odoo_records()).client(), db_session)

    assert commits == []


def test_sync_only_reads_from_odoo(db_session, vendors):
    fake = InMemoryOdoo(odoo_records())

    sync_purchase_orders(fake.client(), db_session)

    assert all(path.endswith("/search_read") for path, _ in fake.calls)


def test_sync_logs_count(db_session, vendors, caplog):
    with caplog.at_level(logging.INFO, logger="app.services.odoo_sync"):
        sync_purchase_orders(InMemoryOdoo(odoo_records()).client(), db_session)

    assert "Synced 2 purchase orders" in caplog.text


def test_sync_with_no_orders_inserts_nothing(db_session, vendors):
    assert sync_purchase_orders(InMemoryOdoo({}).client(), db_session) == 0
    assert orders_by_name(db_session) == {}
