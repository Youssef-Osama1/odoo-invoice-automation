import json
import logging

import httpx
import pytest
from pydantic import SecretStr

from app.clients.odoo import OdooClient, OdooError
from app.core.config import Settings
from scripts import seed_odoo
from scripts.seed_odoo import (
    COMPANY_NAME,
    PRODUCTS,
    PURCHASE_ORDERS,
    RECEIPTS,
    SERVICE_TAG,
    VENDORS,
    find_country_id,
    find_variant_ids,
    seed_bank_accounts,
    seed_company,
    seed_products,
    seed_purchase_orders,
    seed_receipts,
    seed_service_tag,
    seed_vendors,
)

EGYPT_ID = 65
TAG_ID = 77
GOODS_VENDORS = [v for v in VENDORS if not v.get("service")]
SERVICE_VENDORS = [v for v in VENDORS if v.get("service")]


class FakeOdoo:
    def __init__(self, company_id: int = 1, fail_write: bool = False) -> None:
        self.company_id = company_id
        self.fail_write = fail_write
        self.calls: list[tuple[str, dict]] = []
        self.partners: list[dict] = []
        self.tags: list[dict] = []
        self.banks: list[dict] = []
        self.products: list[dict] = []
        self.orders: list[dict] = []
        self.variants: list[dict] = []
        self.confirmed: list[int] = []
        self.pickings: list[dict] = []
        self.moves: list[dict] = []
        self.validated: list[tuple[int, dict]] = []
        self.next_id = 100

    def add_picking(self, po_id: int, quantities: dict[int, int], state: str = "assigned") -> int:
        picking_id = self.next_id
        self.next_id += 1
        self.pickings.append({"id": picking_id, "purchase_id": po_id, "state": state})
        for variant_id, qty in quantities.items():
            self.moves.append(
                {
                    "id": self.next_id,
                    "picking_id": picking_id,
                    "product_id": [variant_id, f"variant {variant_id}"],
                    "quantity": qty,
                    "picked": False,
                }
            )
            self.next_id += 1
        return picking_id

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/json/2/")
        body = json.loads(request.content)
        self.calls.append((path, body))
        if path == "res.company/search_read":
            return httpx.Response(200, json=[{"id": self.company_id, "name": "My Company"}])
        if path == "res.company/write":
            if self.fail_write:
                return httpx.Response(403, json={"message": "Access Denied"})
            return httpx.Response(200, json=True)
        if path == "res.country/search_read":
            code = body["domain"][0][2]
            return httpx.Response(200, json=[{"id": EGYPT_ID}] if code == "EG" else [])
        model, method = path.split("/")
        if path == "product.product/search_read":
            codes = body["domain"][0][2]
            found = [
                {"id": v["id"], "default_code": v["default_code"]}
                for v in self.variants
                if v["default_code"] in codes
            ]
            return httpx.Response(200, json=found)
        if path == "purchase.order/button_confirm":
            for order in self.orders:
                if order["id"] in body["ids"]:
                    order["state"] = "purchase"
                    self.confirmed.append(order["id"])
                    quantities = {
                        line[2]["product_id"]: line[2]["product_qty"]
                        for line in order.get("order_line", [])
                    }
                    self.add_picking(order["id"], quantities)
            return httpx.Response(200, json=True)
        if path == "stock.picking/search_read":
            po_id = body["domain"][0][2]
            found = [
                {"id": p["id"], "state": p["state"]}
                for p in self.pickings
                if p["purchase_id"] == po_id
            ]
            return httpx.Response(200, json=found[: body.get("limit")])
        if path == "stock.move/search_read":
            picking_id = body["domain"][0][2]
            found = [
                {"id": m["id"], "product_id": m["product_id"]}
                for m in self.moves
                if m["picking_id"] == picking_id
            ]
            return httpx.Response(200, json=found)
        if path == "stock.move/write":
            for move in self.moves:
                if move["id"] in body["ids"]:
                    move.update(body["vals"])
            return httpx.Response(200, json=True)
        if path == "stock.picking/button_validate":
            for picking in self.pickings:
                if picking["id"] in body["ids"]:
                    picking["state"] = "done"
                    self.validated.append((picking["id"], body.get("context", {})))
            return httpx.Response(200, json=True)
        store = {
            "res.partner": self.partners,
            "res.partner.category": self.tags,
            "res.partner.bank": self.banks,
            "product.template": self.products,
            "purchase.order": self.orders,
        }.get(model)
        if store is not None and method == "search_read":
            field, _, value = body["domain"][0]
            found = [
                {"id": r["id"], **{f: r[f] for f in body["fields"] if f in r}}
                for r in store
                if r[field] == value
            ]
            return httpx.Response(200, json=found[: body.get("limit")])
        if store is not None and method == "create":
            ids = []
            for vals in body["vals_list"]:
                defaults = {"state": "draft"} if model == "purchase.order" else {}
                store.append({**defaults, **vals, "id": self.next_id})
                if model == "product.template":
                    self.variants.append(
                        {"id": self.next_id + 1000, "default_code": vals["default_code"]}
                    )
                ids.append(self.next_id)
                self.next_id += 1
            return httpx.Response(200, json=ids)
        return httpx.Response(404, json={"message": f"unexpected {path}"})

    def creates(self, model: str = "res.partner") -> list[dict]:
        return [body for path, body in self.calls if path == f"{model}/create"]

    def client(self) -> OdooClient:
        transport = httpx.MockTransport(self.handler)
        return OdooClient(httpx.Client(base_url="http://odoo.test", transport=transport))


def test_company_name_is_genzs():
    assert COMPANY_NAME == "GenZ's"


def test_seed_company_looks_up_one_company():
    fake = FakeOdoo()

    seed_company(fake.client())

    path, body = fake.calls[0]
    assert path == "res.company/search_read"
    assert body["limit"] == 1


def test_seed_company_writes_new_name_to_found_company():
    fake = FakeOdoo(company_id=3)

    seed_company(fake.client())

    assert fake.calls[1] == ("res.company/write", {"ids": [3], "vals": {"name": "GenZ's"}})


def test_seed_company_returns_company_id():
    assert seed_company(FakeOdoo(company_id=3).client()) == 3


def test_seed_company_is_safe_to_run_twice():
    fake = FakeOdoo()
    client = fake.client()

    seed_company(client)
    seed_company(client)

    writes = [body for path, body in fake.calls if path == "res.company/write"]
    assert writes == [{"ids": [1], "vals": {"name": "GenZ's"}}] * 2


def test_seed_company_logs_rename(caplog):
    with caplog.at_level(logging.INFO, logger="scripts.seed_odoo"):
        seed_company(FakeOdoo().client())

    assert "Company 1 renamed to GenZ's" in caplog.text


def test_seed_company_raises_when_write_is_denied():
    with pytest.raises(OdooError, match="Access Denied"):
        seed_company(FakeOdoo(fail_write=True).client())


def make_settings(admin_key: str | None) -> Settings:
    return Settings(
        _env_file=None,
        database_url="postgresql+psycopg://user:pass@127.0.0.1:5434/app",
        odoo_url="http://odoo.test",
        odoo_db="company",
        odoo_api_key="bot-key",
        odoo_admin_api_key=admin_key,
        jwt_secret="j" * 40,
    )


@pytest.fixture
def patched_main(monkeypatch):
    built_with: list[SecretStr | None] = []
    fake = FakeOdoo()

    def fake_build(api_key=None):
        built_with.append(api_key)
        return fake.client()

    monkeypatch.setattr(seed_odoo, "setup_logging", lambda: None)
    monkeypatch.setattr(seed_odoo, "build_odoo_client", fake_build)

    def run(admin_key: str | None):
        monkeypatch.setattr(seed_odoo, "get_settings", lambda: make_settings(admin_key))
        seed_odoo.main()

    return run, built_with, fake


def test_main_stops_when_admin_key_is_missing(patched_main):
    run, built_with, _ = patched_main

    with pytest.raises(SystemExit, match="ODOO_ADMIN_API_KEY is not set"):
        run(None)

    assert built_with == []


def test_main_builds_client_with_admin_key(patched_main):
    run, built_with, _ = patched_main

    run("admin-key")

    assert built_with[0].get_secret_value() == "admin-key"


def test_main_seeds_company(patched_main):
    run, _, fake = patched_main

    run("admin-key")

    assert ("res.company/write", {"ids": [1], "vals": {"name": "GenZ's"}}) in fake.calls


def test_find_country_id_searches_by_code():
    fake = FakeOdoo()

    assert find_country_id(fake.client(), "EG") == EGYPT_ID
    assert fake.calls[0] == (
        "res.country/search_read",
        {"domain": [["code", "=", "EG"]], "fields": ["id"], "limit": 1},
    )


def test_vendors_have_unique_names_and_tax_ids():
    names = [v["name"] for v in VENDORS]
    vats = [v["vat"] for v in VENDORS]

    assert len(GOODS_VENDORS) == 6
    assert len(SERVICE_VENDORS) == 2
    assert len(set(names)) == len(names)
    assert len(set(vats)) == len(vats)


@pytest.mark.parametrize("vendor", VENDORS, ids=lambda v: v["name"])
def test_vendor_tax_id_is_nine_digits_starting_with_000(vendor):
    assert len(vendor["vat"]) == 9
    assert vendor["vat"].isdigit()
    assert vendor["vat"].startswith("000")


def test_seed_vendors_creates_every_vendor_as_egyptian_supplier_company():
    fake = FakeOdoo()

    seed_vendors(fake.client(), EGYPT_ID, TAG_ID)

    created = [body["vals_list"][0] for body in fake.creates()]
    assert [v["name"] for v in created] == [v["name"] for v in VENDORS]
    for vals, vendor in zip(created, VENDORS, strict=True):
        assert vals["name"] == vendor["name"]
        assert vals["vat"] == vendor["vat"]
        assert vals["is_company"] is True
        assert vals["supplier_rank"] == 1
        assert vals["country_id"] == EGYPT_ID


def test_seed_vendors_tags_only_service_vendors():
    fake = FakeOdoo()

    seed_vendors(fake.client(), EGYPT_ID, TAG_ID)

    created = {b["vals_list"][0]["name"]: b["vals_list"][0] for b in fake.creates()}
    for vendor in SERVICE_VENDORS:
        assert created[vendor["name"]]["category_id"] == [[6, 0, [TAG_ID]]]
    for vendor in GOODS_VENDORS:
        assert "category_id" not in created[vendor["name"]]


def test_seed_vendors_does_not_send_seed_only_keys_to_odoo():
    fake = FakeOdoo()

    seed_vendors(fake.client(), EGYPT_ID, TAG_ID)

    for body in fake.creates():
        assert "iban" not in body["vals_list"][0]
        assert "service" not in body["vals_list"][0]


def test_seed_vendors_looks_up_each_vendor_by_tax_id():
    fake = FakeOdoo()

    seed_vendors(fake.client(), EGYPT_ID, TAG_ID)

    searched = [body["domain"] for path, body in fake.calls if path == "res.partner/search_read"]
    assert searched == [[["vat", "=", v["vat"]]] for v in VENDORS]


def test_seed_vendors_returns_name_to_id_map():
    fake = FakeOdoo()

    vendor_ids = seed_vendors(fake.client(), EGYPT_ID, TAG_ID)

    assert list(vendor_ids) == [v["name"] for v in VENDORS]
    assert sorted(vendor_ids.values()) == [p["id"] for p in fake.partners]


def test_seed_vendors_is_safe_to_run_twice():
    fake = FakeOdoo()
    client = fake.client()

    first = seed_vendors(client, EGYPT_ID, TAG_ID)
    second = seed_vendors(client, EGYPT_ID, TAG_ID)

    assert len(fake.creates()) == len(VENDORS)
    assert len(fake.partners) == len(VENDORS)
    assert second == first


def test_seed_vendors_skips_existing_and_creates_missing():
    fake = FakeOdoo()
    existing = VENDORS[0]
    fake.partners.append({**existing, "id": 7})

    vendor_ids = seed_vendors(fake.client(), EGYPT_ID, TAG_ID)

    assert vendor_ids[existing["name"]] == 7
    created_names = [body["vals_list"][0]["name"] for body in fake.creates()]
    assert existing["name"] not in created_names
    assert len(created_names) == len(VENDORS) - 1


def test_seed_vendors_logs_only_created_vendors(caplog):
    fake = FakeOdoo()
    fake.partners.append({**VENDORS[0], "id": 7})

    with caplog.at_level(logging.INFO, logger="scripts.seed_odoo"):
        seed_vendors(fake.client(), EGYPT_ID, TAG_ID)

    assert f"Vendor {VENDORS[0]['name']} created" not in caplog.text
    assert f"Vendor {VENDORS[1]['name']} created" in caplog.text


def test_main_seeds_vendors_with_egypt(patched_main):
    run, _, fake = patched_main

    run("admin-key")

    created = [body["vals_list"][0] for body in fake.creates()]
    assert len(created) == len(VENDORS)
    assert all(vals["country_id"] == EGYPT_ID for vals in created)


def test_products_have_unique_codes_and_positive_costs():
    codes = [p["default_code"] for p in PRODUCTS]

    assert len(PRODUCTS) == 6
    assert len(set(codes)) == len(codes)
    assert all(p["standard_price"] > 0 for p in PRODUCTS)


def test_seed_products_creates_storable_goods_billed_on_received_quantities():
    fake = FakeOdoo()

    seed_products(fake.client())

    created = [body["vals_list"][0] for body in fake.creates("product.template")]
    for vals, product in zip(created, PRODUCTS, strict=True):
        assert vals == {
            **product,
            "type": "consu",
            "is_storable": True,
            "purchase_method": "receive",
        }


def test_seed_products_does_not_set_taxes():
    fake = FakeOdoo()

    seed_products(fake.client())

    created = [body["vals_list"][0] for body in fake.creates("product.template")]
    assert all("supplier_taxes_id" not in vals for vals in created)


def test_seed_products_looks_up_each_product_by_code():
    fake = FakeOdoo()

    seed_products(fake.client())

    searched = [b["domain"] for path, b in fake.calls if path == "product.template/search_read"]
    assert searched == [[["default_code", "=", p["default_code"]]] for p in PRODUCTS]


def test_seed_products_returns_code_to_id_map():
    fake = FakeOdoo()

    product_ids = seed_products(fake.client())

    assert list(product_ids) == [p["default_code"] for p in PRODUCTS]
    assert sorted(product_ids.values()) == [p["id"] for p in fake.products]


def test_seed_products_is_safe_to_run_twice():
    fake = FakeOdoo()
    client = fake.client()

    first = seed_products(client)
    second = seed_products(client)

    assert len(fake.creates("product.template")) == len(PRODUCTS)
    assert second == first


def test_seed_products_skips_existing_and_creates_missing():
    fake = FakeOdoo()
    existing = PRODUCTS[0]
    fake.products.append({**existing, "id": 9})

    product_ids = seed_products(fake.client())

    assert product_ids[existing["default_code"]] == 9
    created_codes = [b["vals_list"][0]["default_code"] for b in fake.creates("product.template")]
    assert existing["default_code"] not in created_codes
    assert len(created_codes) == len(PRODUCTS) - 1


def test_seed_products_logs_only_created_products(caplog):
    fake = FakeOdoo()
    fake.products.append({**PRODUCTS[0], "id": 9})

    with caplog.at_level(logging.INFO, logger="scripts.seed_odoo"):
        seed_products(fake.client())

    assert f"Product {PRODUCTS[0]['default_code']} created" not in caplog.text
    assert f"Product {PRODUCTS[1]['default_code']} created" in caplog.text


def test_main_seeds_products(patched_main):
    run, _, fake = patched_main

    run("admin-key")

    assert len(fake.creates("product.template")) == len(PRODUCTS)


VENDOR_IDS = {v["name"]: i for i, v in enumerate(VENDORS, start=1)}
VARIANT_IDS = {p["default_code"]: i for i, p in enumerate(PRODUCTS, start=50)}
APPROVAL_THRESHOLD = 20_000
TAX_RATE = 0.14


def order_total(po: dict) -> float:
    return sum(qty * price for _, qty, price in po["lines"]) * (1 + TAX_RATE)


def test_find_variant_ids_fetches_all_codes_in_one_call():
    fake = FakeOdoo()
    fake.variants = [{"id": 11, "default_code": "TEE-OVS"}, {"id": 12, "default_code": "CAP-BSB"}]

    variant_ids = find_variant_ids(fake.client(), ["TEE-OVS", "CAP-BSB"])

    assert variant_ids == {"TEE-OVS": 11, "CAP-BSB": 12}
    path, body = fake.calls[0]
    assert len(fake.calls) == 1
    assert path == "product.product/search_read"
    assert body == {
        "domain": [["default_code", "in", ["TEE-OVS", "CAP-BSB"]]],
        "fields": ["default_code"],
    }


def test_purchase_orders_have_unique_refs():
    refs = [po["ref"] for po in PURCHASE_ORDERS]

    assert len(set(refs)) == len(refs)


def test_every_goods_vendor_has_one_purchase_order():
    expected = sorted(v["name"] for v in GOODS_VENDORS)

    assert sorted(po["vendor"] for po in PURCHASE_ORDERS) == expected


def test_service_vendors_have_no_purchase_orders():
    service_names = {v["name"] for v in SERVICE_VENDORS}

    assert not any(po["vendor"] in service_names for po in PURCHASE_ORDERS)


def test_purchase_order_lines_use_known_products_with_positive_values():
    for po in PURCHASE_ORDERS:
        for code, qty, price in po["lines"]:
            assert code in VARIANT_IDS
            assert qty > 0
            assert price > 0


def test_purchase_orders_cover_both_sides_of_approval_threshold():
    totals = [order_total(po) for po in PURCHASE_ORDERS]

    assert any(total > APPROVAL_THRESHOLD for total in totals)
    assert any(total <= APPROVAL_THRESHOLD for total in totals)


def test_seed_purchase_orders_creates_order_with_vendor_ref_and_lines():
    fake = FakeOdoo()

    seed_purchase_orders(fake.client(), VENDOR_IDS, VARIANT_IDS)

    created = [body["vals_list"][0] for body in fake.creates("purchase.order")]
    first = PURCHASE_ORDERS[0]
    assert created[0] == {
        "partner_id": VENDOR_IDS[first["vendor"]],
        "partner_ref": first["ref"],
        "order_line": [
            [0, 0, {"product_id": VARIANT_IDS[code], "product_qty": qty, "price_unit": price}]
            for code, qty, price in first["lines"]
        ],
    }
    assert len(created) == len(PURCHASE_ORDERS)


def test_seed_purchase_orders_confirms_every_new_order():
    fake = FakeOdoo()

    po_ids = seed_purchase_orders(fake.client(), VENDOR_IDS, VARIANT_IDS)

    assert fake.confirmed == list(po_ids.values())
    assert all(order["state"] == "purchase" for order in fake.orders)


def test_seed_purchase_orders_looks_up_by_vendor_ref():
    fake = FakeOdoo()

    seed_purchase_orders(fake.client(), VENDOR_IDS, VARIANT_IDS)

    searched = [b["domain"] for path, b in fake.calls if path == "purchase.order/search_read"]
    assert searched == [[["partner_ref", "=", po["ref"]]] for po in PURCHASE_ORDERS]


def test_seed_purchase_orders_returns_ref_to_id_map():
    fake = FakeOdoo()

    po_ids = seed_purchase_orders(fake.client(), VENDOR_IDS, VARIANT_IDS)

    assert list(po_ids) == [po["ref"] for po in PURCHASE_ORDERS]
    assert sorted(po_ids.values()) == [order["id"] for order in fake.orders]


def test_seed_purchase_orders_is_safe_to_run_twice():
    fake = FakeOdoo()
    client = fake.client()

    first = seed_purchase_orders(client, VENDOR_IDS, VARIANT_IDS)
    second = seed_purchase_orders(client, VENDOR_IDS, VARIANT_IDS)

    assert second == first
    assert len(fake.creates("purchase.order")) == len(PURCHASE_ORDERS)
    assert len(fake.confirmed) == len(PURCHASE_ORDERS)


def test_seed_purchase_orders_confirms_existing_draft_without_recreating():
    fake = FakeOdoo()
    draft = PURCHASE_ORDERS[0]
    fake.orders.append({"id": 9, "partner_ref": draft["ref"], "state": "draft"})

    po_ids = seed_purchase_orders(fake.client(), VENDOR_IDS, VARIANT_IDS)

    assert po_ids[draft["ref"]] == 9
    assert 9 in fake.confirmed
    created_refs = [b["vals_list"][0]["partner_ref"] for b in fake.creates("purchase.order")]
    assert draft["ref"] not in created_refs


def test_seed_purchase_orders_skips_confirmed_order():
    fake = FakeOdoo()
    done = PURCHASE_ORDERS[0]
    fake.orders.append({"id": 9, "partner_ref": done["ref"], "state": "purchase"})

    seed_purchase_orders(fake.client(), VENDOR_IDS, VARIANT_IDS)

    assert 9 not in fake.confirmed


def test_seed_purchase_orders_logs_created_and_confirmed(caplog):
    fake = FakeOdoo()
    first = PURCHASE_ORDERS[0]["ref"]

    with caplog.at_level(logging.INFO, logger="scripts.seed_odoo"):
        seed_purchase_orders(fake.client(), VENDOR_IDS, VARIANT_IDS)

    assert f"Purchase order {first} created" in caplog.text
    assert f"Purchase order {first} confirmed" in caplog.text


def test_main_seeds_and_confirms_purchase_orders_with_seeded_ids(patched_main):
    run, _, fake = patched_main

    run("admin-key")

    created = [b["vals_list"][0] for b in fake.creates("purchase.order")]
    partner_ids = {p["id"] for p in fake.partners}
    variant_ids = {v["id"] for v in fake.variants}
    assert len(created) == len(PURCHASE_ORDERS)
    assert all(vals["partner_id"] in partner_ids for vals in created)
    assert all(
        line[2]["product_id"] in variant_ids for vals in created for line in vals["order_line"]
    )
    assert len(fake.confirmed) == len(PURCHASE_ORDERS)


def seeded_orders(fake: FakeOdoo) -> dict[str, int]:
    return seed_purchase_orders(fake.client(), VENDOR_IDS, VARIANT_IDS)


def moves_by_code(fake: FakeOdoo, po_id: int) -> dict[str, dict]:
    codes = {variant_id: code for code, variant_id in VARIANT_IDS.items()}
    picking_ids = {p["id"] for p in fake.pickings if p["purchase_id"] == po_id}
    return {codes[m["product_id"][0]]: m for m in fake.moves if m["picking_id"] in picking_ids}


def test_receipts_refer_to_known_orders_and_their_products():
    orders = {po["ref"]: po for po in PURCHASE_ORDERS}
    for ref, received in RECEIPTS.items():
        ordered = {code: qty for code, qty, _ in orders[ref]["lines"]}
        assert set(received) == set(ordered)
        assert all(0 < received[code] <= ordered[code] for code in received)


def test_receipts_cover_full_partial_and_missing_deliveries():
    orders = {po["ref"]: {code: qty for code, qty, _ in po["lines"]} for po in PURCHASE_ORDERS}
    full = [ref for ref, received in RECEIPTS.items() if received == orders[ref]]
    partial = [ref for ref, received in RECEIPTS.items() if received != orders[ref]]
    missing = [ref for ref in orders if ref not in RECEIPTS]

    assert full
    assert partial == ["VOID-SO-2001"]
    assert missing == ["27-SO-3001"]


def test_seed_receipts_sets_received_quantities_and_marks_picked():
    fake = FakeOdoo()
    po_ids = seeded_orders(fake)

    seed_receipts(fake.client(), po_ids, VARIANT_IDS)

    for ref, received in RECEIPTS.items():
        moves = moves_by_code(fake, po_ids[ref])
        for code, qty in received.items():
            assert moves[code]["quantity"] == qty
            assert moves[code]["picked"] is True


def test_seed_receipts_records_short_shipment():
    fake = FakeOdoo()
    po_ids = seeded_orders(fake)

    seed_receipts(fake.client(), po_ids, VARIANT_IDS)

    assert moves_by_code(fake, po_ids["VOID-SO-2001"])["HOOD-BSC"]["quantity"] == 25


def test_seed_receipts_validates_without_backorder():
    fake = FakeOdoo()
    po_ids = seeded_orders(fake)

    seed_receipts(fake.client(), po_ids, VARIANT_IDS)

    assert len(fake.validated) == len(RECEIPTS)
    for picking_id, context in fake.validated:
        assert context == {"skip_backorder": True, "picking_ids_not_to_backorder": [picking_id]}


def test_seed_receipts_leaves_undelivered_order_open():
    fake = FakeOdoo()
    po_ids = seeded_orders(fake)

    seed_receipts(fake.client(), po_ids, VARIANT_IDS)

    picking = next(p for p in fake.pickings if p["purchase_id"] == po_ids["27-SO-3001"])
    assert picking["state"] == "assigned"
    assert all(not m["picked"] for m in moves_by_code(fake, po_ids["27-SO-3001"]).values())


def test_seed_receipts_writes_moves_before_validating():
    fake = FakeOdoo()
    po_ids = seeded_orders(fake)
    fake.calls.clear()

    seed_receipts(fake.client(), po_ids, VARIANT_IDS)

    steps = ("stock.move/write", "stock.picking/button_validate")
    paths = [path for path, _ in fake.calls if path in steps]
    first_ref = next(iter(RECEIPTS))
    line_count = len(RECEIPTS[first_ref])
    assert paths[:line_count] == ["stock.move/write"] * line_count
    assert paths[line_count] == "stock.picking/button_validate"


def test_seed_receipts_is_safe_to_run_twice():
    fake = FakeOdoo()
    po_ids = seeded_orders(fake)
    client = fake.client()

    seed_receipts(client, po_ids, VARIANT_IDS)
    seed_receipts(client, po_ids, VARIANT_IDS)

    assert len(fake.validated) == len(RECEIPTS)


def test_seed_receipts_skips_done_picking():
    fake = FakeOdoo()
    ref = next(iter(RECEIPTS))
    po_ids = {r: i for i, r in enumerate(RECEIPTS, start=1)}
    done_id = fake.add_picking(po_ids[ref], {VARIANT_IDS["TEE-OVS"]: 20}, state="done")
    for other in list(RECEIPTS)[1:]:
        quantities = {VARIANT_IDS[code]: qty for code, qty in RECEIPTS[other].items()}
        fake.add_picking(po_ids[other], quantities)

    seed_receipts(fake.client(), po_ids, VARIANT_IDS)

    assert done_id not in [picking_id for picking_id, _ in fake.validated]
    assert len(fake.validated) == len(RECEIPTS) - 1


def test_seed_receipts_logs_validated_receipts(caplog):
    fake = FakeOdoo()
    po_ids = seeded_orders(fake)

    with caplog.at_level(logging.INFO, logger="scripts.seed_odoo"):
        seed_receipts(fake.client(), po_ids, VARIANT_IDS)

    for ref in RECEIPTS:
        assert f"Receipt for {ref} validated" in caplog.text
    assert "Receipt for 27-SO-3001" not in caplog.text


def test_main_validates_receipts(patched_main):
    run, _, fake = patched_main

    run("admin-key")

    assert len(fake.validated) == len(RECEIPTS)
    assert sum(p["state"] == "assigned" for p in fake.pickings) == 1


def iban_is_valid(iban: str) -> bool:
    rearranged = iban[4:] + iban[:4]
    return int("".join(str(int(c, 36)) for c in rearranged)) % 97 == 1


def test_service_tag_name():
    assert SERVICE_TAG == "Service Vendor"


def test_seed_service_tag_creates_tag_when_missing():
    fake = FakeOdoo()

    tag_id = seed_service_tag(fake.client())

    assert fake.tags == [{"name": "Service Vendor", "id": tag_id}]


def test_seed_service_tag_reuses_existing_tag():
    fake = FakeOdoo()
    fake.tags.append({"name": "Service Vendor", "id": 5})

    assert seed_service_tag(fake.client()) == 5
    assert fake.creates("res.partner.category") == []


def test_seed_service_tag_logs_only_when_created(caplog):
    fake = FakeOdoo()
    client = fake.client()

    with caplog.at_level(logging.INFO, logger="scripts.seed_odoo"):
        seed_service_tag(client)
        seed_service_tag(client)

    assert caplog.text.count("Tag Service Vendor created") == 1


def test_vendor_ibans_are_unique():
    ibans = [v["iban"] for v in VENDORS]

    assert len(set(ibans)) == len(ibans)


@pytest.mark.parametrize("vendor", VENDORS, ids=lambda v: v["name"])
def test_vendor_iban_is_a_valid_fictional_egyptian_iban(vendor):
    iban = vendor["iban"]

    assert iban.startswith("EG")
    assert len(iban) == 29
    assert iban[2:].isdigit()
    assert iban[4:12] == "00000000"
    assert iban_is_valid(iban)


def test_seed_bank_accounts_links_each_iban_to_its_vendor():
    fake = FakeOdoo()

    seed_bank_accounts(fake.client(), VENDOR_IDS)

    created = [b["vals_list"][0] for b in fake.creates("res.partner.bank")]
    assert created == [
        {"acc_number": v["iban"], "partner_id": VENDOR_IDS[v["name"]]} for v in VENDORS
    ]


def test_seed_bank_accounts_looks_up_by_account_number():
    fake = FakeOdoo()

    seed_bank_accounts(fake.client(), VENDOR_IDS)

    searched = [b["domain"] for path, b in fake.calls if path == "res.partner.bank/search_read"]
    assert searched == [[["acc_number", "=", v["iban"]]] for v in VENDORS]


def test_seed_bank_accounts_is_safe_to_run_twice():
    fake = FakeOdoo()
    client = fake.client()

    seed_bank_accounts(client, VENDOR_IDS)
    seed_bank_accounts(client, VENDOR_IDS)

    assert len(fake.banks) == len(VENDORS)


def test_seed_bank_accounts_skips_existing_account(caplog):
    fake = FakeOdoo()
    first = VENDORS[0]
    fake.banks.append({"acc_number": first["iban"], "id": 3})

    with caplog.at_level(logging.INFO, logger="scripts.seed_odoo"):
        seed_bank_accounts(fake.client(), VENDOR_IDS)

    assert len(fake.banks) == len(VENDORS)
    assert f"Bank account added for {first['name']}" not in caplog.text
    assert f"Bank account added for {VENDORS[1]['name']}" in caplog.text


def test_main_seeds_service_vendors_with_tag_and_all_bank_accounts(patched_main):
    run, _, fake = patched_main

    run("admin-key")

    tag_id = fake.tags[0]["id"]
    tagged = [p["name"] for p in fake.partners if p.get("category_id") == [[6, 0, [tag_id]]]]
    assert tagged == [v["name"] for v in SERVICE_VENDORS]
    partner_ids = {p["id"] for p in fake.partners}
    assert len(fake.banks) == len(VENDORS)
    assert all(bank["partner_id"] in partner_ids for bank in fake.banks)
