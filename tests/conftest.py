from collections.abc import Iterator

import pytest
from sqlalchemy import Engine, create_engine

from app.core.config import get_settings


@pytest.fixture(scope="session")
def test_engine() -> Iterator[Engine]:
    url = get_settings().test_database_url
    if url is None:
        pytest.skip("TEST_DATABASE_URL is not set")
    engine = create_engine(url, pool_pre_ping=True)
    yield engine
    engine.dispose()
