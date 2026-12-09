from collections.abc import Iterator
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool
from starlette.websockets import WebSocketDisconnect

from app.core import auth_rate_limit, rate_limit, response_cache
from app.api import websocket as websocket_api
from app.db.base import Base
from app.db.session import get_db
from app.services import chat as chat_service
from app.services.ai import AIProviderRateLimitError, AIProviderTimeoutError
from app.main import app
from app.models.message import Message
from app.models import user as user_model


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
    response = client.post(
        "/api/auth/register",
        json={"email": email, "password": "correct-horse-battery"},
    )
    assert response.status_code == 201
    body = response.json()
    assert "password_hash" not in body["user"]
    return body["access_token"]


def create_conversation(client: TestClient, token: str) -> str:
    response = client.post(
        "/api/conversations",
        headers={"Authorization": f"Bearer {token}"},
        json={"title": "API journey"},
    )
    assert response.status_code == 201
    return response.json()["id"]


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
    ).status_code == 409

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
    test_session = app.state.testing_session_factory
    monkeypatch.setattr(websocket_api, "SessionLocal", test_session)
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
    test_session = app.state.testing_session_factory
    monkeypatch.setattr(websocket_api, "SessionLocal", test_session)
    path = f"/api/conversations/{conversation_id}/live"

    for token, expected_code in (("invalid-token", 4401), (second_token, 4403)):
        with client.websocket_connect(path) as socket:
            socket.send_json({"type": "authenticate", "token": token})
            with pytest.raises(WebSocketDisconnect) as closed:
                socket.receive_json()
            assert getattr(closed.value, "code", None) == expected_code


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


def test_admin_analytics_is_allowlisted_and_aggregate_only(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        user_model,
        "get_settings",
        lambda: SimpleNamespace(admin_email_set={"admin@example.com"}),
    )
    admin_token = register(client, "admin@example.com")
    learner_token = register(client, "ordinary@example.com")
    admin_headers = {"Authorization": f"Bearer {admin_token}"}
    learner_headers = {"Authorization": f"Bearer {learner_token}"}
    assert client.get("/api/auth/me", headers=admin_headers).json()["is_admin"] is True
    assert client.get("/api/auth/me", headers=learner_headers).json()["is_admin"] is False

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
    assert client.get("/api/admin/analytics?days=6", headers=admin_headers).status_code == 422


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
