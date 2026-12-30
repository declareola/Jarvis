"""SQLite storage with FTS5 keyword search. All timestamps in UTC."""

from __future__ import annotations

import json
import shutil
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, Iterator

from config import CONFIG
from security import format_lagos, fts_query, parse_utc, redact_sensitive, sensitive_content, utc_iso

MEMORY_CATEGORIES = (
    "profile",
    "preference",
    "project",
    "decision",
    "correction",
    "temporary",
)


def new_id() -> str:
    return uuid.uuid4().hex[:12]


def _refuse_sensitive(value: Any) -> None:
    """Keep the storage layer safe even when a caller bypasses the API."""
    if isinstance(value, str):
        secret = sensitive_content(value)
        if secret:
            raise ValueError(secret)
    elif isinstance(value, dict):
        for item in value.values():
            _refuse_sensitive(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _refuse_sensitive(item)


def _text(value: Any, label: str, *, allow_empty: bool = True) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{label} must be text.")
    value = value.strip()
    if not allow_empty and not value:
        raise ValueError(f"{label} must not be empty.")
    return value


def _utc_text(value: Any, label: str) -> str:
    text = _text(value, label, allow_empty=False)
    try:
        return utc_iso(parse_utc(text))
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{label} must be a valid ISO timestamp.") from exc


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    CONFIG.db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(CONFIG.db_path), timeout=15, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


SCHEMA = """
CREATE TABLE IF NOT EXISTS messages (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_session ON messages(session_id, created_at);

CREATE TABLE IF NOT EXISTS memories (
    id TEXT PRIMARY KEY,
    category TEXT NOT NULL,
    content TEXT NOT NULL,
    source TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'confirmed',
    expires_at TEXT,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    objective TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'unverified',
    next_action TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL,
    status_updated_at TEXT
);

CREATE TABLE IF NOT EXISTS decisions (
    id TEXT PRIMARY KEY,
    project_id TEXT REFERENCES projects(id) ON DELETE CASCADE,
    decision TEXT NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS reminders (
    id TEXT PRIMARY KEY,
    text TEXT NOT NULL,
    due_at TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'pending',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tool_log (
    id TEXT PRIMARY KEY,
    tool TEXT NOT NULL,
    input TEXT NOT NULL,
    result TEXT NOT NULL,
    approved INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS approvals (
    id TEXT PRIMARY KEY,
    tool TEXT NOT NULL,
    input TEXT NOT NULL,
    preview TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    created_at TEXT NOT NULL,
    resolved_at TEXT
);

CREATE TABLE IF NOT EXISTS notifications (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    message TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts USING fts5(content, category, content='memories', content_rowid='rowid');
CREATE TRIGGER IF NOT EXISTS memories_ai AFTER INSERT ON memories BEGIN
  INSERT INTO memories_fts(rowid, content, category) VALUES (new.rowid, new.content, new.category);
END;
CREATE TRIGGER IF NOT EXISTS memories_ad AFTER DELETE ON memories BEGIN
  INSERT INTO memories_fts(memories_fts, rowid, content, category) VALUES('delete', old.rowid, old.content, old.category);
END;
CREATE TRIGGER IF NOT EXISTS memories_au AFTER UPDATE ON memories BEGIN
  INSERT INTO memories_fts(memories_fts, rowid, content, category) VALUES('delete', old.rowid, old.content, old.category);
  INSERT INTO memories_fts(rowid, content, category) VALUES (new.rowid, new.content, new.category);
END;

CREATE VIRTUAL TABLE IF NOT EXISTS projects_fts USING fts5(name, objective, next_action, content='projects', content_rowid='rowid');
CREATE TRIGGER IF NOT EXISTS projects_ai AFTER INSERT ON projects BEGIN
  INSERT INTO projects_fts(rowid, name, objective, next_action) VALUES (new.rowid, new.name, new.objective, new.next_action);
END;
CREATE TRIGGER IF NOT EXISTS projects_ad AFTER DELETE ON projects BEGIN
  INSERT INTO projects_fts(projects_fts, rowid, name, objective, next_action) VALUES('delete', old.rowid, old.name, old.objective, old.next_action);
END;
CREATE TRIGGER IF NOT EXISTS projects_au AFTER UPDATE ON projects BEGIN
  INSERT INTO projects_fts(projects_fts, rowid, name, objective, next_action) VALUES('delete', old.rowid, old.name, old.objective, old.next_action);
  INSERT INTO projects_fts(rowid, name, objective, next_action) VALUES (new.rowid, new.name, new.objective, new.next_action);
END;
"""


TIMESTAMP_COLUMNS = {
    "messages": ("created_at",),
    "memories": ("updated_at", "expires_at"),
    "projects": ("updated_at", "status_updated_at"),
    "decisions": ("created_at",),
    "reminders": ("due_at", "created_at"),
    "tool_log": ("created_at",),
    "approvals": ("created_at", "resolved_at"),
    "notifications": ("created_at",),
}


def _normalize_stored_timestamps(conn: sqlite3.Connection) -> None:
    """One-time migration to fixed-width UTC ISO timestamps."""
    for table, columns in TIMESTAMP_COLUMNS.items():
        selected = ", ".join(columns)
        rows = conn.execute(f"SELECT rowid AS _rowid, {selected} FROM {table}").fetchall()
        for row in rows:
            changes: dict[str, str] = {}
            for column in columns:
                value = row[column]
                if value is None:
                    continue
                try:
                    normalized = utc_iso(parse_utc(value))
                except (TypeError, ValueError, OverflowError):
                    continue
                if normalized != value:
                    changes[column] = normalized
            if changes:
                assignments = ", ".join(f"{column}=?" for column in changes)
                conn.execute(
                    f"UPDATE {table} SET {assignments} WHERE rowid=?",
                    (*changes.values(), row["_rowid"]),
                )


def init_db(seed_if_empty: bool = True) -> None:
    with connect() as conn:
        conn.executescript(SCHEMA)
        project_columns = {row["name"] for row in conn.execute("PRAGMA table_info(projects)")}
        if "status_updated_at" not in project_columns:
            conn.execute("ALTER TABLE projects ADD COLUMN status_updated_at TEXT")
        conn.execute("UPDATE projects SET status_updated_at=updated_at WHERE status_updated_at IS NULL")
        if conn.execute("PRAGMA user_version").fetchone()[0] < 1:
            _normalize_stored_timestamps(conn)
            conn.execute("PRAGMA user_version=1")
        if seed_if_empty:
            count = conn.execute("SELECT COUNT(*) FROM projects").fetchone()[0]
            if count == 0:
                seed(conn)


def seed(conn: sqlite3.Connection) -> None:
    """Seed confirmed profile facts and the portfolio from Sir's charter."""
    now = utc_iso()
    profile = [
        ("profile", "Sir is Olabode Johnson Ilesanmi, based in Nigeria (Africa/Lagos, UTC+1)."),
        ("profile", "Sir is an author, technology professional, AI product builder, entrepreneur, football media creator and Christian."),
        ("profile", "Sir has a Computer Science degree from Madonna University, Okija (Second Class Upper) and works with ITECH GROUPS NIGERIA."),
        ("preference", "Sir strongly dislikes artificial AI-sounding writing: use plain language, be direct, avoid em dashes, exaggerated claims, and unnecessary headings or bold."),
        ("preference", "Be brief by default (1-3 sentences unless the task needs detail). Never invent facts, quotes, statistics or tool results."),
        ("preference", "For Bible study, prefer the King James Version (KJV), name the translation, explain context and distinguish interpretation from scripture."),
        ("preference", "Prime Time World is Sir's football media brand (@prime_time_world); verify current-season facts before publication. OLAR Couture is his fashion brand; do not add unwanted logos or handles to its visuals."),
        ("preference", "Times are shown in Africa/Lagos (WAT); project status older than 14 days must be flagged 'check before relying'."),
    ]
    for category, content in profile:
        conn.execute(
            "INSERT INTO memories(id, category, content, source, status, updated_at) VALUES (?,?,?,?,?,?)",
            (new_id(), category, content, "told by Sir", "confirmed", now),
        )

    projects = [
        ("PAIOS", "Personal AI Operating System coordinating Sir's work and projects."),
        ("AfriScope AI", "AI decision-support platform for African development systems."),
        ("Decision Layer", "Decision-support product for executive and institutional choices."),
        ("Enterprise Business Performance Intelligence", "Business intelligence dashboard for revenue, profitability and operations."),
        ("Fleet Operations Intelligence", "Fleet and inventory analytics platform."),
        ("Tax Technology and Civic Transparency", "Technology for tax administration and public financial accountability."),
        ("Prime Time World", "Football media brand, content strategy and audience growth."),
        ("OLAR Couture", "Fashion and bridal creative direction and marketing."),
        ("Publishing Portfolio", "Books, manuscripts, covers and KDP publishing continuity."),
    ]
    for name, objective in projects:
        conn.execute(
            "INSERT INTO projects(id, name, objective, status, next_action, updated_at, status_updated_at) VALUES (?,?,?,?,?,?,?)",
            (
                new_id(),
                name,
                objective,
                "unverified",
                "Confirm current status and next deliverable with Sir",
                now,
                now,
            ),
        )


def rows_to_dicts(rows: list[sqlite3.Row]) -> list[dict[str, Any]]:
    return [dict(r) for r in rows]


# ---- Messages ----

def add_message(session_id: str, role: str, content: str) -> dict[str, Any]:
    _refuse_sensitive(content)
    row = {"id": new_id(), "session_id": session_id, "role": role, "content": content, "created_at": utc_iso()}
    with connect() as conn:
        conn.execute(
            "INSERT INTO messages(id, session_id, role, content, created_at) VALUES (:id,:session_id,:role,:content,:created_at)",
            row,
        )
    return row


def get_messages(session_id: str, limit: int = 100) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM messages WHERE session_id=? ORDER BY created_at DESC, rowid DESC LIMIT ?",
            (session_id, limit),
        ).fetchall()
    return list(reversed(rows_to_dicts(rows)))


def clear_session(session_id: str) -> None:
    with connect() as conn:
        conn.execute("DELETE FROM messages WHERE session_id=?", (session_id,))


# ---- Memories ----

def list_memories(category: str = "", query: str = "") -> list[dict[str, Any]]:
    now = utc_iso()
    with connect() as conn:
        if query:
            rows = conn.execute(
                """SELECT m.* FROM memories m JOIN memories_fts f ON f.rowid = m.rowid
                   WHERE memories_fts MATCH ? AND (m.expires_at IS NULL OR m.expires_at > ?)
                   ORDER BY m.updated_at DESC""",
                (fts_query(query), now),
            ).fetchall()
        elif category:
            rows = conn.execute(
                "SELECT * FROM memories WHERE category=? AND (expires_at IS NULL OR expires_at > ?) ORDER BY updated_at DESC",
                (category, now),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM memories WHERE expires_at IS NULL OR expires_at > ? ORDER BY updated_at DESC",
                (now,),
            ).fetchall()
    return rows_to_dicts(rows)


def search_memories(query: str, limit: int = 6) -> list[dict[str, Any]]:
    q = fts_query(query)
    now = utc_iso()
    with connect() as conn:
        rows = conn.execute(
            """SELECT m.*, bm25(memories_fts) AS rank FROM memories m
               JOIN memories_fts ON memories_fts.rowid = m.rowid
               WHERE memories_fts MATCH ? AND (m.expires_at IS NULL OR m.expires_at > ?)
               ORDER BY rank LIMIT ?""",
            (q, now, limit),
        ).fetchall()
        if not rows:
            tokens = [t for t in query.lower().split() if len(t) > 2]
            all_rows = conn.execute(
                "SELECT * FROM memories WHERE expires_at IS NULL OR expires_at > ? ORDER BY updated_at DESC",
                (now,),
            ).fetchall()
            hits = [dict(r) for r in all_rows if any(t in r["content"].lower() for t in tokens)]
            return hits[:limit]
    return rows_to_dicts(rows)


def get_memory(memory_id: str) -> dict[str, Any] | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM memories WHERE id=?", (memory_id,)).fetchone()
    return dict(row) if row else None


def add_memory(category: str, content: str, source: str, status: str = "confirmed", expires_at: str | None = None) -> dict[str, Any]:
    category = _text(category, "Memory category", allow_empty=False)
    if category not in MEMORY_CATEGORIES:
        raise ValueError("Invalid memory category.")
    content = _text(content, "Memory content", allow_empty=False)
    source = _text(source, "Memory source", allow_empty=False)
    if source not in ("told by Sir", "suggested by JARVIS and confirmed"):
        raise ValueError("Invalid memory source.")
    status = _text(status, "Memory status", allow_empty=False)
    if status != "confirmed":
        raise ValueError("Only confirmed memories may be saved.")
    _refuse_sensitive(content)
    if category == "temporary" and expires_at is None:
        expires_at = utc_iso(datetime.now(timezone.utc) + timedelta(hours=24))
    expires_at = _utc_text(expires_at, "Memory expiry") if expires_at is not None else None
    now = utc_iso()
    with connect() as conn:
        # Re-saving the same fact refreshes it instead of creating duplicates.
        existing = conn.execute(
            "SELECT id FROM memories WHERE category=? AND content=? ORDER BY updated_at DESC LIMIT 1",
            (category, content),
        ).fetchone()
        if existing:
            conn.execute(
                "UPDATE memories SET source=?, status=?, expires_at=?, updated_at=? WHERE id=?",
                (source, status, expires_at, now, existing["id"]),
            )
            row = conn.execute("SELECT * FROM memories WHERE id=?", (existing["id"],)).fetchone()
            return dict(row)
        row = {
            "id": new_id(),
            "category": category,
            "content": content,
            "source": source,
            "status": status,
            "expires_at": expires_at,
            "updated_at": now,
        }
        conn.execute(
            """INSERT INTO memories(id, category, content, source, status, expires_at, updated_at)
               VALUES (:id,:category,:content,:source,:status,:expires_at,:updated_at)""",
            row,
        )
    return row


def update_memory(memory_id: str, fields: dict[str, Any]) -> dict[str, Any] | None:
    if not isinstance(fields, dict):
        raise ValueError("Memory fields must be an object.")
    _refuse_sensitive(fields)
    allowed = {"category", "content", "source", "status", "expires_at"}
    unknown = set(fields) - allowed
    if unknown:
        raise ValueError(f"Unknown memory field(s): {', '.join(sorted(unknown))}")
    fields = dict(fields)
    if "category" in fields:
        fields["category"] = _text(fields["category"], "Memory category", allow_empty=False)
        if fields["category"] not in MEMORY_CATEGORIES:
            raise ValueError("Invalid memory category.")
    if "content" in fields:
        fields["content"] = _text(fields["content"], "Memory content", allow_empty=False)
    if "source" in fields:
        fields["source"] = _text(fields["source"], "Memory source", allow_empty=False)
        if fields["source"] not in ("told by Sir", "suggested by JARVIS and confirmed"):
            raise ValueError("Invalid memory source.")
    if "status" in fields:
        fields["status"] = _text(fields["status"], "Memory status", allow_empty=False)
        if fields["status"] != "confirmed":
            raise ValueError("Only confirmed memories may be saved.")
    if "expires_at" in fields:
        fields["expires_at"] = _utc_text(fields["expires_at"], "Memory expiry") if fields["expires_at"] is not None else None
    if "category" in fields and "expires_at" not in fields:
        if fields["category"] == "temporary":
            fields["expires_at"] = utc_iso(datetime.now(timezone.utc) + timedelta(hours=24))
        else:
            fields["expires_at"] = None
    if not fields:
        return get_memory(memory_id)
    fields["updated_at"] = utc_iso()
    sets = ", ".join(f"{k}=:{k}" for k in fields)
    with connect() as conn:
        cur = conn.execute(f"UPDATE memories SET {sets} WHERE id=:id", {**fields, "id": memory_id})
        if not cur.rowcount:
            return None
        row = conn.execute("SELECT * FROM memories WHERE id=?", (memory_id,)).fetchone()
    return dict(row) if row else None


def delete_memory(memory_id: str) -> bool:
    with connect() as conn:
        cur = conn.execute("DELETE FROM memories WHERE id=?", (memory_id,))
    return bool(cur.rowcount)


# ---- Projects & decisions ----

def list_projects(query: str = "") -> list[dict[str, Any]]:
    with connect() as conn:
        if query:
            rows = conn.execute(
                """SELECT p.* FROM projects p JOIN projects_fts f ON f.rowid = p.rowid
                   WHERE projects_fts MATCH ? ORDER BY p.updated_at DESC""",
                (fts_query(query),),
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM projects ORDER BY updated_at DESC").fetchall()
    return rows_to_dicts(rows)


def get_project(project: str) -> dict[str, Any] | None:
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM projects WHERE lower(name)=lower(?) OR id=?", (project, project)
        ).fetchone()
    return dict(row) if row else None


def add_project(name: str, objective: str = "", status: str = "unverified", next_action: str = "") -> dict[str, Any]:
    name = _text(name, "Project name", allow_empty=False)
    objective = _text(objective, "Project objective")
    status = _text(status, "Project status", allow_empty=False)
    next_action = _text(next_action, "Project next action")
    _refuse_sensitive({"name": name, "objective": objective, "status": status, "next_action": next_action})
    now = utc_iso()
    row = {"id": new_id(), "name": name, "objective": objective, "status": status, "next_action": next_action, "updated_at": now, "status_updated_at": now}
    with connect() as conn:
        conn.execute(
            "INSERT INTO projects(id,name,objective,status,next_action,updated_at,status_updated_at) VALUES (:id,:name,:objective,:status,:next_action,:updated_at,:status_updated_at)",
            row,
        )
    return row


def update_project(project: str, fields: dict[str, Any]) -> dict[str, Any] | None:
    _refuse_sensitive(fields)
    allowed = {"name", "objective", "status", "next_action"}
    unknown = set(fields) - allowed
    if unknown:
        raise ValueError(f"Unknown project field(s): {', '.join(sorted(unknown))}")
    fields = dict(fields)
    for key in ("name", "objective", "status", "next_action"):
        if key in fields:
            fields[key] = _text(fields[key], f"Project {key}", allow_empty=key in {"objective", "next_action"})
    if not fields:
        return get_project(project)
    status_changed = "status" in fields
    now = utc_iso()
    fields["updated_at"] = now
    if status_changed:
        fields["status_updated_at"] = now
    sets = ", ".join(f"{k}=:{k}" for k in fields)
    with connect() as conn:
        row = conn.execute("SELECT * FROM projects WHERE lower(name)=lower(?) OR id=?", (project, project)).fetchone()
        if not row:
            return None
        conn.execute(f"UPDATE projects SET {sets} WHERE id=:id", {**fields, "id": row["id"]})
        updated = conn.execute("SELECT * FROM projects WHERE id=?", (row["id"],)).fetchone()
    return dict(updated) if updated else None


def add_decision(project_id: str, decision: str, reason: str = "") -> dict[str, Any]:
    project_id = _text(project_id, "Project id", allow_empty=False)
    decision = _text(decision, "Decision", allow_empty=False)
    reason = _text(reason, "Decision reason")
    _refuse_sensitive({"decision": decision, "reason": reason})
    row = {"id": new_id(), "project_id": project_id, "decision": decision, "reason": reason, "created_at": utc_iso()}
    with connect() as conn:
        conn.execute(
            "INSERT INTO decisions(id,project_id,decision,reason,created_at) VALUES (:id,:project_id,:decision,:reason,:created_at)",
            row,
        )
    return row


def list_decisions(project_id: str = "") -> list[dict[str, Any]]:
    with connect() as conn:
        if project_id:
            rows = conn.execute("SELECT * FROM decisions WHERE project_id=? ORDER BY created_at DESC", (project_id,)).fetchall()
        else:
            rows = conn.execute("SELECT * FROM decisions ORDER BY created_at DESC").fetchall()
    return rows_to_dicts(rows)


# ---- Reminders ----

def add_reminder(text: str, due_at: str) -> dict[str, Any]:
    text = _text(text, "Reminder text", allow_empty=False)
    due_at = _utc_text(due_at, "Reminder due time")
    _refuse_sensitive(text)
    row = {"id": new_id(), "text": text, "due_at": due_at, "state": "pending", "created_at": utc_iso()}
    with connect() as conn:
        conn.execute(
            "INSERT INTO reminders(id,text,due_at,state,created_at) VALUES (:id,:text,:due_at,:state,:created_at)",
            row,
        )
    return row


def list_reminders(state: str = "") -> list[dict[str, Any]]:
    with connect() as conn:
        if state:
            rows = conn.execute("SELECT * FROM reminders WHERE state=? ORDER BY due_at ASC", (state,)).fetchall()
        else:
            rows = conn.execute("SELECT * FROM reminders ORDER BY due_at ASC").fetchall()
    return rows_to_dicts(rows)


def get_reminder(reminder_id: str) -> dict[str, Any] | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM reminders WHERE id=?", (reminder_id,)).fetchone()
    return dict(row) if row else None


def update_reminder(reminder_id: str, fields: dict[str, Any]) -> dict[str, Any] | None:
    if not isinstance(fields, dict):
        raise ValueError("Reminder fields must be an object.")
    _refuse_sensitive(fields)
    allowed = {"text", "due_at", "state"}
    unknown = set(fields) - allowed
    if unknown:
        raise ValueError(f"Unknown reminder field(s): {', '.join(sorted(unknown))}")
    fields = dict(fields)
    if "text" in fields:
        fields["text"] = _text(fields["text"], "Reminder text", allow_empty=False)
    if "due_at" in fields:
        fields["due_at"] = _utc_text(fields["due_at"], "Reminder due time")
    if "state" in fields:
        fields["state"] = _text(fields["state"], "Reminder state", allow_empty=False)
        if fields["state"] not in {"pending", "fired", "cancelled"}:
            raise ValueError("Invalid reminder state.")
    if not fields:
        return None
    sets = ", ".join(f"{k}=:{k}" for k in fields)
    with connect() as conn:
        cur = conn.execute(f"UPDATE reminders SET {sets} WHERE id=:id", {**fields, "id": reminder_id})
        if not cur.rowcount:
            return None
        row = conn.execute("SELECT * FROM reminders WHERE id=?", (reminder_id,)).fetchone()
    return dict(row) if row else None


def delete_reminder(reminder_id: str) -> bool:
    with connect() as conn:
        cur = conn.execute("DELETE FROM reminders WHERE id=?", (reminder_id,))
    return bool(cur.rowcount)


def due_reminders() -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM reminders WHERE state='pending' AND due_at <= ?", (utc_iso(),)).fetchall()
    return rows_to_dicts(rows)


def fire_due_reminder(reminder_id: str) -> dict[str, Any] | None:
    """Atomically fire one due reminder and return its notification.

    The state change, notification, and action-log row commit together. A second
    worker therefore cannot fire the same reminder, and a failed insert rolls
    back the state change so a later polling pass can retry it.
    """
    now = utc_iso()
    with connect() as conn:
        cur = conn.execute(
            "UPDATE reminders SET state='fired' WHERE id=? AND state='pending' AND due_at<=?",
            (reminder_id, now),
        )
        if not cur.rowcount:
            return None
        reminder = conn.execute("SELECT * FROM reminders WHERE id=?", (reminder_id,)).fetchone()
        if reminder is None:
            return None
        message = f"Reminder: {reminder['text']} (due {format_lagos(reminder['due_at'])})"
        _refuse_sensitive(message)
        notification = {
            "id": new_id(),
            "kind": "reminder",
            "message": message,
            "created_at": now,
        }
        conn.execute(
            "INSERT INTO notifications(id,kind,message,created_at) VALUES (:id,:kind,:message,:created_at)",
            notification,
        )
        log = {
            "id": new_id(),
            "tool": "reminder_fired",
            "input": redact_sensitive(json.dumps({"id": reminder["id"], "text": reminder["text"]}, ensure_ascii=False)),
            "result": redact_sensitive(json.dumps({"fired_at": now, "notification_id": notification["id"]}, ensure_ascii=False)),
            "approved": 1,
            "created_at": now,
        }
        conn.execute(
            "INSERT INTO tool_log(id,tool,input,result,approved,created_at) VALUES (:id,:tool,:input,:result,:approved,:created_at)",
            log,
        )
        return notification


# ---- Approvals, logs, notifications ----

def add_approval(tool: str, tool_input: dict[str, Any], preview: dict[str, Any]) -> dict[str, Any]:
    _refuse_sensitive(tool_input)
    _refuse_sensitive(preview)
    row = {
        "id": new_id(),
        "tool": tool,
        "input": json.dumps(tool_input, ensure_ascii=False),
        "preview": json.dumps(preview, ensure_ascii=False),
        "status": "pending",
        "created_at": utc_iso(),
        "resolved_at": None,
    }
    with connect() as conn:
        conn.execute(
            "INSERT INTO approvals(id,tool,input,preview,status,created_at,resolved_at) VALUES (:id,:tool,:input,:preview,:status,:created_at,:resolved_at)",
            row,
        )
    return row


def get_approval(approval_id: str) -> dict[str, Any] | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM approvals WHERE id=?", (approval_id,)).fetchone()
    return dict(row) if row else None


def pending_approvals() -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM approvals WHERE status='pending' ORDER BY created_at DESC").fetchall()
    return rows_to_dicts(rows)


def resolve_approval(approval_id: str, approve: bool) -> dict[str, Any] | None:
    status = "approved" if approve else "cancelled"
    with connect() as conn:
        cur = conn.execute(
            "UPDATE approvals SET status=?, resolved_at=? WHERE id=? AND status='pending'",
            (status, utc_iso(), approval_id),
        )
        if not cur.rowcount:
            return None
        row = conn.execute("SELECT * FROM approvals WHERE id=?", (approval_id,)).fetchone()
    return dict(row) if row else None


def claim_approval(approval_id: str) -> dict[str, Any] | None:
    """Atomically claim an explicitly approved row for one execution."""
    with connect() as conn:
        cur = conn.execute(
            "UPDATE approvals SET status='executing' WHERE id=? AND status='approved'",
            (approval_id,),
        )
        if not cur.rowcount:
            return None
        row = conn.execute("SELECT * FROM approvals WHERE id=?", (approval_id,)).fetchone()
    return dict(row) if row else None


def finish_approval(approval_id: str, ok: bool) -> dict[str, Any] | None:
    with connect() as conn:
        cur = conn.execute(
            "UPDATE approvals SET status=?, resolved_at=? WHERE id=? AND status='executing'",
            ("completed" if ok else "failed", utc_iso(), approval_id),
        )
        if not cur.rowcount:
            return None
        row = conn.execute("SELECT * FROM approvals WHERE id=?", (approval_id,)).fetchone()
    return dict(row) if row else None


def add_log(tool: str, tool_input: Any, result: Any, approved: bool = False) -> dict[str, Any]:
    tool = redact_sensitive(str(tool) if tool is not None else "unknown")[:200]
    if tool == "search_web" and isinstance(tool_input, dict) and "query" in tool_input:
        query = str(tool_input["query"])
        markers = ("manuscript", "client name", "confidential", "private note", "bank statement")
        if len(query) > 160 or "\n" in query or any(marker in query.lower() for marker in markers):
            tool_input = {**tool_input, "query": "[REDACTED PRIVATE SEARCH QUERY]"}
    row = {
        "id": new_id(),
        "tool": tool,
        "input": redact_sensitive(json.dumps(tool_input, ensure_ascii=False, default=str))[:8000],
        "result": redact_sensitive(json.dumps(result, ensure_ascii=False, default=str))[:16000],
        "approved": int(bool(approved)),
        "created_at": utc_iso(),
    }
    with connect() as conn:
        conn.execute(
            "INSERT INTO tool_log(id,tool,input,result,approved,created_at) VALUES (:id,:tool,:input,:result,:approved,:created_at)",
            row,
        )
    return row


def list_log(limit: int = 100) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM tool_log ORDER BY created_at DESC, rowid DESC LIMIT ?", (limit,)).fetchall()
    return rows_to_dicts(rows)


def add_notification(kind: str, message: str) -> dict[str, Any]:
    _refuse_sensitive(message)
    row = {"id": new_id(), "kind": kind, "message": message, "created_at": utc_iso()}
    with connect() as conn:
        conn.execute("INSERT INTO notifications(id,kind,message,created_at) VALUES (:id,:kind,:message,:created_at)", row)
    return row


def list_notifications(since: str = "", last_id: str = "", limit: int = 50) -> list[dict[str, Any]]:
    """Return a deterministic notification page after an optional cursor.

    ``(created_at, id)`` is the cursor. The id locates the row's insertion
    sequence, so identical timestamps cannot skip rows or depend on random UUID order.
    """
    with connect() as conn:
        if since and last_id:
            rows = conn.execute(
                """SELECT * FROM notifications
                   WHERE created_at > ?
                      OR (created_at = ? AND rowid > COALESCE(
                          (SELECT rowid FROM notifications WHERE id=?), 0))
                   ORDER BY created_at ASC, rowid ASC LIMIT ?""",
                (since, since, last_id, limit),
            ).fetchall()
        elif since:
            rows = conn.execute(
                "SELECT * FROM notifications WHERE created_at > ? ORDER BY created_at ASC, rowid ASC LIMIT ?",
                (since, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM notifications ORDER BY created_at DESC, rowid DESC LIMIT ?", (limit,)
            ).fetchall()
    return rows_to_dicts(rows)


def export_all() -> dict[str, Any]:
    with connect() as conn:
        tables = ["messages", "memories", "projects", "decisions", "reminders", "tool_log", "approvals", "notifications"]
        return {t: rows_to_dicts(conn.execute(f"SELECT * FROM {t}").fetchall()) for t in tables}


def wipe_all() -> None:
    with connect() as conn:
        for table in ["messages", "memories", "projects", "decisions", "reminders", "tool_log", "approvals", "notifications"]:
            conn.execute(f"DELETE FROM {table}")
    # File-write backups can contain the same private content as approved
    # files. Remove them too; never follow a backup-directory symlink.
    backup_dir = CONFIG.data_dir / "backups"
    if backup_dir.is_symlink():
        backup_dir.unlink()
    elif backup_dir.exists():
        shutil.rmtree(backup_dir)
