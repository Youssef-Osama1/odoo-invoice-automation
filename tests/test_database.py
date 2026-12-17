from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core import database
from app.core.config import get_settings


def test_test_engine_connects_to_the_test_database(test_engine):
    with test_engine.connect() as connection:
        name = connection.execute(text("SELECT current_database()")).scalar()

    assert name == "invoice_automation_test"


def test_app_engine_uses_database_url_from_settings():
    url = database.engine.url.render_as_string(hide_password=False)

    assert url == get_settings().database_url


def test_app_engine_uses_psycopg_driver():
    assert database.engine.dialect.driver == "psycopg"


def test_app_engine_pings_connections_before_use():
    assert database.engine.pool._pre_ping is True


def test_app_engine_connects_to_the_main_database():
    with database.engine.connect() as connection:
        name = connection.execute(text("SELECT current_database()")).scalar()

    assert name == "invoice_automation"


def test_get_db_yields_a_session_and_closes_it():
    generator = database.get_db()
    session = next(generator)

    assert isinstance(session, Session)
    session.execute(text("SELECT 1"))
    assert session.in_transaction()

    generator.close()

    assert not session.in_transaction()
