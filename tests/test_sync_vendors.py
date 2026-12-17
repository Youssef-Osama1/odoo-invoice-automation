import logging

import pytest
from sqlalchemy import select

from app.models import Vendor
from app.models.enums import MatchPolicy
from app.services.odoo_sync import (
    SERVICE_VENDOR_TAG,
    fetch_ibans,
    find_service_tag_id,
    odoo_value,
    sync_vendors,
)
from scripts.seed_odoo import SERVICE_TAG
from tests.odoo_fakes import InMemoryOdoo

TAG_ID = 1


def odoo_records() -> dict[str, list[dict]]:
    return {
        "res.partner.category": [{"id": TAG_ID, "name": "Service Vendor"}],
        "res.partner": [
            {"id": 8, "name": "VOID", "vat": "000100202", "category_id": [], "supplier_rank": 1},
            {
                "id": 13,
                "name": "Swift Courier",
                "vat": "000100707",
                "category_id": [TAG_ID],
                "supplier_rank": 1,
            },
            {"id": 20, "name": "No Tax Co", "vat": False, "category_id": [], "supplier_rank": 1},
            {"id": 30, "name": "A Customer", "vat": "999", "category_id": [], "supplier_rank": 0},
        ],
        "res.partner.bank": [
            {"id": 2, "partner_id": [8, "VOID"], "acc_number": "EG750000000000000000000100102"},
            {"id": 9, "partner_id": [8, "VOID"], "acc_number": "EG000000000000000000000000999"},
            {
                "id": 7,
                "partner_id": [13, "Swift Courier"],
                "acc_number": "EG370000000000000000000100107",
            },
        ],
    }


def vendors_by_odoo_id(session) -> dict[int, Vendor]:
    return {vendor.odoo_id: vendor for vendor in session.scalars(select(Vendor))}


@pytest.mark.parametrize(
    ("value", "expected"),
    [(False, None), ("000100202", "000100202"), (0, 0), ("", ""), (None, None)],
)
def test_odoo_value_turns_only_false_into_none(value, expected):
    assert odoo_value(value) == expected


def test_seed_and_sync_share_the_service_tag_name():
    assert SERVICE_TAG == SERVICE_VENDOR_TAG == "Service Vendor"


def test_find_service_tag_id_returns_tag_id():
    assert find_service_tag_id(InMemoryOdoo(odoo_records()).client()) == TAG_ID


def test_find_service_tag_id_returns_none_when_tag_is_missing():
    assert find_service_tag_id(InMemoryOdoo({}).client()) is None


def test_fetch_ibans_keeps_first_account_per_partner():
    ibans = fetch_ibans(InMemoryOdoo(odoo_records()).client(), [8, 13])

    assert ibans == {
        8: "EG750000000000000000000100102",
        13: "EG370000000000000000000100107",
    }


def test_fetch_ibans_asks_only_for_given_partners():
    fake = InMemoryOdoo(odoo_records())

    fetch_ibans(fake.client(), [13])

    path, body = fake.calls[0]
    assert path == "res.partner.bank/search_read"
    assert body["domain"] == [["partner_id", "in", [13]]]


def test_sync_vendors_inserts_only_suppliers(db_session):
    count = sync_vendors(InMemoryOdoo(odoo_records()).client(), db_session)

    assert count == 3
    assert set(vendors_by_odoo_id(db_session)) == {8, 13, 20}


def test_sync_vendors_copies_name_tax_id_and_iban(db_session):
    sync_vendors(InMemoryOdoo(odoo_records()).client(), db_session)

    void = vendors_by_odoo_id(db_session)[8]
    assert void.name == "VOID"
    assert void.tax_id == "000100202"
    assert void.iban == "EG750000000000000000000100102"


def test_sync_vendors_stores_missing_values_as_none(db_session):
    sync_vendors(InMemoryOdoo(odoo_records()).client(), db_session)

    no_tax = vendors_by_odoo_id(db_session)[20]
    assert no_tax.tax_id is None
    assert no_tax.iban is None


def test_sync_vendors_sets_match_policy_from_service_tag(db_session):
    sync_vendors(InMemoryOdoo(odoo_records()).client(), db_session)

    vendors = vendors_by_odoo_id(db_session)
    assert vendors[8].match_policy is MatchPolicy.THREE_WAY
    assert vendors[13].match_policy is MatchPolicy.NONE


def test_sync_vendors_without_service_tag_makes_everyone_three_way(db_session):
    records = odoo_records()
    records["res.partner.category"] = []

    sync_vendors(InMemoryOdoo(records).client(), db_session)

    assert all(
        v.match_policy is MatchPolicy.THREE_WAY for v in vendors_by_odoo_id(db_session).values()
    )


def test_sync_vendors_is_safe_to_run_twice(db_session):
    client = InMemoryOdoo(odoo_records()).client()

    sync_vendors(client, db_session)
    first_ids = {odoo_id: v.id for odoo_id, v in vendors_by_odoo_id(db_session).items()}
    sync_vendors(client, db_session)

    second_ids = {odoo_id: v.id for odoo_id, v in vendors_by_odoo_id(db_session).items()}
    assert second_ids == first_ids


def test_sync_vendors_updates_changed_vendor_in_place(db_session):
    records = odoo_records()
    sync_vendors(InMemoryOdoo(records).client(), db_session)
    local_id = vendors_by_odoo_id(db_session)[8].id

    records["res.partner"][0].update(name="VOID Studio", vat="000100299")
    records["res.partner"][0]["category_id"] = [TAG_ID]
    records["res.partner.bank"] = []
    sync_vendors(InMemoryOdoo(records).client(), db_session)

    void = vendors_by_odoo_id(db_session)[8]
    assert void.id == local_id
    assert void.name == "VOID Studio"
    assert void.tax_id == "000100299"
    assert void.iban is None
    assert void.match_policy is MatchPolicy.NONE


def test_sync_vendors_keeps_local_vendor_missing_from_odoo(db_session):
    records = odoo_records()
    sync_vendors(InMemoryOdoo(records).client(), db_session)

    records["res.partner"] = records["res.partner"][:1]
    sync_vendors(InMemoryOdoo(records).client(), db_session)

    assert set(vendors_by_odoo_id(db_session)) == {8, 13, 20}


def test_sync_vendors_does_not_commit(db_session, monkeypatch):
    commits = []
    monkeypatch.setattr(db_session, "commit", lambda: commits.append(True))

    sync_vendors(InMemoryOdoo(odoo_records()).client(), db_session)

    assert commits == []


def test_sync_vendors_only_reads_from_odoo(db_session):
    fake = InMemoryOdoo(odoo_records())

    sync_vendors(fake.client(), db_session)

    assert all(path.endswith("/search_read") for path, _ in fake.calls)


def test_sync_vendors_logs_count(db_session, caplog):
    with caplog.at_level(logging.INFO, logger="app.services.odoo_sync"):
        sync_vendors(InMemoryOdoo(odoo_records()).client(), db_session)

    assert "Synced 3 vendors" in caplog.text


def test_sync_vendors_with_no_suppliers_inserts_nothing(db_session):
    assert sync_vendors(InMemoryOdoo({}).client(), db_session) == 0
    assert vendors_by_odoo_id(db_session) == {}
