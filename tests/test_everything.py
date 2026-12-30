"""Coverage for the full build-out: briefing, priorities, calendar, email,
files, backups, voice adapters, specialists and decisions."""

from __future__ import annotations

import importlib.util
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

import briefing as briefing_module
import db
import integrations
import specialists
import voice as voice_module
from config import CONFIG
from main import app
from specialists import suggest_specialist
from tools import execute_approved, execute_tool

HEADERS = {"X-Jarvis-Token": "test-token"}
ICS_SAMPLE = """BEGIN:VCALENDAR
VERSION:2.0
BEGIN:VEVENT
UID:evt-1@example.com
DTSTART;TZID=Africa/Lagos:20261231T090000
DTEND;TZID=Africa/Lagos:20261231T100000
SUMMARY:Write the chap
 ter
LOCATION:Home office
END:VEVENT
BEGIN:VEVENT
UID:evt-2@example.com
DTSTART;VALUE=DATE:20270102
SUMMARY:Reading day
END:VEVENT
BEGIN:VEVENT
UID:evt-3@example.com
DTSTART:20270101T070000Z
DURATION:PT30M
RRULE:FREQ=WEEKLY;COUNT=3
SUMMARY:Weekly standup-ish call
END:VEVENT
END:VCALENDAR
"""


@pytest.fixture
def no_integrations(monkeypatch):
    """Make every optional integration unconfigured, whatever .env says."""
    monkeypatch.setattr(CONFIG, "calendar_ics_url", "")
    monkeypatch.setattr(CONFIG, "calendar_ics_file", None)
    monkeypatch.setattr(CONFIG, "google_access_token", "")
    monkeypatch.setattr(CONFIG, "imap_host", "")
    monkeypatch.setattr(CONFIG, "imap_user", "")
    monkeypatch.setattr(CONFIG, "smtp_host", "")
    monkeypatch.setattr(CONFIG, "searxng_url", "")
    monkeypatch.setattr(CONFIG, "brave_api_key", "")


def _age_project(project_id: str, days: int) -> None:
    import sqlite3

    old = (
        datetime.now(timezone.utc) - timedelta(days=days)
    ).isoformat().replace("+00:00", "Z")
    conn = sqlite3.connect(str(CONFIG.db_path))
    try:
        conn.execute("UPDATE projects SET updated_at=? WHERE id=?", (old, project_id))
        conn.commit()
    finally:
        conn.close()


# ---- Calendar ----

def test_ics_parsing_handles_tzid_dates_folding_and_recurrence():
    now = datetime(2026, 12, 30, 16, 0, tzinfo=timezone.utc)  # 17:00 Lagos
    events = integrations.parse_ics(ICS_SAMPLE, now=now, days=20)
    titles = [event["title"] for event in events]
    assert "Write the chapter" in titles  # folded SUMMARY rejoined
    assert "Reading day" in titles
    standups = [e for e in events if e["title"] == "Weekly standup-ish call"]
    assert len(standups) == 3  # RRULE COUNT=3
    first = next(e for e in events if e["title"] == "Write the chapter")
    assert first["start"] == "2026-12-31T08:00:00Z"  # 09:00 Lagos = 08:00 UTC
    assert first["location"] == "Home office"
    assert all(e["start_lagos"].endswith("WAT") for e in events)


def test_calendar_tool_reads_configured_ics_file(jarvis_env, tmp_path, monkeypatch):
    ics = tmp_path / "cal.ics"
    ics.write_text(ICS_SAMPLE, encoding="utf-8")
    monkeypatch.setattr(CONFIG, "calendar_ics_file", ics)
    monkeypatch.setattr(CONFIG, "calendar_ics_url", "")
    monkeypatch.setattr(CONFIG, "google_access_token", "")
    result = execute_tool("get_calendar", {"days": 14})
    assert result["ok"] is True, result
    assert result["data"]["source"] == "ics-file"
    assert result["data"]["count"] >= 3


def test_calendar_unconfigured_is_a_plain_error(jarvis_env, no_integrations):
    result = execute_tool("get_calendar", {"days": 7})
    assert result["ok"] is False
    assert "not configured" in result["error"]


# ---- Email: draft -> approval -> send ----

def test_email_read_unconfigured_is_plain(jarvis_env, no_integrations):
    result = execute_tool("read_email", {"query": "hello"})
    assert result["ok"] is False
    assert "not configured" in result["error"]
    assert "JARVIS_IMAP_HOST" in result["error"]


def test_draft_send_requires_approval_and_cancel_sends_nothing(jarvis_env, monkeypatch):
    sent: list[tuple[str, str, str]] = []
    monkeypatch.setattr(
        integrations,
        "send_email_message",
        lambda to, subject, body: sent.append((to, subject, body)) or {"provider": "test", "message_id": "1", "to": to},
    )
    draft_result = execute_tool("draft_email", {"to": "sir@example.com", "subject": "Hello", "body": "Full body text."})
    assert draft_result["ok"] is True, draft_result
    draft_id = draft_result["data"]["draft"]["id"]

    send_result = execute_tool("send_email", {"draft_id": draft_id})
    assert send_result["approval_required"] is True
    preview = send_result["data"]["preview"]
    assert preview["target"] == "sir@example.com"
    assert "Subject: Hello" in preview["content"] and "Full body text." in preview["content"]
    assert sent == []  # nothing sent before approval
    assert execute_approved(send_result["data"]["approval_id"])["ok"] is False  # pending cannot execute

    db.resolve_approval(send_result["data"]["approval_id"], False)
    assert sent == []
    assert db.get_draft(draft_id)["status"] == "draft"


def test_approved_send_marks_draft_sent_and_cannot_resend(jarvis_env, monkeypatch):
    sent: list[tuple[str, str, str]] = []
    monkeypatch.setattr(
        integrations,
        "send_email_message",
        lambda to, subject, body: sent.append((to, subject, body)) or {"provider": "test", "message_id": "7", "to": to},
    )
    draft = execute_tool("draft_email", {"to": "team@example.com", "subject": "Update", "body": "Body."})["data"]["draft"]
    prepared = execute_tool("send_email", {"draft_id": draft["id"]})
    approval_id = prepared["data"]["approval_id"]
    db.resolve_approval(approval_id, True)
    completed = execute_approved(approval_id)
    assert completed["ok"] is True, completed
    assert sent == [("team@example.com", "Update", "Body.")]
    assert db.get_draft(draft["id"])["status"] == "sent"
    # A second send attempt is refused at preparation.
    again = execute_tool("send_email", {"draft_id": draft["id"]})
    assert again["ok"] is False and "sent" in (again["error"] or "")


def test_draft_rejects_bad_address_and_secrets(jarvis_env):
    bad = execute_tool("draft_email", {"to": "not-an-address", "subject": "x", "body": "y"})
    assert bad["ok"] is False
    secret = execute_tool("draft_email", {"to": "a@b.com", "subject": "x", "body": "password=hunter2"})
    assert secret["ok"] is False
    assert db.list_drafts() == []


def test_email_api_draft_crud_and_send_preview(jarvis_env, no_integrations):
    with TestClient(app) as client:
        created = client.post(
            "/api/email/drafts", headers=HEADERS,
            json={"to": "sir@example.com", "subject": "Hi", "body": "Via API"},
        )
        assert created.status_code == 200, created.text
        draft_id = created.json()["draft"]["id"]
        patched = client.patch(
            f"/api/email/drafts/{draft_id}", headers=HEADERS, json={"subject": "Hi again"}
        )
        assert patched.json()["draft"]["subject"] == "Hi again"
        prepared = client.post(f"/api/email/drafts/{draft_id}/send", headers=HEADERS)
        assert prepared.status_code == 200
        body = prepared.json()
        assert body["approval_required"] is True
        assert "Via API" in body["preview"]["content"]
        inbox = client.get("/api/email", headers=HEADERS)
        assert inbox.status_code == 400 and "not configured" in inbox.json()["detail"]


# ---- Files ----

def test_list_files_and_delete_file_approval_flow(jarvis_env):
    approved = jarvis_env["approved_dir"]
    (approved / "sub").mkdir()
    (approved / "sub" / "note.txt").write_text("delete me", encoding="utf-8")

    listed = execute_tool("list_files", {"path": "sub"})
    assert listed["ok"] is True, listed
    assert listed["data"]["entries"][0]["name"] == "note.txt"

    prepared = execute_tool("delete_file", {"path": "sub/note.txt"})
    assert prepared["approval_required"] is True
    assert (approved / "sub" / "note.txt").exists()  # cancel-safe default
    approval_id = prepared["data"]["approval_id"]
    db.resolve_approval(approval_id, True)
    completed = execute_approved(approval_id)
    assert completed["ok"] is True, completed
    assert not (approved / "sub" / "note.txt").exists()
    import os

    assert os.path.exists(completed["data"]["trashed_to"])  # recoverable trash

    folder_delete = execute_tool("delete_file", {"path": "sub"})
    assert folder_delete["approval_required"] is True  # preview first...
    db.resolve_approval(folder_delete["data"]["approval_id"], True)
    refused = execute_approved(folder_delete["data"]["approval_id"])
    assert refused["ok"] is False and "folders" in refused["error"]  # ...execution refuses


def test_files_api_lists_reads_and_gates_delete(jarvis_env):
    (jarvis_env["approved_dir"] / "hello.txt").write_text("hello sir", encoding="utf-8")
    with TestClient(app) as client:
        listed = client.get("/api/files", headers=HEADERS)
        assert listed.status_code == 200
        assert any(e["name"] == "hello.txt" for e in listed.json()["entries"])
        read = client.get("/api/files/read?path=hello.txt", headers=HEADERS)
        assert read.json()["content"] == "hello sir"
        escape = client.get("/api/files/read?path=../hello.txt", headers=HEADERS)
        assert escape.status_code == 400
        prepared = client.post("/api/files/delete", headers=HEADERS, json={"path": "hello.txt"})
        assert prepared.json()["approval_required"] is True
        assert (jarvis_env["approved_dir"] / "hello.txt").exists()


# ---- Priorities, decisions, briefing ----

def test_priorities_api_and_prompt(jarvis_env, no_integrations):
    project = db.add_project("Priority project", "Objective", "active", "Next")
    with TestClient(app) as client:
        saved = client.post(
            "/api/priorities", headers=HEADERS,
            json={"position": 1, "title": "Finish the MVP", "project_id": project["id"]},
        )
        assert saved.status_code == 200, saved.text
        assert saved.json()["priority"]["project_name"] == "Priority project"
        assert client.get("/api/priorities", headers=HEADERS).json()["priorities"][0]["title"] == "Finish the MVP"
        from core_prompt import build_system_prompt

        prompt = build_system_prompt("What should I work on?")
        assert "TOP THREE PRIORITIES" in prompt and "Finish the MVP" in prompt
        pid = saved.json()["priority"]["id"]
        assert client.delete(f"/api/priorities/{pid}", headers=HEADERS).status_code == 200
        assert client.get("/api/priorities", headers=HEADERS).json()["priorities"] == []


def test_briefing_aggregates_without_inventing_integrations(jarvis_env, no_integrations):
    db.set_priority(1, "Finish the book")
    stale = db.add_project("Old project", "Objective", "stalled", "Revive it")
    _age_project(stale["id"], 30)
    from security import utc_iso

    db.add_reminder("Due today item", utc_iso(datetime.now(timezone.utc) - timedelta(minutes=5)))
    result = execute_tool("daily_briefing", {})
    assert result["ok"] is True, result
    briefing = result["data"]["briefing"]
    assert briefing["priorities"][0]["title"] == "Finish the book"
    assert any(p["name"] == "Old project" for p in briefing["stale_projects"])
    assert briefing["calendar"]["configured"] is False
    assert briefing["email"]["configured"] is False
    assert any("Calendar is not configured" in note for note in briefing["notes"])
    assert briefing["recommended_next"]  # deterministic suggestion present

    with TestClient(app) as client:
        api_briefing = client.get("/api/briefing", headers=HEADERS)
        assert api_briefing.status_code == 200
        assert api_briefing.json()["briefing"]["date_lagos"]


def test_briefing_due_time_logic():
    from zoneinfo import ZoneInfo

    lagos = ZoneInfo("Africa/Lagos")
    before = datetime(2026, 12, 30, 6, 59, tzinfo=lagos)
    after = datetime(2026, 12, 30, 7, 0, tzinfo=lagos)
    assert briefing_module.briefing_is_due(before, "07:00") is False
    assert briefing_module.briefing_is_due(after, "07:00") is True
    assert briefing_module.briefing_is_due(after, "not-a-time") is False


def test_decisions_api(jarvis_env):
    project = db.add_project("Decision project", "Objective", "active", "Next")
    with TestClient(app) as client:
        created = client.post(
            "/api/decisions", headers=HEADERS,
            json={"project_id": project["id"], "decision": "Ship v1", "reason": "MVP first"},
        )
        assert created.status_code == 200, created.text
        rows = client.get("/api/decisions", headers=HEADERS).json()["decisions"]
        assert rows[0]["decision"] == "Ship v1"
        missing = client.post(
            "/api/decisions", headers=HEADERS,
            json={"project_id": "nope", "decision": "X"},
        )
        assert missing.status_code == 404


# ---- Backup & restore ----

def test_backup_restore_round_trip(jarvis_env):
    db.add_memory("profile", "backup sentinel fact", "told by Sir")
    info = db.backup_db()
    assert info["name"].startswith("jarvis-backup-") and info["size"] > 0
    assert db.list_backups()[0]["name"] == info["name"]

    db.wipe_all()
    assert all(m["content"] != "backup sentinel fact" for m in db.list_memories())
    restored = db.restore_backup(info["name"])
    assert restored["restored"] == info["name"]
    db.init_db(seed_if_empty=False)
    assert any(m["content"] == "backup sentinel fact" for m in db.list_memories())

    with pytest.raises(ValueError):
        db.restore_backup("../jarvis.db")
    with pytest.raises(ValueError):
        db.restore_backup("not-a-backup.db")


def test_backup_api_requires_phrase(jarvis_env):
    with TestClient(app) as client:
        created = client.post("/api/backup", headers=HEADERS)
        assert created.status_code == 200, created.text
        name = created.json()["backup"]["name"]
        wrong = client.post(f"/api/backups/{name}/restore", headers=HEADERS, json={"phrase": "yes"})
        assert wrong.status_code == 400
        right = client.post(f"/api/backups/{name}/restore", headers=HEADERS, json={"phrase": "RESTORE BACKUP"})
        assert right.status_code == 200, right.text


# ---- Specialists ----

def test_specialist_suggestions_and_registry():
    assert suggest_specialist("Check this football fixture for Prime Time") == "prime_time"
    assert suggest_specialist("Explain this Bible verse in KJV") == "bible"
    assert suggest_specialist("Edit my manuscript chapter") == "author"
    assert suggest_specialist("hello there") == "general"
    assert specialists.get_specialist("nonsense")["key"] == "general"
    assert specialists.get_specialist("auto")["key"] == "general"
    for key in ("author", "tech", "prime_time", "business", "bible", "research"):
        assert specialists.specialist_addendum(key), key


def test_specialist_reaches_system_prompt(jarvis_env):
    from core_prompt import build_system_prompt

    prompt = build_system_prompt("Draft a match preview", specialist="prime_time")
    assert "PRIME TIME WORLD" in prompt
    auto = build_system_prompt("Explain this scripture verse", specialist="auto")
    assert "BIBLE STUDY" in auto


# ---- Voice adapters ----

def test_voice_adapters_fail_plainly_when_not_installed():
    if importlib.util.find_spec("faster_whisper") is None:
        with pytest.raises(voice_module.VoiceError, match="not installed"):
            voice_module.transcribe_audio(b"fake audio bytes", "clip.webm")
    if not voice_module.tts_available():
        with pytest.raises(voice_module.VoiceError, match="Piper"):
            voice_module.synthesize_speech("Hello Sir")
    with pytest.raises(voice_module.VoiceError, match="no text"):
        voice_module.synthesize_speech("   ")


def test_voice_speak_endpoint_is_honest_when_unconfigured(jarvis_env):
    if voice_module.tts_available():
        pytest.skip("Piper is configured in this environment")
    with TestClient(app) as client:
        response = client.post("/api/voice/speak", headers=HEADERS, json={"text": "Hello Sir"})
        assert response.status_code == 503
        assert "Piper" in response.json()["detail"]


# ---- Status / health ----

def test_status_and_health_report_integrations(jarvis_env, no_integrations):
    with TestClient(app) as client:
        status = client.get("/api/status")
        assert status.status_code == 200
        body = status.json()
        assert body["integrations"]["calendar"] is False
        assert body["integrations"]["email_read"] is False
        assert "voice" in body
        health = client.get("/api/health")
        assert health.status_code == 200
        checks = health.json()["checks"]
        assert checks["database"]["ok"] is True
        assert checks["calendar"]["ok"] is False
