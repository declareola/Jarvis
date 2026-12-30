from __future__ import annotations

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
