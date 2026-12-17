import logging

import pytest
from sqlalchemy import select

from app.models import Invoice
from app.models.enums import InvoiceSource, InvoiceStatus
from app.services.intake import (
    EmptyFile,
    FileTooLarge,
    NotAPdf,
    check_pdf,
    clean_filename,
    receive_invoice,
)
from app.services.storage import FileStorage, file_hash

PDF = b"%PDF-1.7\nVOID invoice 1001\n%%EOF"
MAX_BYTES = 1024


@pytest.fixture
def storage(tmp_path) -> FileStorage:
    return FileStorage(tmp_path / "invoices")


def receive(session, storage, data=PDF, **overrides):
    values = {
        "filename": "VOID-INV-1001.pdf",
        "source": InvoiceSource.UPLOAD,
        "max_bytes": MAX_BYTES,
    }
    return receive_invoice(session, storage, data, **{**values, **overrides})


def all_invoices(session) -> list[Invoice]:
    return list(session.scalars(select(Invoice).order_by(Invoice.id)))


def test_check_pdf_accepts_a_pdf():
    check_pdf(PDF, MAX_BYTES)


def test_check_pdf_rejects_an_empty_file():
    with pytest.raises(EmptyFile):
        check_pdf(b"", MAX_BYTES)


def test_check_pdf_rejects_a_file_over_the_limit():
    with pytest.raises(FileTooLarge):
        check_pdf(PDF + b"x" * MAX_BYTES, MAX_BYTES)


def test_check_pdf_accepts_a_file_exactly_at_the_limit():
    check_pdf(PDF + b"x" * (MAX_BYTES - len(PDF)), MAX_BYTES)


@pytest.mark.parametrize("data", [b"PK\x03\x04zip", b"<html>", b"hello %PDF-1.7"])
def test_check_pdf_rejects_files_that_are_not_pdf(data):
    with pytest.raises(NotAPdf):
        check_pdf(data, MAX_BYTES)


@pytest.mark.parametrize(
    ("filename", "expected"),
    [
        ("VOID-INV-1001.pdf", "VOID-INV-1001.pdf"),
        ("../../etc/passwd.pdf", "passwd.pdf"),
        ("C:\\Users\\clerk\\Desktop\\bill.pdf", "bill.pdf"),
        ("  spaced.pdf  ", "spaced.pdf"),
        ("", "invoice.pdf"),
        (None, "invoice.pdf"),
        ("/", "invoice.pdf"),
    ],
)
def test_clean_filename(filename, expected):
    assert clean_filename(filename) == expected


def test_clean_filename_keeps_the_extension_of_long_names():
    cleaned = clean_filename("a" * 300 + ".pdf")

    assert len(cleaned) == 255
    assert cleaned.endswith(".pdf")


def test_upload_creates_a_received_invoice(db_session, storage):
    result = receive(db_session, storage)

    assert result.created is True
    invoice = result.invoice
    assert invoice.id is not None
    assert invoice.status is InvoiceStatus.RECEIVED
    assert invoice.source is InvoiceSource.UPLOAD
    assert invoice.file_hash == file_hash(PDF)
    assert invoice.file_path == f"{file_hash(PDF)}.pdf"
    assert invoice.original_filename == "VOID-INV-1001.pdf"
    assert invoice.sender_email is None
    assert invoice.gmail_message_id is None


def test_the_file_is_saved_in_storage(db_session, storage):
    result = receive(db_session, storage)

    assert storage.read(result.invoice.file_path) == PDF


def test_email_invoice_keeps_sender_and_message_id(db_session, storage):
    result = receive(
        db_session,
        storage,
        source=InvoiceSource.EMAIL,
        sender_email="billing@void.example",
        gmail_message_id="msg-1",
    )

    assert result.invoice.source is InvoiceSource.EMAIL
    assert result.invoice.sender_email == "billing@void.example"
    assert result.invoice.gmail_message_id == "msg-1"


def test_same_file_twice_returns_the_first_invoice(db_session, storage):
    first = receive(db_session, storage)
    second = receive(db_session, storage, filename="renamed.pdf", source=InvoiceSource.EMAIL)

    assert second.created is False
    assert second.invoice.id == first.invoice.id
    assert second.invoice.original_filename == "VOID-INV-1001.pdf"
    assert len(all_invoices(db_session)) == 1


def test_duplicate_file_is_logged(db_session, storage, caplog):
    receive(db_session, storage)

    with caplog.at_level(logging.INFO, logger="app.services.intake"):
        receive(db_session, storage)

    assert "already received" in caplog.text


def test_different_files_become_different_invoices(db_session, storage):
    receive(db_session, storage)
    receive(db_session, storage, data=PDF + b"\n")

    assert len(all_invoices(db_session)) == 2


def test_rejected_file_saves_nothing(db_session, storage):
    with pytest.raises(NotAPdf):
        receive(db_session, storage, data=b"not a pdf")

    assert all_invoices(db_session) == []
    assert not storage.root.exists()


def test_intake_does_not_commit(db_session, storage):
    receive(db_session, storage)
    db_session.rollback()

    assert all_invoices(db_session) == []
