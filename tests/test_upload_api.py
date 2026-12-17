from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.api.deps import get_current_user, get_enqueue, get_storage
from app.core.config import get_settings
from app.core.database import get_db
from app.main import create_app
from app.models import Invoice
from app.models.enums import InvoiceSource, InvoiceStatus, UserRole
from app.services.audit import invoice_events
from app.services.storage import FileStorage, file_hash
from app.services.users import create_user

PDF = b"%PDF-1.7\nKYMA invoice 3001\n%%EOF"
MAX_BYTES = 1024


@pytest.fixture
def storage(tmp_path) -> FileStorage:
    return FileStorage(tmp_path / "invoices")


@pytest.fixture
def queued() -> list[int]:
    return []


@pytest.fixture
def client(db_session, storage, queued) -> Iterator[TestClient]:
    app = create_app()
    settings = get_settings().model_copy(update={"max_invoice_bytes": MAX_BYTES})
    app.dependency_overrides[get_db] = lambda: db_session
    app.dependency_overrides[get_storage] = lambda: storage
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_enqueue] = lambda: (
        lambda invoice_id: queued.append(invoice_id) or True
    )
    user = create_user(db_session, "clerk@genzs.example", "Mona", "password1", UserRole.CLERK)
    app.dependency_overrides[get_current_user] = lambda: user
    with TestClient(app) as test_client:
        yield test_client


def upload(client, data=PDF, filename="KYMA-3001.pdf", content_type="application/pdf"):
    return client.post("/api/invoices/upload", files={"file": (filename, data, content_type)})


def all_invoices(session) -> list[Invoice]:
    return list(session.scalars(select(Invoice).order_by(Invoice.id)))


def test_health(client):
    response = client.get("/api/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_upload_creates_an_invoice(client, db_session):
    response = upload(client)

    assert response.status_code == 201
    body = response.json()
    assert body["source"] == "upload"
    assert body["status"] == "received"
    assert body["original_filename"] == "KYMA-3001.pdf"
    assert body["file_hash"] == file_hash(PDF)
    assert body["sender_email"] is None
    invoice = all_invoices(db_session)[0]
    assert body["id"] == invoice.id
    assert invoice.source is InvoiceSource.UPLOAD
    assert invoice.status is InvoiceStatus.RECEIVED


def test_upload_saves_the_file(client, storage):
    upload(client)

    assert storage.read(f"{file_hash(PDF)}.pdf") == PDF


def test_response_does_not_expose_the_storage_path(client):
    assert "file_path" not in upload(client).json()


def test_same_file_twice_returns_200_and_the_first_invoice(client, db_session):
    first = upload(client)
    second = upload(client, filename="again.pdf")

    assert second.status_code == 200
    assert second.json()["id"] == first.json()["id"]
    assert second.json()["original_filename"] == "KYMA-3001.pdf"
    assert len(all_invoices(db_session)) == 1


def test_pdf_with_a_wrong_content_type_is_still_accepted(client):
    response = upload(client, content_type="application/octet-stream")

    assert response.status_code == 201


def test_non_pdf_is_rejected_with_415(client, db_session):
    response = upload(client, data=b"PK\x03\x04", filename="invoice.pdf")

    assert response.status_code == 415
    assert response.json()["detail"] == "The file is not a PDF"
    assert all_invoices(db_session) == []


def test_empty_file_is_rejected_with_422(client, db_session):
    response = upload(client, data=b"")

    assert response.status_code == 422
    assert all_invoices(db_session) == []


def test_file_over_the_limit_is_rejected_with_413(client, db_session, storage):
    response = upload(client, data=PDF + b"x" * MAX_BYTES)

    assert response.status_code == 413
    assert all_invoices(db_session) == []
    assert not storage.root.exists()


def test_missing_file_field_is_rejected_with_422(client):
    response = client.post("/api/invoices/upload")

    assert response.status_code == 422


def test_path_in_filename_is_dropped(client):
    response = upload(client, filename="../../secret/KYMA-3001.pdf")

    assert response.json()["original_filename"] == "KYMA-3001.pdf"


def test_new_upload_is_queued(client, queued):
    response = upload(client)

    assert queued == [response.json()["id"]]


def test_same_file_again_is_not_queued_twice(client, queued):
    upload(client)
    upload(client)

    assert len(queued) == 1


def test_rejected_file_is_not_queued(client, queued):
    upload(client, data=b"not a pdf")

    assert queued == []


def test_upload_succeeds_when_the_queue_is_down(db_session, storage):
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db_session
    app.dependency_overrides[get_storage] = lambda: storage
    app.dependency_overrides[get_enqueue] = lambda: lambda invoice_id: False
    app.dependency_overrides[get_current_user] = lambda: None
    with TestClient(app) as test_client:
        response = upload(test_client)

    assert response.status_code == 201
    assert all_invoices(db_session)[0].status is InvoiceStatus.RECEIVED


def test_upload_needs_a_login(client, db_session):
    del client.app.dependency_overrides[get_current_user]

    response = upload(client)

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert all_invoices(db_session) == []


def test_upload_is_recorded_with_the_user(client, db_session):
    invoice_id = upload(client).json()["id"]

    [entry] = invoice_events(db_session, invoice_id)
    assert entry.user.email == "clerk@genzs.example"
