from __future__ import annotations

import os
from datetime import timedelta
from pathlib import Path
from tempfile import gettempdir
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import sessionmaker

from app.api import deps, websocket as websocket_api
from app.db.base import Base
from app.main import app
from app.models.conversation import Conversation
from app.models.message import Message
from app.models.user import User
from app.services import chat as chat_service
from app.services.ai import AIProviderTimeoutError


if not os.environ.get("CHATBOT_TEST_DATABASE_URL"):
    pytestmark = pytest.mark.skip(reason="Run via scripts/run_postgres_concurrency_tests.py")


def _validate_disposable_database_url():
    url = make_url(os.environ["CHATBOT_TEST_DATABASE_URL"])
    if url.get_backend_name() != "postgresql":
        pytest.fail("PostgreSQL concurrency tests require a PostgreSQL URL.")
    if not url.database or not url.database.startswith("chatbot_test_"):
        pytest.fail("Refusing a database without the disposable test database name prefix.")
    if not url.username or not url.username.startswith("chatbot_test_"):
        pytest.fail("Refusing a database without a temporary test role.")
    socket_host = url.query.get("host")
    if url.host or not isinstance(socket_host, str) or not Path(socket_host).is_absolute():
        pytest.fail("Refusing a non-local PostgreSQL host; tests require a private Unix socket.")

    socket_dir = Path(socket_host).resolve()
    temp_root = Path(gettempdir()).resolve()
    if not socket_dir.is_relative_to(temp_root):
        pytest.fail("Refusing a PostgreSQL socket outside the system temporary directory.")
    if not (socket_dir / ".chatbot-disposable-pg-cluster").is_file():
        pytest.fail("Refusing a PostgreSQL socket without the temporary-cluster marker.")
    return url


@pytest.fixture(scope="module")
def postgres_resources():
    url = _validate_disposable_database_url()
    engine = create_engine(
        url,
        pool_pre_ping=True,
        pool_size=4,
        max_overflow=0,
        pool_timeout=5,
        connect_args={"connect_timeout": 5},
    )
    try:
        Base.metadata.create_all(engine)
        factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
        yield engine, factory
    finally:
        try:
            Base.metadata.drop_all(engine)
        finally:
            engine.dispose()


@pytest.fixture
def postgres_client(postgres_resources, monkeypatch: pytest.MonkeyPatch):
    _, factory = postgres_resources

    def override_database():
        with factory() as db:
            yield db

    monkeypatch.setattr(websocket_api, "SessionLocal", factory)
    app.dependency_overrides[deps.get_db] = override_database
    try:
        with TestClient(app) as client:
            yield client, factory
    finally:
        app.dependency_overrides.pop(deps.get_db, None)
        websocket_api.manager.connections.clear()


def _create_user_and_conversations(factory, count: int = 1):
    with factory() as db:
        user = User(email=f"pg-{uuid4().hex}@example.test", password_hash="test-only-hash")
        db.add(user)
        db.flush()
        conversations = [
            Conversation(user_id=user.id, title=f"PostgreSQL test {index}")
            for index in range(count)
        ]
        db.add_all(conversations)
        db.commit()
        return user.id, [conversation.id for conversation in conversations]


def _message_rows(factory, conversation_id):
    with factory() as db:
        return list(
            db.scalars(
                select(Message)
                .where(Message.conversation_id == conversation_id)
                .order_by(Message.created_at, Message.id)
            ).all()
        )


def test_same_conversation_lock_conflicts_and_other_conversation_proceeds(postgres_resources) -> None:
    _, factory = postgres_resources
    user_id, (first_conversation, second_conversation) = _create_user_and_conversations(factory, count=2)
    first = factory()
    contender = factory()
    independent = factory()
    try:
        first.begin()
        assert first.scalar(chat_service.conversation_turn_query(user_id, first_conversation)) is not None

        contender.begin()
        with pytest.raises(SQLAlchemyError) as conflict:
            contender.scalar(chat_service.conversation_turn_query(user_id, first_conversation))
        sqlstate = getattr(conflict.value.orig, "sqlstate", None)
        assert sqlstate == "55P03"
        assert chat_service.is_conversation_turn_conflict(conflict.value) is True
        contender.rollback()

        independent.begin()
        assert independent.scalar(chat_service.conversation_turn_query(user_id, second_conversation)) is not None
        independent.commit()
        first.commit()
    finally:
        first.close()
        contender.close()
        independent.close()


@pytest.mark.parametrize("completion", ["commit", "rollback"])
def test_conversation_lock_is_released_after_commit_or_rollback(postgres_resources, completion: str) -> None:
    _, factory = postgres_resources
    user_id, (conversation_id,) = _create_user_and_conversations(factory)
    first = factory()
    second = factory()
    try:
        first.begin()
        assert first.scalar(chat_service.conversation_turn_query(user_id, conversation_id)) is not None
        getattr(first, completion)()

        second.begin()
        assert second.scalar(chat_service.conversation_turn_query(user_id, conversation_id)) is not None
        second.rollback()
    finally:
        first.close()
        second.close()


def test_provider_failure_leaves_no_partial_turn_and_releases_lock(
    postgres_resources,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, factory = postgres_resources
    user_id, (conversation_id,) = _create_user_and_conversations(factory)

    def provider_failure(_history):
        raise AIProviderTimeoutError("test-only provider timeout")

    monkeypatch.setattr(chat_service, "generate_reply", provider_failure)
    with factory() as db:
        with pytest.raises(HTTPException) as failure:
            chat_service.create_chat_turn(db, user_id, conversation_id, "provider failure case")
        assert getattr(failure.value, "status_code", None) == 504

    assert _message_rows(factory, conversation_id) == []
    with factory() as db:
        assert db.scalar(chat_service.conversation_turn_query(user_id, conversation_id)) is not None
        db.rollback()


def test_database_timestamp_is_captured_after_lock_and_orders_turn_messages(
    postgres_resources,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, factory = postgres_resources
    user_id, (conversation_id,) = _create_user_and_conversations(factory)
    provider_started_at = []

    def provider_reply(_history):
        with factory() as clock_db:
            provider_started_at.append(clock_db.scalar(select(func.clock_timestamp())))
        return "PostgreSQL timestamp reply"

    monkeypatch.setattr(chat_service, "generate_reply", provider_reply)
    with factory() as db:
        turn = chat_service.create_chat_turn(db, user_id, conversation_id, "timestamp case")

    assert len(provider_started_at) == 1
    assert turn.user_message.created_at.tzinfo is not None
    assert turn.user_message.created_at <= provider_started_at[0]
    assert turn.assistant_message.created_at == turn.user_message.created_at + timedelta(microseconds=1)
    rows = _message_rows(factory, conversation_id)
    assert [message.role for message in rows] == ["user", "assistant"]
    assert len(rows) == 2
    assert rows[0].created_at == turn.user_message.created_at
    assert rows[1].created_at == turn.assistant_message.created_at


def test_postgresql_persistence_failure_rolls_back_message_pair(postgres_resources, monkeypatch) -> None:
    engine, factory = postgres_resources
    user_id, (conversation_id,) = _create_user_and_conversations(factory)
    suffix = uuid4().hex[:12]
    function_name = f"fail_assistant_{suffix}"
    trigger_name = f"reject_assistant_{suffix}"
    with engine.begin() as connection:
        connection.exec_driver_sql(
            f'''CREATE FUNCTION "{function_name}"() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN
                IF NEW.role = 'assistant' THEN
                    RAISE EXCEPTION 'isolated persistence failure' USING ERRCODE = '23514';
                END IF;
                RETURN NEW;
            END;
            $$'''
        )
        connection.exec_driver_sql(
            f'''CREATE TRIGGER "{trigger_name}" BEFORE INSERT ON messages
            FOR EACH ROW EXECUTE FUNCTION "{function_name}"()'''
        )

    monkeypatch.setattr(chat_service, "generate_reply", lambda _history: "Must not persist")
    try:
        with factory() as db:
            with pytest.raises(HTTPException) as failure:
                chat_service.create_chat_turn(db, user_id, conversation_id, "persistence failure case")
            assert getattr(failure.value, "status_code", None) == 503
    finally:
        with engine.begin() as connection:
            connection.exec_driver_sql(f'DROP TRIGGER IF EXISTS "{trigger_name}" ON messages')
            connection.exec_driver_sql(f'DROP FUNCTION IF EXISTS "{function_name}"()')

    assert _message_rows(factory, conversation_id) == []
    with factory() as db:
        assert db.scalar(chat_service.conversation_turn_query(user_id, conversation_id)) is not None
        db.rollback()


def test_real_postgresql_lock_conflict_maps_to_http_and_websocket_responses(
    postgres_client,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, factory = postgres_client
    email = f"api-{uuid4().hex}@example.com"
    registration = client.post(
        "/api/auth/register",
        json={"email": email, "password": "correct-horse-battery"},
    )
    assert registration.status_code == 202
    login = client.post(
        "/api/auth/login",
        json={
            "email": email,
            "password": "correct-horse-battery",
        },
    )
    assert login.status_code == 200
    token = login.json()["access_token"]
    user_id = UUID(login.json()["user"]["id"])
    conversation_response = client.post(
        "/api/conversations",
        headers={"Authorization": f"Bearer {token}"},
        json={"title": "Locked conversation"},
    )
    assert conversation_response.status_code == 201
    conversation_id = conversation_response.json()["id"]

    monkeypatch.setattr(
        chat_service,
        "generate_reply",
        lambda _history: pytest.fail("a rejected overlapping turn must not call the provider"),
    )
    conversation_uuid = UUID(conversation_id)
    holder = factory()
    try:
        holder.begin()
        assert holder.scalar(chat_service.conversation_turn_query(user_id, conversation_uuid)) is not None

        response = client.post(
            f"/api/conversations/{conversation_id}/messages",
            headers={"Authorization": f"Bearer {token}"},
            json={"content": "Concurrent HTTP turn"},
        )
        assert response.status_code == 409

        with client.websocket_connect(f"/api/conversations/{conversation_id}/live") as socket:
            socket.send_json({"type": "authenticate", "token": token})
            assert socket.receive_json()["type"] == "ready"
            socket.send_json({"type": "message", "content": "Concurrent WebSocket turn"})
            packet = socket.receive_json()
        assert packet["status"] == 409
        assert packet["detail"] == response.json()["detail"]
    finally:
        holder.rollback()
        holder.close()

    assert _message_rows(factory, conversation_uuid) == []
