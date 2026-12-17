import pytest

from app.models import Approval
from app.models.enums import ApprovalDecision, AuditEvent, InvoiceStatus, UserRole
from app.services.audit import invoice_events
from app.services.posting import NotRetryable, retry_posting
from app.services.storage import FileStorage
from app.services.users import create_user
from tests.api_helpers import api_client
from tests.validation_helpers import add_invoice


@pytest.fixture
def clerk(db_session):
    return create_user(db_session, "clerk@genzs.example", "Mona", "password1", UserRole.CLERK)


@pytest.fixture
def manager(db_session):
    return create_user(db_session, "boss@genzs.example", "Karim", "password1", UserRole.MANAGER)


def decided(session, user, status, decision=ApprovalDecision.APPROVED, **overrides):
    invoice = add_invoice(session, status=status, **overrides)
    session.add(Approval(invoice_id=invoice.id, user_id=user.id, decision=decision))
    session.flush()
    session.expire(invoice, ["approval"])
    return invoice


@pytest.fixture
def failed(db_session, clerk):
    return decided(db_session, clerk, InvoiceStatus.FAILED, error="Odoo was down", post_attempts=3)


@pytest.fixture
def posts():
    return []


@pytest.fixture
def client(db_session, tmp_path, posts):
    with api_client(db_session, FileStorage(tmp_path), [], posts) as client:
        yield client


def test_failed_posting_goes_back_to_approved_with_fresh_attempts(db_session, failed, manager):
    retry_posting(db_session, failed, manager)

    assert failed.status is InvoiceStatus.APPROVED
    assert failed.post_attempts == 0
    assert failed.error is None
    [event] = invoice_events(db_session, failed.id)
    assert event.event is AuditEvent.POST_RETRIED
    assert event.user_id == manager.id
    assert event.data == {"previous_error": "Odoo was down"}


def test_failed_extraction_is_not_retried_as_posting(db_session, manager):
    invoice = add_invoice(db_session, status=InvoiceStatus.FAILED)

    with pytest.raises(NotRetryable):
        retry_posting(db_session, invoice, manager)


def test_rejected_then_failed_invoice_is_not_posted(db_session, clerk, manager):
    invoice = decided(db_session, clerk, InvoiceStatus.FAILED, decision=ApprovalDecision.REJECTED)

    with pytest.raises(NotRetryable):
        retry_posting(db_session, invoice, manager)


@pytest.mark.parametrize("status", [InvoiceStatus.POSTED, InvoiceStatus.POSTING])
def test_posted_or_posting_invoice_is_not_retried(db_session, clerk, manager, status):
    invoice = decided(db_session, clerk, status)

    with pytest.raises(NotRetryable):
        retry_posting(db_session, invoice, manager)


def test_manager_retries_through_the_api(client, failed, manager, posts):
    response = client.as_user(manager).post(f"/api/invoices/{failed.id}/post")

    assert response.status_code == 200
    assert response.json()["status"] == "approved"
    assert posts == [failed.id]


def test_clerk_cannot_retry(client, failed, clerk, posts):
    response = client.as_user(clerk).post(f"/api/invoices/{failed.id}/post")

    assert response.status_code == 403
    assert posts == []


def test_api_refuses_an_invoice_that_cannot_be_retried(client, db_session, manager, posts):
    invoice = add_invoice(db_session, status=InvoiceStatus.FAILED)

    response = client.as_user(manager).post(f"/api/invoices/{invoice.id}/post")

    assert response.status_code == 409
    assert posts == []


def test_api_unknown_invoice_is_404(client, manager):
    assert client.as_user(manager).post("/api/invoices/999999/post").status_code == 404
