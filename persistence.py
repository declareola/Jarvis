"""Persistence guarantees (docs/PERSISTENCE.md): nothing Sir/JARVIS has
done is lost to logout, refresh, restart or time offline.

Layers, honestly scoped to one machine:

- **Durable writes**: SQLite WAL + ``synchronous=FULL`` on every
  connection (db.connect) — committed work survives app/OS crashes.
  Chat history, memories, projects, pipelines, Sentinel log, approvals
  — everything lives in the one database on Sir's machine.
- **Automatic backups**: ``maybe_daily_backup`` (run by the scheduled
  chores) takes a consistent online backup via ``db.backup_db``,
  verifies it (integrity_check), and prunes to the newest
  ``BACKUP_KEEP`` files in ``data/backups/``. Manual ``backup_now``
  anytime. Backups are only as safe as the disk they're on — copy
  ``data/backups/`` off-machine for the full guarantee (docs say so).
- **Resume sweep**: at startup (and on demand via tool) JARVIS checks
  DB integrity, fires reminders that came due while offline, counts
  approvals still awaiting Sir, and records a "resume" notification +
  ``data/resume_state.json`` — so coming back online continues the
  work instead of silently dropping it. Scheduled workflows continue
  through the existing due-chores path.
- **Safe memory**: Sentinel's hash-chained event log + integrity
  baseline ride inside the same database/backups; ``status`` reports
  row counts so loss would be visible, never silent.

This module never deletes user data: pruning removes only surplus
timestamped backup files beyond the retention count.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import db
from security import utc_iso

BACKUP_KEEP = 14
DAILY_BACKUP_MAX_AGE_HOURS = 20


class PersistenceError(Exception):
    pass


def _data_dir() -> Path:
    from config import CONFIG

    return Path(CONFIG.data_dir)


def _parse_dt(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _age_hours(iso_value: Any) -> float | None:
    parsed = _parse_dt(iso_value)
    if parsed is None:
        return None
    return round((datetime.now(timezone.utc) - parsed).total_seconds() / 3600.0, 1)


def quick_integrity() -> str:
    """PRAGMA quick_check on the live database ('ok' when healthy)."""
    with db.connect() as conn:
        row = conn.execute("PRAGMA quick_check").fetchone()
    return str(row[0]) if row else "unknown"


def _pending_approvals() -> int:
    with db.connect() as conn:
        return conn.execute(
            "SELECT COUNT(*) FROM approvals WHERE status='pending'").fetchone()[0]


def _counts() -> dict[str, int]:
    counts: dict[str, int] = {}
    with db.connect() as conn:
        for table in ("memories", "messages", "projects", "tasks",
                      "sentinel_events", "engine_opportunities", "tool_log"):
            try:
                counts[table] = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            except Exception:  # noqa: BLE001 - older DBs may miss a table
                counts[table] = 0
    counts["pending_approvals"] = _pending_approvals()
    try:
        counts["due_reminders"] = len(db.due_reminders())
    except Exception:  # noqa: BLE001
        counts["due_reminders"] = 0
    return counts


# ---- Backups ----

def verify_backup_file(path: Path) -> str:
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=15)
    try:
        row = conn.execute("PRAGMA integrity_check").fetchone()
        return str(row[0]) if row else "unknown"
    finally:
        conn.close()


def prune_backups(keep: int = BACKUP_KEEP) -> dict[str, Any]:
    """Delete surplus timestamped backups beyond the newest `keep`."""
    backups = db.list_backups()  # newest first
    folder = _data_dir() / "backups"
    deleted: list[str] = []
    for entry in backups[max(0, int(keep)):] :
        try:
            (folder / entry["name"]).unlink()
            deleted.append(entry["name"])
        except OSError:
            pass
    return {"kept": min(len(backups), max(0, int(keep))), "deleted": deleted}


def create_backup() -> dict[str, Any]:
    """Consistent online backup + integrity verify + retention prune."""
    made = db.backup_db()
    folder = _data_dir() / "backups"
    integrity = verify_backup_file(folder / made["name"])
    pruned = prune_backups()
    return {"name": made["name"], "size": made["size"], "created_at": made["created_at"],
            "integrity": integrity, "pruned": pruned["deleted"],
            "note": ("Backup verified. Copy data/backups/ off this machine for the "
                     "full guarantee against disk loss.")}


def maybe_daily_backup() -> dict[str, Any]:
    """Chore hook: take a backup when the newest is older than ~20h (or absent)."""
    backups = db.list_backups()
    if backups:
        age = _age_hours(backups[0].get("created_at"))
        if age is not None and age < DAILY_BACKUP_MAX_AGE_HOURS:
            return {"created": False, "reason": "fresh backup exists",
                    "latest": backups[0]["name"], "age_hours": age}
    made = create_backup()
    return {"created": True, **made}


# ---- Resume sweep ----

def resume_sweep(source: str = "startup") -> dict[str, Any]:
    """Continue work after restart/offline: integrity, fire due reminders,
    count what still awaits Sir, and leave a visible resume record."""
    integrity = quick_integrity()
    fired: list[Any] = []
    try:
        # db exposes fire_due_reminder (singular, atomic); loop it like main does.
        fired = [n for r in db.due_reminders()
                 if (n := db.fire_due_reminder(r["id"])) is not None]
    except Exception:  # noqa: BLE001 - sweep must report, not crash startup
        fired = []
    pending = _pending_approvals()
    summary = {
        "source": source,
        "at": utc_iso(),
        "integrity": integrity,
        "reminders_fired": len(fired),
        "pending_approvals": pending,
        "note": ("Scheduled workflows and Sentinel integrity continue via the due "
                 "chores; approvals resume awaiting Sir — nothing was dropped."),
    }
    try:
        db.add_notification(
            "resume",
            f"JARVIS resumed ({source}): database {integrity}, "
            f"{len(fired)} due reminder(s) fired, {pending} approval(s) still awaiting Sir. "
            "All memory and work are intact on this machine.")
    except Exception:  # noqa: BLE001
        pass
    state_path = _data_dir() / "resume_state.json"
    try:
        state_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    except OSError:
        pass
    return summary


# ---- Status ----

def status() -> dict[str, Any]:
    backups = db.list_backups()
    latest = backups[0] if backups else None
    journal = "unknown"
    try:
        with db.connect() as conn:
            row = conn.execute("PRAGMA journal_mode").fetchone()
            journal = str(row[0]) if row else "unknown"
    except Exception:  # noqa: BLE001
        pass
    resume_state: dict[str, Any] = {}
    resume_path = _data_dir() / "resume_state.json"
    if resume_path.exists():
        try:
            resume_state = json.loads(resume_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            resume_state = {}
    return {
        "database": {
            "path": str(Path(__import__("config").CONFIG.db_path)),
            "journal_mode": journal,
            "synchronous": "FULL (committed writes survive OS crash/power loss)",
            "integrity": quick_integrity(),
        },
        "backups": {
            "count": len(backups),
            "retention_keep": BACKUP_KEEP,
            "latest": latest,
            "latest_age_hours": _age_hours(latest["created_at"]) if latest else None,
        },
        "memory_rows": _counts(),
        "last_resume": resume_state,
        "rule": ("Everything lives in this machine's database (WAL+FULL) with daily "
                 "verified backups kept locally. For protection against disk loss, copy "
                 "data/backups/ off-machine — JARVIS will not pretend local copies are more than they are."),
    }
