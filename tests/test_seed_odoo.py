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
    VENDORS,
    find_country_id,
    find_variant_ids,
    seed_company,
    seed_products,
    seed_purchase_orders,
    seed_vendors,
)

EGYPT_ID = 65


class FakeOdoo:
    def __init__(self, company_id: int = 1, fail_write: bool = False) -> None:
        self.company_id = company_id
        self.fail_write = fail_write
        self.calls: list[tuple[str, dict]] = []
        self.partners: list[dict] = []
        self.products: list[dict] = []
        self.orders: list[dict] = []
        self.variants: list[dict] = []
        self.confirmed: list[int] = []
        self.next_id = 100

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
            return httpx.Response(200, json=True)
        store = {
            "res.partner": self.partners,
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

    assert len(VENDORS) == 6
    assert len(set(names)) == len(names)
    assert len(set(vats)) == len(vats)


@pytest.mark.parametrize("vendor", VENDORS, ids=lambda v: v["name"])
def test_vendor_tax_id_is_nine_digits_starting_with_000(vendor):
    assert len(vendor["vat"]) == 9
    assert vendor["vat"].isdigit()
    assert vendor["vat"].startswith("000")


def test_seed_vendors_creates_every_vendor_as_egyptian_supplier_company():
    fake = FakeOdoo()

    seed_vendors(fake.client(), EGYPT_ID)

    created = [body["vals_list"][0] for body in fake.creates()]
    assert [v["name"] for v in created] == [v["name"] for v in VENDORS]
    for vals, vendor in zip(created, VENDORS, strict=True):
        assert vals == {
            "name": vendor["name"],
            "vat": vendor["vat"],
            "is_company": True,
            "supplier_rank": 1,
            "country_id": EGYPT_ID,
        }


def test_seed_vendors_looks_up_each_vendor_by_tax_id():
    fake = FakeOdoo()

    seed_vendors(fake.client(), EGYPT_ID)

    searched = [body["domain"] for path, body in fake.calls if path == "res.partner/search_read"]
    assert searched == [[["vat", "=", v["vat"]]] for v in VENDORS]


def test_seed_vendors_returns_name_to_id_map():
    fake = FakeOdoo()

    vendor_ids = seed_vendors(fake.client(), EGYPT_ID)

    assert list(vendor_ids) == [v["name"] for v in VENDORS]
    assert sorted(vendor_ids.values()) == [p["id"] for p in fake.partners]


def test_seed_vendors_is_safe_to_run_twice():
    fake = FakeOdoo()
    client = fake.client()

    first = seed_vendors(client, EGYPT_ID)
    second = seed_vendors(client, EGYPT_ID)

    assert len(fake.creates()) == len(VENDORS)
    assert len(fake.partners) == len(VENDORS)
    assert second == first


def test_seed_vendors_skips_existing_and_creates_missing():
    fake = FakeOdoo()
    existing = VENDORS[0]
    fake.partners.append({**existing, "id": 7})

    vendor_ids = seed_vendors(fake.client(), EGYPT_ID)

    assert vendor_ids[existing["name"]] == 7
    created_names = [body["vals_list"][0]["name"] for body in fake.creates()]
    assert existing["name"] not in created_names
    assert len(created_names) == len(VENDORS) - 1


def test_seed_vendors_logs_only_created_vendors(caplog):
    fake = FakeOdoo()
    fake.partners.append({**VENDORS[0], "id": 7})

    with caplog.at_level(logging.INFO, logger="scripts.seed_odoo"):
        seed_vendors(fake.client(), EGYPT_ID)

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


def test_every_vendor_has_one_purchase_order():
    assert sorted(po["vendor"] for po in PURCHASE_ORDERS) == sorted(VENDOR_IDS)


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
