from decimal import Decimal

import pytest
from sqlalchemy.exc import IntegrityError

from app.models import Approval
from app.models.enums import ApprovalDecision, AuditEvent, InvoiceStatus, UserRole
from app.schemas.extraction import InvoiceCorrection
from app.services.approvals import (
    ApprovalBlocked,
    ApprovalRules,
    NotAllowed,
    ReasonRequired,
    approve_invoice,
    reject_invoice,
)
from app.services.audit import invoice_events
from app.services.corrections import NotReviewable, correct_invoice
from app.services.storage import FileStorage
from app.services.users import create_user
from app.services.validation.validate import validate_invoice
from tests.api_helpers import api_client
from tests.validation_helpers import TOLERANCES, add_invoice, add_order, add_vendor

RULES = ApprovalRules(manager_threshold=Decimal("20000"))


@pytest.fixture
def clerk(db_session):
    return create_user(db_session, "clerk@genzs.example", "Mona", "password1", UserRole.CLERK)


@pytest.fixture
def manager(db_session):
    return create_user(db_session, "boss@genzs.example", "Karim", "password1", UserRole.MANAGER)


@pytest.fixture
def order(db_session):
    return add_order(db_session, add_vendor(db_session), [{}])


def validated(db_session, **overrides):
    invoice = add_invoice(db_session, **overrides)
    validate_invoice(db_session, invoice, TOLERANCES)
    return invoice


def small(db_session):
    return validated(
        db_session,
        subtotal=Decimal("7500"),
        tax_amount=Decimal("1050"),
        total=Decimal("8550"),
        lines=[
            {
                "description": "Basic Hoodie",
                "quantity": Decimal("10"),
                "unit_price": Decimal("750"),
                "line_total": Decimal("7500"),
            }
        ],
    )


def test_clerk_approves_a_clean_small_invoice(db_session, order, clerk):
    invoice = small(db_session)
    assert invoice.status is InvoiceStatus.PENDING_APPROVAL

    approval = approve_invoice(db_session, invoice, clerk, None, RULES)

    assert invoice.status is InvoiceStatus.APPROVED
    assert (approval.decision, approval.user_id) == (ApprovalDecision.APPROVED, clerk.id)
    assert invoice.approval == approval
    entry = invoice_events(db_session, invoice.id)[-1]
    assert entry.event is AuditEvent.APPROVED
    assert entry.user_id == clerk.id
    assert entry.data == {"total": "8550", "note": None, "accepted_exceptions": []}


def test_above_the_threshold_needs_a_manager(db_session, order, clerk, manager):
    invoice = validated(db_session)
    assert invoice.total == Decimal("21375")

    with pytest.raises(NotAllowed, match="above 20,000.00 need a manager"):
        approve_invoice(db_session, invoice, clerk, None, RULES)

    approve_invoice(db_session, invoice, manager, None, RULES)
    assert invoice.status is InvoiceStatus.APPROVED


def test_exactly_at_the_threshold_a_clerk_may_approve(db_session, order, clerk):
    invoice = small(db_session)

    approve_invoice(db_session, invoice, clerk, None, ApprovalRules(Decimal("8550")))

    assert invoice.status is InvoiceStatus.APPROVED


def test_whoever_corrected_cannot_approve(db_session, order, clerk, manager):
    invoice = validated(db_session, total=Decimal("1"))
    correct_invoice(db_session, invoice, InvoiceCorrection(total="21375"), manager, TOLERANCES)
    assert invoice.status is InvoiceStatus.PENDING_APPROVAL

    with pytest.raises(NotAllowed, match="someone else must approve"):
        approve_invoice(db_session, invoice, manager, None, RULES)


def test_another_person_can_approve_after_a_correction(db_session, order, clerk):
    invoice = small(db_session)
    correct_invoice(
        db_session, invoice, InvoiceCorrection(due_date="2027-01-16"), clerk, TOLERANCES
    )
    other = create_user(db_session, "clerk2@genzs.example", "Sara", "password1", UserRole.CLERK)

    approve_invoice(db_session, invoice, other, None, RULES)

    assert invoice.status is InvoiceStatus.APPROVED


@pytest.mark.parametrize(
    "overrides",
    [
        {"vendor_name": "Nobody", "vendor_tax_id": None},
        {"invoice_number": None},
        {"po_number": None},
    ],
)
def test_blocking_exceptions_stop_even_a_manager(db_session, order, manager, overrides):
    invoice = validated(db_session, **overrides)

    with pytest.raises(ApprovalBlocked, match="Fix these first"):
        approve_invoice(db_session, invoice, manager, "I know", RULES)

    assert invoice.status is InvoiceStatus.NEEDS_REVIEW


def test_clerk_cannot_accept_open_exceptions(db_session, order, clerk):
    invoice = validated(db_session, total=Decimal("1"))

    with pytest.raises(NotAllowed, match="Only a manager"):
        approve_invoice(db_session, invoice, clerk, "Looks fine", RULES)


def test_manager_must_explain_accepted_exceptions(db_session, order, manager):
    invoice = validated(db_session, total=Decimal("1"))

    with pytest.raises(ReasonRequired):
        approve_invoice(db_session, invoice, manager, "  ", RULES)


def test_manager_accepts_exceptions_with_a_note(db_session, order, manager):
    invoice = validated(
        db_session,
        lines=[
            {
                "description": "Basic Hoodie",
                "quantity": Decimal("25"),
                "unit_price": Decimal("800"),
                "line_total": Decimal("20000"),
            }
        ],
        subtotal=Decimal("20000"),
        tax_amount=Decimal("2800"),
        total=Decimal("22800"),
    )

    approve_invoice(db_session, invoice, manager, " Price rise agreed by phone ", RULES)

    assert invoice.status is InvoiceStatus.APPROVED
    assert invoice.approval.note == "Price rise agreed by phone"
    data = invoice_events(db_session, invoice.id)[-1].data
    assert data["accepted_exceptions"] == ["price_variance"]


@pytest.mark.parametrize(
    "status", [InvoiceStatus.EXTRACTING, InvoiceStatus.APPROVED, InvoiceStatus.REJECTED]
)
def test_only_invoices_under_review_can_be_decided(db_session, manager, status):
    invoice = add_invoice(db_session, status=status)

    with pytest.raises(NotReviewable):
        approve_invoice(db_session, invoice, manager, None, RULES)
    with pytest.raises(NotReviewable):
        reject_invoice(db_session, invoice, manager, "Wrong vendor")


def test_reject_needs_a_reason(db_session, order, clerk):
    invoice = small(db_session)

    with pytest.raises(ReasonRequired):
        reject_invoice(db_session, invoice, clerk, " ")


def test_clerk_can_reject(db_session, order, clerk):
    invoice = validated(db_session, total=Decimal("1"))

    approval = reject_invoice(db_session, invoice, clerk, "Not our order")

    assert invoice.status is InvoiceStatus.REJECTED
    assert (approval.decision, approval.note) == (ApprovalDecision.REJECTED, "Not our order")
    entry = invoice_events(db_session, invoice.id)[-1]
    assert (entry.event, entry.data) == (AuditEvent.REJECTED, {"reason": "Not our order"})


def test_one_decision_per_invoice_in_the_database(db_session, order, clerk):
    invoice = small(db_session)
    approve_invoice(db_session, invoice, clerk, None, RULES)
    db_session.add(
        Approval(invoice_id=invoice.id, user_id=clerk.id, decision=ApprovalDecision.REJECTED)
    )

    with pytest.raises(IntegrityError):
        db_session.flush()


@pytest.fixture
def posts():
    return []


@pytest.fixture
def client(db_session, tmp_path, posts):
    with api_client(db_session, FileStorage(tmp_path), [], posts) as client:
        yield client


def test_approve_endpoint(client, db_session, order, clerk, posts):
    invoice = small(db_session)

    response = client.as_user(clerk).post(f"/api/invoices/{invoice.id}/approve", json={})

    assert response.status_code == 200
    assert posts == [invoice.id]
    body = response.json()
    assert body["status"] == "approved"
    assert body["approval"]["decision"] == "approved"
    assert body["approval"]["user"] == {"id": clerk.id, "name": "Mona"}


@pytest.mark.parametrize(
    ("overrides", "user", "code"),
    [
        ({"total": Decimal("1")}, "clerk", 403),
        ({"total": Decimal("1")}, "manager", 422),
        ({"invoice_number": None}, "manager", 409),
        ({}, "clerk", 403),
    ],
)
def test_approve_endpoint_errors(
    client, db_session, order, clerk, manager, posts, overrides, user, code
):
    invoice = validated(db_session, **overrides)
    actor = clerk if user == "clerk" else manager

    response = client.as_user(actor).post(f"/api/invoices/{invoice.id}/approve", json={})

    assert response.status_code == code
    assert posts == []
    assert db_session.get(type(invoice), invoice.id).status is not InvoiceStatus.APPROVED


def test_reject_endpoint(client, db_session, order, clerk, posts):
    invoice = small(db_session)

    response = client.as_user(clerk).post(
        f"/api/invoices/{invoice.id}/reject", json={"reason": "Duplicate paper copy"}
    )

    assert response.status_code == 200
    assert response.json()["status"] == "rejected"
    assert response.json()["approval"]["note"] == "Duplicate paper copy"
    assert posts == []


def test_reject_endpoint_needs_a_reason(client, db_session, order, clerk):
    invoice = small(db_session)

    response = client.as_user(clerk).post(f"/api/invoices/{invoice.id}/reject", json={})

    assert response.status_code == 422


def test_second_decision_is_409(client, db_session, order, clerk):
    invoice = small(db_session)
    client.as_user(clerk).post(f"/api/invoices/{invoice.id}/approve", json={})

    response = client.post(f"/api/invoices/{invoice.id}/reject", json={"reason": "Too late"})

    assert response.status_code == 409


def test_decisions_need_a_login(client, db_session, order):
    invoice = small(db_session)

    assert client.post(f"/api/invoices/{invoice.id}/approve", json={}).status_code == 401
    assert (
        client.post(f"/api/invoices/{invoice.id}/reject", json={"reason": "No"}).status_code == 401
    )
