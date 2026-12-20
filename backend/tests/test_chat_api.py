from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import UUID

import jwt
from fastapi.testclient import TestClient
import pytest
from scripts import admin_provision
from sqlalchemy import create_engine, event, select
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import OperationalError, TimeoutError as SQLAlchemyTimeoutError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool
from starlette.websockets import WebSocketDisconnect

from app.core import auth_rate_limit, rate_limit, response_cache
from app.core.config import get_settings
from app.api import auth as auth_api
from app.api import websocket as websocket_api
from app.db.base import Base
from app.db.session import engine, get_db
from app.services import chat as chat_service
from app.services.ai import AIProviderRateLimitError, AIProviderTimeoutError
from app.main import app
from app.models.message import Message
from app.models.user import User


@pytest.fixture
def client() -> Iterator[TestClient]:
    auth_rate_limit._attempts_by_ip.clear()
    rate_limit._requests_by_user.clear()
    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    test_session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def override_database() -> Iterator[Session]:
        with test_session() as db:
            yield db

    app.dependency_overrides[get_db] = override_database
    app.state.testing_session_factory = test_session
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
    del app.state.testing_session_factory
    Base.metadata.drop_all(engine)
    engine.dispose()


def register(client: TestClient, email: str = "learner@example.com") -> str:
    registration = client.post(
        "/api/auth/register",
        json={"email": email, "password": "correct-horse-battery"},
    )
    assert registration.status_code == 202
    assert registration.json() == {
        "detail": "If an account can be created for this address, it is ready. Sign in to continue."
    }
    login = client.post(
        "/api/auth/login",
        json={"email": email, "password": "correct-horse-battery"},
    )
    assert login.status_code == 200
    assert "password_hash" not in login.json()["user"]
    return login.json()["access_token"]


def create_conversation(client: TestClient, token: str) -> str:
    response = client.post(
        "/api/conversations",
        headers={"Authorization": f"Bearer {token}"},
        json={"title": "API journey"},
    )
    assert response.status_code == 201
    return response.json()["id"]


def track_websocket_sessions(monkeypatch: pytest.MonkeyPatch) -> list[object]:
    session_factory = app.state.testing_session_factory
    tracked_sessions: list[object] = []

    class TrackedSession:
        def __init__(self) -> None:
            self.session = session_factory()
            self.closed = False

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc_value, traceback) -> None:
            self.close()

        def __getattr__(self, name: str):
            return getattr(self.session, name)

        def close(self) -> None:
            self.closed = True
            self.session.close()

    def create_tracked_session() -> TrackedSession:
        session = TrackedSession()
        tracked_sessions.append(session)
        return session

    monkeypatch.setattr(websocket_api, "SessionLocal", create_tracked_session)
    return tracked_sessions


def test_health_stays_live_when_database_is_unavailable(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def unavailable_database():
        raise OperationalError("SELECT 1", {}, RuntimeError("private database details"))

    monkeypatch.setattr(engine, "begin", unavailable_database)

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    registration = client.post(
        "/api/auth/register",
        json={"email": "health-check@example.com", "password": "correct-horse-battery"},
    )
    assert registration.status_code == 202


def test_registration_response_does_not_reveal_existing_email(client: TestClient) -> None:
    first_account = client.post(
        "/api/auth/register",
        json={"email": "existing@example.com", "password": "correct-horse-battery"},
    )
    new_address = client.post(
        "/api/auth/register",
        json={"email": "new-address@example.com", "password": "correct-horse-battery"},
    )
    duplicate_address = client.post(
        "/api/auth/register",
        json={"email": "existing@example.com", "password": "different-correct-password"},
    )

    expected = {
        "detail": "If an account can be created for this address, it is ready. Sign in to continue."
    }
    assert first_account.status_code == new_address.status_code == duplicate_address.status_code == 202
    assert first_account.json() == new_address.json() == duplicate_address.json() == expected

    original_password = client.post(
        "/api/auth/login",
        json={"email": "existing@example.com", "password": "correct-horse-battery"},
    )
    attempted_password = client.post(
        "/api/auth/login",
        json={"email": "existing@example.com", "password": "different-correct-password"},
    )
    assert original_password.status_code == 200
    assert attempted_password.status_code == 401


def test_unknown_login_uses_dummy_hash_and_matches_wrong_password_response(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    register(client, "known-account@example.com")
    verified_hashes: list[str] = []
    original_verify = auth_api.verify_password

    def track_verification(password: str, password_hash: str) -> bool:
        verified_hashes.append(password_hash)
        return original_verify(password, password_hash)

    monkeypatch.setattr(auth_api, "verify_password", track_verification)
    unknown_account = client.post(
        "/api/auth/login",
        json={"email": "unknown-account@example.com", "password": "wrong-password"},
    )
    wrong_password = client.post(
        "/api/auth/login",
        json={"email": "known-account@example.com", "password": "wrong-password"},
    )

    assert verified_hashes[0] == auth_api._DUMMY_PASSWORD_HASH
    assert verified_hashes[1] != auth_api._DUMMY_PASSWORD_HASH
    assert unknown_account.status_code == wrong_password.status_code == 401
    assert unknown_account.json() == wrong_password.json() == {
        "detail": "Email or password is incorrect."
    }
    assert unknown_account.headers["www-authenticate"] == wrong_password.headers["www-authenticate"] == "Bearer"


def test_readiness_returns_success_when_database_check_succeeds(client: TestClient) -> None:
    response = client.get("/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_readiness_returns_generic_unavailable_response_on_database_error(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def unavailable_database():
        raise OperationalError("SELECT 1", {}, RuntimeError("private database details"))

    monkeypatch.setattr(engine, "begin", unavailable_database)

    response = client.get("/ready")

    assert response.status_code == 503
    assert response.json() == {"status": "not_ready"}
    assert "private database details" not in response.text


def test_readiness_releases_database_connection(client: TestClient) -> None:
    checkouts: list[object] = []
    checkins: list[object] = []

    def record_checkout(dbapi_connection, connection_record, connection_proxy) -> None:
        checkouts.append(connection_record)

    def record_checkin(dbapi_connection, connection_record) -> None:
        checkins.append(connection_record)

    event.listen(engine, "checkout", record_checkout)
    event.listen(engine, "checkin", record_checkin)
    try:
        response = client.get("/ready")
    finally:
        event.remove(engine, "checkout", record_checkout)
        event.remove(engine, "checkin", record_checkin)

    assert response.status_code == 200
    assert len(checkouts) == 1
    assert checkins == checkouts


def test_database_pool_timeout_returns_generic_api_error(
    client: TestClient,
) -> None:
    token = register(client, "pool-timeout@example.com")

    def exhausted_pool():
        raise SQLAlchemyTimeoutError("internal pool details")

    app.dependency_overrides[get_db] = exhausted_pool
    response = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 503
    assert response.json() == {
        "detail": "The database is temporarily unavailable. Please try again."
    }
    assert "internal pool details" not in response.text


def test_authenticated_chat_persists_turns_and_pages_history(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    token = register(client)
    conversation_id = create_conversation(client, token)
    model_inputs: list[list[dict[str, str]]] = []

    def fake_reply(history: list[dict[str, str]]) -> str:
        model_inputs.append(history)
        return f"Assistant reply {len(model_inputs)}"

    monkeypatch.setattr(chat_service, "generate_reply", fake_reply)
    headers = {"Authorization": f"Bearer {token}"}

    first = client.post(
        f"/api/conversations/{conversation_id}/messages",
        headers=headers,
        json={"content": "First question"},
    )
    second = client.post(
        f"/api/conversations/{conversation_id}/messages",
        headers=headers,
        json={"content": "Follow-up question"},
    )

    assert first.status_code == second.status_code == 200
    assert first.json()["assistant_message"]["content"] == "Assistant reply 1"
    assert second.json()["user_message"]["content"] == "Follow-up question"
    assert [item["role"] for item in model_inputs[1]] == ["developer", "user", "assistant", "user"]

    full_history = client.get(f"/api/conversations/{conversation_id}", headers=headers)
    assert full_history.status_code == 200
    body = full_history.json()
    assert [message["role"] for message in body["messages"]] == ["user", "assistant", "user", "assistant"]
    assert body["has_more_messages"] is False

    latest_page = client.get(
        f"/api/conversations/{conversation_id}?message_limit=2",
        headers=headers,
    )
    assert [message["content"] for message in latest_page.json()["messages"]] == [
        "Follow-up question",
        "Assistant reply 2",
    ]
    assert latest_page.json()["has_more_messages"] is True

    older_page = client.get(
        f"/api/conversations/{conversation_id}?message_limit=2&message_offset=2",
        headers=headers,
    )
    assert [message["content"] for message in older_page.json()["messages"]] == [
        "First question",
        "Assistant reply 1",
    ]
    assert older_page.json()["has_more_messages"] is False


def test_auth_and_conversation_ownership_are_enforced(client: TestClient) -> None:
    first_token = register(client)
    conversation_id = create_conversation(client, first_token)

    assert client.get("/api/conversations").status_code == 401

    login = client.post(
        "/api/auth/login",
        json={"email": "learner@example.com", "password": "correct-horse-battery"},
    )
    assert login.status_code == 200
    assert client.post(
        "/api/auth/login",
        json={"email": "learner@example.com", "password": "incorrect"},
    ).status_code == 401
    assert client.post(
        "/api/auth/register",
        json={"email": "learner@example.com", "password": "correct-horse-battery"},
    ).status_code == 202

    own_conversations = client.get(
        "/api/conversations",
        headers={"Authorization": f"Bearer {first_token}"},
    )
    assert [item["id"] for item in own_conversations.json()] == [conversation_id]

    second_token = register(client, "another@example.com")
    response = client.get(
        f"/api/conversations/{conversation_id}",
        headers={"Authorization": f"Bearer {second_token}"},
    )
    assert response.status_code == 404


def test_provider_failures_do_not_store_partial_turns(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    token = register(client)
    conversation_id = create_conversation(client, token)
    headers = {"Authorization": f"Bearer {token}"}

    def timeout(_: list[dict[str, str]]) -> str:
        raise AIProviderTimeoutError("private provider detail")

    monkeypatch.setattr(chat_service, "generate_reply", timeout)
    response = client.post(
        f"/api/conversations/{conversation_id}/messages",
        headers=headers,
        json={"content": "This should not be saved"},
    )
    assert response.status_code == 504
    assert "private provider detail" not in response.text

    history = client.get(f"/api/conversations/{conversation_id}", headers=headers)
    assert history.json()["messages"] == []

    def provider_rate_limit(_: list[dict[str, str]]) -> str:
        raise AIProviderRateLimitError("provider limit detail")

    monkeypatch.setattr(chat_service, "generate_reply", provider_rate_limit)
    provider_limited = client.post(
        f"/api/conversations/{conversation_id}/messages",
        headers=headers,
        json={"content": "Try while provider is busy"},
    )
    assert provider_limited.status_code == 503
    assert provider_limited.headers["Retry-After"] == "5"
    assert "provider limit detail" not in provider_limited.text

    monkeypatch.setattr(
        chat_service,
        "get_settings",
        lambda: SimpleNamespace(openai_api_key=""),
    )
    missing_key = client.post(
        f"/api/conversations/{conversation_id}/messages",
        headers=headers,
        json={"content": "Try without a key"},
    )
    assert missing_key.status_code == 503
    assert client.get(f"/api/conversations/{conversation_id}", headers=headers).json()["messages"] == []


def test_database_persistence_failure_rolls_back_both_turn_messages(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    token = register(client, "persistence-error@example.com")
    conversation_id = create_conversation(client, token)
    monkeypatch.setattr(chat_service, "generate_reply", lambda _: "Generated but not persisted")
    original_commit = Session.commit

    def fail_turn_commit(session: Session) -> None:
        if any(isinstance(item, Message) for item in session.new):
            raise OperationalError("INSERT messages", {}, RuntimeError("private persistence detail"))
        original_commit(session)

    with monkeypatch.context() as patch_context:
        patch_context.setattr(Session, "commit", fail_turn_commit)
        response = client.post(
            f"/api/conversations/{conversation_id}/messages",
            headers={"Authorization": f"Bearer {token}"},
            json={"content": "Persist atomically"},
        )

    assert response.status_code == 503
    assert "private persistence detail" not in response.text
    history = client.get(
        f"/api/conversations/{conversation_id}",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert history.status_code == 200
    assert history.json()["messages"] == []


def test_turn_lock_is_conversation_scoped_and_nonblocking_in_postgresql() -> None:
    user_id = UUID("00000000-0000-0000-0000-000000000001")
    first_conversation_id = UUID("00000000-0000-0000-0000-000000000002")
    second_conversation_id = UUID("00000000-0000-0000-0000-000000000003")
    first_query = chat_service.conversation_turn_query(user_id, first_conversation_id)
    second_query = chat_service.conversation_turn_query(user_id, second_conversation_id)

    first_sql = str(first_query.compile(dialect=postgresql.dialect()))
    second_sql = str(second_query.compile(dialect=postgresql.dialect()))

    assert "FOR UPDATE OF conversations NOWAIT" in first_sql
    assert "FOR UPDATE OF conversations NOWAIT" in second_sql
    assert first_query.compile().params["id_1"] == first_conversation_id
    assert second_query.compile().params["id_1"] == second_conversation_id


def test_postgresql_lock_conflict_is_recognized_without_driver_details() -> None:
    class LockNotAvailable:
        sqlstate = "55P03"

    conflict = OperationalError("SELECT conversation", {}, LockNotAvailable())
    unrelated = OperationalError("SELECT conversation", {}, RuntimeError("unrelated"))

    assert chat_service.is_conversation_turn_conflict(conflict) is True
    assert chat_service.is_conversation_turn_conflict(unrelated) is False


def test_overlapping_turn_conflict_is_reported_over_http_and_websocket(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    token = register(client, "turn-conflict@example.com")
    conversation_id = create_conversation(client, token)
    original_scalar = Session.scalar

    class LockNotAvailable:
        sqlstate = "55P03"

    def conflict_on_locked_conversation(session: Session, statement, *args, **kwargs):
        if getattr(statement, "_for_update_arg", None) is not None:
            raise OperationalError("SELECT conversation", {}, LockNotAvailable())
        return original_scalar(session, statement, *args, **kwargs)

    monkeypatch.setattr(Session, "scalar", conflict_on_locked_conversation)
    monkeypatch.setattr(
        chat_service,
        "generate_reply",
        lambda _: pytest.fail("a conflicting turn must not call the provider"),
    )

    response = client.post(
        f"/api/conversations/{conversation_id}/messages",
        headers={"Authorization": f"Bearer {token}"},
        json={"content": "Overlapping HTTP turn"},
    )
    assert response.status_code == 409
    assert response.json() == {
        "detail": "A turn is already in progress for this conversation. Please try again."
    }

    track_websocket_sessions(monkeypatch)
    path = f"/api/conversations/{conversation_id}/live"
    with client.websocket_connect(path) as socket:
        socket.send_json({"type": "authenticate", "token": token})
        assert socket.receive_json() == {"type": "ready", "conversation_id": conversation_id}
        socket.send_json({"type": "message", "content": "Overlapping WebSocket turn"})
        packet = socket.receive_json()

    assert packet == {
        "type": "error",
        "status": 409,
        "detail": "A turn is already in progress for this conversation. Please try again.",
        "retry_after": None,
    }
    history = client.get(
        f"/api/conversations/{conversation_id}",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert history.status_code == 200
    assert history.json()["messages"] == []


def test_chat_rate_limit_returns_retry_after(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    token = register(client)
    conversation_id = create_conversation(client, token)
    headers = {"Authorization": f"Bearer {token}"}
    monkeypatch.setattr(chat_service, "generate_reply", lambda _: "A short answer")

    for number in range(10):
        response = client.post(
            f"/api/conversations/{conversation_id}/messages",
            headers=headers,
            json={"content": f"Question {number}"},
        )
        assert response.status_code == 200

    limited = client.post(
        f"/api/conversations/{conversation_id}/messages",
        headers=headers,
        json={"content": "One more question"},
    )
    assert limited.status_code == 429
    assert int(limited.headers["Retry-After"]) > 0



def test_websocket_authenticates_and_broadcasts_turns_to_connected_clients(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    token = register(client)
    conversation_id = create_conversation(client, token)
    tracked_sessions = track_websocket_sessions(monkeypatch)
    monkeypatch.setattr(chat_service, "generate_reply", lambda _: "Live reply")
    path = f"/api/conversations/{conversation_id}/live"

    with client.websocket_connect(path) as first, client.websocket_connect(path) as second:
        for socket in (first, second):
            socket.send_json({"type": "authenticate", "token": token})
            assert socket.receive_json()["type"] == "ready"

        request_id = "d8e3bcd2-9cde-4922-bc50-36efc1987876"
        first.send_json({"type": "message", "request_id": request_id, "content": "Hello over a socket"})
        events = [first.receive_json(), second.receive_json()]

    assert all(event["type"] == "message" for event in events)
    assert all(event["request_id"] == request_id for event in events)
    assert all(event["data"]["user_message"]["content"] == "Hello over a socket" for event in events)
    assert all(event["data"]["assistant_message"]["content"] == "Live reply" for event in events)
    assert len(tracked_sessions) == 3
    assert all(session.closed for session in tracked_sessions)
    history = client.get(
        f"/api/conversations/{conversation_id}",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert [item["role"] for item in history.json()["messages"]] == ["user", "assistant"]


def test_websocket_rejects_invalid_tokens_and_foreign_conversations(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first_token = register(client)
    conversation_id = create_conversation(client, first_token)
    second_token = register(client, "socket-other@example.com")
    track_websocket_sessions(monkeypatch)
    path = f"/api/conversations/{conversation_id}/live"

    for token, expected_code in (("invalid-token", 4401), (second_token, 4403)):
        with client.websocket_connect(path) as socket:
            socket.send_json({"type": "authenticate", "token": token})
            with pytest.raises(WebSocketDisconnect) as closed:
                socket.receive_json()
            assert getattr(closed.value, "code", None) == expected_code

    with client.websocket_connect(path) as socket:
        socket.send_json({"type": "message", "content": "Authentication was omitted."})
        with pytest.raises(WebSocketDisconnect) as closed:
            socket.receive_json()
        assert getattr(closed.value, "code", None) == 4401


def test_websocket_handshake_database_failure_closes_safely_and_releases_session(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    token = register(client)
    conversation_id = create_conversation(client, token)
    tracked_sessions = track_websocket_sessions(monkeypatch)

    def fail_user_lookup(token: str, db: Session):
        raise OperationalError("SELECT users", {}, RuntimeError("private database details"))

    monkeypatch.setattr(websocket_api, "get_user_from_token", fail_user_lookup)
    path = f"/api/conversations/{conversation_id}/live"

    with client.websocket_connect(path) as socket:
        socket.send_json({"type": "authenticate", "token": token})
        with pytest.raises(WebSocketDisconnect) as closed:
            socket.receive_json()

    assert getattr(closed.value, "code", None) == 1013
    assert getattr(closed.value, "reason", "") == "Database temporarily unavailable."
    assert len(tracked_sessions) == 1
    assert tracked_sessions[0].closed is True
    assert "private database details" not in getattr(closed.value, "reason", "")


def test_websocket_message_database_failure_is_generic_and_releases_session(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    token = register(client)
    conversation_id = create_conversation(client, token)
    tracked_sessions = track_websocket_sessions(monkeypatch)

    def fail_chat_turn(db: Session, user_id, requested_conversation_id, content: str):
        raise OperationalError("SELECT messages", {}, RuntimeError("private database details"))

    monkeypatch.setattr(websocket_api, "create_chat_turn", fail_chat_turn)
    path = f"/api/conversations/{conversation_id}/live"

    with client.websocket_connect(path) as socket:
        socket.send_json({"type": "authenticate", "token": token})
        assert socket.receive_json() == {"type": "ready", "conversation_id": conversation_id}
        socket.send_json({"type": "message", "content": "Hello"})
        packet = socket.receive_json()

    assert packet == {
        "type": "error",
        "status": 503,
        "detail": "The database is temporarily unavailable.",
    }
    assert "private database details" not in str(packet)
    assert len(tracked_sessions) == 2
    assert all(session.closed for session in tracked_sessions)


def test_blank_and_oversized_messages_are_rejected_before_provider_call(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    token = register(client)
    conversation_id = create_conversation(client, token)
    headers = {"Authorization": f"Bearer {token}"}
    called = False

    def fake_reply(_: list[dict[str, str]]) -> str:
        nonlocal called
        called = True
        return "should not run"

    monkeypatch.setattr(chat_service, "generate_reply", fake_reply)
    blank = client.post(
        f"/api/conversations/{conversation_id}/messages",
        headers=headers,
        json={"content": "   "},
    )
    oversized = client.post(
        f"/api/conversations/{conversation_id}/messages",
        headers=headers,
        json={"content": "x" * 12001},
    )

    assert blank.status_code == oversized.status_code == 422
    assert called is False


def test_preferences_categories_and_ratings_are_persisted_with_ownership(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    token = register(client)
    headers = {"Authorization": f"Bearer {token}"}
    defaults = client.get("/api/preferences", headers=headers)
    assert defaults.status_code == 200
    assert defaults.json()["preferred_chatbot_name"] == "Nova"
    assert defaults.json()["theme_mode"] == "light"

    saved_preferences = client.put(
        "/api/preferences",
        headers=headers,
        json={"preferred_chatbot_name": "Orbit", "theme_mode": "dark"},
    )
    assert saved_preferences.status_code == 200
    assert saved_preferences.json()["preferred_chatbot_name"] == "Orbit"
    assert saved_preferences.json()["theme_mode"] == "dark"

    created = client.post(
        "/api/conversations",
        headers=headers,
        json={"title": "Work notes", "category": "professional"},
    )
    conversation_id = created.json()["id"]
    assert created.status_code == 201
    monkeypatch.setattr(chat_service, "generate_reply", lambda _: "A professional answer")
    turn = client.post(
        f"/api/conversations/{conversation_id}/messages",
        headers=headers,
        json={"content": "Review this note"},
    )
    assert turn.status_code == 200
    assistant_id = turn.json()["assistant_message"]["id"]

    rated = client.put(
        f"/api/conversations/{conversation_id}/messages/{assistant_id}/feedback",
        headers=headers,
        json={"rating": 5, "feedback": "Clear and useful"},
    )
    assert rated.status_code == 200
    assert rated.json()["rating"] == 5
    assert rated.json()["feedback"] == "Clear and useful"
    detail = client.get(f"/api/conversations/{conversation_id}", headers=headers).json()
    assert detail["category"] == "professional"
    assert detail["messages"][1]["rating"] == 5

    another_token = register(client, "other-learner@example.com")
    unauthorized_rating = client.put(
        f"/api/conversations/{conversation_id}/messages/{assistant_id}/feedback",
        headers={"Authorization": f"Bearer {another_token}"},
        json={"rating": 4},
    )
    assert unauthorized_rating.status_code == 404
    assert client.put(
        f"/api/conversations/{conversation_id}/messages/{assistant_id}/feedback",
        headers=headers,
        json={"rating": 6},
    ).status_code == 422


def test_response_cache_is_scoped_and_metrics_are_saved(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    response_cache.response_cache._entries.clear()
    token = register(client)
    first_id = create_conversation(client, token)
    second_id = client.post(
        "/api/conversations",
        headers={"Authorization": f"Bearer {token}"},
        json={"title": "A second chat", "category": "casual"},
    ).json()["id"]
    calls = 0

    def fake_reply(_: list[dict[str, str]]) -> str:
        nonlocal calls
        calls += 1
        return "Cached result"

    monkeypatch.setattr(chat_service, "generate_reply", fake_reply)
    headers = {"Authorization": f"Bearer {token}"}
    for conversation_id in (first_id, second_id):
        response = client.post(
            f"/api/conversations/{conversation_id}/messages",
            headers=headers,
            json={"content": "Same initial question"},
        )
        assert response.status_code == 200

    another_token = register(client, "cache-isolation@example.com")
    another_conversation = create_conversation(client, another_token)
    isolated = client.post(
        f"/api/conversations/{another_conversation}/messages",
        headers={"Authorization": f"Bearer {another_token}"},
        json={"content": "Same initial question"},
    )
    assert isolated.status_code == 200
    assert calls == 2
    with app.state.testing_session_factory() as db:
        assistant_messages = db.query(Message).filter(Message.role == "assistant").all()
        assert len(assistant_messages) == 3
        assert sorted(message.served_from_cache for message in assistant_messages) == [False, False, True]
        assert all(message.response_time_ms is not None for message in assistant_messages)


def test_admin_analytics_requires_explicit_grant_and_is_aggregate_only(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ADMIN_EMAILS", "admin@example.com")
    admin_token = register(client, "admin@example.com")
    learner_token = register(client, "ordinary@example.com")
    admin_headers = {"Authorization": f"Bearer {admin_token}"}
    learner_headers = {"Authorization": f"Bearer {learner_token}"}
    assert client.get("/api/auth/me", headers=admin_headers).json()["is_admin"] is False
    assert client.get("/api/auth/me", headers=learner_headers).json()["is_admin"] is False
    assert client.get("/api/admin/analytics", headers=admin_headers).status_code == 403
    with app.state.testing_session_factory() as db:
        assert admin_provision.set_admin_status(db, "admin@example.com", enabled=True) is True
    assert client.get("/api/auth/me", headers=admin_headers).json()["is_admin"] is True

    conversation_id = create_conversation(client, learner_token)
    monkeypatch.setattr(chat_service, "generate_reply", lambda _: "Private answer content")
    message = client.post(
        f"/api/conversations/{conversation_id}/messages",
        headers=learner_headers,
        json={"content": "Private question content"},
    )
    assert message.status_code == 200
    assistant_id = message.json()["assistant_message"]["id"]
    client.put(
        f"/api/conversations/{conversation_id}/messages/{assistant_id}/feedback",
        headers=learner_headers,
        json={"rating": 4},
    )

    analytics = client.get("/api/admin/analytics?days=7", headers=admin_headers)
    assert analytics.status_code == 200
    result = analytics.json()
    assert result["total_users"] == 2
    assert result["total_conversations"] == 1
    assert result["messages_in_period"] == 2
    assert result["active_users"] == 1
    assert result["rated_responses"] == 1
    assert result["average_rating"] == 4.0
    assert len(result["daily_usage"]) == 7
    assert "Private question content" not in analytics.text
    assert "Private answer content" not in analytics.text

    assert client.get("/api/admin/analytics", headers=learner_headers).status_code == 403
    assert client.get("/api/admin/analytics").status_code == 401
    assert client.get("/api/admin/analytics?days=6", headers=admin_headers).status_code == 422


def test_public_registration_cannot_claim_admin_in_payload_or_by_email(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ADMIN_EMAILS", "listed@example.com")
    response = client.post(
        "/api/auth/register",
        json={
            "email": "listed@example.com",
            "password": "correct-horse-battery",
            "is_admin": True,
            "admin_granted": True,
        },
    )
    assert response.status_code == 202
    assert response.json() == {
        "detail": "If an account can be created for this address, it is ready. Sign in to continue."
    }
    login = client.post(
        "/api/auth/login",
        json={"email": "listed@example.com", "password": "correct-horse-battery"},
    )
    assert login.status_code == 200
    token = login.json()["access_token"]
    assert client.get(
        "/api/admin/analytics",
        headers={"Authorization": f"Bearer {token}"},
    ).status_code == 403
    assert client.post("/api/admin/provision", json={"email": "listed@example.com"}).status_code == 404


def test_admin_provisioning_cli_successfully_grants_with_exact_confirmation(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    token = register(client, "grant-admin@example.com")
    monkeypatch.setattr(admin_provision, "SessionLocal", app.state.testing_session_factory)
    prompts: list[str] = []

    def confirm(prompt: str) -> str:
        prompts.append(prompt)
        return "GRANT grant-admin@example.com"

    monkeypatch.setattr("builtins.input", confirm)
    assert admin_provision.main(["grant", "grant-admin@example.com"]) == 0
    assert prompts == ["Type 'GRANT grant-admin@example.com' to continue: "]
    assert capsys.readouterr().out.strip() == "grant-admin@example.com updated (admin)."
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"}).json()["is_admin"] is True

    with app.state.testing_session_factory() as db:
        user = db.scalar(select(User).where(User.email == "grant-admin@example.com"))
        assert user is not None and user.admin_granted is True


def test_admin_provisioning_cli_revokes_and_fresh_login_loses_access(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    token = register(client, "revoke-admin@example.com")
    monkeypatch.setattr(admin_provision, "SessionLocal", app.state.testing_session_factory)
    with app.state.testing_session_factory() as db:
        assert admin_provision.set_admin_status(db, "revoke-admin@example.com", enabled=True) is True

    original_headers = {"Authorization": f"Bearer {token}"}
    assert client.get("/api/admin/analytics", headers=original_headers).status_code == 200
    prompts: list[str] = []

    def confirm(prompt: str) -> str:
        prompts.append(prompt)
        return "REVOKE revoke-admin@example.com"

    monkeypatch.setattr("builtins.input", confirm)
    assert admin_provision.main(["revoke", "revoke-admin@example.com"]) == 0
    assert prompts == ["Type 'REVOKE revoke-admin@example.com' to continue: "]
    assert capsys.readouterr().out.strip() == "revoke-admin@example.com updated (non-admin)."

    fresh_login = client.post(
        "/api/auth/login",
        json={"email": "revoke-admin@example.com", "password": "correct-horse-battery"},
    )
    assert fresh_login.status_code == 200
    fresh_token = fresh_login.json()["access_token"]
    fresh_headers = {"Authorization": f"Bearer {fresh_token}"}
    assert client.get("/api/auth/me", headers=fresh_headers).json()["is_admin"] is False
    assert client.get("/api/admin/analytics", headers=fresh_headers).status_code == 403
    with app.state.testing_session_factory() as db:
        user = db.scalar(select(User).where(User.email == "revoke-admin@example.com"))
        assert user is not None and user.admin_granted is False


def test_admin_provisioning_cli_rejects_wrong_confirmation_and_unknown_account(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    token = register(client, "not-granted@example.com")
    monkeypatch.setattr(admin_provision, "SessionLocal", app.state.testing_session_factory)
    monkeypatch.setattr("builtins.input", lambda _: "wrong confirmation")
    assert admin_provision.main(["grant", "not-granted@example.com"]) == 1
    assert capsys.readouterr().out.strip() == "Confirmation did not match; no changes were made."
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"}).json()["is_admin"] is False
    with app.state.testing_session_factory() as db:
        user = db.scalar(select(User).where(User.email == "not-granted@example.com"))
        assert user is not None and user.admin_granted is False

    monkeypatch.setattr("builtins.input", lambda _: "GRANT missing@example.com")
    assert admin_provision.main(["grant", "missing@example.com"]) == 1
    assert capsys.readouterr().out.strip() == (
        "No account exists for that email. The CLI does not create accounts."
    )
    with app.state.testing_session_factory() as db:
        assert db.scalar(select(User).where(User.email == "missing@example.com")) is None


def test_admin_jwt_role_claim_is_ignored_and_invalid_signature_is_rejected(
    client: TestClient,
) -> None:
    token = register(client, "jwt-claim@example.com")
    user = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"}).json()
    now = datetime.now(timezone.utc)
    role_claim_token = jwt.encode(
        {
            "sub": user["id"],
            "is_admin": True,
            "iat": now,
            "exp": now + timedelta(minutes=5),
        },
        get_settings().jwt_secret_key,
        algorithm=get_settings().jwt_algorithm,
    )
    assert client.get(
        "/api/admin/analytics",
        headers={"Authorization": f"Bearer {role_claim_token}"},
    ).status_code == 403

    invalid_signature_token = jwt.encode(
        {
            "sub": user["id"],
            "is_admin": True,
            "iat": now,
            "exp": now + timedelta(minutes=5),
        },
        "invalid-test-signing-key-with-sufficient-length-0000",
        algorithm=get_settings().jwt_algorithm,
    )
    assert client.get(
        "/api/admin/analytics",
        headers={"Authorization": f"Bearer {invalid_signature_token}"},
    ).status_code == 401


def test_authentication_attempts_are_rate_limited(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    auth_rate_limit._attempts_by_ip.clear()
    monkeypatch.setattr(
        auth_rate_limit,
        "get_settings",
        lambda: SimpleNamespace(auth_rate_limit_per_minute=2),
    )
    payload = {"email": "missing@example.com", "password": "invalid-password"}
    assert client.post("/api/auth/login", json=payload).status_code == 401
    assert client.post("/api/auth/login", json=payload).status_code == 401
    limited = client.post("/api/auth/login", json=payload)
    assert limited.status_code == 429
    assert int(limited.headers["Retry-After"]) > 0
