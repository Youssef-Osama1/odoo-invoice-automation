import pytest

from app.models.enums import ExceptionType, MatchPolicy
from app.services.validation.findings import Finding
from app.services.validation.vendor import check_vendor, find_vendor, normalize_name
from tests.validation_helpers import add_invoice, add_vendor


@pytest.fixture
def void(db_session):
    return add_vendor(db_session)


@pytest.fixture
def courier(db_session):
    return add_vendor(
        db_session,
        odoo_id=13,
        name="Swift Courier",
        tax_id="000-100-707",
        match_policy=MatchPolicy.NONE,
    )


@pytest.mark.parametrize(
    ("raw", "key"),
    [
        ("Swift Courier", "swiftcourier"),
        (" swift-courier. ", "swiftcourier"),
        ("مخبز النور", "مخبزالنور"),
    ],
)
def test_normalize_name(raw, key):
    assert normalize_name(raw) == key


def test_tax_id_finds_the_vendor(db_session, void, courier):
    assert find_vendor(db_session, "000100202", None) == void


def test_tax_id_ignores_formatting_on_the_vendor(db_session, void, courier):
    assert find_vendor(db_session, "000100707", None) == courier


def test_tax_id_wins_over_name(db_session, void, courier):
    assert find_vendor(db_session, "000100707", "VOID") == courier


def test_name_is_used_when_tax_id_is_missing(db_session, void, courier):
    assert find_vendor(db_session, None, "swift courier") == courier


def test_name_is_used_when_tax_id_is_unknown(db_session, void):
    assert find_vendor(db_session, "000999999", "Void") == void


def test_nothing_found(db_session, void):
    assert find_vendor(db_session, "000999999", "Unknown Brand") is None
    assert find_vendor(db_session, None, None) is None


def test_two_vendors_with_the_same_name_find_none(db_session, void):
    add_vendor(db_session, odoo_id=99, name="void", tax_id=None)

    assert find_vendor(db_session, None, "VOID") is None


def test_check_vendor_links_the_vendor(db_session, void):
    invoice = add_invoice(db_session)

    assert check_vendor(db_session, invoice) == []
    assert invoice.vendor == void


def test_check_vendor_reports_unknown_vendor(db_session, void):
    invoice = add_invoice(db_session, vendor_name="Nobody", vendor_tax_id=None)

    assert check_vendor(db_session, invoice) == [
        Finding(ExceptionType.UNKNOWN_VENDOR, "No vendor with tax ID - or name Nobody")
    ]
    assert invoice.vendor is None


def test_check_vendor_without_name_or_tax_id(db_session, void):
    invoice = add_invoice(db_session, vendor_name=None, vendor_tax_id=None)

    assert check_vendor(db_session, invoice) == [
        Finding(ExceptionType.UNKNOWN_VENDOR, "No vendor name or tax ID on the invoice")
    ]
