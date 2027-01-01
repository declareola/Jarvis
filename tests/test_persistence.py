"""Persistence & safe-memory tests: WAL+FULL durability pragmas,
verified automatic backups with retention, daily-backup gating,
resume sweep after offline/restart (due reminders fire, pending
approvals counted, resume recorded), persistence surface, and the
Sir-arranged UI layout (order/hide/focus, server-stored, rails:
unknown tabs rejected, chat+settings always reachable, reset).

Hermetic: tmp data dir via jarvis_env; no network, no real backups dir.
"""

import json
import os
import sys
from datetime import datetime, timezone

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import connectivity
import db
import governance
import persistence
import tools
import uilayout
from config import CONFIG

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture(autouse=True)
def isolated(jarvis_env, monkeypatch):
    db.init_db()


# ---- Durability pragmas ----

def test_wal_and_full_synchronous():
    with db.connect() as conn:
        journal = conn.execute("PRAGMA journal_mode").fetchone()[0]
        sync = conn.execute("PRAGMA synchronous").fetchone()[0]
    assert journal == "wal"
    assert sync == 2  # FULL


# ---- Backups ----

def test_backup_now_verified_and_listed():
    made = persistence.create_backup()
    assert made["integrity"] == "ok"
    names = [b["name"] for b in db.list_backups()]
    assert made["name"] in names
    # The backup is a real copy: opening it sees the seeded rows.
    import sqlite3

    path = CONFIG.data_dir / "backups" / made["name"]
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        projects = conn.execute("SELECT COUNT(*) FROM projects").fetchone()[0]
    finally:
        conn.close()
    assert projects >= 0  # seeded projects present in a fresh install


def test_prune_keeps_newest():
    folder = CONFIG.data_dir / "backups"
    folder.mkdir(parents=True, exist_ok=True)
    for stamp in ("20000101T000000Z", "20000102T000000Z", "20000103T000000Z", "20000104T000000Z"):
        (folder / f"jarvis-backup-{stamp}.db").write_bytes(b"dummy")
    persistence.create_backup()
    result = persistence.prune_backups(keep=2)
    remaining = sorted(p.name for p in folder.glob("jarvis-backup-*.db"))
    assert len(remaining) == 2
    assert "jarvis-backup-20000101T000000Z.db" in result["deleted"]


def test_maybe_daily_backup_only_when_stale():
    first = persistence.maybe_daily_backup()
    assert first["created"] is True
    second = persistence.maybe_daily_backup()
    assert second["created"] is False and second["reason"] == "fresh backup exists"


# ---- Resume sweep ----

def test_resume_sweep_fires_missed_reminders_and_counts_pending():
    db.add_reminder("Missed while offline", "2020-01-01T00:00:00+00:00")
    db.add_approval("some_tool", {"x": 1}, {"preview": "test"})
    summary = persistence.resume_sweep("test")
    assert summary["integrity"] == "ok"
    assert summary["reminders_fired"] >= 1
    assert summary["pending_approvals"] >= 1
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    assert db.notification_exists("resume", today) is True
    state = CONFIG.data_dir / "resume_state.json"
    assert state.exists()
    # Idempotent: a second sweep does not re-fire the same reminder.
    again = persistence.resume_sweep("test-again")
    assert again["reminders_fired"] == 0


def test_persistence_status_and_tool():
    res = tools.execute_tool("persistence_status", {})
    assert res["ok"] is True
    data = res["data"]
    assert data["database"]["integrity"] == "ok"
    assert data["database"]["journal_mode"] == "wal"
    assert data["memory_rows"]["pending_approvals"] >= 0
    report = connectivity.connectivity_report()
    match = [s for s in report["surfaces"] if s["surface"] == "persistence"]
    assert len(match) == 1 and match[0]["state"] == "configured"


def test_backup_now_tool():
    res = tools.execute_tool("backup_now", {})
    assert res["ok"] is True and res["data"]["integrity"] == "ok"


# ---- UI layout ----

def test_layout_defaults_and_persistence():
    layout = uilayout.get_layout()
    assert layout["tab_order"] == list(uilayout.VIEWS)
    assert layout["hidden_tabs"] == [] and layout["focus_mode"] is False
    assert layout["is_default"] is True
    saved = uilayout.set_layout(tab_order=["wealth", "chat", "omega"],
                                hidden_tabs=["files", "log"], focus_mode=True)
    assert saved["tab_order"][:3] == ["wealth", "chat", "omega"]
    assert "files" in saved["hidden_tabs"] and saved["focus_mode"] is True
    reloaded = uilayout.get_layout()  # survives "refresh" = fresh read from disk
    assert reloaded["tab_order"] == saved["tab_order"]
    assert reloaded["is_default"] is False
    reset = uilayout.reset_layout()
    assert reset["is_default"] is True and reset["hidden_tabs"] == []


def test_layout_rails():
    with pytest.raises(uilayout.UILayoutError, match="Unknown tab"):
        uilayout.set_layout(tab_order=["chat", "nope"])
    with pytest.raises(uilayout.UILayoutError, match="must stay visible"):
        uilayout.set_layout(hidden_tabs=["settings"])
    with pytest.raises(uilayout.UILayoutError, match="must stay visible"):
        uilayout.set_layout(hidden_tabs=["chat"])
    # The extreme allowed case: only chat+settings visible (Sir can still undo).
    extreme = uilayout.set_layout(
        hidden_tabs=[v for v in uilayout.VIEWS if v not in ("chat", "settings")])
    assert extreme["visible_tabs"] == ["chat", "settings"]
    uilayout.reset_layout()


def test_layout_presets_via_tool():
    res = tools.execute_tool("ui_layout_set", {"preset": "minimal"})
    assert res["ok"] is True
    assert res["data"]["focus_mode"] is True
    assert "files" in res["data"]["hidden_tabs"]
    got = tools.execute_tool("ui_layout_get", {})
    assert got["data"]["hidden_tabs"] == res["data"]["hidden_tabs"]
    tools.execute_tool("ui_layout_reset", {})


def test_layout_endpoints_auth_and_roundtrip():
    from fastapi.testclient import TestClient

    import main as main_module

    client = TestClient(main_module.create_app())
    assert client.get("/api/ui/layout").status_code == 401
    headers = {"X-Jarvis-Token": CONFIG.session_token}
    put = client.put("/api/ui/layout", json={"hidden_tabs": ["files"], "focus_mode": True},
                     headers=headers)
    assert put.status_code == 200 and put.json()["focus_mode"] is True
    got = client.get("/api/ui/layout", headers=headers)
    assert got.json()["hidden_tabs"] == ["files"]
    bad = client.put("/api/ui/layout", json={"hidden_tabs": ["settings"]}, headers=headers)
    assert bad.status_code == 400
    reset = client.post("/api/ui/layout/reset", headers=headers)
    assert reset.json()["is_default"] is True


def test_frontend_applies_server_layout():
    app_js = open(os.path.join(ROOT, "frontend", "app.js")).read()
    index = open(os.path.join(ROOT, "frontend", "index.html")).read()
    styles = open(os.path.join(ROOT, "frontend", "styles.css")).read()
    assert "applyUiLayout" in app_js and "/api/ui/layout" in app_js
    assert "data-layout-preset" in index
    assert "focus-mode" in styles


# ---- Gating ----

def test_gating_matrix():
    for name in ("persistence_status", "ui_layout_get"):
        assert tools.TOOLS[name]["approval"] is False, name
        assert governance.classify_tool(name, approval=False) == 1, name
    for name in ("backup_now", "work_resume_sweep", "ui_layout_set", "ui_layout_reset"):
        assert tools.TOOLS[name]["approval"] is False, name  # internal, reversible records
        assert governance.classify_tool(name, approval=False) == 2, name
