from collections.abc import Iterator
from contextlib import contextmanager

from fastapi.testclient import TestClient

from app.api.deps import (
    get_current_user,
    get_enqueue,
    get_enqueue_posting,
    get_storage,
    unauthorized,
)
from app.core.database import get_db
from app.main import create_app
from app.models import User
from app.services.storage import FileStorage


class ApiClient:
    def __init__(self, client: TestClient) -> None:
        self.client = client
        self.user: User | None = None

    def as_user(self, user: User | None) -> "ApiClient":
        self.user = user
        return self

    def __getattr__(self, name: str):
        return getattr(self.client, name)


@contextmanager
def api_client(
    db_session, storage: FileStorage, queued: list[int], posts: list[int] | None = None
) -> Iterator[ApiClient]:
    posts = [] if posts is None else posts
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db_session
    app.dependency_overrides[get_storage] = lambda: storage
    app.dependency_overrides[get_enqueue] = lambda: (
        lambda invoice_id: queued.append(invoice_id) or True
    )
    app.dependency_overrides[get_enqueue_posting] = lambda: (
        lambda invoice_id: posts.append(invoice_id) or True
    )
    with TestClient(app) as test_client:
        wrapper = ApiClient(test_client)

        def current_user() -> User:
            if wrapper.user is None:
                raise unauthorized("Not logged in")
            return wrapper.user

        app.dependency_overrides[get_current_user] = current_user
        yield wrapper
