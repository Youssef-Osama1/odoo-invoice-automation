import logging
from decimal import Decimal
from pathlib import Path

import pytest

from app.ai.reader import UnreadableInvoice
from app.models import Invoice
from app.models.enums import AuditEvent, ExceptionType, InvoiceSource, InvoiceStatus
from app.schemas.extraction import ExtractedLine, InvoiceExtraction
from app.services.audit import invoice_events
from app.services.intake import receive_invoice
from app.services.storage import FileStorage
from app.worker import tasks
from app.worker.tasks import RETRY_DELAY_SECONDS, Pipeline, handle_invoice, process_invoice
from tests.validation_helpers import TOLERANCES, add_order, add_vendor

PDF = b"%PDF-1.7\nDUKE invoice 5001\n%%EOF"
MARKDOWN = "DUKE - Tax Invoice\nInvoice No: DUKE-INV-5001\nTotal: 11,400.00"
EXTRACTION = InvoiceExtraction(
    vendor_name="DUKE",
    vendor_tax_id="000100505",
    invoice_number="DUKE-INV-5001",
    invoice_date="2026-12-17",
    po_number="P00005",
    subtotal=Decimal("10000.00"),
    tax_amount=Decimal("1400.00"),
    total=Decimal("11400.00"),
    lines=[
        ExtractedLine(
            description="Canvas Tote Bag",
            quantity=Decimal("40"),
            unit_price=Decimal("250"),
            line_total=Decimal("10000"),
        )
    ],
)
MAX_ATTEMPTS = 3


class FakeSteps:
    def __init__(self) -> None:
        self.read_error: Exception | None = None
        self.extract_errors: list[Exception] = []
        self.reads: list[Path] = []
        self.extracts: list[str] = []
        self.retries: list[tuple[int, int]] = []
        self.retry_error: Exception | None = None
        self.validate_errors: list[Exception] = []

    def read(self, path: Path) -> str:
        self.reads.append(path)
        if self.read_error is not None:
            raise self.read_error
        return MARKDOWN

    def extract(self, markdown: str) -> InvoiceExtraction:
        self.extracts.append(markdown)
        if self.extract_errors:
            raise self.extract_errors.pop(0)
        return EXTRACTION

    def retry(self, invoice_id: int, delay: int) -> None:
        if self.retry_error is not None:
            raise self.retry_error
        self.retries.append((invoice_id, delay))


@pytest.fixture
def storage(tmp_path) -> FileStorage:
    return FileStorage(tmp_path / "invoices")


@pytest.fixture
def steps() -> FakeSteps:
    return FakeSteps()


@pytest.fixture
def pipeline(storage, steps) -> Pipeline:
    return Pipeline(
        storage=storage,
        read=steps.read,
        extract=steps.extract,
        max_attempts=MAX_ATTEMPTS,
        retry=steps.retry,
        tolerances=TOLERANCES,
    )


@pytest.fixture
def duke(db_session):
    vendor = add_vendor(db_session, odoo_id=11, name="DUKE", tax_id="000100505")
    order = add_order(
        db_session,
        vendor,
        [
            {
                "product_code": "BAG-TOT",
                "description": "[BAG-TOT] Canvas Tote Bag",
                "quantity": Decimal("40"),
                "qty_received": Decimal("40"),
                "price_unit": Decimal("250"),
            }
        ],
        name="P00005",
        vendor_ref="DUKE-SO-5001",
    )
    db_session.commit()
    return order


def add_received(session, storage) -> Invoice:
    invoice = receive_invoice(
        session, storage, PDF, "DUKE-5001.pdf", InvoiceSource.UPLOAD, 1024
    ).invoice
    session.commit()
    return invoice


def reload(session, invoice_id) -> Invoice:
    session.expire_all()
    return session.get(Invoice, invoice_id)


def test_clean_invoice_is_read_extracted_and_sent_to_approval(
    db_session, storage, pipeline, steps, duke
):
    invoice = add_received(db_session, storage)

    handled = handle_invoice(db_session, pipeline, invoice.id)

    assert handled.id == invoice.id
    saved = reload(db_session, invoice.id)
    assert saved.status is InvoiceStatus.PENDING_APPROVAL
    assert saved.vendor_id == duke.vendor_id
    assert saved.purchase_order_id == duke.id
    assert saved.exceptions == []
    assert [entry.event for entry in invoice_events(db_session, invoice.id)] == [
        AuditEvent.RECEIVED,
        AuditEvent.EXTRACTED,
        AuditEvent.VALIDATED,
    ]
    assert saved.attempts == 1
    assert saved.error is None
    assert saved.markdown == MARKDOWN
    assert saved.invoice_number == "DUKE-INV-5001"
    assert saved.total == Decimal("11400.00")
    assert [line.description for line in saved.lines] == ["Canvas Tote Bag"]
    assert steps.reads == [storage.path_of(invoice.file_path)]
    assert steps.extracts == [MARKDOWN]


def test_second_delivery_of_the_same_task_is_skipped(db_session, storage, pipeline, steps):
    invoice = add_received(db_session, storage)
    handle_invoice(db_session, pipeline, invoice.id)

    assert handle_invoice(db_session, pipeline, invoice.id) is None
    assert reload(db_session, invoice.id).attempts == 1
    assert len(steps.extracts) == 1


def test_unknown_invoice_is_skipped(db_session, pipeline):
    assert handle_invoice(db_session, pipeline, 999_999) is None


def test_missing_file_fails_the_invoice(db_session, storage, pipeline, steps):
    invoice = add_received(db_session, storage)
    storage.path_of(invoice.file_path).unlink()

    assert handle_invoice(db_session, pipeline, invoice.id) is None
    saved = reload(db_session, invoice.id)
    assert saved.status is InvoiceStatus.FAILED
    assert saved.error == "Stored file is missing"
    assert steps.reads == []


def test_changed_file_fails_the_invoice(db_session, storage, pipeline):
    invoice = add_received(db_session, storage)
    storage.path_of(invoice.file_path).write_bytes(PDF + b"tampered")

    handle_invoice(db_session, pipeline, invoice.id)

    saved = reload(db_session, invoice.id)
    assert saved.status is InvoiceStatus.FAILED
    assert saved.error == "Stored file does not match its hash"


def test_invoice_with_problems_needs_review(db_session, storage, pipeline):
    invoice = add_received(db_session, storage)

    handle_invoice(db_session, pipeline, invoice.id)

    saved = reload(db_session, invoice.id)
    assert saved.status is InvoiceStatus.NEEDS_REVIEW
    assert [e.type for e in saved.exceptions] == [ExceptionType.UNKNOWN_VENDOR]


def test_unreadable_file_goes_to_review_without_retry(db_session, storage, pipeline, steps):
    invoice = add_received(db_session, storage)
    steps.read_error = UnreadableInvoice("No text found in the file")

    handle_invoice(db_session, pipeline, invoice.id)

    saved = reload(db_session, invoice.id)
    assert saved.status is InvoiceStatus.NEEDS_REVIEW
    assert [(e.type, e.details) for e in saved.exceptions] == [
        (ExceptionType.EXTRACTION_FAILED, "No text found in the file")
    ]
    assert steps.extracts == []
    assert steps.retries == []


def test_validation_error_is_retried_without_a_new_extraction(
    db_session, storage, pipeline, steps, duke, monkeypatch
):
    invoice = add_received(db_session, storage)
    validate_invoice = tasks.validate_invoice
    errors = [ConnectionError("Database went away")]

    def flaky_validate(session, invoice, tolerances):
        if errors:
            raise errors.pop()
        return validate_invoice(session, invoice, tolerances)

    monkeypatch.setattr(tasks, "validate_invoice", flaky_validate)

    handle_invoice(db_session, pipeline, invoice.id)
    assert reload(db_session, invoice.id).status is InvoiceStatus.RECEIVED
    assert reload(db_session, invoice.id).extraction is not None

    handle_invoice(db_session, pipeline, invoice.id)

    assert reload(db_session, invoice.id).status is InvoiceStatus.PENDING_APPROVAL
    assert len(steps.extracts) == 1
    assert len(steps.reads) == 1


def test_ai_error_puts_the_invoice_back_and_schedules_a_retry(
    db_session, storage, pipeline, steps, caplog
):
    invoice = add_received(db_session, storage)
    steps.extract_errors = [TimeoutError("Groq timed out")]

    with caplog.at_level(logging.WARNING, logger="app.worker.tasks"):
        handle_invoice(db_session, pipeline, invoice.id)

    saved = reload(db_session, invoice.id)
    assert saved.status is InvoiceStatus.RECEIVED
    assert saved.error == "TimeoutError: Groq timed out"
    assert steps.retries == [(invoice.id, RETRY_DELAY_SECONDS)]
    assert "will be retried" in caplog.text


def test_markdown_is_kept_so_a_retry_skips_docling(db_session, storage, pipeline, steps):
    invoice = add_received(db_session, storage)
    steps.extract_errors = [TimeoutError("Groq timed out")]
    handle_invoice(db_session, pipeline, invoice.id)

    handle_invoice(db_session, pipeline, invoice.id)

    saved = reload(db_session, invoice.id)
    assert saved.status is InvoiceStatus.NEEDS_REVIEW
    assert saved.attempts == 2
    assert saved.error is None
    assert len(steps.reads) == 1
    assert len(steps.extracts) == 2


def test_retry_delay_grows_with_attempts(db_session, storage, pipeline, steps):
    invoice = add_received(db_session, storage)
    steps.extract_errors = [TimeoutError("1"), TimeoutError("2")]

    handle_invoice(db_session, pipeline, invoice.id)
    handle_invoice(db_session, pipeline, invoice.id)

    assert [delay for _, delay in steps.retries] == [RETRY_DELAY_SECONDS, 2 * RETRY_DELAY_SECONDS]


def test_last_attempt_fails_the_invoice(db_session, storage, pipeline, steps):
    invoice = add_received(db_session, storage)
    steps.extract_errors = [TimeoutError(str(n)) for n in range(MAX_ATTEMPTS)]

    for _ in range(MAX_ATTEMPTS):
        handle_invoice(db_session, pipeline, invoice.id)

    saved = reload(db_session, invoice.id)
    assert saved.status is InvoiceStatus.FAILED
    assert saved.error == "Gave up after 3 attempts: TimeoutError: 2"
    assert len(steps.retries) == MAX_ATTEMPTS - 1


def test_failed_extraction_leaves_no_partial_fields(db_session, storage, pipeline, steps):
    invoice = add_received(db_session, storage)
    steps.extract_errors = [TimeoutError("Groq timed out")]

    handle_invoice(db_session, pipeline, invoice.id)

    saved = reload(db_session, invoice.id)
    assert saved.extraction is None
    assert saved.lines == []


def test_retry_queue_failure_is_left_to_the_sweeper(db_session, storage, pipeline, steps, caplog):
    invoice = add_received(db_session, storage)
    steps.extract_errors = [TimeoutError("Groq timed out")]
    steps.retry_error = ConnectionError("Redis is down")

    with caplog.at_level(logging.ERROR, logger="app.worker.tasks"):
        handle_invoice(db_session, pipeline, invoice.id)

    assert reload(db_session, invoice.id).status is InvoiceStatus.RECEIVED
    assert "the sweeper will" in caplog.text


def test_task_uses_the_pipeline_and_its_own_session(db_session, storage, pipeline, monkeypatch):
    invoice = add_received(db_session, storage)
    monkeypatch.setattr(tasks, "SessionLocal", lambda: db_session)
    monkeypatch.setattr(tasks, "get_pipeline", lambda: pipeline)

    process_invoice.run(invoice.id)

    assert reload(db_session, invoice.id).status is InvoiceStatus.NEEDS_REVIEW


def test_task_name_is_stable():
    assert process_invoice.name == "app.worker.tasks.process_invoice"
