import logging

import pytest

from app.core.config import get_settings
from app.models import Invoice
from app.models.enums import InvoiceSource, InvoiceStatus
from app.services.intake import receive_invoice
from app.services.storage import FileStorage
from app.worker import tasks
from app.worker.tasks import handle_invoice, process_invoice

PDF = b"%PDF-1.7\nDUKE invoice 5001\n%%EOF"


@pytest.fixture
def storage(tmp_path) -> FileStorage:
    return FileStorage(tmp_path / "invoices")


def add_received(session, storage) -> Invoice:
    invoice = receive_invoice(
        session, storage, PDF, "DUKE-5001.pdf", InvoiceSource.UPLOAD, 1024
    ).invoice
    session.commit()
    return invoice


def reload(session, invoice_id) -> Invoice:
    session.expire_all()
    return session.get(Invoice, invoice_id)


def test_received_invoice_is_claimed_and_checked(db_session, storage, caplog):
    invoice = add_received(db_session, storage)

    with caplog.at_level(logging.INFO, logger="app.worker.tasks"):
        handled = handle_invoice(db_session, storage, invoice.id)

    assert handled.id == invoice.id
    saved = reload(db_session, invoice.id)
    assert saved.status is InvoiceStatus.EXTRACTING
    assert saved.attempts == 1
    assert saved.error is None
    assert "ready for reading" in caplog.text


def test_second_delivery_of_the_same_task_is_skipped(db_session, storage):
    invoice = add_received(db_session, storage)
    handle_invoice(db_session, storage, invoice.id)

    assert handle_invoice(db_session, storage, invoice.id) is None
    assert reload(db_session, invoice.id).attempts == 1


def test_unknown_invoice_is_skipped(db_session, storage):
    assert handle_invoice(db_session, storage, 999_999) is None


def test_missing_file_fails_the_invoice(db_session, storage):
    invoice = add_received(db_session, storage)
    storage.path_of(invoice.file_path).unlink()

    assert handle_invoice(db_session, storage, invoice.id) is None
    saved = reload(db_session, invoice.id)
    assert saved.status is InvoiceStatus.FAILED
    assert saved.error == "Stored file is missing"


def test_changed_file_fails_the_invoice(db_session, storage):
    invoice = add_received(db_session, storage)
    storage.path_of(invoice.file_path).write_bytes(PDF + b"tampered")

    handle_invoice(db_session, storage, invoice.id)

    saved = reload(db_session, invoice.id)
    assert saved.status is InvoiceStatus.FAILED
    assert saved.error == "Stored file does not match its hash"


def test_task_runs_with_its_own_session(db_session, storage, monkeypatch):
    invoice = add_received(db_session, storage)
    monkeypatch.setattr(tasks, "SessionLocal", lambda: db_session)
    settings = get_settings().model_copy(update={"storage_dir": storage.root})
    monkeypatch.setattr(tasks, "get_settings", lambda: settings)

    process_invoice.run(invoice.id)

    assert reload(db_session, invoice.id).status is InvoiceStatus.EXTRACTING


def test_task_name_is_stable():
    assert process_invoice.name == "app.worker.tasks.process_invoice"
