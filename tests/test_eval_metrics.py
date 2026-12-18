import pytest

from evals.metrics import same_lines, same_value, score_case, summarize, summarize_groups


def entry(**overrides):
    values = {
        "id": "001-clean_po",
        "scenario": "clean_po",
        "group": "po",
        "scanned": False,
        "expected": {
            "status": "pending_approval",
            "exceptions": [],
            "fields": {"vendor_name": "VOID", "invoice_number": "VO-1", "total": "1140.00"},
            "lines": [
                {
                    "description": "[HOOD-BSC] Basic Hoodie",
                    "quantity": "1.00",
                    "unit_price": "1000.00",
                    "line_total": "1000.00",
                }
            ],
        },
    }
    return {**values, **overrides}


def result(**overrides):
    values = {
        "fields": {"vendor_name": "void", "invoice_number": "VO-1", "total": "1140"},
        "lines": [
            {
                "description": "[HOOD-BSC]  Basic Hoodie",
                "quantity": "1",
                "unit_price": "1000.0",
                "line_total": "1000",
            }
        ],
        "status": "pending_approval",
        "exceptions": [],
    }
    return {**values, **overrides}


@pytest.mark.parametrize(
    ("name", "expected", "actual", "same"),
    [
        ("total", "1140.00", "1140", True),
        ("total", "1140.00", "1140.01", False),
        ("vendor_name", "Swift Courier", "SWIFT  courier", True),
        ("invoice_number", "VO-1", "VO 1", False),
        ("invoice_number", "VO-1", " VO-1 ", True),
        ("due_date", None, None, True),
        ("due_date", None, "2026-12-30", False),
        ("total", "1140.00", None, False),
    ],
)
def test_same_value(name, expected, actual, same):
    assert same_value(name, expected, actual) is same


def test_lines_must_match_in_count_and_values():
    line = {"description": "a", "quantity": "1", "unit_price": "2", "line_total": "2"}

    assert same_lines([line], [dict(line)])
    assert not same_lines([line], [])
    assert not same_lines([line], [{**line, "line_total": "3"}])


def test_perfect_case():
    score = score_case(entry(), result())

    assert score.invoice_correct
    assert score.decision_correct
    assert not score.bad_auto_approved


def test_one_wrong_field_breaks_the_invoice_but_not_the_decision():
    score = score_case(entry(), result(fields={**result()["fields"], "total": "1"}))

    assert score.field_hits["total"] is False
    assert not score.invoice_correct
    assert score.decision_correct


def test_exception_types_must_match_for_the_decision():
    review = entry(expected={**entry()["expected"], "status": "needs_review", "exceptions": ["a"]})

    assert score_case(review, result(status="needs_review", exceptions=["a"])).decision_correct
    assert not score_case(review, result(status="needs_review", exceptions=["b"])).decision_correct


def test_review_case_that_ends_clean_is_a_bad_auto_approval():
    review = entry(expected={**entry()["expected"], "status": "needs_review", "exceptions": ["a"]})

    assert score_case(review, result()).bad_auto_approved


def test_error_result_counts_as_wrong():
    score = score_case(entry(), {"error": "Groq timeout"})

    assert score.actual_status == "error"
    assert not score.decision_correct
    assert not score.invoice_correct


def test_summary_rates():
    clean = score_case(entry(), result())
    missed = score_case(
        entry(
            id="002-price_variance",
            expected={**entry()["expected"], "status": "needs_review", "exceptions": ["x"]},
        ),
        result(),
    )
    blank = score_case(
        entry(
            id="003-unreadable",
            group="po",
            expected={
                "status": "needs_review",
                "exceptions": ["extraction_failed"],
                "fields": {},
                "lines": [],
            },
        ),
        {"status": "needs_review", "exceptions": ["extraction_failed"]},
    )

    summary = summarize([clean, missed, blank])

    assert summary.cases == 3
    assert summary.field_accuracy == 1.0
    assert summary.invoice_accuracy == 1.0
    assert summary.decision_accuracy == pytest.approx(0.6667)
    assert summary.touchless_rate == pytest.approx(0.6667)
    assert summary.clean_touchless_rate == 1.0
    assert summary.bad_auto_approved == ["002-price_variance"]
    assert summary.by_field["total"] == 1.0


def test_groups_split_po_non_po_and_scanned():
    po = score_case(entry(), result())
    service = score_case(entry(id="002-clean_service", group="non_po", scanned=True), result())

    groups = summarize_groups([po, service])

    assert set(groups) == {"all", "po", "non_po", "scanned"}
    assert groups["non_po"].cases == 1
    assert groups["scanned"].cases == 1
