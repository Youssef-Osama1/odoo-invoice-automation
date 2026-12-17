from datetime import date
from decimal import Decimal

import pytest

from app.models import GlAccount
from app.models.enums import AuditEvent, InvoiceStatus, MatchPolicy
from app.services.audit import invoice_events
from app.services.posting import (
    PostingBlocked,
    attach_pdf,
    check_total,
    create_bill,
    find_existing_bill,
    mark_posted,
    post_bill,
    read_bill,
)
from app.services.storage import FileStorage
from tests.posting_helpers import (
    TAX_ID,
    FakeAccounting,
    accept_quantity_variance,
    approved_invoice,
    hoodie_order,
    hoodie_po_line,
)
from tests.validation_helpers import add_invoice, add_vendor

PDF = b"%PDF-1.7\nVOID invoice\n%%EOF"
TOLERANCE = Decimal("0.05")


@pytest.fixture
def order(db_session):
    return hoodie_order(db_session)


@pytest.fixture
def invoice(db_session, order):
    return approved_invoice(db_session, order)


@pytest.fixture
def fake(order):
    return FakeAccounting([hoodie_po_line(order)])


@pytest.fixture
def storage(tmp_path):
    return FileStorage(tmp_path)


def service_invoice(db_session, **overrides):
    vendor = add_vendor(
        db_session,
        odoo_id=12,
        name="Swift Courier",
        tax_id="000200101",
        match_policy=MatchPolicy.NONE,
    )
    values = {
        "file_hash": "c" * 64,
        "invoice_number": "SC-77",
        "po_number": None,
        "subtotal": Decimal("1000"),
        "tax_amount": Decimal("140"),
        "total": Decimal("1140"),
        "lines": [
            {
                "description": "Deliveries, December",
                "quantity": Decimal("1"),
                "unit_price": Decimal("1000"),
                "line_total": Decimal("1000"),
            }
        ],
    }
    invoice = add_invoice(db_session, status=InvoiceStatus.APPROVED, **{**values, **overrides})
    invoice.vendor = vendor
    db_session.flush()
    return invoice


def test_bill_is_a_vendor_bill_linked_to_the_po_line(fake, invoice, order):
    bill_id = create_bill(fake.client(), invoice)

    bill = fake.bill(bill_id)
    assert bill["move_type"] == "in_invoice"
    assert bill["partner_id"] == order.vendor.odoo_id
    assert bill["ref"] == "VOID-INV-1001"
    assert bill["invoice_date"] == "2026-12-17"
    assert bill["invoice_date_due"] == "2026-12-17"
    assert bill["invoice_origin"] == "P00002"
    assert bill["invoice_line_ids"] == [
        [
            0,
            0,
            {
                "name": "[HOOD-BSC] Basic Hoodie",
                "quantity": 25.0,
                "price_unit": 750.0,
                "product_id": 2,
                "purchase_line_id": order.lines[0].odoo_id,
            },
        ]
    ]
    assert bill["amount_total"] == pytest.approx(21375)


def test_due_date_is_sent_when_the_invoice_has_one(fake, db_session, order):
    invoice = approved_invoice(db_session, order, due_date=date(2027, 1, 16))

    bill_id = create_bill(fake.client(), invoice)

    assert fake.bill(bill_id)["invoice_date_due"] == "2027-01-16"


def test_po_lines_are_refreshed_from_odoo_before_the_bill(fake, db_session, order, invoice):
    fake.records["purchase.order.line"][0].update(qty_received=30.0, price_unit=760.0)

    create_bill(fake.client(), invoice)

    assert order.lines[0].qty_received == Decimal("30")
    assert order.lines[0].price_unit == Decimal("760")


def test_quantity_billed_meanwhile_in_odoo_blocks_the_bill(fake, invoice):
    fake.records["purchase.order.line"][0]["qty_invoiced"] = 5.0

    with pytest.raises(PostingBlocked, match="only 20.00 received and not yet billed"):
        create_bill(fake.client(), invoice)

    assert fake.records["account.move"] == []


def test_quantity_variance_accepted_at_approval_does_not_block(fake, db_session, invoice):
    fake.records["purchase.order.line"][0]["qty_invoiced"] = 5.0
    accept_quantity_variance(db_session, invoice)

    create_bill(fake.client(), invoice)

    assert len(fake.records["account.move"]) == 1


def test_lines_on_the_same_po_line_are_added_up(fake, db_session, order):
    half = {
        "description": "Basic Hoodie",
        "quantity": Decimal("13"),
        "unit_price": Decimal("750"),
        "line_total": Decimal("9750"),
    }
    invoice = approved_invoice(db_session, order, lines=[half, half])

    with pytest.raises(PostingBlocked, match="billing 26.00"):
        create_bill(fake.client(), invoice)


def test_po_line_deleted_in_odoo_blocks_the_bill(fake, invoice):
    fake.records["purchase.order.line"] = []

    with pytest.raises(PostingBlocked, match="no longer exists in Odoo"):
        create_bill(fake.client(), invoice)


def test_foreign_currency_blocks_the_bill(fake, db_session, order):
    invoice = approved_invoice(db_session, order, currency="USD")

    with pytest.raises(PostingBlocked, match="in USD"):
        create_bill(fake.client(), invoice)


def test_lowercase_company_currency_is_fine(fake, db_session, order):
    invoice = approved_invoice(db_session, order, currency="egp")

    create_bill(fake.client(), invoice)


def test_invoice_without_vendor_is_blocked(fake, db_session, order):
    invoice = approved_invoice(db_session, order)
    invoice.vendor = None

    with pytest.raises(PostingBlocked, match="no matched vendor"):
        create_bill(fake.client(), invoice)


def test_service_line_gets_the_chosen_account_and_purchase_tax(fake, db_session):
    account = GlAccount(odoo_id=130, code="400300", name="Freight", account_type="expense")
    invoice = service_invoice(db_session, gl_account=account)

    bill_id = create_bill(fake.client(), invoice)

    bill = fake.bill(bill_id)
    [[_, _, line]] = bill["invoice_line_ids"]
    assert line == {
        "name": "Deliveries, December",
        "quantity": 1.0,
        "price_unit": 1000.0,
        "account_id": 130,
        "tax_ids": [[6, 0, [TAX_ID]]],
    }
    assert "invoice_origin" not in bill
    assert bill["amount_total"] == pytest.approx(1140)


def test_untaxed_service_line_has_no_tax_and_default_account(fake, db_session):
    invoice = service_invoice(db_session, tax_amount=Decimal("0"), total=Decimal("1000"))

    bill_id = create_bill(fake.client(), invoice)

    [[_, _, line]] = fake.bill(bill_id)["invoice_line_ids"]
    assert line["tax_ids"] == [[6, 0, []]]
    assert "account_id" not in line


def test_existing_bill_is_found_by_vendor_and_number(fake, invoice, order):
    fake.records["account.move"] = [
        {
            "id": 1,
            "move_type": "in_invoice",
            "partner_id": [order.vendor.odoo_id, "VOID"],
            "ref": "VOID-INV-1001",
            "state": "cancel",
            "name": "BILL/1",
            "amount_total": 1.0,
        },
        {
            "id": 2,
            "move_type": "in_invoice",
            "partner_id": [99, "Other"],
            "ref": "VOID-INV-1001",
            "state": "draft",
            "name": False,
            "amount_total": 1.0,
        },
        {
            "id": 3,
            "move_type": "in_invoice",
            "partner_id": [order.vendor.odoo_id, "VOID"],
            "ref": "VOID-INV-1001",
            "state": "posted",
            "name": "BILL/3",
            "amount_total": 21375.0,
        },
    ]

    assert find_existing_bill(fake.client(), invoice) == {
        "id": 3,
        "name": "BILL/3",
        "state": "posted",
        "amount_total": 21375.0,
    }


def test_no_existing_bill_is_none(fake, invoice):
    assert find_existing_bill(fake.client(), invoice) is None


def test_pdf_is_attached_once(fake, storage, invoice):
    invoice.file_path = storage.save(PDF).file_path
    odoo = fake.client()
    bill_id = create_bill(odoo, invoice)

    assert attach_pdf(odoo, storage, invoice, bill_id) is True
    assert attach_pdf(odoo, storage, invoice, bill_id) is False

    [attachment] = fake.records["ir.attachment"]
    assert attachment["res_model"] == "account.move"
    assert attachment["res_id"] == bill_id
    assert attachment["name"] == "VOID-INV-1001.pdf"
    assert attachment["datas"] == "JVBERi0xLjcKVk9JRCBpbnZvaWNlCiUlRU9G"
    [message] = fake.called("account.move/message_post")
    assert message["ids"] == [bill_id]
    assert message["attachment_ids"] == [attachment["id"]]


def test_total_within_tolerance_passes(invoice):
    invoice.odoo_bill_id = 7

    check_total({"amount_total": 21375.04}, invoice, TOLERANCE)


def test_total_mismatch_blocks_and_names_the_draft(invoice):
    invoice.odoo_bill_id = 7

    with pytest.raises(PostingBlocked, match="18,750.00 .* 21,375.00; draft bill 7"):
        check_total({"amount_total": 18750.0}, invoice, TOLERANCE)


def test_post_bill_posts_and_reads_the_name(fake, invoice):
    odoo = fake.client()
    bill_id = create_bill(odoo, invoice)

    bill = post_bill(odoo, bill_id)

    assert bill["state"] == "posted"
    assert bill["name"] == f"BILL/2026/12/{bill_id:04d}"


def test_bill_odoo_did_not_post_is_blocked(fake, invoice):
    odoo = fake.client()
    bill_id = create_bill(odoo, invoice)
    fake.methods["account.move/action_post"] = lambda body: True

    with pytest.raises(PostingBlocked, match="state draft"):
        post_bill(odoo, bill_id)


@pytest.mark.parametrize(
    ("records", "message"),
    [([], "no longer exists"), ([{"id": 5, "state": "cancel"}], "was cancelled")],
)
def test_missing_or_cancelled_bill_is_blocked(fake, records, message):
    fake.records["account.move"] = records

    with pytest.raises(PostingBlocked, match=message):
        read_bill(fake.client(), 5)


def test_mark_posted_records_the_bill(db_session, invoice):
    invoice.odoo_bill_id = 5
    invoice.error = "old error"

    mark_posted(
        db_session,
        invoice,
        {"id": 5, "name": "BILL/2026/12/0005", "amount_total": 21375.0},
        adopted=False,
    )

    assert invoice.status is InvoiceStatus.POSTED
    assert invoice.odoo_bill_name == "BILL/2026/12/0005"
    assert invoice.posted_at is not None
    assert invoice.error is None
    [event] = invoice_events(db_session, invoice.id)
    assert event.event is AuditEvent.POSTED
    assert event.user_id is None
    assert event.data == {
        "bill_id": 5,
        "bill_name": "BILL/2026/12/0005",
        "odoo_total": "21375.0",
        "adopted_existing_bill": False,
    }
