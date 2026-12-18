import json
from collections import Counter
from decimal import Decimal

from app.ai.iban import iban_is_valid
from evals.cases import CLEAN, LAYOUTS, SCENARIO_COUNTS, build_cases
from evals.reference import PO_NAMES
from scripts.seed_odoo import RECEIPTS

CASES = build_cases()


def by_scenario(name: str):
    return [case for case in CASES if case.scenario == name]


def test_builds_one_hundred_cases_with_unique_ids():
    assert len(CASES) == 100
    assert len({case.id for case in CASES}) == 100


def test_scenario_counts_match_the_plan():
    counts = Counter(case.scenario for case in CASES)
    expected = {name.replace("blank", "unreadable"): count for name, count in SCENARIO_COUNTS}
    assert counts == expected


def test_same_seed_builds_the_same_set():
    again = build_cases()
    assert [case.manifest_entry() for case in again] == [case.manifest_entry() for case in CASES]


def test_first_cases_cover_every_scenario():
    assert {case.scenario for case in CASES[:12]} == {case.scenario for case in CASES}


def test_layouts_rotate_and_some_are_scanned():
    assert {case.layout for case in CASES} == set(LAYOUTS)
    assert 10 <= sum(case.scanned for case in CASES) <= 40


def test_invoice_numbers_are_unique():
    numbers = [case.invoice_number for case in CASES if case.invoice_number]
    assert len(numbers) == len(set(numbers))


def test_clean_cases_add_up():
    for case in CASES:
        if case.expected_status != CLEAN:
            continue
        for line in case.lines:
            assert line.quantity * line.unit_price == line.line_total
        assert sum(line.line_total for line in case.lines) == case.subtotal
        assert case.subtotal + case.tax_amount == case.total
        assert case.tax_amount == (case.subtotal * Decimal("0.14")).quantize(Decimal("0.01"))


def test_clean_po_cases_stay_within_received_quantities():
    received = {PO_NAMES[ref]: lines for ref, lines in RECEIPTS.items()}
    received.update(RECEIPTS)
    for case in by_scenario("clean_po") + by_scenario("injection"):
        assert case.po_number in received
        for line in case.lines:
            code = next(code for code in received[case.po_number] if code in line.description)
            assert line.quantity <= received[case.po_number][code]


def test_service_cases_carry_no_po_and_are_non_po_group():
    for case in by_scenario("clean_service"):
        assert case.po_number is None
        assert case.group == "non_po"


def test_every_review_case_expects_an_exception():
    for case in CASES:
        if case.expected_status == CLEAN:
            assert case.expected_exceptions == ()
        else:
            assert case.expected_exceptions


def test_duplicates_carry_an_existing_number_with_the_same_key():
    for case in by_scenario("duplicate"):
        key = "".join(char for char in case.existing_invoice_number.casefold() if char.isalnum())
        assert key == "".join(char for char in case.invoice_number.casefold() if char.isalnum())


def test_missing_fields_cases_really_miss_something():
    for case in by_scenario("missing_fields"):
        assert (
            case.invoice_number is None
            or case.invoice_date is None
            or case.total is None
            or any(line.unit_price is None for line in case.lines)
        )


def test_unreadable_cases_expect_no_fields():
    for case in by_scenario("unreadable"):
        assert case.blank
        assert case.expected_fields() == {}
        assert case.expected_exceptions == ("extraction_failed",)


def test_every_printed_iban_passes_the_checksum():
    for case in CASES:
        assert iban_is_valid(case.vendor.iban), case.id


def test_manifest_entries_are_plain_json():
    entry = CASES[0].manifest_entry()
    assert json.loads(json.dumps(entry)) == entry
    assert entry["expected"]["fields"]["vendor_tax_id"].isdigit()
    assert entry["file"] == f"{entry['id']}.pdf"
