from __future__ import annotations

import pytest

import run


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
