from pathlib import Path

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import create_engine

from fitness_poc import store as store_module
from fitness_poc.store import Base, Store

REQUEST = {"view": "back", "detect_every": 4, "reference": {"stored": "a.mp4"}, "user": {"stored": "b.mp4"}}


def test_migrations_build_exactly_what_the_code_expects(tmp_path):
    store = Store(tmp_path / "new" / "fitness.db")
    with store.engine.connect() as connection:
        assert compare_metadata(MigrationContext.configure(connection), Base.metadata) == []


def test_reopening_keeps_existing_records(tmp_path):
    first = Store(tmp_path / "fitness.db")
    first.add("one", REQUEST, exercise="划船")
    first.close()
    again = Store(tmp_path / "fitness.db").get("one")
    assert again["exercise"] == "划船" and again["request"] == REQUEST and again["status"] == "queued"


def test_queue_runs_in_order_and_interrupted_work_goes_first(tmp_path):
    store = Store(tmp_path / "fitness.db")
    for name in ("one", "two", "three"):
        store.add(name, REQUEST)
    assert store.claim_next()["id"] == "one"
    assert store.cancel_queued("two") and not store.cancel_queued("one")
    store.requeue_interrupted()
    assert [store.claim_next()["id"], store.claim_next()["id"], store.claim_next()] == ["one", "three", None]


def test_database_from_the_previous_version_is_upgraded(tmp_path):
    path = tmp_path / "fitness.db"
    config = Config()
    config.set_main_option("script_location", str(Path(store_module.__file__).with_name("migrations")))
    with create_engine(f"sqlite:///{path}").begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "0001")
        connection.execute(Base.metadata.tables["comparisons"].insert().values(
            id="old", created_at=1.0, queued_at=1.0, status="done", stage="完成", request=REQUEST, ranges={}, timing={},
            exercise="划船", sets="", load="", note="原本的備註"))
    store = Store(path)
    assert store.get("old")["note"] == "原本的備註" and store.reports("old") == []
