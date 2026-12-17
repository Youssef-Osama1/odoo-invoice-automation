import httpx
import pytest

from app.api import odoo as odoo_api
from app.clients.odoo import OdooClient, OdooError
from app.models import Vendor
from app.models.enums import MatchPolicy, UserRole
from app.services.storage import FileStorage
from app.services.users import create_user
from tests.api_helpers import api_client

COUNTS = {"vendors": 8, "purchase_orders": 6, "gl_accounts": 94}


@pytest.fixture
def clerk(db_session):
    return create_user(db_session, "clerk@genzs.example", "Mona", "password1", UserRole.CLERK)


@pytest.fixture
def manager(db_session):
    return create_user(db_session, "boss@genzs.example", "Karim", "password1", UserRole.MANAGER)


@pytest.fixture
def client(db_session, tmp_path):
    with api_client(db_session, FileStorage(tmp_path), []) as client:
        client.app.dependency_overrides[odoo_api.get_odoo] = lambda: object()
        yield client


def fake_sync(result):
    def sync_all(odoo, session):
        if isinstance(result, Exception):
            session.add(Vendor(odoo_id=1, name="Half", match_policy=MatchPolicy.NONE))
            session.flush()
            raise result
        return result

    return sync_all


def test_manager_runs_the_sync(client, manager, monkeypatch):
    monkeypatch.setattr(odoo_api, "sync_all", fake_sync(COUNTS))

    response = client.as_user(manager).post("/api/odoo/sync")

    assert response.status_code == 200
    assert response.json() == COUNTS


def test_clerk_cannot_run_the_sync(client, clerk, monkeypatch):
    monkeypatch.setattr(odoo_api, "sync_all", fake_sync(COUNTS))

    assert client.as_user(clerk).post("/api/odoo/sync").status_code == 403


def test_sync_needs_a_login(client):
    assert client.post("/api/odoo/sync").status_code == 401


@pytest.mark.parametrize(
    ("error", "detail"),
    [
        (httpx.ConnectError("refused"), "Could not reach Odoo"),
        (OdooError("search_read failed (500): Traceback"), "Odoo rejected the sync"),
    ],
)
def test_odoo_failure_is_502_and_saves_nothing(
    client, db_session, manager, monkeypatch, error, detail
):
    monkeypatch.setattr(odoo_api, "sync_all", fake_sync(error))

    response = client.as_user(manager).post("/api/odoo/sync")

    assert response.status_code == 502
    assert response.json() == {"detail": detail}
    assert db_session.query(Vendor).count() == 0


def test_get_odoo_closes_the_client(monkeypatch):
    closed = []
    client = OdooClient(httpx.Client())
    monkeypatch.setattr(client, "close", lambda: closed.append(True))
    monkeypatch.setattr(odoo_api, "build_odoo_client", lambda: client)

    dependency = odoo_api.get_odoo()
    assert next(dependency) is client
    with pytest.raises(StopIteration):
        next(dependency)

    assert closed == [True]
