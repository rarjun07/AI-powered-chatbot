from collections.abc import Iterator
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.api import conversations as conversations_api
from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.models.message import Message


@pytest.fixture
def client() -> Iterator[TestClient]:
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
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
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

    monkeypatch.setattr(conversations_api, "generate_reply", fake_reply)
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
        raise conversations_api.AIProviderTimeoutError("private provider detail")

    monkeypatch.setattr(conversations_api, "generate_reply", timeout)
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
        raise conversations_api.AIProviderRateLimitError("provider limit detail")

    monkeypatch.setattr(conversations_api, "generate_reply", provider_rate_limit)
    provider_limited = client.post(
        f"/api/conversations/{conversation_id}/messages",
        headers=headers,
        json={"content": "Try while provider is busy"},
    )
    assert provider_limited.status_code == 503
    assert provider_limited.headers["Retry-After"] == "5"
    assert "provider limit detail" not in provider_limited.text

    monkeypatch.setattr(
        conversations_api,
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
    monkeypatch.setattr(conversations_api, "generate_reply", lambda _: "A short answer")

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

    monkeypatch.setattr(conversations_api, "generate_reply", fake_reply)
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
