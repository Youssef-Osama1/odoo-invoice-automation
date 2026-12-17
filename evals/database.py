from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from evals.reference import add_reference_data

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def migrate(url: str) -> None:
    config = Config()
    config.set_main_option("script_location", str(PROJECT_ROOT / "alembic"))
    config.set_main_option("sqlalchemy.url", url)
    command.upgrade(config, "head")


@contextmanager
def reference_session(engine: Engine) -> Iterator[Session]:
    with engine.connect() as connection:
        transaction = connection.begin()
        session = Session(bind=connection, join_transaction_mode="create_savepoint")
        try:
            add_reference_data(session)
            yield session
        finally:
            session.close()
            transaction.rollback()


@contextmanager
def isolated_case(session: Session) -> Iterator[Session]:
    savepoint = session.begin_nested()
    try:
        yield session
    finally:
        savepoint.rollback()
        session.expunge_all()
