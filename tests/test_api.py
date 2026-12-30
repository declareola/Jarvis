from __future__ import annotations

from fastapi.testclient import TestClient

import db
from config import CONFIG
from main import app
from tools import execute_tool


HEADERS = {"X-Jarvis-Token": "test-token"}


def test_token_origin_and_json_body_contract(jarvis_env):
    with TestClient(app) as client:
        assert client.get("/api/memories").status_code == 401
        assert client.get("/api/memories", headers=HEADERS).status_code == 200
        assert client.get(
            "/api/memories", headers={**HEADERS, "Origin": "https://evil.example"}
        ).status_code == 403
        assert client.get(
            "/api/memories",
            headers={**HEADERS, "Origin": "https://rebind.example", "Host": "rebind.example"},
        ).status_code == 403
        response = client.post(
            "/api/memories",
            headers=HEADERS,
            json={"category": "profile", "content": "Sir likes tea", "source": "told by Sir"},
        )
        assert response.status_code == 200, response.text
        assert response.json()["memory"]["content"] == "Sir likes tea"
        secret = client.post(
            "/api/memories",
            headers=HEADERS,
            json={"category": "profile", "content": "password=never-store-this"},
        )
        assert secret.status_code == 400
        assert all("never-store-this" not in row["content"] for row in db.list_memories())


def test_bootstrap_requires_explicit_loopback_same_origin(jarvis_env, monkeypatch):
    monkeypatch.delenv("JARVIS_SESSION_TOKEN", raising=False)
    monkeypatch.setattr(CONFIG, "mode", "local")
    with TestClient(app) as client:
        assert client.post("/api/bootstrap").status_code == 403
        assert client.post(
            "/api/bootstrap", headers={"Origin": "https://evil.example", "Host": "evil.example"}
        ).status_code == 403
        response = client.post(
            "/api/bootstrap", headers={"Origin": "http://127.0.0.1", "Host": "127.0.0.1"}
        )
        assert response.status_code == 200, response.text
        assert response.json()["token"] == "test-token"


def test_chat_rejects_unsafe_session_ids(jarvis_env):
    with TestClient(app) as client:
        response = client.post(
            "/api/chat",
            headers=HEADERS,
            json={"message": "hello", "session_id": "password=do-not-store"},
        )
        assert response.status_code == 400
        assert db.get_messages("default") == []


def test_reminder_requires_screen_approval_and_cancel_is_safe(jarvis_env):
    with TestClient(app) as client:
        response = client.post(
            "/api/reminders", headers=HEADERS, json={"text": "Call Sir", "time": "in 30 minutes"}
        )
        assert response.status_code == 200, response.text
        preview = response.json()
        assert preview["confirmation_required"] is True
        assert preview["preview"]["content"] == "Call Sir"
        assert db.list_reminders() == []

        approval_id = preview["approval_id"]
        cancelled = client.post(
            f"/api/approvals/{approval_id}/decision", headers=HEADERS, json={"approve": False}
        )
        assert cancelled.status_code == 200
        assert cancelled.json()["cancelled"] is True
        assert db.list_reminders() == []
        assert client.post(
            f"/api/approvals/{approval_id}/decision", headers=HEADERS, json={"approve": True}
        ).status_code == 409

        shortcut = client.post(
            "/api/reminders",
            headers=HEADERS,
            json={"text": "Call Sir", "time": "in 30 minutes", "confirmed": True},
        )
        assert shortcut.status_code == 400

        response = client.post(
            "/api/reminders", headers=HEADERS, json={"text": "Call Sir", "time": "in 30 minutes"}
        )
        approval_id = response.json()["approval_id"]
        approved = client.post(
            f"/api/approvals/{approval_id}/decision", headers=HEADERS, json={"approve": True}
        )
        assert approved.status_code == 200
        assert approved.json()["result"]["ok"] is True
        assert len(db.list_reminders()) == 1


def test_write_approval_screen_has_full_content_and_cancel(jarvis_env):
    path = jarvis_env["approved_dir"] / "note.txt"
    path.write_text("before", encoding="utf-8")
    result = execute_tool("write_file", {"path": "note.txt", "content": "complete replacement text"})
    approval_id = result["data"]["approval_id"]
    with TestClient(app) as client:
        approvals = client.get("/api/approvals", headers=HEADERS).json()["approvals"]
        row = next(row for row in approvals if row["id"] == approval_id)
        assert row["preview"]["target"] == "note.txt"
        assert row["preview"]["content"] == "complete replacement text"
        response = client.post(
            f"/api/approvals/{approval_id}/decision", headers=HEADERS, json={"approve": False}
        )
        assert response.status_code == 200
        assert path.read_text(encoding="utf-8") == "before"


def test_memory_edit_and_delete(jarvis_env):
    with TestClient(app) as client:
        created = client.post(
            "/api/memories",
            headers=HEADERS,
            json={"category": "preference", "content": "Sir prefers water", "source": "told by Sir"},
        )
        assert created.status_code == 200, created.text
        memory_id = created.json()["memory"]["id"]

        edited = client.patch(
            f"/api/memories/{memory_id}", headers=HEADERS, json={"content": "Sir prefers tea"}
        )
        assert edited.status_code == 200, edited.text
        assert edited.json()["memory"]["content"] == "Sir prefers tea"

        deleted = client.delete(f"/api/memories/{memory_id}", headers=HEADERS)
        assert deleted.status_code == 200
        assert all(row["id"] != memory_id for row in db.list_memories())


def test_project_edit_uses_approval_gate(jarvis_env):
    project = db.add_project("Register project", "Objective", "unverified", "Before")
    with TestClient(app) as client:
        response = client.patch(
            f"/api/projects/{project['id']}", headers=HEADERS, json={"next_action": "After"}
        )
        assert response.status_code == 200, response.text
        assert response.json()["approval_required"] is True
        assert db.get_project(project["id"])["next_action"] == "Before"
        approval_id = response.json()["approval_id"]
        client.post(f"/api/approvals/{approval_id}/decision", headers=HEADERS, json={"approve": False})
        assert db.get_project(project["id"])["next_action"] == "Before"


def test_reminder_edit_and_delete_require_approval(jarvis_env):
    reminder = db.add_reminder("Before", "2026-12-31T08:00:00Z")
    with TestClient(app) as client:
        edited = client.patch(
            f"/api/reminders/{reminder['id']}", headers=HEADERS, json={"text": "After"}
        )
        assert edited.status_code == 200, edited.text
        assert edited.json()["approval_required"] is True
        assert db.get_reminder(reminder["id"])["text"] == "Before"
        approval_id = edited.json()["approval_id"]
        cancelled = client.post(
            f"/api/approvals/{approval_id}/decision", headers=HEADERS, json={"approve": False}
        )
        assert cancelled.status_code == 200
        assert db.get_reminder(reminder["id"])["text"] == "Before"

        edited = client.patch(
            f"/api/reminders/{reminder['id']}", headers=HEADERS, json={"text": "After"}
        )
        approval_id = edited.json()["approval_id"]
        approved = client.post(
            f"/api/approvals/{approval_id}/decision", headers=HEADERS, json={"approve": True}
        )
        assert approved.status_code == 200
        assert approved.json()["result"]["ok"] is True
        assert db.get_reminder(reminder["id"])["text"] == "After"

        deleted = client.delete(f"/api/reminders/{reminder['id']}", headers=HEADERS)
        assert deleted.status_code == 200
        assert deleted.json()["approval_required"] is True
        assert db.get_reminder(reminder["id"]) is not None
        approval_id = deleted.json()["approval_id"]
        client.post(f"/api/approvals/{approval_id}/decision", headers=HEADERS, json={"approve": True})
        assert db.get_reminder(reminder["id"]) is None

        direct_state = client.patch(
            f"/api/reminders/{reminder['id']}", headers=HEADERS, json={"state": "fired"}
        )
        assert direct_state.status_code == 400


def test_export_and_wipe_require_explicit_phrase(jarvis_env):
    db.add_memory("profile", "export me", "told by Sir")
    backup = jarvis_env["data_dir"] / "backups" / "old-note.txt"
    backup.parent.mkdir(parents=True)
    backup.write_text("old private content", encoding="utf-8")
    with TestClient(app) as client:
        exported = client.get("/api/export", headers=HEADERS)
        assert exported.status_code == 200
        assert "memories" in exported.json() and "projects" in exported.json()
        wrong = client.request("DELETE", "/api/data", headers=HEADERS, json={"phrase": "no"})
        assert wrong.status_code == 400
        assert db.list_memories()
        wiped = client.request("DELETE", "/api/data", headers=HEADERS, json={"phrase": "DELETE ALL DATA"})
        assert wiped.status_code == 200
        assert db.list_memories() == []
        assert db.list_projects() == []
        assert not backup.exists()
        assert not backup.parent.exists()
