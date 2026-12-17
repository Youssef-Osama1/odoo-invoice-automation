import logging

import pytest
from sqlalchemy import select, text

from app.clients.gmail import GmailClient
from app.core.config import get_settings
from app.models import Invoice
from app.models.enums import InvoiceSource, InvoiceStatus
from app.services.intake import receive_invoice
from app.services.storage import FileStorage, file_hash
from app.worker import poller
from app.worker.poller import poll_once, run_cycle
from tests.fake_gmail import FakeGmailService, pdf_part, raw_message, text_part

MAX_BYTES = 1024
VOID_PDF = b"%PDF-1.7\nVOID invoice 1001\n%%EOF"
KYMA_PDF = b"%PDF-1.7\nKYMA invoice 3001\n%%EOF"


@pytest.fixture
def service() -> FakeGmailService:
    return FakeGmailService()


@pytest.fixture
def gmail(service) -> GmailClient:
    return GmailClient(service)


@pytest.fixture
def storage(tmp_path) -> FileStorage:
    return FileStorage(tmp_path / "invoices")


def poll(gmail, session, storage) -> list[int]:
    return poll_once(gmail, session, storage, MAX_BYTES)


def all_invoices(session) -> list[Invoice]:
    return list(session.scalars(select(Invoice).order_by(Invoice.id)))


def labeled_ids(service, gmail) -> list[str]:
    return [
        message_id
        for message_id, labels in service.labeled.items()
        if gmail.processed_label_id in labels
    ]


def test_empty_inbox_saves_nothing(db_session, gmail, service, storage):
    assert poll(gmail, db_session, storage) == []
    assert all_invoices(db_session) == []
    assert service.calls_to("messages.get") == []


def test_pdf_attachment_becomes_a_received_invoice(db_session, gmail, service, storage):
    service.attachments["att-1"] = VOID_PDF
    service.put_in_inbox(
        raw_message(
            "m1",
            [text_part(), pdf_part("VOID-1001.pdf", "att-1")],
            sender="VOID <Billing@Void.Example>",
        )
    )

    new_ids = poll(gmail, db_session, storage)

    invoice = all_invoices(db_session)[0]
    assert new_ids == [invoice.id]
    assert invoice.source is InvoiceSource.EMAIL
    assert invoice.status is InvoiceStatus.RECEIVED
    assert invoice.sender_email == "billing@void.example"
    assert invoice.gmail_message_id == "m1"
    assert invoice.original_filename == "VOID-1001.pdf"
    assert storage.read(invoice.file_path) == VOID_PDF


def test_message_is_labeled_after_saving(db_session, gmail, service, storage):
    service.attachments["att-1"] = VOID_PDF
    service.put_in_inbox(raw_message("m1", [pdf_part("VOID-1001.pdf", "att-1")]))

    poll(gmail, db_session, storage)

    assert labeled_ids(service, gmail) == ["m1"]


def test_saved_invoices_are_committed(db_session, gmail, service, storage):
    service.attachments["att-1"] = VOID_PDF
    service.put_in_inbox(raw_message("m1", [pdf_part("VOID-1001.pdf", "att-1")]))

    poll(gmail, db_session, storage)
    db_session.rollback()

    assert len(all_invoices(db_session)) == 1


def test_two_pdfs_in_one_message_become_two_invoices(db_session, gmail, service, storage):
    service.attachments.update({"att-1": VOID_PDF, "att-2": KYMA_PDF})
    service.put_in_inbox(
        raw_message("m1", [pdf_part("VOID-1001.pdf", "att-1"), pdf_part("KYMA-3001.pdf", "att-2")])
    )

    new_ids = poll(gmail, db_session, storage)

    invoices = all_invoices(db_session)
    assert new_ids == [invoice.id for invoice in invoices]
    assert [invoice.gmail_message_id for invoice in invoices] == ["m1", "m1"]
    assert [invoice.original_filename for invoice in invoices] == ["VOID-1001.pdf", "KYMA-3001.pdf"]


def test_message_without_pdf_is_labeled_and_skipped(db_session, gmail, service, storage, caplog):
    service.put_in_inbox(raw_message("m1", [text_part("Hello, any news on our order?")]))

    with caplog.at_level(logging.INFO, logger="app.worker.poller"):
        new_ids = poll(gmail, db_session, storage)

    assert new_ids == []
    assert all_invoices(db_session) == []
    assert labeled_ids(service, gmail) == ["m1"]
    assert "no PDF attachment" in caplog.text


def test_fake_pdf_is_skipped_but_the_real_one_is_saved(db_session, gmail, service, storage, caplog):
    service.attachments.update({"att-1": b"<html>not a pdf</html>", "att-2": KYMA_PDF})
    service.put_in_inbox(
        raw_message("m1", [pdf_part("fake.pdf", "att-1"), pdf_part("KYMA-3001.pdf", "att-2")])
    )

    with caplog.at_level(logging.WARNING, logger="app.worker.poller"):
        new_ids = poll(gmail, db_session, storage)

    invoices = all_invoices(db_session)
    assert [invoice.original_filename for invoice in invoices] == ["KYMA-3001.pdf"]
    assert new_ids == [invoices[0].id]
    assert labeled_ids(service, gmail) == ["m1"]
    assert "Skipped fake.pdf in message m1" in caplog.text


def test_oversized_pdf_is_skipped(db_session, gmail, service, storage):
    service.attachments["att-1"] = VOID_PDF + b"x" * MAX_BYTES
    service.put_in_inbox(raw_message("m1", [pdf_part("huge.pdf", "att-1")]))

    assert poll(gmail, db_session, storage) == []
    assert all_invoices(db_session) == []
    assert labeled_ids(service, gmail) == ["m1"]


def test_same_pdf_in_two_messages_is_one_invoice(db_session, gmail, service, storage):
    service.attachments.update({"att-1": VOID_PDF, "att-2": VOID_PDF})
    service.put_in_inbox(
        raw_message("m1", [pdf_part("VOID-1001.pdf", "att-1")]),
        raw_message("m2", [pdf_part("VOID-1001-resent.pdf", "att-2")]),
    )

    new_ids = poll(gmail, db_session, storage)

    invoices = all_invoices(db_session)
    assert len(invoices) == 1
    assert new_ids == [invoices[0].id]
    assert invoices[0].gmail_message_id == "m1"
    assert sorted(labeled_ids(service, gmail)) == ["m1", "m2"]


def test_email_copy_of_an_uploaded_invoice_is_not_new(db_session, gmail, service, storage):
    uploaded = receive_invoice(
        db_session, storage, VOID_PDF, "VOID-1001.pdf", InvoiceSource.UPLOAD, MAX_BYTES
    ).invoice
    service.attachments["att-1"] = VOID_PDF
    service.put_in_inbox(raw_message("m1", [pdf_part("VOID-1001.pdf", "att-1")]))

    assert poll(gmail, db_session, storage) == []
    assert [invoice.id for invoice in all_invoices(db_session)] == [uploaded.id]
    assert all_invoices(db_session)[0].source is InvoiceSource.UPLOAD


def test_broken_message_is_retried_later_and_others_still_saved(
    db_session, gmail, service, storage, caplog
):
    service.attachments["att-2"] = KYMA_PDF
    service.put_in_inbox(
        raw_message("m1", [pdf_part("VOID-1001.pdf", "att-1")]),
        raw_message("m2", [pdf_part("KYMA-3001.pdf", "att-2")]),
    )
    service.broken_messages.add("m1")

    with caplog.at_level(logging.ERROR, logger="app.worker.poller"):
        new_ids = poll(gmail, db_session, storage)

    invoices = all_invoices(db_session)
    assert [invoice.gmail_message_id for invoice in invoices] == ["m2"]
    assert new_ids == [invoices[0].id]
    assert labeled_ids(service, gmail) == ["m2"]
    assert "Could not save message m1" in caplog.text


def test_failed_download_rolls_back_the_whole_message(db_session, gmail, service, storage):
    service.attachments["att-1"] = VOID_PDF
    service.put_in_inbox(
        raw_message("m1", [pdf_part("VOID-1001.pdf", "att-1"), pdf_part("missing.pdf", "att-x")])
    )

    assert poll(gmail, db_session, storage) == []
    assert all_invoices(db_session) == []
    assert labeled_ids(service, gmail) == []


def test_retry_after_a_failed_download_saves_the_message(db_session, gmail, service, storage):
    service.attachments["att-1"] = VOID_PDF
    service.put_in_inbox(
        raw_message("m1", [pdf_part("VOID-1001.pdf", "att-1"), pdf_part("KYMA-3001.pdf", "att-2")])
    )
    poll(gmail, db_session, storage)

    service.attachments["att-2"] = KYMA_PDF
    new_ids = poll(gmail, db_session, storage)

    assert len(new_ids) == 2
    assert len(all_invoices(db_session)) == 2


class LabelFailingGmail(GmailClient):
    def mark_processed(self, message_id: str) -> None:
        raise RuntimeError("Gmail is down")


def test_label_failure_keeps_the_saved_invoice(db_session, service, storage, caplog):
    gmail = LabelFailingGmail(service)
    service.attachments["att-1"] = VOID_PDF
    service.put_in_inbox(raw_message("m1", [pdf_part("VOID-1001.pdf", "att-1")]))

    with caplog.at_level(logging.ERROR, logger="app.worker.poller"):
        new_ids = poll(gmail, db_session, storage)

    invoices = all_invoices(db_session)
    assert new_ids == [invoices[0].id]
    assert invoices[0].file_hash == file_hash(VOID_PDF)
    assert "Could not label message m1" in caplog.text


def test_unlabeled_message_read_again_creates_no_duplicate(db_session, service, storage):
    gmail = LabelFailingGmail(service)
    service.attachments["att-1"] = VOID_PDF
    service.put_in_inbox(raw_message("m1", [pdf_part("VOID-1001.pdf", "att-1")]))

    poll(gmail, db_session, storage)
    second = poll(gmail, db_session, storage)

    assert second == []
    assert len(all_invoices(db_session)) == 1


class ListFailingGmail(GmailClient):
    def list_new_message_ids(self) -> list[str]:
        raise RuntimeError("Gmail is down")


def test_run_cycle_survives_a_failed_poll(db_session, service, storage, caplog, monkeypatch):
    monkeypatch.setattr(poller, "SessionLocal", lambda: db_session)
    queued = []

    with caplog.at_level(logging.ERROR, logger="app.worker.poller"):
        assert run_cycle(ListFailingGmail(service), storage, get_settings(), queued.append) == []

    assert queued == []

    assert "Poll failed" in caplog.text


def test_run_cycle_queues_every_new_invoice(db_session, gmail, service, storage, monkeypatch):
    monkeypatch.setattr(poller, "SessionLocal", lambda: db_session)
    service.attachments.update({"att-1": VOID_PDF, "att-2": KYMA_PDF})
    service.put_in_inbox(
        raw_message("m1", [pdf_part("VOID-1001.pdf", "att-1"), pdf_part("KYMA-3001.pdf", "att-2")])
    )
    queued = []

    new_ids = run_cycle(gmail, storage, get_settings(), queued.append)

    assert queued == new_ids
    assert len(queued) == 2


def age(session, invoice_id: int, minutes: int) -> None:
    session.execute(
        text("UPDATE invoices SET updated_at = now() - make_interval(mins => :m) WHERE id = :id"),
        {"m": minutes, "id": invoice_id},
    )


def add_upload(session, storage, data=VOID_PDF, status=InvoiceStatus.RECEIVED, attempts=0) -> int:
    invoice = receive_invoice(
        session, storage, data, "upload.pdf", InvoiceSource.UPLOAD, MAX_BYTES
    ).invoice
    invoice.status = status
    invoice.attempts = attempts
    session.flush()
    return invoice.id


def test_run_cycle_requeues_stuck_invoices(db_session, gmail, storage, monkeypatch):
    monkeypatch.setattr(poller, "SessionLocal", lambda: db_session)
    stuck = add_upload(db_session, storage, status=InvoiceStatus.EXTRACTING, attempts=1)
    age(db_session, stuck, 30)
    queued = []

    assert run_cycle(gmail, storage, get_settings(), queued.append) == [stuck]
    assert queued == [stuck]
    db_session.expire_all()
    assert db_session.get(Invoice, stuck).status is InvoiceStatus.RECEIVED


def test_run_cycle_fails_exhausted_invoices_without_queueing(
    db_session, gmail, storage, monkeypatch, caplog
):
    monkeypatch.setattr(poller, "SessionLocal", lambda: db_session)
    settings = get_settings()
    exhausted = add_upload(
        db_session, storage, status=InvoiceStatus.EXTRACTING, attempts=settings.max_attempts
    )
    age(db_session, exhausted, 30)
    queued = []

    with caplog.at_level(logging.ERROR, logger="app.worker.poller"):
        run_cycle(gmail, storage, settings, queued.append)

    assert queued == []
    db_session.expire_all()
    assert db_session.get(Invoice, exhausted).status is InvoiceStatus.FAILED
    assert "Gave up on 1 invoices" in caplog.text


def test_sweeper_still_runs_when_gmail_is_down(db_session, service, storage, monkeypatch):
    monkeypatch.setattr(poller, "SessionLocal", lambda: db_session)
    stuck = add_upload(db_session, storage)
    age(db_session, stuck, 30)
    queued = []

    run_cycle(ListFailingGmail(service), storage, get_settings(), queued.append)

    assert queued == [stuck]


def test_recent_invoices_are_not_swept(db_session, gmail, storage, monkeypatch):
    monkeypatch.setattr(poller, "SessionLocal", lambda: db_session)
    add_upload(db_session, storage, status=InvoiceStatus.EXTRACTING, attempts=1)
    queued = []

    assert run_cycle(gmail, storage, get_settings(), queued.append) == []
    assert queued == []


def test_run_cycle_requeues_stuck_postings_separately(db_session, gmail, storage, monkeypatch):
    monkeypatch.setattr(poller, "SessionLocal", lambda: db_session)
    stuck = add_upload(db_session, storage, status=InvoiceStatus.POSTING)
    age(db_session, stuck, 30)
    queued, posts = [], []

    assert run_cycle(gmail, storage, get_settings(), queued.append, posts.append) == []
    assert queued == []
    assert posts == [stuck]
    db_session.expire_all()
    assert db_session.get(Invoice, stuck).status is InvoiceStatus.APPROVED


def test_posting_sweep_failure_does_not_stop_the_poll(
    db_session, gmail, service, storage, monkeypatch, caplog
):
    monkeypatch.setattr(poller, "SessionLocal", lambda: db_session)

    def broken(session, settings):
        raise RuntimeError("database hiccup")

    monkeypatch.setattr(poller, "sweep_postings", broken)
    service.attachments["att-1"] = VOID_PDF
    service.put_in_inbox(raw_message("m1", [pdf_part("VOID-1001.pdf", "att-1")]))

    with caplog.at_level(logging.ERROR, logger="app.worker.poller"):
        new_ids = run_cycle(gmail, storage, get_settings(), [].append, [].append)

    assert len(new_ids) == 1
    assert "Posting sweep failed" in caplog.text
