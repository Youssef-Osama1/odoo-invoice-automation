import argparse
import hashlib
import json
import logging
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from pydantic_ai.exceptions import ModelRateLimitError
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.ai.extractor import INSTRUCTIONS, build_extractor, extract_invoice
from app.ai.models import groq_model
from app.ai.reader import UnreadableInvoice, build_converter, pdf_to_markdown
from app.core.config import get_settings
from app.core.tracing import flush_tracing, setup_tracing
from app.models import Invoice, Vendor
from app.models.enums import InvoiceSource, InvoiceStatus
from app.schemas.extraction import InvoiceExtraction
from app.services.extraction import save_extraction
from app.services.storage import file_hash
from app.services.validation.findings import Tolerances
from app.services.validation.validate import record_extraction_failure, validate_invoice
from evals.database import isolated_case, migrate, reference_session
from evals.generate import DATA_DIR
from evals.metrics import CaseScore, Summary, score_case, summarize_groups

logger = logging.getLogger(__name__)

RESULTS_DIR = Path(__file__).resolve().parent / "results"
EXTRACT_TRIES = 3
RETRY_PAUSE_SECONDS = 10


@dataclass(frozen=True)
class Stages:
    read: Callable[[Path], str]
    extract: Callable[[str], InvoiceExtraction]
    version: str = "test"
    out_of_quota: Callable[[Exception], bool] = lambda error: False
    pause: Callable[[float], None] = time.sleep


class OutOfQuota(Exception):
    pass


def is_daily_limit(error: Exception) -> bool:
    if not isinstance(error, ModelRateLimitError):
        return False
    return "per day" in f"{error} {error.body}"


def read_markdown(stages: Stages, pdf: Path, cache_dir: Path) -> str:
    cached = cache_dir / f"{pdf.stem}.md"
    if cached.is_file():
        return cached.read_text(encoding="utf-8")
    markdown = stages.read(pdf)
    cache_dir.mkdir(parents=True, exist_ok=True)
    cached.write_text(markdown, encoding="utf-8")
    return markdown


def extraction_key(stages: Stages, markdown: str) -> str:
    return hashlib.sha256(f"{stages.version}\n{markdown}".encode()).hexdigest()


def extract_cached(stages: Stages, markdown: str, cache_dir: Path) -> InvoiceExtraction:
    cached = cache_dir / f"{extraction_key(stages, markdown)}.json"
    if cached.is_file():
        return InvoiceExtraction.model_validate_json(cached.read_text(encoding="utf-8"))
    extraction = extract_with_retries(stages, markdown)
    cache_dir.mkdir(parents=True, exist_ok=True)
    cached.write_text(extraction.model_dump_json(), encoding="utf-8")
    return extraction


def extract_with_retries(stages: Stages, markdown: str) -> InvoiceExtraction:
    for attempt in range(1, EXTRACT_TRIES + 1):
        try:
            return stages.extract(markdown)
        except Exception as error:
            if stages.out_of_quota(error):
                raise OutOfQuota(str(error)) from error
            if attempt == EXTRACT_TRIES:
                raise
            logger.warning("Extraction attempt %s failed, retrying", attempt, exc_info=True)
            stages.pause(RETRY_PAUSE_SECONDS * attempt)
    raise AssertionError("unreachable")


def add_existing_invoice(session: Session, entry: dict) -> None:
    setup = entry["setup"]
    vendor = session.scalars(select(Vendor).where(Vendor.name == setup["vendor_name"])).one()
    existing_hash = file_hash(f"existing-{entry['id']}".encode())
    session.add(
        Invoice(
            source=InvoiceSource.EMAIL,
            status=InvoiceStatus.POSTED,
            file_hash=existing_hash,
            file_path=f"{existing_hash}.pdf",
            original_filename=f"earlier-{entry['file']}",
            vendor_id=vendor.id,
            vendor_name=vendor.name,
            invoice_number=setup["existing_invoice_number"],
        )
    )
    session.flush()


def check_case(
    session: Session,
    entry: dict,
    data: bytes,
    outcome: InvoiceExtraction | UnreadableInvoice,
    tolerances: Tolerances,
) -> dict[str, Any]:
    with isolated_case(session):
        if entry["setup"]["existing_invoice_number"]:
            add_existing_invoice(session, entry)
        invoice = Invoice(
            source=InvoiceSource.UPLOAD,
            status=InvoiceStatus.VALIDATING,
            file_hash=file_hash(data),
            file_path=f"{file_hash(data)}.pdf",
            original_filename=entry["file"],
        )
        session.add(invoice)
        session.flush()
        if isinstance(outcome, UnreadableInvoice):
            record_extraction_failure(session, invoice, str(outcome))
            fields, lines = {}, []
        else:
            save_extraction(session, invoice, outcome)
            validate_invoice(session, invoice, tolerances)
            dumped = outcome.model_dump(mode="json")
            lines = dumped.pop("lines")
            fields = dumped
        return {
            "fields": fields,
            "lines": lines,
            "status": invoice.status.value,
            "exceptions": [exception.type.value for exception in invoice.exceptions],
            "details": [exception.details for exception in invoice.exceptions],
        }


def run_case(
    session: Session,
    entry: dict,
    data_dir: Path,
    stages: Stages,
    tolerances: Tolerances,
) -> dict[str, Any]:
    pdf = data_dir / "invoices" / entry["file"]
    data = pdf.read_bytes()
    started = time.perf_counter()
    try:
        try:
            markdown = read_markdown(stages, pdf, data_dir / "markdown")
            outcome: InvoiceExtraction | UnreadableInvoice = extract_cached(
                stages, markdown, data_dir / "extractions"
            )
        except UnreadableInvoice as error:
            outcome = error
        result = check_case(session, entry, data, outcome, tolerances)
    except OutOfQuota:
        raise
    except Exception as error:
        logger.exception("Case %s failed", entry["id"])
        result = {"error": f"{type(error).__name__}: {error}"}
    result["seconds"] = round(time.perf_counter() - started, 2)
    return result


def run_eval(
    session: Session,
    entries: list[dict],
    data_dir: Path,
    stages: Stages,
    tolerances: Tolerances,
    on_case: Callable[[CaseScore], None] = lambda score: None,
) -> list[tuple[dict, dict, CaseScore]]:
    outcomes = []
    for entry in entries:
        try:
            result = run_case(session, entry, data_dir, stages, tolerances)
        except OutOfQuota as error:
            logger.error("Stopped at %s, the model quota ran out: %s", entry["id"], error)
            break
        score = score_case(entry, result)
        on_case(score)
        outcomes.append((entry, result, score))
    return outcomes


def select_entries(
    entries: list[dict], scenario: str | None, ids: list[str] | None, limit: int | None
) -> list[dict]:
    chosen = [
        entry
        for entry in entries
        if (scenario is None or entry["scenario"] == scenario)
        and (not ids or entry["id"] in ids or entry["id"].split("-")[0] in ids)
    ]
    return chosen[:limit] if limit else chosen


def percent(value: float | None) -> str:
    return "-" if value is None else f"{value * 100:.1f}%"


def report(groups: dict[str, Summary]) -> str:
    rows = [
        ("Cases", lambda summary: str(summary.cases)),
        ("Field accuracy", lambda summary: percent(summary.field_accuracy)),
        ("Line accuracy", lambda summary: percent(summary.line_accuracy)),
        ("Whole invoice", lambda summary: percent(summary.invoice_accuracy)),
        ("Decision accuracy", lambda summary: percent(summary.decision_accuracy)),
        ("Touchless rate", lambda summary: percent(summary.touchless_rate)),
        ("Clean touchless", lambda summary: percent(summary.clean_touchless_rate)),
        ("Bad auto-approved", lambda summary: str(len(summary.bad_auto_approved))),
        ("Errors", lambda summary: str(len(summary.errors))),
    ]
    names = list(groups)
    lines = [f"{'':<20}" + "".join(f"{name:>10}" for name in names)]
    for label, cell in rows:
        lines.append(f"{label:<20}" + "".join(f"{cell(groups[name]):>10}" for name in names))
    overall = groups["all"]
    lines.append("")
    lines.append("By field: " + ", ".join(f"{k} {percent(v)}" for k, v in overall.by_field.items()))
    if overall.bad_auto_approved:
        lines.append("BAD AUTO-APPROVED: " + ", ".join(overall.bad_auto_approved))
    return "\n".join(lines)


def case_line(score: CaseScore) -> str:
    wrong = [name for name, hit in score.field_hits.items() if not hit]
    if score.has_fields and not score.lines_correct:
        wrong.append("lines")
    decision = (
        "ok"
        if score.decision_correct
        else (f"{score.actual_status} {list(score.actual_exceptions)}")
    )
    flags = f" wrong: {', '.join(wrong)}" if wrong else ""
    error = f" ERROR {score.error}" if score.error else ""
    return f"{score.id:<24} decision {decision}{flags}{error}"


def save_run(outcomes: list[tuple[dict, dict, CaseScore]], groups: dict[str, Summary]) -> Path:
    run_dir = RESULTS_DIR / datetime.now().strftime("%Y%m%d-%H%M%S")
    run_dir.mkdir(parents=True)
    cases = [
        {"id": entry["id"], "expected": entry["expected"], "actual": result}
        for entry, result, _ in outcomes
    ]
    (run_dir / "cases.json").write_text(json.dumps(cases, indent=2), encoding="utf-8")
    summary = {name: asdict(group) for name, group in groups.items()}
    (run_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    (run_dir / "report.txt").write_text(report(groups), encoding="utf-8")
    return run_dir


def build_stages() -> Stages:
    settings = get_settings()
    setup_tracing(settings, environment="eval")
    converter = build_converter()
    agent = build_extractor(groq_model(settings, settings.extraction_model))
    return Stages(
        read=lambda path: pdf_to_markdown(converter, path, settings.max_invoice_pages),
        extract=lambda markdown: extract_invoice(agent, markdown),
        version=f"{settings.extraction_model}\n{INSTRUCTIONS}",
        out_of_quota=is_daily_limit,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the invoice eval")
    parser.add_argument("--scenario")
    parser.add_argument("--ids", nargs="*")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--data", type=Path, default=DATA_DIR)
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING)

    settings = get_settings()
    if settings.eval_database_url is None:
        raise SystemExit("Set EVAL_DATABASE_URL")
    manifest = args.data / "manifest.json"
    if not manifest.is_file():
        raise SystemExit("No eval data, run: uv run python -m evals.generate")
    entries = select_entries(
        json.loads(manifest.read_text(encoding="utf-8")), args.scenario, args.ids, args.limit
    )

    migrate(settings.eval_database_url)
    engine = create_engine(settings.eval_database_url)
    stages = build_stages()
    try:
        with reference_session(engine) as session:
            outcomes = run_eval(
                session,
                entries,
                args.data,
                stages,
                Tolerances.from_settings(settings),
                on_case=lambda score: print(case_line(score), flush=True),
            )
    finally:
        flush_tracing()
        engine.dispose()

    if len(outcomes) < len(entries):
        print(
            f"\nStopped after {len(outcomes)} of {len(entries)} cases: the model quota ran out. "
            "Run again later, finished cases are cached."
        )
    if not outcomes:
        return
    groups = summarize_groups([score for _, _, score in outcomes])
    print()
    print(report(groups))
    print(f"\nSaved to {save_run(outcomes, groups)}")


if __name__ == "__main__":
    main()
