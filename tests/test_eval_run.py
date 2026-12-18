from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.ai.reader import UnreadableInvoice
from app.models import Invoice
from app.schemas.extraction import InvoiceExtraction
from evals.cases import build_cases
from evals.metrics import summarize, summarize_groups
from evals.reference import add_reference_data
from evals.run import Stages, case_line, report, run_eval, select_entries
from tests.validation_helpers import TOLERANCES

ENTRIES = [case.manifest_entry() for case in build_cases()]
BY_ID = {entry["id"]: entry for entry in ENTRIES}


def perfect_extraction(entry: dict) -> InvoiceExtraction:
    expected = entry["expected"]
    return InvoiceExtraction.model_validate({**expected["fields"], "lines": expected["lines"]})


def perfect_stages(calls: list[str] | None = None) -> Stages:
    def read(path: Path) -> str:
        if calls is not None:
            calls.append(path.stem)
        if not BY_ID[path.stem]["expected"]["fields"]:
            raise UnreadableInvoice("No text found in the file")
        return path.stem

    return Stages(
        read=read,
        extract=lambda markdown: perfect_extraction(BY_ID[markdown]),
        pause=lambda seconds: None,
    )


@pytest.fixture
def data_dir(tmp_path) -> Path:
    invoices = tmp_path / "invoices"
    invoices.mkdir()
    for entry in ENTRIES:
        (invoices / entry["file"]).write_bytes(f"%PDF- {entry['id']}".encode())
    return tmp_path


@pytest.fixture
def reference(db_session):
    add_reference_data(db_session)
    return db_session


def test_perfect_reading_gives_every_expected_decision(reference, data_dir):
    outcomes = run_eval(reference, ENTRIES, data_dir, perfect_stages(), TOLERANCES)

    wrong = [case_line(score) for _, _, score in outcomes if not score.decision_correct]
    assert wrong == []
    summary = summarize([score for _, _, score in outcomes])
    assert summary.field_accuracy == 1.0
    assert summary.invoice_accuracy == 1.0
    assert summary.bad_auto_approved == []


def test_cases_leave_no_rows_behind(reference, data_dir):
    run_eval(reference, ENTRIES[:12], data_dir, perfect_stages(), TOLERANCES)

    assert reference.scalar(select(func.count()).select_from(Invoice)) == 0


def test_markdown_is_cached_between_runs(reference, data_dir):
    calls: list[str] = []
    entries = [entry for entry in ENTRIES if entry["expected"]["fields"]][:3]

    run_eval(reference, entries, data_dir, perfect_stages(calls), TOLERANCES)
    run_eval(reference, entries, data_dir, perfect_stages(calls), TOLERANCES)

    assert calls == [entry["id"] for entry in entries]
    assert (data_dir / "markdown" / f"{entries[0]['id']}.md").is_file()


def test_extraction_is_retried_then_recorded_as_an_error(reference, data_dir):
    attempts = []

    def failing(markdown: str) -> InvoiceExtraction:
        attempts.append(markdown)
        raise RuntimeError("Groq is down")

    stages = Stages(read=lambda path: path.stem, extract=failing, pause=lambda seconds: None)

    outcomes = run_eval(reference, ENTRIES[:2], data_dir, stages, TOLERANCES)

    assert len(attempts) == 6
    _, result, score = outcomes[0]
    assert result["error"] == "RuntimeError: Groq is down"
    assert score.actual_status == "error"
    assert len(outcomes) == 2


def test_extraction_recovers_after_one_failure(reference, data_dir):
    entry = next(entry for entry in ENTRIES if entry["scenario"] == "clean_po")
    attempts = []

    def flaky(markdown: str) -> InvoiceExtraction:
        attempts.append(markdown)
        if len(attempts) == 1:
            raise RuntimeError("rate limited")
        return perfect_extraction(BY_ID[markdown])

    stages = Stages(read=lambda path: path.stem, extract=flaky, pause=lambda seconds: None)

    _, result, score = run_eval(reference, [entry], data_dir, stages, TOLERANCES)[0]

    assert result["status"] == "pending_approval"
    assert score.decision_correct


def test_select_entries_by_scenario_ids_and_limit():
    assert {entry["scenario"] for entry in select_entries(ENTRIES, "duplicate", None, None)} == {
        "duplicate"
    }
    assert [entry["id"] for entry in select_entries(ENTRIES, None, ["001", "002"], None)] == [
        ENTRIES[0]["id"],
        ENTRIES[1]["id"],
    ]
    assert len(select_entries(ENTRIES, None, None, 5)) == 5


def test_report_shows_each_group(reference, data_dir):
    outcomes = run_eval(reference, ENTRIES[:12], data_dir, perfect_stages(), TOLERANCES)

    text = report(summarize_groups([score for _, _, score in outcomes]))

    assert "Decision accuracy" in text
    assert "non_po" in text
    assert "BAD AUTO-APPROVED" not in text


def test_extractions_are_cached_per_prompt_version(reference, data_dir):
    entry = next(entry for entry in ENTRIES if entry["scenario"] == "clean_po")
    calls = []

    def counting(version):
        def extract(markdown):
            calls.append(version)
            return perfect_extraction(BY_ID[markdown])

        return Stages(read=lambda path: path.stem, extract=extract, version=version)

    run_eval(reference, [entry], data_dir, counting("v1"), TOLERANCES)
    run_eval(reference, [entry], data_dir, counting("v1"), TOLERANCES)
    run_eval(reference, [entry], data_dir, counting("v2"), TOLERANCES)

    assert calls == ["v1", "v2"]


def test_failed_extraction_is_not_cached(reference, data_dir):
    entry = next(entry for entry in ENTRIES if entry["scenario"] == "clean_po")

    def failing(markdown):
        raise RuntimeError("down")

    stages = Stages(read=lambda path: path.stem, extract=failing, pause=lambda seconds: None)
    run_eval(reference, [entry], data_dir, stages, TOLERANCES)

    assert not (data_dir / "extractions").exists()


def test_run_stops_when_the_daily_quota_runs_out(reference, data_dir):
    entries = [entry for entry in ENTRIES if entry["expected"]["fields"]][:3]
    calls = []

    def extract(markdown):
        calls.append(markdown)
        if len(calls) == 2:
            raise RuntimeError("Rate limit reached on requests per day")
        return perfect_extraction(BY_ID[markdown])

    stages = Stages(
        read=lambda path: path.stem,
        extract=extract,
        out_of_quota=lambda error: "per day" in str(error),
        pause=lambda seconds: None,
    )

    outcomes = run_eval(reference, entries, data_dir, stages, TOLERANCES)

    assert len(outcomes) == 1
    assert len(calls) == 2


def test_daily_limit_is_told_apart_from_a_short_rate_limit():
    from pydantic_ai.exceptions import ModelRateLimitError

    from evals.run import is_daily_limit

    daily = ModelRateLimitError(
        "gpt", "status_code: 429", body={"error": {"message": "on requests per day (RPD)"}}
    )
    minute = ModelRateLimitError(
        "gpt", "status_code: 429", body={"error": {"message": "on tokens per minute (TPM)"}}
    )

    assert is_daily_limit(daily)
    assert not is_daily_limit(minute)
    assert not is_daily_limit(RuntimeError("per day"))
