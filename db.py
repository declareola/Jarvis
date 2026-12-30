"""SQLite storage with FTS5 keyword search. All timestamps in UTC."""

from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import contextmanager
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
    updated_at TEXT NOT NULL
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

CREATE TABLE IF NOT EXISTS priorities (
    id TEXT PRIMARY KEY,
    position INTEGER NOT NULL UNIQUE CHECK (position BETWEEN 1 AND 3),
    title TEXT NOT NULL,
    project_id TEXT REFERENCES projects(id) ON DELETE SET NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS email_drafts (
    id TEXT PRIMARY KEY,
    to_addr TEXT NOT NULL,
    subject TEXT NOT NULL,
    body TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'draft',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_email_drafts_status ON email_drafts(status, updated_at);
CREATE INDEX IF NOT EXISTS idx_priorities_position ON priorities(position);

CREATE TABLE IF NOT EXISTS document_chunks (
    id TEXT PRIMARY KEY,
    path TEXT NOT NULL,
    rel_path TEXT NOT NULL,
    chunk_index INTEGER NOT NULL,
    text TEXT NOT NULL,
    pages INTEGER,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_doc_chunks_path ON document_chunks(path);

CREATE VIRTUAL TABLE IF NOT EXISTS documents_fts USING fts5(text, rel_path, content='document_chunks', content_rowid='rowid');
CREATE TRIGGER IF NOT EXISTS documents_ai AFTER INSERT ON document_chunks BEGIN
  INSERT INTO documents_fts(rowid, text, rel_path) VALUES (new.rowid, new.text, new.rel_path);
END;
CREATE TRIGGER IF NOT EXISTS documents_ad AFTER DELETE ON document_chunks BEGIN
  INSERT INTO documents_fts(documents_fts, rowid, text, rel_path) VALUES('delete', old.rowid, old.text, old.rel_path);
END;
CREATE TRIGGER IF NOT EXISTS documents_au AFTER UPDATE ON document_chunks BEGIN
  INSERT INTO documents_fts(documents_fts, rowid, text, rel_path) VALUES('delete', old.rowid, old.text, old.rel_path);
  INSERT INTO documents_fts(rowid, text, rel_path) VALUES (new.rowid, new.text, new.rel_path);
END;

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


def _migrate(conn: sqlite3.Connection) -> None:
    """Add columns introduced after a table was first created (existing DBs)."""
    columns = {row[1] for row in conn.execute("PRAGMA table_info(reminders)").fetchall()}
    if columns and "recurrence" not in columns:
        conn.execute("ALTER TABLE reminders ADD COLUMN recurrence TEXT NOT NULL DEFAULT ''")


def init_db(seed_if_empty: bool = True) -> None:
    with connect() as conn:
        conn.executescript(SCHEMA)
        _migrate(conn)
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
            "INSERT INTO projects(id, name, objective, status, next_action, updated_at) VALUES (?,?,?,?,?,?)",
            (
                new_id(),
                name,
                objective,
                "unverified",
                "Confirm current status and next deliverable with Sir",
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
    _refuse_sensitive(content)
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
    _refuse_sensitive(fields)
    allowed = {"category", "content", "source", "status", "expires_at"}
    fields = {k: v for k, v in fields.items() if k in allowed}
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
    _refuse_sensitive({"name": name, "objective": objective, "status": status, "next_action": next_action})
    row = {"id": new_id(), "name": name, "objective": objective, "status": status, "next_action": next_action, "updated_at": utc_iso()}
    with connect() as conn:
        conn.execute(
            "INSERT INTO projects(id,name,objective,status,next_action,updated_at) VALUES (:id,:name,:objective,:status,:next_action,:updated_at)",
            row,
        )
    return row


def update_project(project: str, fields: dict[str, Any]) -> dict[str, Any] | None:
    _refuse_sensitive(fields)
    allowed = {"name", "objective", "status", "next_action"}
    fields = {k: v for k, v in fields.items() if k in allowed}
    if not fields:
        return get_project(project)
    fields["updated_at"] = utc_iso()
    sets = ", ".join(f"{k}=:{k}" for k in fields)
    with connect() as conn:
        row = conn.execute("SELECT * FROM projects WHERE lower(name)=lower(?) OR id=?", (project, project)).fetchone()
        if not row:
            return None
        conn.execute(f"UPDATE projects SET {sets} WHERE id=:id", {**fields, "id": row["id"]})
        updated = conn.execute("SELECT * FROM projects WHERE id=?", (row["id"],)).fetchone()
    return dict(updated) if updated else None


def add_decision(project_id: str, decision: str, reason: str = "") -> dict[str, Any]:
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

REMINDER_RECURRENCES = ("", "daily", "weekly")


def add_reminder(text: str, due_at: str, recurrence: str = "") -> dict[str, Any]:
    _refuse_sensitive(text)
    if recurrence not in REMINDER_RECURRENCES:
        raise ValueError("Reminder recurrence must be '', 'daily' or 'weekly'.")
    row = {
        "id": new_id(),
        "text": text,
        "due_at": due_at,
        "state": "pending",
        "recurrence": recurrence,
        "created_at": utc_iso(),
    }
    with connect() as conn:
        conn.execute(
            """INSERT INTO reminders(id,text,due_at,state,recurrence,created_at)
               VALUES (:id,:text,:due_at,:state,:recurrence,:created_at)""",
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


def update_reminder(reminder_id: str, fields: dict[str, Any]) -> dict[str, Any] | None:
    allowed = {"text", "due_at", "state", "recurrence"}
    fields = {k: v for k, v in fields.items() if k in allowed}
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
        # Recurring reminders reschedule themselves in the same transaction:
        # fired once, next occurrence pending. One-shot reminders stop here.
        recurrence = reminder["recurrence"] if "recurrence" in reminder.keys() else ""
        if recurrence in {"daily", "weekly"}:
            from datetime import timedelta

            step = timedelta(days=1) if recurrence == "daily" else timedelta(weeks=1)
            next_due = utc_iso(parse_utc(reminder["due_at"]) + step)
            conn.execute(
                """INSERT INTO reminders(id,text,due_at,state,recurrence,created_at)
                   VALUES (?,?,?,?,?,?)""",
                (new_id(), reminder["text"], next_due, "pending", recurrence, now),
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
    if tool == "search_web" and isinstance(tool_input, dict) and "query" in tool_input:
        query = str(tool_input["query"])
        markers = ("manuscript", "client name", "confidential", "private note", "bank statement")
        if len(query) > 300 or "\n" in query or any(marker in query.lower() for marker in markers):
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


def list_notifications(since: str = "", limit: int = 50) -> list[dict[str, Any]]:
    with connect() as conn:
        if since:
            rows = conn.execute(
                "SELECT * FROM notifications WHERE created_at > ? ORDER BY created_at ASC LIMIT ?", (since, limit)
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM notifications ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
    return rows_to_dicts(rows)


def export_all() -> dict[str, Any]:
    with connect() as conn:
        tables = ["messages", "memories", "projects", "decisions", "reminders", "tool_log", "approvals", "notifications", "priorities", "email_drafts", "document_chunks"]
        return {t: rows_to_dicts(conn.execute(f"SELECT * FROM {t}").fetchall()) for t in tables}


def wipe_all() -> None:
    with connect() as conn:
        for table in ["messages", "memories", "projects", "decisions", "reminders", "tool_log", "approvals", "notifications", "priorities", "email_drafts", "document_chunks"]:
            conn.execute(f"DELETE FROM {table}")


def notification_exists(kind: str, created_prefix: str) -> bool:
    """True when a notification of this kind was already created on that date (UTC prefix)."""
    with connect() as conn:
        row = conn.execute(
            "SELECT 1 FROM notifications WHERE kind=? AND created_at LIKE ? LIMIT 1",
            (kind, created_prefix + "%"),
        ).fetchone()
    return row is not None


# ---- Priorities (Sir's top three) ----

def list_priorities() -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute(
            """SELECT pr.*, p.name AS project_name FROM priorities pr
               LEFT JOIN projects p ON p.id = pr.project_id
               ORDER BY pr.position ASC"""
        ).fetchall()
    return rows_to_dicts(rows)


def set_priority(position: int, title: str, project_id: str = "") -> dict[str, Any]:
    _refuse_sensitive(title)
    if position not in (1, 2, 3):
        raise ValueError("Priority position must be 1, 2 or 3.")
    title = title.strip()
    if not title:
        raise ValueError("Priority title must not be empty.")
    linked = project_id.strip() or None
    now = utc_iso()
    with connect() as conn:
        if linked is not None:
            exists = conn.execute("SELECT id FROM projects WHERE id=?", (linked,)).fetchone()
            if not exists:
                raise ValueError("Priority project not found.")
        existing = conn.execute("SELECT id FROM priorities WHERE position=?", (position,)).fetchone()
        if existing:
            conn.execute(
                "UPDATE priorities SET title=?, project_id=?, updated_at=? WHERE id=?",
                (title, linked, now, existing["id"]),
            )
            row_id = existing["id"]
        else:
            row_id = new_id()
            conn.execute(
                "INSERT INTO priorities(id,position,title,project_id,updated_at) VALUES (?,?,?,?,?)",
                (row_id, position, title, linked, now),
            )
        row = conn.execute(
            """SELECT pr.*, p.name AS project_name FROM priorities pr
               LEFT JOIN projects p ON p.id = pr.project_id WHERE pr.id=?""",
            (row_id,),
        ).fetchone()
    return dict(row)


def delete_priority(priority_id: str) -> bool:
    with connect() as conn:
        cur = conn.execute("DELETE FROM priorities WHERE id=?", (priority_id,))
    return bool(cur.rowcount)


# ---- Email drafts (read/draft in V2; sending always needs approval) ----

def add_draft(to_addr: str, subject: str, body: str) -> dict[str, Any]:
    _refuse_sensitive({"to": to_addr, "subject": subject, "body": body})
    now = utc_iso()
    row = {
        "id": new_id(),
        "to_addr": to_addr.strip(),
        "subject": subject.strip(),
        "body": body,
        "status": "draft",
        "created_at": now,
        "updated_at": now,
    }
    with connect() as conn:
        conn.execute(
            """INSERT INTO email_drafts(id,to_addr,subject,body,status,created_at,updated_at)
               VALUES (:id,:to_addr,:subject,:body,:status,:created_at,:updated_at)""",
            row,
        )
    return row


def get_draft(draft_id: str) -> dict[str, Any] | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM email_drafts WHERE id=?", (draft_id,)).fetchone()
    return dict(row) if row else None


def list_drafts(status: str = "") -> list[dict[str, Any]]:
    with connect() as conn:
        if status:
            rows = conn.execute(
                "SELECT * FROM email_drafts WHERE status=? ORDER BY updated_at DESC", (status,)
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM email_drafts ORDER BY updated_at DESC").fetchall()
    return rows_to_dicts(rows)


def update_draft(draft_id: str, fields: dict[str, Any]) -> dict[str, Any] | None:
    _refuse_sensitive(fields)
    allowed = {"to_addr", "subject", "body", "status"}
    fields = {k: v for k, v in fields.items() if k in allowed}
    if not fields:
        return get_draft(draft_id)
    fields["updated_at"] = utc_iso()
    sets = ", ".join(f"{k}=:{k}" for k in fields)
    with connect() as conn:
        cur = conn.execute(f"UPDATE email_drafts SET {sets} WHERE id=:id", {**fields, "id": draft_id})
        if not cur.rowcount:
            return None
        row = conn.execute("SELECT * FROM email_drafts WHERE id=?", (draft_id,)).fetchone()
    return dict(row) if row else None


def delete_draft(draft_id: str) -> bool:
    with connect() as conn:
        cur = conn.execute("DELETE FROM email_drafts WHERE id=?", (draft_id,))
    return bool(cur.rowcount)


def set_draft_status(draft_id: str, status: str) -> dict[str, Any] | None:
    return update_draft(draft_id, {"status": status})


# ---- Backup & restore (M3: back up, restore once, prove it) ----

BACKUP_PREFIX = "jarvis-backup-"


def _backups_dir() -> Any:
    folder = CONFIG.data_dir / "backups"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def backup_db() -> dict[str, Any]:
    """Take a consistent online backup of the SQLite database."""
    import datetime as _dt

    stamp = _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    name = f"{BACKUP_PREFIX}{stamp}.db"
    dest = _backups_dir() / name
    suffix = 1
    while dest.exists():
        suffix += 1
        name = f"{BACKUP_PREFIX}{stamp}-{suffix}.db"
        dest = _backups_dir() / name
    src = sqlite3.connect(str(CONFIG.db_path), timeout=15)
    try:
        dst = sqlite3.connect(str(dest), timeout=15)
        try:
            with dst:
                src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()
    return {"name": name, "size": dest.stat().st_size, "created_at": utc_iso()}


def list_backups() -> list[dict[str, Any]]:
    folder = _backups_dir()
    out = []
    for path in sorted(folder.glob(f"{BACKUP_PREFIX}*.db"), key=lambda p: p.name, reverse=True):
        try:
            stat = path.stat()
            created = _dt_from_name(path.name) or utc_iso(_dt_from_mtime(stat.st_mtime))
        except OSError:
            continue
        out.append({"name": path.name, "size": stat.st_size, "created_at": created})
    return out


def _dt_from_name(name: str) -> str | None:
    import datetime as _dt

    raw = name[len(BACKUP_PREFIX):-3] if name.startswith(BACKUP_PREFIX) and name.endswith(".db") else ""
    raw = raw.split("-")[0]
    try:
        parsed = _dt.datetime.strptime(raw, "%Y%m%dT%H%M%S%fZ").replace(tzinfo=_dt.timezone.utc)
    except ValueError:
        return None
    return utc_iso(parsed)


def _dt_from_mtime(mtime: float) -> Any:
    import datetime as _dt

    return _dt.datetime.fromtimestamp(mtime, tz=_dt.timezone.utc)


def restore_backup(name: str) -> dict[str, Any]:
    """Restore a backup created by backup_db(). The name must be a plain backup filename."""
    if not isinstance(name, str) or "/" in name or "\\" in name or ".." in name:
        raise ValueError("Invalid backup name.")
    if not (name.startswith(BACKUP_PREFIX) and name.endswith(".db")):
        raise ValueError("That file is not a JARVIS backup.")
    src = _backups_dir() / name
    if not src.is_file():
        raise ValueError("Backup not found.")
    check = sqlite3.connect(f"file:{src}?mode=ro", uri=True, timeout=15)
    try:
        integrity = check.execute("PRAGMA integrity_check").fetchone()
        if not integrity or integrity[0] != "ok":
            raise ValueError("Backup failed its integrity check; nothing was restored.")
        tables = {
            row[0]
            for row in check.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        required = {"memories", "projects", "reminders"}
        if not required.issubset(tables):
            raise ValueError("Backup is missing JARVIS tables; nothing was restored.")
    finally:
        check.close()
    CONFIG.db_path.parent.mkdir(parents=True, exist_ok=True)
    import shutil

    tmp = CONFIG.db_path.with_suffix(".db.restore-tmp")
    shutil.copy2(src, tmp)
    # WAL sidecars belong to the old database file; remove them with the swap.
    for sidecar in (CONFIG.db_path.with_name(CONFIG.db_path.name + "-wal"),
                    CONFIG.db_path.with_name(CONFIG.db_path.name + "-shm")):
        try:
            sidecar.unlink(missing_ok=True)
        except OSError:
            pass
    tmp.replace(CONFIG.db_path)
    return {"restored": name, "size": CONFIG.db_path.stat().st_size}


# ---- Document index (approved-folder RAG over FTS5) ----

def replace_document_chunks(path: str, rel_path: str, chunks: list[str], pages: int | None = None) -> int:
    """Replace all chunks for one file path. Returns the chunk count stored."""
    for chunk in chunks:
        _refuse_sensitive(chunk[:5000])
    now = utc_iso()
    with connect() as conn:
        conn.execute("DELETE FROM document_chunks WHERE path=?", (path,))
        for index, chunk in enumerate(chunks):
            conn.execute(
                """INSERT INTO document_chunks(id,path,rel_path,chunk_index,text,pages,updated_at)
                   VALUES (?,?,?,?,?,?,?)""",
                (new_id(), path, rel_path, index, chunk, pages, now),
            )
    return len(chunks)


def delete_document_chunks(path: str) -> bool:
    with connect() as conn:
        cur = conn.execute("DELETE FROM document_chunks WHERE path=?", (path,))
    return bool(cur.rowcount)


def clear_document_index() -> None:
    with connect() as conn:
        conn.execute("DELETE FROM document_chunks")


def search_documents(query: str, limit: int = 6) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute(
            """SELECT d.*, bm25(documents_fts) AS rank FROM document_chunks d
               JOIN documents_fts ON documents_fts.rowid = d.rowid
               WHERE documents_fts MATCH ? ORDER BY rank LIMIT ?""",
            (fts_query(query), limit),
        ).fetchall()
    return rows_to_dicts(rows)


def document_index_stats() -> dict[str, Any]:
    with connect() as conn:
        chunk_count = conn.execute("SELECT COUNT(*) FROM document_chunks").fetchone()[0]
        file_count = conn.execute("SELECT COUNT(DISTINCT path) FROM document_chunks").fetchone()[0]
    return {"chunks": chunk_count, "files": file_count}


# ---- Memory maintenance ----

def count_expired_memories() -> int:
    with connect() as conn:
        row = conn.execute(
            "SELECT COUNT(*) FROM memories WHERE expires_at IS NOT NULL AND expires_at <= ?",
            (utc_iso(),),
        ).fetchone()
    return int(row[0]) if row else 0


def prune_expired_memories() -> int:
    """Delete expired temporary memories. Returns how many were removed."""
    with connect() as conn:
        cur = conn.execute(
            "DELETE FROM memories WHERE expires_at IS NOT NULL AND expires_at <= ?",
            (utc_iso(),),
        )
    return int(cur.rowcount or 0)


def duplicate_memory_groups() -> list[dict[str, Any]]:
    """Near-duplicate memories (same category, same normalised text) for Sir to review."""
    with connect() as conn:
        rows = conn.execute(
            """SELECT category, lower(trim(content)) AS norm, COUNT(*) AS n
               FROM memories GROUP BY category, norm HAVING n > 1 ORDER BY n DESC"""
        ).fetchall()
    return rows_to_dicts(rows)
