import pytest
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from app.models import Vendor
from app.models.enums import MatchPolicy


def make_vendor(**overrides) -> Vendor:
    values = {
        "odoo_id": 8,
        "name": "VOID",
        "tax_id": "000100202",
        "iban": "EG750000000000000000000100102",
        "match_policy": MatchPolicy.THREE_WAY,
    }
    return Vendor(**{**values, **overrides})


def test_match_policy_values():
    assert [policy.value for policy in MatchPolicy] == ["three_way", "none"]


def test_vendor_is_saved_with_all_fields(db_session):
    db_session.add(make_vendor())
    db_session.flush()

    vendor = db_session.query(Vendor).one()
    assert vendor.odoo_id == 8
    assert vendor.name == "VOID"
    assert vendor.tax_id == "000100202"
    assert vendor.iban == "EG750000000000000000000100102"
    assert vendor.match_policy is MatchPolicy.THREE_WAY


def test_match_policy_is_stored_as_its_value(db_session):
    db_session.add(make_vendor(match_policy=MatchPolicy.NONE))
    db_session.flush()

    stored = db_session.execute(text("SELECT match_policy FROM vendors")).scalar_one()
    assert stored == "none"


def test_tax_id_and_iban_are_optional(db_session):
    db_session.add(make_vendor(tax_id=None, iban=None))
    db_session.flush()

    vendor = db_session.query(Vendor).one()
    assert vendor.tax_id is None
    assert vendor.iban is None


def test_timestamps_are_set_by_the_database(db_session):
    db_session.add(make_vendor())
    db_session.flush()

    vendor = db_session.query(Vendor).one()
    db_session.refresh(vendor)
    assert vendor.created_at is not None
    assert vendor.updated_at is not None
    assert vendor.created_at.tzinfo is not None


def test_odoo_id_is_unique(db_session):
    db_session.add(make_vendor())
    db_session.flush()
    db_session.add(make_vendor(name="Another"))

    with pytest.raises(IntegrityError):
        db_session.flush()


@pytest.mark.parametrize("column", ["odoo_id", "name", "match_policy"])
def test_required_columns_are_not_nullable(db_session, column):
    columns = {c["name"]: c for c in inspect(db_session.connection()).get_columns("vendors")}

    assert columns[column]["nullable"] is False


def test_tax_id_is_indexed(db_session):
    indexes = inspect(db_session.connection()).get_indexes("vendors")

    assert any(index["column_names"] == ["tax_id"] for index in indexes)
