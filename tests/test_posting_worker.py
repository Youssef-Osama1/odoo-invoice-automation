import httpx
import pytest

from app.models import Invoice
from app.models.enums import AuditEvent, InvoiceStatus
from app.services.audit import invoice_events
from app.services.storage import FileStorage
from app.worker.posting import RETRY_DELAY_SECONDS, Poster, handle_posting
from tests.posting_helpers import FakeAccounting, approved_invoice, hoodie_order, hoodie_po_line
from tests.validation_helpers import TOLERANCES

PDF = b"%PDF-1.7\nVOID invoice 1001\n%%EOF"
MAX_ATTEMPTS = 3


class Connections:
    def __init__(self, fake: FakeAccounting) -> None:
        self.fake = fake
        self.clients = []

    def __call__(self):
        client = self.fake.client()
        self.clients.append(client)
        return client

    def all_closed(self) -> bool:
        return all(client._http.is_closed for client in self.clients)


@pytest.fixture
def order(db_session):
    return hoodie_order(db_session)


@pytest.fixture
def fake(order):
    fake = FakeAccounting([hoodie_po_line(order)])
    post = fake.methods["account.move/action_post"]

    def post_and_bill_the_po_line(body):
        fake.records["purchase.order.line"][0]["qty_invoiced"] = 25.0
        return post(body)

    fake.methods["account.move/action_post"] = post_and_bill_the_po_line
    return fake


@pytest.fixture
def connections(fake):
    return Connections(fake)


@pytest.fixture
def retries():
    return []


@pytest.fixture
def storage(tmp_path):
    return FileStorage(tmp_path)


@pytest.fixture
def poster(connections, storage, retries):
    return Poster(
        connect=connections,
        storage=storage,
        amount_tolerance=TOLERANCES.amount,
        max_attempts=MAX_ATTEMPTS,
        retry=lambda invoice_id, delay: retries.append((invoice_id, delay)),
    )


@pytest.fixture
def invoice(db_session, order, storage):
    stored = storage.save(PDF)
    return approved_invoice(
        db_session, order, file_hash=stored.file_hash, file_path=stored.file_path
    )


def events(db_session, invoice):
    return [entry.event for entry in invoice_events(db_session, invoice.id)]


def test_approved_invoice_is_posted_with_its_pdf(
    db_session, poster, fake, connections, invoice, order
):
    result = handle_posting(db_session, poster, invoice.id)

    assert result is invoice
    assert invoice.status is InvoiceStatus.POSTED
    [bill] = fake.records["account.move"]
    assert bill["state"] == "posted"
    assert invoice.odoo_bill_id == bill["id"]
    assert invoice.odoo_bill_name == bill["name"]
    assert invoice.post_attempts == 1
    assert len(fake.records["ir.attachment"]) == 1
    assert events(db_session, invoice) == [AuditEvent.POSTED]
    assert order.lines[0].qty_invoiced == 25
    assert connections.all_closed()


def test_invoice_not_approved_is_skipped(db_session, poster, fake, connections, invoice):
    invoice.status = InvoiceStatus.PENDING_APPROVAL
    db_session.flush()

    assert handle_posting(db_session, poster, invoice.id) is None
    assert fake.calls == []
    assert connections.clients == []


def test_second_delivery_of_the_task_posts_nothing_more(db_session, poster, fake, invoice):
    handle_posting(db_session, poster, invoice.id)

    assert handle_posting(db_session, poster, invoice.id) is None
    assert len(fake.records["account.move"]) == 1


def test_blocked_invoice_fails_without_a_bill_or_retry(
    db_session, poster, fake, connections, invoice, retries
):
    fake.records["purchase.order.line"][0]["qty_invoiced"] = 10.0

    assert handle_posting(db_session, poster, invoice.id) is None

    db_session.refresh(invoice)
    assert invoice.status is InvoiceStatus.FAILED
    assert "only 15.00 received and not yet billed" in invoice.error
    assert fake.records["account.move"] == []
    assert retries == []
    assert events(db_session, invoice) == [AuditEvent.FAILED]
    assert connections.all_closed()


def test_total_mismatch_fails_and_keeps_the_draft_id(db_session, poster, fake, invoice):
    invoice.total = invoice.total + 100
    db_session.flush()

    handle_posting(db_session, poster, invoice.id)

    db_session.refresh(invoice)
    [bill] = fake.records["account.move"]
    assert bill["state"] == "draft"
    assert invoice.status is InvoiceStatus.FAILED
    assert invoice.odoo_bill_id == bill["id"]
    assert f"draft bill {bill['id']} was left in Odoo" in invoice.error


def test_odoo_down_goes_back_to_approved_and_retries_later(
    db_session, poster, fake, connections, invoice, retries
):
    fake.fail("res.company/search_read", httpx.ConnectError("Connection refused"))

    assert handle_posting(db_session, poster, invoice.id) is None

    db_session.refresh(invoice)
    assert invoice.status is InvoiceStatus.APPROVED
    assert invoice.error == "ConnectError: Connection refused"
    assert retries == [(invoice.id, RETRY_DELAY_SECONDS)]
    assert connections.all_closed()


def test_retry_after_the_bill_was_made_reuses_it(db_session, poster, fake, invoice, retries):
    fake.fail("account.move/action_post", httpx.Response(500, json={"message": "lock timeout"}))

    handle_posting(db_session, poster, invoice.id)
    db_session.refresh(invoice)
    assert invoice.status is InvoiceStatus.APPROVED
    assert invoice.odoo_bill_id is not None
    assert "lock timeout" in invoice.error

    handle_posting(db_session, poster, invoice.id)

    assert invoice.status is InvoiceStatus.POSTED
    assert len(fake.records["account.move"]) == 1
    assert len(fake.called("account.move/create")) == 1
    assert len(fake.records["ir.attachment"]) == 1
    assert invoice.post_attempts == 2


def test_last_attempt_fails_for_good(db_session, poster, fake, invoice, retries):
    invoice.post_attempts = MAX_ATTEMPTS - 1
    db_session.flush()
    fake.fail("res.company/search_read", httpx.ConnectError("Connection refused"))

    handle_posting(db_session, poster, invoice.id)

    db_session.refresh(invoice)
    assert invoice.status is InvoiceStatus.FAILED
    assert invoice.error == ("Gave up posting after 3 attempts: ConnectError: Connection refused")
    assert retries == []


def test_retry_that_cannot_be_queued_is_logged(db_session, fake, connections, storage, invoice):
    def broken_retry(invoice_id, delay):
        raise ConnectionError("Redis is down")

    poster = Poster(connections, storage, TOLERANCES.amount, MAX_ATTEMPTS, broken_retry)
    fake.fail("res.company/search_read", httpx.ConnectError("Connection refused"))

    handle_posting(db_session, poster, invoice.id)

    assert db_session.get(Invoice, invoice.id).status is InvoiceStatus.APPROVED


def test_bill_already_posted_in_odoo_is_adopted_not_duplicated(
    db_session, poster, fake, invoice, order
):
    fake.records["account.move"] = [
        {
            "id": 7,
            "move_type": "in_invoice",
            "partner_id": [order.vendor.odoo_id, "VOID"],
            "ref": "VOID-INV-1001",
            "state": "posted",
            "name": "BILL/2026/12/0007",
            "amount_total": 21375.0,
        }
    ]

    handle_posting(db_session, poster, invoice.id)

    assert invoice.status is InvoiceStatus.POSTED
    assert invoice.odoo_bill_id == 7
    assert fake.called("account.move/create") == []
    assert fake.called("account.move/action_post") == []
    [entry] = invoice_events(db_session, invoice.id)
    assert entry.data["adopted_existing_bill"] is True


def test_po_refresh_failure_after_posting_keeps_the_invoice_posted(
    db_session, poster, fake, invoice
):
    calls = {"count": 0}
    search = fake.dispatch

    def failing_second_po_read(key, model, method, body):
        if model == "purchase.order.line":
            calls["count"] += 1
            if calls["count"] == 2:
                raise LookupError("PO read failed")
        return search(key, model, method, body)

    fake.dispatch = failing_second_po_read

    handle_posting(db_session, poster, invoice.id)

    db_session.refresh(invoice)
    assert invoice.status is InvoiceStatus.POSTED
