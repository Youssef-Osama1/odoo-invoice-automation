from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import Depends
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.api.deps import require_manager
from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import create_access_token, read_access_token
from app.main import create_app
from app.models.enums import UserRole
from app.services.users import create_user

PASSWORD = "password1"
SECRET = "s" * 40


@pytest.fixture
def settings():
    return get_settings().model_copy(
        update={"jwt_secret": SecretStr(SECRET), "access_token_minutes": 60}
    )


@pytest.fixture
def client(db_session, settings) -> Iterator[TestClient]:
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db_session
    app.dependency_overrides[get_settings] = lambda: settings

    @app.get("/api/manager-only", dependencies=[Depends(require_manager)])
    def manager_only() -> dict[str, bool]:
        return {"ok": True}

    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def clerk(db_session):
    return create_user(db_session, "clerk@genzs.example", "Mona", PASSWORD, UserRole.CLERK)


@pytest.fixture
def manager(db_session):
    return create_user(db_session, "boss@genzs.example", "Karim", PASSWORD, UserRole.MANAGER)


def login(client, email="clerk@genzs.example", password=PASSWORD):
    return client.post("/api/auth/login", json={"email": email, "password": password})


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_token_round_trip():
    token = create_access_token(7, SECRET, 60)

    assert read_access_token(token, SECRET) == 7


def test_token_with_another_secret_is_rejected():
    assert read_access_token(create_access_token(7, SECRET, 60), "o" * 40) is None


def test_expired_token_is_rejected():
    old = datetime.now(UTC) - timedelta(hours=2)

    assert read_access_token(create_access_token(7, SECRET, 60, now=old), SECRET) is None


def test_garbage_token_is_rejected():
    assert read_access_token("not.a.token", SECRET) is None


def test_login_returns_a_token_and_the_user(client, clerk):
    response = login(client, email="CLERK@genzs.example")

    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["user"] == {
        "id": clerk.id,
        "email": "clerk@genzs.example",
        "name": "Mona",
        "role": "clerk",
    }
    assert read_access_token(body["access_token"], SECRET) == clerk.id


@pytest.mark.parametrize(
    ("email", "password"),
    [("clerk@genzs.example", "wrong-password"), ("nobody@genzs.example", PASSWORD)],
)
def test_wrong_login_gets_the_same_answer(client, clerk, email, password):
    response = login(client, email, password)

    assert response.status_code == 401
    assert response.json() == {"detail": "Wrong email or password"}


def test_me_returns_the_logged_in_user(client, clerk):
    token = login(client).json()["access_token"]

    response = client.get("/api/auth/me", headers=bearer(token))

    assert response.status_code == 200
    assert response.json()["email"] == "clerk@genzs.example"


def test_me_without_token(client):
    response = client.get("/api/auth/me")

    assert response.status_code == 401
    assert response.json() == {"detail": "Not logged in"}


def test_me_with_a_bad_token(client):
    response = client.get("/api/auth/me", headers=bearer("not.a.token"))

    assert response.status_code == 401
    assert response.json() == {"detail": "Session is not valid, log in again"}


def test_deactivated_user_loses_access(client, clerk):
    token = login(client).json()["access_token"]
    clerk.is_active = False

    assert client.get("/api/auth/me", headers=bearer(token)).status_code == 401


def test_token_of_a_deleted_user_is_rejected(client):
    token = create_access_token(999_999, SECRET, 60)

    assert client.get("/api/auth/me", headers=bearer(token)).status_code == 401


def test_manager_route_rejects_a_clerk(client, clerk, manager):
    clerk_token = login(client).json()["access_token"]
    manager_token = login(client, "boss@genzs.example").json()["access_token"]

    assert client.get("/api/manager-only", headers=bearer(clerk_token)).status_code == 403
    assert client.get("/api/manager-only", headers=bearer(manager_token)).json() == {"ok": True}
