from __future__ import annotations

import os

import pytest

from config import CONFIG
import db


@pytest.fixture(autouse=True)
def _reset_auth_throttle():
    import security

    security.reset_auth_throttle()
    yield
    security.reset_auth_throttle()


@pytest.fixture
def jarvis_env(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    approved_dir = tmp_path / "approved"
    data_dir.mkdir()
    approved_dir.mkdir()
    monkeypatch.setattr(CONFIG, "data_dir", data_dir)
    monkeypatch.setattr(CONFIG, "approved_dirs", [approved_dir])
    monkeypatch.setattr(CONFIG, "session_token", "test-token")
    monkeypatch.setattr(CONFIG, "mode", "local")
    monkeypatch.setattr(CONFIG, "searxng_url", "")
    monkeypatch.setattr(CONFIG, "brave_api_key", "")
    monkeypatch.setattr(CONFIG, "llm_base_url", "")
    monkeypatch.setenv("JARVIS_SESSION_TOKEN", "test-token")
    monkeypatch.setenv("JARVIS_DISABLE_REMINDER_LOOP", "1")
    db.init_db()
    yield {"tmp_path": tmp_path, "data_dir": data_dir, "approved_dir": approved_dir}
    db.init_db(seed_if_empty=False)
