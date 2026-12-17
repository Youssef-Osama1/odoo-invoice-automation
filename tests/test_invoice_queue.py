from datetime import timedelta

import pytest
from sqlalchemy import text

from app.models import Invoice
from app.models.enums import InvoiceSource, InvoiceStatus
from app.services.invoice_queue import (
    claim_invoice,
    claim_posting,
    fail_exhausted_invoices,
    fail_exhausted_postings,
    fail_invoice,
    release_for_retry,
    release_posting_for_retry,
    release_stuck_invoices,
    release_stuck_postings,
)

STUCK_AFTER = timedelta(minutes=10)
MAX_ATTEMPTS = 3


def add_invoice(session, status=InvoiceStatus.RECEIVED, attempts=0, minutes_ago=0) -> int:
    count = session.query(Invoice).count()
    invoice = Invoice(
        source=InvoiceSource.UPLOAD,
        status=status,
        attempts=attempts,
        file_hash=f"{count:064d}",
        file_path=f"{count:064d}.pdf",
        original_filename="invoice.pdf",
    )
    session.add(invoice)
    session.flush()
    if minutes_ago:
        session.execute(
            text(
                "UPDATE invoices SET updated_at = now() - make_interval(mins => :m) WHERE id = :id"
            ),
            {"m": minutes_ago, "id": invoice.id},
        )
    return invoice.id


def reload(session, invoice_id) -> Invoice:
    session.expire_all()
    return session.get(Invoice, invoice_id)


def test_claim_moves_received_to_extracting(db_session):
    invoice_id = add_invoice(db_session)

    claimed = claim_invoice(db_session, invoice_id)

    assert claimed.id == invoice_id
    invoice = reload(db_session, invoice_id)
    assert invoice.status is InvoiceStatus.EXTRACTING
    assert invoice.attempts == 1


def test_claim_clears_the_last_error(db_session):
    invoice_id = add_invoice(db_session)
    db_session.get(Invoice, invoice_id).error = "Worker crashed"
    db_session.flush()

    claim_invoice(db_session, invoice_id)

    assert reload(db_session, invoice_id).error is None


def test_an_invoice_can_be_claimed_only_once(db_session):
    invoice_id = add_invoice(db_session)

    assert claim_invoice(db_session, invoice_id) is not None
    assert claim_invoice(db_session, invoice_id) is None
    assert reload(db_session, invoice_id).attempts == 1


@pytest.mark.parametrize(
    "status",
    [
        InvoiceStatus.EXTRACTING,
        InvoiceStatus.NEEDS_REVIEW,
        InvoiceStatus.POSTED,
        InvoiceStatus.FAILED,
    ],
)
def test_only_received_invoices_can_be_claimed(db_session, status):
    invoice_id = add_invoice(db_session, status=status)

    assert claim_invoice(db_session, invoice_id) is None
    assert reload(db_session, invoice_id).status is status


def test_claim_of_a_missing_invoice_returns_none(db_session):
    assert claim_invoice(db_session, 999_999) is None


def test_claim_commits(db_session):
    invoice_id = add_invoice(db_session)
    db_session.commit()

    claim_invoice(db_session, invoice_id)
    db_session.rollback()

    assert reload(db_session, invoice_id).status is InvoiceStatus.EXTRACTING


def test_fail_invoice_records_the_error(db_session):
    invoice_id = add_invoice(db_session, status=InvoiceStatus.EXTRACTING)

    fail_invoice(db_session, invoice_id, "File is missing")

    invoice = reload(db_session, invoice_id)
    assert invoice.status is InvoiceStatus.FAILED
    assert invoice.error == "File is missing"


def test_fail_invoice_does_not_touch_finished_invoices(db_session):
    invoice_id = add_invoice(db_session, status=InvoiceStatus.POSTED)

    fail_invoice(db_session, invoice_id, "late failure")

    assert reload(db_session, invoice_id).status is InvoiceStatus.POSTED


def test_stuck_invoice_is_released(db_session):
    invoice_id = add_invoice(
        db_session, status=InvoiceStatus.EXTRACTING, attempts=1, minutes_ago=15
    )

    assert release_stuck_invoices(db_session, STUCK_AFTER) == [invoice_id]
    invoice = reload(db_session, invoice_id)
    assert invoice.status is InvoiceStatus.RECEIVED
    assert invoice.attempts == 1


def test_stuck_validating_invoice_is_released(db_session):
    invoice_id = add_invoice(
        db_session, status=InvoiceStatus.VALIDATING, attempts=1, minutes_ago=15
    )

    assert release_stuck_invoices(db_session, STUCK_AFTER) == [invoice_id]


def test_received_invoice_that_was_never_queued_is_released(db_session):
    invoice_id = add_invoice(db_session, minutes_ago=15)

    assert release_stuck_invoices(db_session, STUCK_AFTER) == [invoice_id]


def test_released_invoice_is_not_released_again_right_away(db_session):
    add_invoice(db_session, minutes_ago=15)
    release_stuck_invoices(db_session, STUCK_AFTER)

    assert release_stuck_invoices(db_session, STUCK_AFTER) == []


def test_recent_invoices_are_left_alone(db_session):
    add_invoice(db_session, status=InvoiceStatus.EXTRACTING, minutes_ago=5)
    add_invoice(db_session, minutes_ago=5)

    assert release_stuck_invoices(db_session, STUCK_AFTER) == []


@pytest.mark.parametrize(
    "status",
    [
        InvoiceStatus.NEEDS_REVIEW,
        InvoiceStatus.PENDING_APPROVAL,
        InvoiceStatus.POSTED,
        InvoiceStatus.FAILED,
    ],
)
def test_waiting_and_finished_invoices_are_never_released(db_session, status):
    add_invoice(db_session, status=status, minutes_ago=60)

    assert release_stuck_invoices(db_session, STUCK_AFTER) == []


def test_exhausted_invoice_is_failed(db_session):
    invoice_id = add_invoice(
        db_session, status=InvoiceStatus.EXTRACTING, attempts=MAX_ATTEMPTS, minutes_ago=15
    )

    assert fail_exhausted_invoices(db_session, STUCK_AFTER, MAX_ATTEMPTS) == [invoice_id]
    invoice = reload(db_session, invoice_id)
    assert invoice.status is InvoiceStatus.FAILED
    assert invoice.error == "Gave up after 3 attempts"


def test_invoice_with_attempts_left_is_not_failed(db_session):
    add_invoice(
        db_session, status=InvoiceStatus.EXTRACTING, attempts=MAX_ATTEMPTS - 1, minutes_ago=15
    )

    assert fail_exhausted_invoices(db_session, STUCK_AFTER, MAX_ATTEMPTS) == []


def test_exhausted_but_still_running_invoice_is_not_failed(db_session):
    add_invoice(db_session, status=InvoiceStatus.EXTRACTING, attempts=MAX_ATTEMPTS, minutes_ago=5)

    assert fail_exhausted_invoices(db_session, STUCK_AFTER, MAX_ATTEMPTS) == []


def test_received_invoice_is_never_failed_by_the_sweeper(db_session):
    add_invoice(db_session, attempts=MAX_ATTEMPTS, minutes_ago=15)

    assert fail_exhausted_invoices(db_session, STUCK_AFTER, MAX_ATTEMPTS) == []


def test_failing_exhausted_first_keeps_them_out_of_release(db_session):
    exhausted = add_invoice(
        db_session, status=InvoiceStatus.EXTRACTING, attempts=MAX_ATTEMPTS, minutes_ago=15
    )
    retry = add_invoice(db_session, status=InvoiceStatus.EXTRACTING, attempts=1, minutes_ago=15)

    assert fail_exhausted_invoices(db_session, STUCK_AFTER, MAX_ATTEMPTS) == [exhausted]
    assert release_stuck_invoices(db_session, STUCK_AFTER) == [retry]


def test_release_for_retry_puts_the_invoice_back_with_the_error(db_session):
    invoice_id = add_invoice(db_session, status=InvoiceStatus.EXTRACTING, attempts=1)

    assert release_for_retry(db_session, invoice_id, "Groq timed out") is True
    invoice = reload(db_session, invoice_id)
    assert invoice.status is InvoiceStatus.RECEIVED
    assert invoice.error == "Groq timed out"
    assert invoice.attempts == 1


def test_release_for_retry_ignores_finished_invoices(db_session):
    invoice_id = add_invoice(db_session, status=InvoiceStatus.POSTED)

    assert release_for_retry(db_session, invoice_id, "late") is False
    assert reload(db_session, invoice_id).status is InvoiceStatus.POSTED


def test_claim_posting_moves_approved_to_posting_and_counts(db_session):
    invoice_id = add_invoice(db_session, InvoiceStatus.APPROVED)

    invoice = claim_posting(db_session, invoice_id)

    assert invoice.status is InvoiceStatus.POSTING
    assert invoice.post_attempts == 1
    assert claim_posting(db_session, invoice_id) is None


@pytest.mark.parametrize(
    "status", [InvoiceStatus.PENDING_APPROVAL, InvoiceStatus.POSTED, InvoiceStatus.FAILED]
)
def test_only_approved_invoices_are_claimed_for_posting(db_session, status):
    assert claim_posting(db_session, add_invoice(db_session, status)) is None


def test_release_posting_goes_back_to_approved_with_the_error(db_session):
    invoice_id = add_invoice(db_session, InvoiceStatus.POSTING)

    assert release_posting_for_retry(db_session, invoice_id, "Odoo is down") is True

    invoice = db_session.get(Invoice, invoice_id)
    assert invoice.status is InvoiceStatus.APPROVED
    assert invoice.error == "Odoo is down"
    assert release_posting_for_retry(db_session, invoice_id, "again") is False


def test_fail_invoice_from_posting_only_when_asked(db_session):
    invoice_id = add_invoice(db_session, InvoiceStatus.POSTING)

    fail_invoice(db_session, invoice_id, "nope")
    assert db_session.get(Invoice, invoice_id).status is InvoiceStatus.POSTING

    fail_invoice(db_session, invoice_id, "blocked", (InvoiceStatus.POSTING,))
    assert db_session.get(Invoice, invoice_id).status is InvoiceStatus.FAILED


@pytest.mark.parametrize("status", [InvoiceStatus.APPROVED, InvoiceStatus.POSTING])
def test_stuck_posting_goes_back_to_approved(db_session, status):
    invoice_id = add_invoice(db_session, status, minutes_ago=30)

    assert release_stuck_postings(db_session, STUCK_AFTER) == [invoice_id]

    assert db_session.get(Invoice, invoice_id).status is InvoiceStatus.APPROVED
    assert release_stuck_postings(db_session, STUCK_AFTER) == []


@pytest.mark.parametrize(
    "status",
    [InvoiceStatus.PENDING_APPROVAL, InvoiceStatus.POSTED, InvoiceStatus.FAILED],
)
def test_other_statuses_are_not_released_for_posting(db_session, status):
    add_invoice(db_session, status, minutes_ago=30)

    assert release_stuck_postings(db_session, STUCK_AFTER) == []


def test_recent_postings_are_left_alone(db_session):
    add_invoice(db_session, InvoiceStatus.POSTING)

    assert release_stuck_postings(db_session, STUCK_AFTER) == []


def test_exhausted_posting_is_failed_and_audited(db_session):
    invoice_id = add_invoice(db_session, InvoiceStatus.POSTING, minutes_ago=30)
    db_session.execute(
        text("UPDATE invoices SET post_attempts = :n WHERE id = :id"),
        {"n": MAX_ATTEMPTS, "id": invoice_id},
    )

    assert fail_exhausted_postings(db_session, STUCK_AFTER, MAX_ATTEMPTS) == [invoice_id]

    invoice = db_session.get(Invoice, invoice_id)
    assert invoice.status is InvoiceStatus.FAILED
    assert invoice.error == "Gave up posting after 3 attempts"
    assert release_stuck_postings(db_session, STUCK_AFTER) == []


def test_posting_with_attempts_left_is_not_failed(db_session):
    add_invoice(db_session, InvoiceStatus.POSTING, minutes_ago=30)

    assert fail_exhausted_postings(db_session, STUCK_AFTER, MAX_ATTEMPTS) == []
