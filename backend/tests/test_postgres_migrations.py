"""Opt-in PostgreSQL tests for Alembic migrations and SQLAlchemy sessions.

Run only through scripts/run_postgres_migration_tests.py, which creates a
temporary PostgreSQL cluster and passes its URL through the test-only variable.
"""

from __future__ import annotations

import os
from pathlib import Path
from tempfile import gettempdir
from types import SimpleNamespace
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, event, inspect, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from app.core import config as app_config
from app.db import session as database_session
from app.db.base import Base
from app.models import Conversation, Message, User


if not os.environ.get("CHATBOT_TEST_DATABASE_URL"):
    pytestmark = pytest.mark.skip(reason="Run via scripts/run_postgres_migration_tests.py")


BACKEND_ROOT = Path(__file__).resolve().parents[1]
EXPECTED_HEAD = "0006_admin_provisioning"


def _validated_test_url():
    url = make_url(os.environ["CHATBOT_TEST_DATABASE_URL"])
    socket_host = url.query.get("host")
    if (
        url.get_backend_name() != "postgresql"
        or not url.database
        or not url.database.startswith("chatbot_test_")
        or not url.username
        or not url.username.startswith("chatbot_test_")
        or url.host
        or not isinstance(socket_host, str)
        or not Path(socket_host).is_absolute()
    ):
        pytest.fail("Refusing a database that is not the isolated temporary PostgreSQL database.")
    socket_dir = Path(socket_host).resolve()
    if not socket_dir.is_relative_to(Path(gettempdir()).resolve()):
        pytest.fail("Refusing a PostgreSQL socket outside the system temporary directory.")
    if not (socket_dir / ".chatbot-disposable-pg-cluster").is_file():
        pytest.fail("Refusing a PostgreSQL socket without the disposable-cluster marker.")
    return url


@pytest.fixture(scope="module")
def migrated_database(monkeypatch_module):
    url = _validated_test_url()
    engine = create_engine(
        url,
        pool_size=3,
        max_overflow=0,
        pool_timeout=5,
        connect_args={"connect_timeout": 5},
    )
    try:
        assert inspect(engine).get_table_names() == []
        safe_url = url.render_as_string(hide_password=False)
        monkeypatch_module.setattr(app_config, "get_settings", lambda: SimpleNamespace(database_url=safe_url))
        alembic_config = Config(str(BACKEND_ROOT / "alembic.ini"))
        command.upgrade(alembic_config, "head")

        factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
        yield engine, factory, alembic_config
    finally:
        engine.dispose()


@pytest.fixture(scope="module")
def monkeypatch_module():
    patcher = pytest.MonkeyPatch()
    yield patcher
    patcher.undo()


def _schema_snapshot(engine) -> dict[str, object]:
    inspector = inspect(engine)
    result: dict[str, object] = {}
    for table_name in sorted(name for name in inspector.get_table_names() if name != "alembic_version"):
        result[table_name] = {
            "columns": sorted(
                (column["name"], str(column["type"]), column["nullable"], column["default"])
                for column in inspector.get_columns(table_name)
            ),
            "indexes": sorted(
                (index["name"], tuple(index["column_names"]), index["unique"])
                for index in inspector.get_indexes(table_name)
            ),
            "unique_constraints": sorted(
                (constraint["name"], tuple(constraint["column_names"]))
                for constraint in inspector.get_unique_constraints(table_name)
            ),
            "foreign_keys": sorted(
                (
                    constraint["name"],
                    tuple(constraint["constrained_columns"]),
                    constraint["referred_table"],
                    tuple(constraint["referred_columns"]),
                    (constraint.get("options") or {}).get("ondelete"),
                )
                for constraint in inspector.get_foreign_keys(table_name)
            ),
            "checks": sorted(
                (constraint["name"], " ".join(constraint["sqltext"].split()))
                for constraint in inspector.get_check_constraints(table_name)
            ),
        }
    return result


def test_alembic_upgrade_reaches_head_and_matches_orm_schema(migrated_database) -> None:
    engine, _, alembic_config = migrated_database
    inspector = inspect(engine)
    expected_tables = set(Base.metadata.tables)
    assert set(inspector.get_table_names()) == expected_tables | {"alembic_version"}
    script = ScriptDirectory.from_config(alembic_config)
    assert script.get_heads() == [EXPECTED_HEAD]
    chain = []
    revision = script.get_revision(EXPECTED_HEAD)
    while revision is not None:
        chain.append(revision.revision)
        revision = script.get_revision(revision.down_revision) if revision.down_revision else None
    assert list(reversed(chain)) == [
        "0001_initial",
        "0002_message_history_index",
        "0003_personalization",
        "0004_category_filter_index",
        "0005_admin_analytics",
        "0006_admin_provisioning",
    ]
    with engine.connect() as connection:
        assert MigrationContext.configure(connection).get_current_revision() == EXPECTED_HEAD

    for table_name, model_table in Base.metadata.tables.items():
        columns = {column["name"]: column for column in inspector.get_columns(table_name)}
        assert set(columns) == set(model_table.columns.keys())
        for model_column in model_table.columns:
            assert columns[model_column.name]["nullable"] is model_column.nullable
            assert columns[model_column.name]["type"]._type_affinity is model_column.type._type_affinity
            if getattr(model_column.type, "length", None) is not None:
                assert columns[model_column.name]["type"].length == model_column.type.length

        assert set(inspector.get_pk_constraint(table_name)["constrained_columns"]) == {
            column.name for column in model_table.primary_key.columns
        }

        migrated_indexes = {
            (index["name"], tuple(index["column_names"])) for index in inspector.get_indexes(table_name)
        }
        model_indexes = {
            (index.name, tuple(column.name for column in index.columns))
            for index in model_table.indexes
        }
        assert model_indexes <= migrated_indexes

        migrated_unique_columns = {
            tuple(constraint["column_names"])
            for constraint in inspector.get_unique_constraints(table_name)
        }
        model_unique_columns = {
            tuple(column.name for column in constraint.columns)
            for constraint in model_table.constraints
            if constraint.__class__.__name__ == "UniqueConstraint"
        }
        assert model_unique_columns <= migrated_unique_columns

        migrated_checks = {item["name"] for item in inspector.get_check_constraints(table_name)}
        model_checks = {constraint.name for constraint in model_table.constraints if constraint.name}
        assert {name for name in model_checks if name.startswith("ck_")} <= migrated_checks

    users = {item["name"]: item for item in inspector.get_columns("users")}
    conversations = {item["name"]: item for item in inspector.get_columns("conversations")}
    messages = {item["name"]: item for item in inspector.get_columns("messages")}
    assert users["created_at"]["default"] is not None
    assert users["preferred_chatbot_name"]["default"] is not None
    assert users["theme_mode"]["default"] is not None
    assert users["admin_granted"]["nullable"] is True
    assert conversations["category"]["default"] is not None
    assert conversations["created_at"]["default"] is not None
    assert messages["served_from_cache"]["default"] is not None
    assert messages["created_at"]["default"] is not None

    for table_name, column_name, target_table, target_column in (
        ("conversations", "user_id", "users", "id"),
        ("messages", "conversation_id", "conversations", "id"),
    ):
        foreign_keys = inspector.get_foreign_keys(table_name)
        assert any(
            item["constrained_columns"] == [column_name]
            and item["referred_table"] == target_table
            and item["referred_columns"] == [target_column]
            and (item.get("options") or {}).get("ondelete") == "CASCADE"
            for item in foreign_keys
        )


def test_migrated_server_defaults_are_effective(migrated_database) -> None:
    engine, _, _ = migrated_database
    user_id, conversation_id, message_id = (uuid4() for _ in range(3))
    with engine.begin() as connection:
        user = connection.execute(
            text(
                "INSERT INTO users (id, email, password_hash) VALUES (:id, :email, 'test-hash') "
                "RETURNING preferred_chatbot_name, theme_mode, admin_granted, created_at"
            ),
            {"id": user_id, "email": f"defaults-{user_id.hex}@example.test"},
        ).one()
        assert user.preferred_chatbot_name == "Nova"
        assert user.theme_mode == "light"
        assert user.admin_granted is None
        assert user.created_at is not None

        conversation = connection.execute(
            text(
                "INSERT INTO conversations (id, user_id, title) VALUES (:id, :user_id, 'test') "
                "RETURNING category, created_at, updated_at"
            ),
            {"id": conversation_id, "user_id": user_id},
        ).one()
        assert conversation.category == "casual"
        assert conversation.created_at is not None
        assert conversation.updated_at is not None

        message = connection.execute(
            text(
                "INSERT INTO messages (id, conversation_id, role, content) "
                "VALUES (:id, :conversation_id, 'user', 'test') "
                "RETURNING served_from_cache, created_at"
            ),
            {"id": message_id, "conversation_id": conversation_id},
        ).one()
        assert message.served_from_cache is False
        assert message.created_at is not None


def test_repeated_upgrade_is_a_noop(migrated_database) -> None:
    engine, _, alembic_config = migrated_database
    before = _schema_snapshot(engine)
    command.upgrade(alembic_config, "head")
    after = _schema_snapshot(engine)
    assert after == before
    with engine.connect() as connection:
        assert MigrationContext.configure(connection).get_current_revision() == EXPECTED_HEAD


def test_sessions_are_independent_and_release_successful_connections(migrated_database) -> None:
    engine, factory, _ = migrated_database
    checkouts: list[object] = []
    checkins: list[object] = []

    def checkout(_dbapi_connection, record, _proxy) -> None:
        checkouts.append(record)

    def checkin(_dbapi_connection, record) -> None:
        checkins.append(record)

    event.listen(engine, "checkout", checkout)
    event.listen(engine, "checkin", checkin)
    first, second = factory(), factory()
    try:
        assert first is not second
        first_connection = first.connection()
        second_connection = second.connection()
        assert first_connection.connection.driver_connection is not second_connection.connection.driver_connection
        assert first.scalar(select(text("1"))) == 1
        assert second.scalar(select(text("1"))) == 1
    finally:
        first.close()
        second.close()
        event.remove(engine, "checkout", checkout)
        event.remove(engine, "checkin", checkin)

    assert len(checkouts) == 2
    assert checkins == checkouts


def test_dependency_exception_rolls_back_and_returns_connection(migrated_database, monkeypatch) -> None:
    engine, factory, _ = migrated_database
    checkins: list[object] = []
    checkouts: list[object] = []

    def checkout(_dbapi_connection, record, _proxy) -> None:
        checkouts.append(record)

    def checkin(_dbapi_connection, record) -> None:
        checkins.append(record)

    event.listen(engine, "checkout", checkout)
    event.listen(engine, "checkin", checkin)
    monkeypatch.setattr(database_session, "SessionLocal", factory)
    user_id = uuid4()
    dependency = database_session.get_db()
    db = next(dependency)
    try:
        db.add(User(id=user_id, email=f"rollback-{user_id.hex}@example.test", password_hash="test-hash"))
        db.flush()
        with pytest.raises(RuntimeError, match="synthetic request failure"):
            dependency.throw(RuntimeError("synthetic request failure"))
    finally:
        dependency.close()
        event.remove(engine, "checkout", checkout)
        event.remove(engine, "checkin", checkin)

    assert checkouts
    assert checkins == checkouts
    with factory() as verification:
        assert verification.get(User, user_id) is None


def test_failed_write_can_rollback_and_session_releases_connection(migrated_database) -> None:
    engine, factory, _ = migrated_database
    checkouts: list[object] = []
    checkins: list[object] = []

    def checkout(_dbapi_connection, record, _proxy) -> None:
        checkouts.append(record)

    def checkin(_dbapi_connection, record) -> None:
        checkins.append(record)

    event.listen(engine, "checkout", checkout)
    event.listen(engine, "checkin", checkin)
    db = factory()
    user_id = uuid4()
    try:
        db.add(
            User(
                id=user_id,
                email=f"invalid-{user_id.hex}@example.test",
                password_hash="test-hash",
                theme_mode="invalid",
            )
        )
        with pytest.raises(IntegrityError):
            db.flush()
        db.rollback()
        assert db.scalar(select(text("1"))) == 1
    finally:
        db.close()
        event.remove(engine, "checkout", checkout)
        event.remove(engine, "checkin", checkin)

    assert checkouts
    assert checkins == checkouts
    with factory() as verification:
        assert verification.get(User, user_id) is None
