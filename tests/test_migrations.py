from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import inspect, text

from app.models import Base
from app.models.base import NAMING_CONVENTION


def test_base_metadata_uses_the_naming_convention():
    for key, template in NAMING_CONVENTION.items():
        assert Base.metadata.naming_convention[key] == template


def test_test_database_is_at_head(test_engine, migrations):
    heads = set(ScriptDirectory.from_config(migrations).get_heads())
    with test_engine.connect() as connection:
        context = MigrationContext.configure(connection)
        current = set(context.get_current_heads())

    assert current == heads


def test_there_is_at_most_one_head(migrations):
    assert len(ScriptDirectory.from_config(migrations).get_heads()) <= 1


def test_models_and_migrations_are_in_sync(test_engine, migrations):
    with test_engine.connect() as connection:
        diff = compare_metadata(MigrationContext.configure(connection), Base.metadata)

    assert diff == []


def test_db_session_sees_its_own_changes(db_session):
    db_session.execute(text("CREATE TABLE rollback_probe (id int)"))

    assert inspect(db_session.connection()).has_table("rollback_probe")


def test_db_session_rolls_back_after_each_test(test_engine, db_session):
    assert not inspect(test_engine).has_table("rollback_probe")
