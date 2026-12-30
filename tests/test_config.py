from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import HTTPException

import run
from config import Config
from security import verify_token


def test_local_server_defaults_to_loopback(monkeypatch):
    monkeypatch.setenv("JARVIS_MODE", "local")
    monkeypatch.delenv("JARVIS_HOST", raising=False)
    monkeypatch.delenv("JARVIS_PORT", raising=False)
    captured = {}

    def fake_run(app, host, port, reload):
        captured.update({"app": app, "host": host, "port": port, "reload": reload})

    monkeypatch.setattr(run.uvicorn, "run", fake_run)
    run.main()

    assert captured["app"] == "main:app"
    assert captured["host"] == "127.0.0.1"
    assert captured["port"] == 8000
    assert captured["reload"] is False


def test_local_mode_cannot_be_exposed_by_host_override(monkeypatch):
    monkeypatch.setenv("JARVIS_MODE", "local")
    monkeypatch.setenv("JARVIS_HOST", "0.0.0.0")
    captured = {}
    monkeypatch.setattr(
        run.uvicorn,
        "run",
        lambda app, host, port, reload: captured.update({"host": host}),
    )

    run.main()

    assert captured["host"] == "127.0.0.1"


def test_cloud_run_never_defaults_to_public_bind(monkeypatch):
    monkeypatch.setenv("JARVIS_MODE", "cloud")
    monkeypatch.delenv("JARVIS_HOST", raising=False)
    captured = {}
    monkeypatch.setattr(
        run.uvicorn,
        "run",
        lambda app, host, port, reload: captured.update({"host": host}),
    )
    run.main()
    assert captured["host"] == "127.0.0.1"


def test_unknown_mode_fails_closed(monkeypatch):
    monkeypatch.setenv("JARVIS_MODE", "public")
    with pytest.raises(ValueError):
        run.main()


def test_cloud_mode_requires_an_explicit_token(monkeypatch, tmp_path):
    monkeypatch.setenv("JARVIS_MODE", "cloud")
    monkeypatch.delenv("JARVIS_SESSION_TOKEN", raising=False)
    monkeypatch.setenv("JARVIS_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("JARVIS_APPROVED_DIRS", str(tmp_path / "approved"))
    with pytest.raises(ValueError, match="JARVIS_SESSION_TOKEN"):
        Config()


def test_unicode_session_token_is_rejected_without_a_server_error():
    request = SimpleNamespace(headers={"X-Jarvis-Token": "tök-en"}, cookies={})
    with pytest.raises(HTTPException) as error:
        verify_token(request)
    assert error.value.status_code == 401
