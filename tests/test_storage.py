"""Secure storage: live inventory/permissions report, AES-256-GCM encrypted
backups (the only form allowed off-machine), passphrase custody rules
(env/file only — never tool arguments), wrong-passphrase plain failures,
encrypted restore, and the /api/storage surface."""

from __future__ import annotations

import os
import stat

import db
import storage
from config import CONFIG
from fastapi.testclient import TestClient
from main import app
from tools import execute_approved, execute_tool

HEADERS = {"X-Jarvis-Token": "test-token"}
PASSPHRASE = "correct horse battery staple — Sir's vault phrase"


def _approve(prepared):
    assert prepared.get("approval_required") is True, prepared
    approval_id = prepared["data"]["approval_id"]
    db.resolve_approval(approval_id, True)
    return execute_approved(approval_id)


def _clear_passphrase(monkeypatch):
    monkeypatch.delenv("JARVIS_BACKUP_PASSPHRASE", raising=False)
    path = CONFIG.data_dir / "backup_passphrase"
    if path.exists():
        path.unlink()


def test_storage_report_inventory(jarvis_env, monkeypatch):
    _clear_passphrase(monkeypatch)
    report = storage.storage_report()
    assert report["database"]["integrity_check"] == "ok"
    assert report["database"]["journal_mode"] == "wal"
    assert report["database"]["tables"] > 20
    # The report reflects reality: a loose data dir is flagged, a tight one is not.
    os.chmod(CONFIG.data_dir, 0o755)
    loose = storage.storage_report()
    assert loose["permissions"]["data_dir"] == "0o755"
    assert any("want 0o700" in p for p in loose["problems"])
    os.chmod(CONFIG.data_dir, 0o700)
    tight = storage.storage_report()
    assert tight["permissions"]["data_dir"] == "0o700"
    assert not any("want 0o700" in p for p in tight["problems"])
    assert report["passphrase"]["configured"] is False
    assert report["passphrase"]["source"] == "none"
    assert any("passphrase" in a for a in report["advice"])
    assert report["disk"]["free_bytes"] > 0


def test_create_without_passphrase_fails_plainly(jarvis_env, monkeypatch):
    _clear_passphrase(monkeypatch)
    try:
        storage.create_encrypted_backup()
        raise AssertionError("expected StorageError")
    except storage.StorageError as exc:
        assert "No backup passphrase configured" in str(exc)
    # Through the tool layer the approval gate comes first; approval then fails plainly.
    prepared = execute_tool("create_encrypted_backup", {})
    result = _approve(prepared)
    assert result["ok"] is False and "passphrase" in result["error"]
    assert storage.list_encrypted_backups() == []


def test_encrypted_backup_round_trip(jarvis_env, monkeypatch):
    monkeypatch.setenv("JARVIS_BACKUP_PASSPHRASE", PASSPHRASE)
    created = _approve(execute_tool("create_encrypted_backup", {}))
    assert created["ok"] is True, created
    name = created["data"]["name"]
    assert name.endswith(".db.enc")
    blob = (CONFIG.data_dir / "backups" / name).read_bytes()
    assert blob[:len(storage.MAGIC)] == storage.MAGIC
    assert b"SQLite format 3" not in blob[:200]  # ciphertext, not a plain database
    # The temporary plaintext snapshot is removed after encryption.
    assert db.list_backups() == []

    wrong = execute_tool("restore_encrypted_backup", {"name": name})
    # (gate first) — decrypt directly with a wrong passphrase for the crypto check:
    try:
        storage.decrypt_backup(name, passphrase=b"definitely the wrong passphrase")
        raise AssertionError("expected StorageError")
    except storage.StorageError as exc:
        assert "wrong passphrase" in str(exc)

    decrypted = storage.decrypt_backup(name)
    assert decrypted["integrity_check"] == "ok"
    listed = storage.list_encrypted_backups()
    assert listed and listed[0]["valid_header"] is True


def test_passphrase_file_source_and_permissions(jarvis_env, monkeypatch):
    _clear_passphrase(monkeypatch)
    path = CONFIG.data_dir / "backup_passphrase"
    path.write_text(PASSPHRASE + "\n", encoding="utf-8")
    os.chmod(path, 0o644)
    status = storage.passphrase_status()
    assert status["source"] == "file" and status["configured"] is True
    assert status["mode_ok"] is False
    report = storage.storage_report()
    assert any("0600" in p for p in report["problems"])
    os.chmod(path, 0o600)
    assert storage.passphrase_status()["mode_ok"] is True

    path.write_text("short", encoding="utf-8")
    assert storage.passphrase_status()["configured"] is False


def test_restore_encrypted_backup_recovers_data(jarvis_env, monkeypatch):
    monkeypatch.setenv("JARVIS_BACKUP_PASSPHRASE", PASSPHRASE)
    db.add_memory("profile", "Restore-marker fact for the storage drill.", "test")
    created = _approve(execute_tool("create_encrypted_backup", {}))
    assert created["ok"] is True
    with db.connect() as conn:
        conn.execute("DELETE FROM memories WHERE content LIKE 'Restore-marker%'")
    assert not db.search_memories("Restore-marker")
    restored = _approve(execute_tool("restore_encrypted_backup", {"name": created["data"]["name"]}))
    assert restored["ok"] is True, restored
    assert db.search_memories("Restore-marker")


def test_storage_api(jarvis_env, monkeypatch):
    monkeypatch.setenv("JARVIS_BACKUP_PASSPHRASE", PASSPHRASE)
    with TestClient(app) as client:
        report = client.get("/api/storage/report", headers=HEADERS)
        assert report.status_code == 200, report.text
        assert report.json()["database"]["integrity_check"] == "ok"

        denied = client.get("/api/storage/report")
        assert denied.status_code == 401

        created = client.post("/api/storage/encrypted-backup", headers=HEADERS)
        assert created.status_code == 409  # approval gate
        pending = [a for a in db.pending_approvals() if a["tool"] == "create_encrypted_backup"]
        assert pending
        decision = client.post(f"/api/approvals/{pending[-1]['id']}/decision",
                               headers=HEADERS, json={"approve": True})
        assert decision.json()["ok"] is True
        after = client.get("/api/storage/report", headers=HEADERS)
        assert after.json()["backups"]["encrypted_count"] == 1

        bad_restore = client.post("/api/storage/restore-encrypted", headers=HEADERS,
                                  json={"name": "../escape.db.enc"})
        assert bad_restore.status_code == 409  # gated first; name validated on execution
        assert stat.S_IMODE((CONFIG.data_dir / "backups").stat().st_mode) == 0o700
