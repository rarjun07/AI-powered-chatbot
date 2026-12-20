from __future__ import annotations

import logging

from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app.db.diagnostics import log_database_failure
from app.main import app, engine, readiness_check


def test_application_lifespan_disposes_singleton_engine_after_each_shutdown(
    monkeypatch,
) -> None:
    disposals: list[bool] = []
    monkeypatch.setattr(engine, "dispose", lambda: disposals.append(True))

    for expected_after_shutdown in (1, 2):
        with TestClient(app) as client:
            assert len(disposals) == expected_after_shutdown - 1
            response = client.get("/health")
            assert response.status_code == 200
            assert response.json() == {"status": "ok"}
        assert len(disposals) == expected_after_shutdown


def test_database_diagnostic_logs_only_operation_and_exception_type(caplog) -> None:
    sensitive_values = (
        "sentinel-password",
        "sentinel-access-token",
        "sentinel-refresh-token",
        "sentinel-chat-content",
        "sentinel-sql-parameter",
        "postgresql://user:sentinel-password@db.invalid/chatbot",
    )
    error = OperationalError(
        "SELECT 'sentinel-chat-content'",
        {"token": sensitive_values[1], "value": sensitive_values[4]},
        RuntimeError(sensitive_values[-1]),
    )

    with caplog.at_level(logging.WARNING, logger="app.database"):
        log_database_failure("safe_test_operation", error)

    assert "safe_test_operation" in caplog.text
    assert "OperationalError" in caplog.text
    assert all(secret not in caplog.text for secret in sensitive_values)
    assert "SELECT" not in caplog.text


def test_readiness_logs_safe_context_and_keeps_generic_response(monkeypatch, caplog) -> None:
    def fail_database_check():
        raise OperationalError(
            "SELECT 'sentinel-chat-content'",
            {"credential": "sentinel-password"},
            RuntimeError("postgresql://user:sentinel-password@db.invalid/chatbot"),
        )

    monkeypatch.setattr(engine, "begin", fail_database_check)
    with caplog.at_level(logging.WARNING, logger="app.database"):
        response = readiness_check()

    assert response.status_code == 503
    assert response.body == b'{"status":"not_ready"}'
    assert "readiness_check" in caplog.text
    assert "OperationalError" in caplog.text
    assert "sentinel-password" not in caplog.text
    assert "sentinel-chat-content" not in caplog.text
    assert "db.invalid" not in caplog.text
