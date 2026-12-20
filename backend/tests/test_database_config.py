import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import ValidationError
from sqlalchemy.engine import make_url

from app.core.config import Settings
from app.db import session as database_session


def settings_for(database_url: str = "sqlite+pysqlite:///:memory:", **overrides: object) -> Settings:
    return Settings(
        _env_file=None,
        database_url=database_url,
        jwt_secret_key="test-only-secret-key-that-is-long-enough-123456",
        **overrides,
    )


def test_database_pool_settings_have_bounded_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    for variable in (
        "DATABASE_POOL_SIZE",
        "DATABASE_MAX_OVERFLOW",
        "DATABASE_POOL_TIMEOUT_SECONDS",
        "DATABASE_CONNECT_TIMEOUT_SECONDS",
    ):
        monkeypatch.delenv(variable, raising=False)
    settings = settings_for()

    assert settings.database_pool_size == 3
    assert settings.database_max_overflow == 2
    assert settings.database_pool_timeout_seconds == 5
    assert settings.database_connect_timeout_seconds == 5


def test_default_database_url_targets_host_published_port(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    settings = Settings(
        _env_file=None,
        jwt_secret_key="test-only-secret-key-that-is-long-enough-123456",
    )

    url = make_url(settings.database_url)

    assert url.get_backend_name() == "postgresql"
    assert url.host == "localhost"
    assert url.port == 5433
    assert url.password is None


def test_environment_database_url_can_select_compose_service_address(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://db:5432/chatbot")
    settings = Settings(
        _env_file=None,
        jwt_secret_key="test-only-secret-key-that-is-long-enough-123456",
    )

    url = make_url(settings.database_url)

    assert url.host == "db"
    assert url.port == 5432


@pytest.mark.parametrize("example_path", [".env.example", "backend/.env.example"])
def test_local_environment_examples_use_host_published_port(example_path: str) -> None:
    repository_root = Path(__file__).resolve().parents[2]
    lines = (repository_root / example_path).read_text(encoding="utf-8").splitlines()
    database_url = next(line.partition("=")[2] for line in lines if line.startswith("DATABASE_URL="))
    compose_password = next(line.partition("=")[2] for line in lines if line.startswith("POSTGRES_PASSWORD="))

    url = make_url(database_url)

    assert url.host == "localhost"
    assert url.port == 5433
    assert url.password == "replace_with_the_same_url_safe_password"
    assert compose_password == ""


def test_compose_requires_an_explicit_password_and_loopback_binding() -> None:
    repository_root = Path(__file__).resolve().parents[2]
    compose = (repository_root / "docker-compose.yml").read_text(encoding="utf-8")

    assert "${POSTGRES_PASSWORD:?" in compose
    assert '"127.0.0.1:5433:5432"' in compose
    assert "chatbot_dev" not in compose


def test_gitignore_covers_environment_variants_but_allows_examples() -> None:
    repository_root = Path(__file__).resolve().parents[2]

    def is_ignored(path: str) -> bool:
        result = subprocess.run(
            ["git", "check-ignore", "--no-index", "-q", path],
            cwd=repository_root,
            check=False,
        )
        return result.returncode == 0

    for environment_file in (
        ".env",
        ".env.local",
        ".env.production",
        "backend/.env.production",
        "frontend/.env.local",
    ):
        assert is_ignored(environment_file)
    for example_file in (".env.example", "backend/.env.example", "frontend/.env.example"):
        assert not is_ignored(example_file)


@pytest.mark.parametrize(
    ("setting", "value"),
    [
        ("database_pool_size", 0),
        ("database_max_overflow", -1),
        ("database_pool_timeout_seconds", 0),
        ("database_pool_timeout_seconds", 61),
        ("database_connect_timeout_seconds", 0),
        ("database_connect_timeout_seconds", 61),
    ],
)
def test_database_pool_settings_reject_invalid_values(setting: str, value: int) -> None:
    with pytest.raises(ValidationError):
        settings_for(**{setting: value})


def test_postgresql_engine_uses_bounded_configured_pool_without_connecting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}

    def capture_engine(database_url: str, **options: object) -> SimpleNamespace:
        captured["url"] = database_url
        captured.update(options)
        return SimpleNamespace()

    monkeypatch.setattr(database_session, "create_engine", capture_engine)
    settings = settings_for(
        "postgresql+psycopg://db.invalid/chatbot",
        database_pool_size=3,
        database_max_overflow=2,
        database_pool_timeout_seconds=5,
        database_connect_timeout_seconds=5,
    )

    database_session.create_database_engine(settings.database_url, settings)

    assert captured == {
        "url": settings.database_url,
        "pool_pre_ping": True,
        "pool_size": 3,
        "max_overflow": 2,
        "pool_timeout": 5,
        "connect_args": {"connect_timeout": 5},
    }


def test_sqlite_engine_does_not_receive_postgresql_pool_arguments(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}

    def capture_engine(database_url: str, **options: object) -> SimpleNamespace:
        captured["url"] = database_url
        captured.update(options)
        return SimpleNamespace()

    monkeypatch.setattr(database_session, "create_engine", capture_engine)
    settings = settings_for()

    database_session.create_database_engine(settings.database_url, settings)

    assert captured == {"url": settings.database_url, "pool_pre_ping": True}


def test_get_db_closes_session_when_dependency_is_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    class StubSession:
        closed = False

        def close(self) -> None:
            self.closed = True

    session = StubSession()
    monkeypatch.setattr(database_session, "SessionLocal", lambda: session)
    dependency = database_session.get_db()

    assert next(dependency) is session
    dependency.close()

    assert session.closed is True


def test_get_db_closes_session_when_request_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    class StubSession:
        closed = False

        def close(self) -> None:
            self.closed = True

    session = StubSession()
    monkeypatch.setattr(database_session, "SessionLocal", lambda: session)
    dependency = database_session.get_db()

    assert next(dependency) is session
    with pytest.raises(RuntimeError, match="request failure"):
        dependency.throw(RuntimeError("request failure"))

    assert session.closed is True
