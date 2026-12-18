import pytest

from app.ai.iban import iban_is_valid, ibans_in_text, settle_iban

VALID = "EG050000000000000000000100101"
OTHER = "EG370000000000000000000100107"


@pytest.mark.parametrize(
    ("iban", "valid"),
    [
        (VALID, True),
        (OTHER, True),
        ("GB82WEST12345698765432", True),
        ("EG05000000000000000000100101", False),
        ("EG060000000000000000000100101", False),
        ("eg050000000000000000000100101", False),
        ("EG05", False),
        ("EG05 0000 0000", False),
    ],
)
def test_iban_checksum(iban, valid):
    assert iban_is_valid(iban) is valid


@pytest.mark.parametrize(
    "text",
    [
        f"IBAN {VALID}",
        "Bank transfer to IBAN: EG05 0000 0000 0000 0000 0001 0010 1",
        "Bank account (IBAN): EG05 0000 0000 0000 0000 0001 0010 1 Thank you",
        "IBAN: EG05 0000 0000 0000 0000 0001 0010 1\nTOTAL 100",
    ],
)
def test_finds_printed_iban_in_any_format(text):
    assert ibans_in_text(text) == [VALID]


def test_ignores_text_that_only_looks_like_an_iban():
    assert ibans_in_text("Ref AB12 3456 7890 1234") == []


def test_valid_iban_is_kept_as_read():
    assert settle_iban(OTHER, f"IBAN {VALID}") == OTHER


def test_missing_iban_stays_missing():
    assert settle_iban(None, f"IBAN {VALID}") is None


def test_invalid_iban_takes_the_single_printed_one():
    assert settle_iban("EG05000000000000000000100101", f"IBAN {VALID}") == VALID


def test_invalid_iban_with_two_printed_becomes_null():
    assert settle_iban("EG0500", f"IBAN {VALID} or {OTHER}") is None
