import pytest
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from app.models import GlAccount, Invoice
from app.models.enums import InvoiceSource, InvoiceStatus


def make_invoice(**overrides) -> Invoice:
    values = {
        "source": InvoiceSource.EMAIL,
        "file_hash": "a" * 64,
        "file_path": f"{'a' * 64}.pdf",
        "original_filename": "VOID-INV-1001.pdf",
        "sender_email": "billing@void.example",
        "gmail_message_id": "18c2f0a1b2c3d4e5",
    }
    return Invoice(**{**values, **overrides})


def test_invoice_source_values():
    assert [source.value for source in InvoiceSource] == ["email", "upload"]


def test_invoice_status_values():
    assert [status.value for status in InvoiceStatus] == [
        "received",
        "extracting",
        "validating",
        "needs_review",
        "pending_approval",
        "approved",
        "rejected",
        "posting",
        "posted",
        "failed",
    ]


def test_invoice_is_saved_with_all_fields(db_session):
    db_session.add(make_invoice())
    db_session.flush()

    invoice = db_session.query(Invoice).one()
    assert invoice.source is InvoiceSource.EMAIL
    assert invoice.file_hash == "a" * 64
    assert invoice.file_path == f"{'a' * 64}.pdf"
    assert invoice.original_filename == "VOID-INV-1001.pdf"
    assert invoice.sender_email == "billing@void.example"
    assert invoice.gmail_message_id == "18c2f0a1b2c3d4e5"


def test_status_defaults_to_received(db_session):
    db_session.add(make_invoice())
    db_session.flush()

    assert db_session.query(Invoice).one().status is InvoiceStatus.RECEIVED


def test_enums_are_stored_as_their_values(db_session):
    db_session.add(make_invoice(source=InvoiceSource.UPLOAD, status=InvoiceStatus.NEEDS_REVIEW))
    db_session.flush()

    row = db_session.execute(text("SELECT source, status FROM invoices")).one()
    assert tuple(row) == ("upload", "needs_review")


def test_email_fields_are_optional_for_uploads(db_session):
    db_session.add(
        make_invoice(source=InvoiceSource.UPLOAD, sender_email=None, gmail_message_id=None)
    )
    db_session.flush()

    invoice = db_session.query(Invoice).one()
    assert invoice.sender_email is None
    assert invoice.gmail_message_id is None


def test_file_hash_is_unique(db_session):
    db_session.add(make_invoice())
    db_session.flush()
    db_session.add(make_invoice(original_filename="copy.pdf"))

    with pytest.raises(IntegrityError):
        db_session.flush()


def test_one_email_can_carry_several_invoices(db_session):
    db_session.add(make_invoice())
    db_session.add(make_invoice(file_hash="b" * 64, file_path=f"{'b' * 64}.pdf"))
    db_session.flush()

    assert db_session.query(Invoice).count() == 2


def test_timestamps_are_set_by_the_database(db_session):
    db_session.add(make_invoice())
    db_session.flush()

    invoice = db_session.query(Invoice).one()
    db_session.refresh(invoice)
    assert invoice.created_at.tzinfo is not None
    assert invoice.updated_at is not None


@pytest.mark.parametrize(
    "column", ["source", "status", "file_hash", "file_path", "original_filename"]
)
def test_required_columns_are_not_nullable(db_session, column):
    columns = {c["name"]: c for c in inspect(db_session.connection()).get_columns("invoices")}

    assert columns[column]["nullable"] is False


@pytest.mark.parametrize("column", ["status", "gmail_message_id"])
def test_lookup_columns_are_indexed(db_session, column):
    indexes = inspect(db_session.connection()).get_indexes("invoices")

    assert any(index["column_names"] == [column] for index in indexes)


def test_attempts_start_at_zero_and_error_is_empty(db_session):
    db_session.add(make_invoice())
    db_session.flush()

    invoice = db_session.query(Invoice).one()
    assert invoice.attempts == 0
    assert invoice.error is None


def test_existing_rows_get_zero_attempts_from_the_database(db_session):
    db_session.execute(
        text(
            "INSERT INTO invoices (source, status, file_hash, file_path, original_filename) "
            "VALUES ('upload', 'received', :hash, 'x.pdf', 'x.pdf')"
        ),
        {"hash": "c" * 64},
    )

    assert db_session.execute(text("SELECT attempts FROM invoices")).scalar_one() == 0


def test_a_new_invoice_has_no_bill_and_no_posting_attempts(db_session):
    db_session.add(make_invoice())
    db_session.flush()

    invoice = db_session.query(Invoice).one()
    assert invoice.post_attempts == 0
    assert invoice.odoo_bill_id is None
    assert invoice.odoo_bill_name is None
    assert invoice.posted_at is None
    assert invoice.gl_account is None


def test_two_invoices_cannot_point_to_the_same_odoo_bill(db_session):
    db_session.add(make_invoice(odoo_bill_id=41))
    db_session.add(make_invoice(file_hash="b" * 64, file_path="b.pdf", odoo_bill_id=41))

    with pytest.raises(IntegrityError):
        db_session.flush()


def test_deleting_a_gl_account_clears_it_from_invoices(db_session):
    account = GlAccount(odoo_id=115, code="400100", name="Others", account_type="expense")
    invoice = make_invoice(gl_account=account)
    db_session.add(invoice)
    db_session.flush()

    db_session.execute(text("DELETE FROM gl_accounts"))
    db_session.expire_all()

    assert db_session.get(Invoice, invoice.id).gl_account_id is None
