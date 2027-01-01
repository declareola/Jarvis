"""Operations Command — Sir's standing operational directive, built in.

Proactive, persistent operations over the central project/task register:
every project and task carries objective/plan, priority, dates, a classified
status (NOT STARTED, PLANNED, IN PROGRESS, UNDER REVIEW, BLOCKED, AWAITING
APPROVAL, COMPLETED, OVERDUE, ON HOLD), percent complete, dependencies, work
completed, outstanding work, challenges and a next action. Morning (07:00
WAT) and evening (19:00 WAT) operational reports are generated from recorded
facts only on the server's due-chore sweep and delivered as notifications; a
report whose window passes while JARVIS is down is recorded as missed, never
silently dropped or back-filled with invented content. Planned work is never
reported as completed.

Offline operations (§6 of the directive): a cached connectivity probe decides
ONLINE/OFFLINE mode. Work done offline is applied to the local register
immediately and logged in ops_activity_log with timestamp, project/task
references and status; queued entries carry their field payload so that, when
connectivity returns, sync_now can reconcile them — an older offline payload
never overwrites a newer record (conflicts are skipped and reported), and an
already-applied payload is recognised as synced rather than duplicated.

Dashboard figures are aggregated from recorded rows only. See
docs/OPERATIONS.md.
"""

from __future__ import annotations

import json
import socket
import time
from datetime import datetime, timedelta, timezone
from typing import Any

try:
    from zoneinfo import ZoneInfo

    WAT = ZoneInfo("Africa/Lagos")
except Exception:  # pragma: no cover - tzdata missing fallback (Nigeria: UTC+1, no DST)
    WAT = timezone(timedelta(hours=1), "WAT")

import db
from security import format_lagos, parse_utc

MORNING_HOUR = 7
EVENING_HOUR = 19

# Stored register statuses (the directive's nine, minus the two derived ones:
# COMPLETED comes from the task's done state, OVERDUE from a passed deadline).
REGISTER_STATUSES = ("NOT_STARTED", "PLANNED", "IN_PROGRESS", "UNDER_REVIEW",
                     "BLOCKED", "AWAITING_APPROVAL", "ON_HOLD")
_REGISTER_LABELS = {s: s.replace("_", " ") for s in REGISTER_STATUSES}

_TASK_COLUMNS = ("title", "details", "project_id", "due_at", "started_at", "status",
                 "priority", "percent_complete", "register_status", "dependencies",
                 "work_completed", "outstanding_work", "challenges", "next_action",
                 "original_due_at", "deadline_history", "completed_at")
_PROJECT_COLUMNS = ("objective", "status", "next_action", "deadline_at", "started_at",
                    "percent_complete", "plan", "challenges", "dependencies",
                    "original_deadline_at", "deadline_history")

_PRIORITY_ORDER = {"urgent": 0, "high": 1, "normal": 2, "low": 3}
_PROJECT_DONE_MARKERS = ("complet", "done", "closed", "finished")


class OpsError(Exception):
    """Plain-language operations failure (surfaced to Sir, never hidden)."""


# --------------------------------------------------------------------------
# Time helpers (WAT = Africa/Lagos, UTC+1 year-round)
# --------------------------------------------------------------------------

def wat_now(now: datetime | None = None) -> datetime:
    base = now or datetime.now(timezone.utc)
    return _aware(base).astimezone(WAT)


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _to_dt(value: Any) -> datetime | None:
    if not value:
        return None
    if isinstance(value, datetime):
        return _aware(value)
    try:
        parsed = parse_utc(str(value))
    except Exception:  # noqa: BLE001
        return None
    return _aware(parsed) if parsed else None


def _iso(value: datetime) -> str:
    return _aware(value).astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _wat_day(value: Any) -> str:
    dt = _to_dt(value)
    return dt.astimezone(WAT).date().isoformat() if dt else ""


def _today_wat(now: datetime | None = None) -> str:
    return wat_now(now).date().isoformat()


def _clock_wat(value: Any) -> str:
    dt = _to_dt(value)
    return dt.astimezone(WAT).strftime("%H:%M") if dt else "no time set"


def _date_wat(value: Any) -> str:
    dt = _to_dt(value)
    return dt.astimezone(WAT).strftime("%d %b %Y") if dt else "none set"


# --------------------------------------------------------------------------
# Connectivity probe + persistent ops state
# --------------------------------------------------------------------------

_PROBE_TARGETS = (("github.com", 443), ("1.1.1.1", 443), ("8.8.8.8", 53))
_PROBE_TTL_SECONDS = 60.0
_probe_cache: dict[str, Any] = {"at": 0.0, "online": None}
_pending_seen: dict[str, int] = {"n": -1}


def _reset_probe_cache() -> None:
    _probe_cache.update(at=0.0, online=None)


def _probe_raw(timeout: float = 1.5) -> bool:
    for host, port in _PROBE_TARGETS:
        try:
            with socket.create_connection((host, port), timeout=timeout):
                return True
        except OSError:
            continue
    return False


def probe_online(force: bool = False) -> bool:
    """Cached connectivity probe; also records the latest known mode."""
    tick = time.monotonic()
    if (not force and _probe_cache["online"] is not None
            and tick - _probe_cache["at"] < _PROBE_TTL_SECONDS):
        return bool(_probe_cache["online"])
    online = _probe_raw()
    _probe_cache.update(at=tick, online=online)
    _state_set(mode="online" if online else "offline")
    return online


def _state_get() -> dict[str, Any] | None:
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM ops_state WHERE id=1").fetchone()
    return dict(row) if row else None


def _state_set(**fields: Any) -> dict[str, Any]:
    allowed = {"mode", "last_sync_at", "last_sync_status", "last_monitor_at",
               "alert_fingerprint_json"}
    values = {k: v for k, v in fields.items() if k in allowed}
    values["updated_at"] = _iso(datetime.now(timezone.utc))
    sets = ", ".join(f"{k}=:{k}" for k in values)
    with db.connect() as conn:
        conn.execute(
            f"INSERT INTO ops_state(id,{','.join(values)}) VALUES(1,{','.join(':' + k for k in values)}) "
            f"ON CONFLICT(id) DO UPDATE SET {sets}", values)
    return _state_get() or {}


# --------------------------------------------------------------------------
# Activity log (offline queue) + synchronisation
# --------------------------------------------------------------------------

def record_activity(action: str, project_id: str = "", task_id: str = "",
                    status: str = "recorded", mode: str | None = None,
                    payload: dict[str, Any] | None = None, note: str = "",
                    ts_iso: str | None = None) -> dict[str, Any]:
    """Log one operational activity. Online entries are already synced;
    offline entries queue (synced_at NULL) until sync_now reconciles them."""
    db._refuse_sensitive(action)
    db._refuse_sensitive(note)
    resolved_mode = mode or ("online" if probe_online() else "offline")
    ts = ts_iso or _iso(datetime.now(timezone.utc))
    row = {
        "id": db.new_id(), "ts": ts, "project_id": project_id or "",
        "task_id": task_id or "", "action": str(action), "status": status,
        "mode": resolved_mode,
        "payload_json": json.dumps(payload or {}, sort_keys=True),
        "note": note or "", "synced_at": ts if resolved_mode == "online" else None,
    }
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO ops_activity_log(id,ts,project_id,task_id,action,status,mode,"
            "payload_json,note,synced_at) VALUES(:id,:ts,:project_id,:task_id,:action,"
            ":status,:mode,:payload_json,:note,:synced_at)", row)
    if resolved_mode == "online" and payload:
        # Online with a payload: apply now (same newer-wins rule as sync).
        outcome = _apply_payload(row)
        row["status"] = outcome
        with db.connect() as conn:
            conn.execute("UPDATE ops_activity_log SET status=? WHERE id=?",
                         (outcome, row["id"]))
    return row


def pending_sync_entries() -> list[dict[str, Any]]:
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT * FROM ops_activity_log WHERE mode='offline' AND synced_at IS NULL "
            "AND status='recorded' ORDER BY ts ASC LIMIT 500").fetchall()
    return [dict(r) for r in rows]


def _apply_payload(entry: dict[str, Any]) -> str:
    """Reconcile one queued offline entry. Returns 'synced' or 'conflict'.

    A payload whose fields already match the record is a duplicate of work
    applied locally while offline — synced, not re-applied. A payload that
    would overwrite a record newer than the entry is a conflict: skipped,
    recorded, and reported. Newer information is never overwritten by older.
    """
    try:
        payload = json.loads(entry.get("payload_json") or "{}")
    except ValueError:
        return "conflict"
    table = payload.get("table")
    target_id = payload.get("id")
    fields = payload.get("fields") or {}
    if not table or not target_id or not fields:
        return "synced"  # note-only entry: acknowledging the log is the sync
    allowed_columns = {"tasks": _TASK_COLUMNS, "projects": _PROJECT_COLUMNS}.get(table)
    if allowed_columns is None:
        return "conflict"
    clean = {k: v for k, v in fields.items() if k in allowed_columns}
    if not clean:
        return "synced"
    with db.connect() as conn:
        row = conn.execute(f"SELECT * FROM {table} WHERE id=?", (target_id,)).fetchone()
        if row is None:
            return "conflict"  # target gone; never resurrect silently
        current = dict(row)
        if all(str(current.get(k)) == str(v) for k, v in clean.items()):
            return "synced"  # already applied locally while offline
        entry_dt = _to_dt(entry.get("ts"))
        current_dt = _to_dt(current.get("updated_at"))
        if entry_dt and current_dt and current_dt > entry_dt:
            return "conflict"  # a newer record exists; the older payload loses
        values = dict(clean)
        values["updated_at"] = _iso(datetime.now(timezone.utc))
        sets = ", ".join(f"{k}=:{k}" for k in values)
        conn.execute(f"UPDATE {table} SET {sets} WHERE id=:id", {**values, "id": target_id})
    return "synced"


def sync_now(now: datetime | None = None, online: bool | None = None) -> dict[str, Any]:
    """Synchronise queued offline work if connectivity is available."""
    moment = _aware(now) if now else datetime.now(timezone.utc)
    is_online = probe_online() if online is None else online
    entries = pending_sync_entries()
    if not is_online:
        _state_set(mode="offline",
                   last_sync_status=f"offline: {len(entries)} activit(ies) queued for sync")
        _pending_seen["n"] = len(entries)
        return {"ok": True, "online": False, "synced": 0, "conflicts": 0,
                "pending": len(entries),
                "status": f"Still offline — {len(entries)} activit(ies) remain queued safely."}
    synced = conflicts = 0
    stamp = _iso(moment)
    # Apply payloads first (each in its own transaction), then record the
    # outcomes in one batch — no nested write transactions.
    outcomes = [(entry["id"], _apply_payload(entry)) for entry in entries]
    with db.connect() as conn:
        for entry_id, outcome in outcomes:
            conn.execute("UPDATE ops_activity_log SET status=?, synced_at=? WHERE id=?",
                         (outcome, stamp, entry_id))
            if outcome == "synced":
                synced += 1
            else:
                conflicts += 1
    status_text = (f"synced {synced} offline activit(ies)" +
                   (f"; {conflicts} conflict(s) skipped (newer record kept)" if conflicts else ""))
    _state_set(mode="online", last_sync_at=stamp, last_sync_status=status_text)
    _pending_seen["n"] = 0
    if conflicts:
        db.add_notification(
            "ops_sync_conflict",
            f"Operations sync: {conflicts} offline update(s) conflicted with newer records "
            "and were skipped — the newer records were kept. Nothing was overwritten.")
    return {"ok": True, "online": True, "synced": synced, "conflicts": conflicts,
            "pending": 0, "status": status_text + "."}


# --------------------------------------------------------------------------
# Classification + enrichment
# --------------------------------------------------------------------------

def classify_task(task: dict[str, Any], now: datetime | None = None) -> str:
    """The directive's nine statuses from recorded fields (OVERDUE and
    COMPLETED are derived; the other seven come from register_status, then
    the base task status). Legacy 'cancelled' stays honestly labelled."""
    if task.get("status") == "done":
        return "COMPLETED"
    if task.get("status") == "cancelled":
        return "CANCELLED"
    moment = _aware(now) if now else datetime.now(timezone.utc)
    due = _to_dt(task.get("due_at"))
    if due and due < moment:
        return "OVERDUE"
    stored = str(task.get("register_status") or "").upper()
    if stored in _REGISTER_LABELS:
        return _REGISTER_LABELS[stored]
    if task.get("status") == "in_progress":
        return "IN PROGRESS"
    return "PLANNED" if task.get("due_at") else "NOT STARTED"


def _json_list(value: Any) -> list[Any]:
    try:
        parsed = json.loads(value or "[]")
        return parsed if isinstance(parsed, list) else []
    except (ValueError, TypeError):
        return []


def enrich_task(task: dict[str, Any], now: datetime | None = None) -> dict[str, Any]:
    out = dict(task)
    out["classification"] = classify_task(task, now)
    out["dependencies"] = [str(d) for d in _json_list(task.get("dependencies"))]
    out["deadline_history"] = _json_list(task.get("deadline_history"))
    try:
        out["percent_complete"] = max(0, min(100, int(task.get("percent_complete") or 0)))
    except (TypeError, ValueError):
        out["percent_complete"] = 0
    return out


def classify_project(project: dict[str, Any], tasks: list[dict[str, Any]] | None = None) -> str:
    status = str(project.get("status") or "").lower()
    if any(marker in status for marker in _PROJECT_DONE_MARKERS):
        return "COMPLETED"
    moment = datetime.now(timezone.utc)
    due = _to_dt(project.get("deadline_at"))
    if due and due < moment:
        return "OVERDUE"
    return "IN PROGRESS" if status not in ("", "unverified") else "PLANNED"


def project_percent(project: dict[str, Any], tasks: list[dict[str, Any]]) -> tuple[int, str]:
    """Recorded percent wins; otherwise computed from recorded task states
    (still recorded information — never an estimate)."""
    recorded = project.get("percent_complete")
    if recorded is not None:
        try:
            return max(0, min(100, int(recorded))), "recorded"
        except (TypeError, ValueError):
            pass
    relevant = [t for t in tasks if t.get("project_id") == project.get("id")
                and t.get("status") != "cancelled"]
    if not relevant:
        return 0, "computed (no tasks recorded)"
    done = sum(1 for t in relevant if t.get("status") == "done")
    return round(100 * done / len(relevant)), "computed from tasks"


def _all_tasks(now: datetime | None = None) -> list[dict[str, Any]]:
    return [enrich_task(t, now) for t in db.list_tasks(limit=1000)]


def _all_projects() -> list[dict[str, Any]]:
    return db.list_projects()


def _project_name(project_id: str, projects: list[dict[str, Any]]) -> str:
    for project in projects:
        if project.get("id") == project_id:
            return str(project.get("name") or "")
    return ""


def _rank_key(task: dict[str, Any]):
    """Today's-priorities order: OVERDUE, then BLOCKED, then AWAITING
    APPROVAL, then the rest — within each group earliest deadline first,
    then priority (urgent first), then title. Deterministic and documented."""
    bucket = {"OVERDUE": 0, "BLOCKED": 1, "AWAITING APPROVAL": 2}.get(
        task.get("classification", ""), 3)
    due = _to_dt(task.get("due_at"))
    due_ts = due.timestamp() if due else float("inf")
    return (bucket, due_ts, _PRIORITY_ORDER.get(str(task.get("priority") or "normal"), 2),
            str(task.get("title") or ""))


def _active_tasks(tasks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [t for t in tasks if t.get("status") not in ("done", "cancelled")]


def _blocked(tasks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [t for t in _active_tasks(tasks)
            if str(t.get("register_status") or "").upper() == "BLOCKED"]


# --------------------------------------------------------------------------
# Register writes (the directive's project/task record)
# --------------------------------------------------------------------------

def _validate_iso_or_error(value: Any, field: str) -> str | None:
    if value is None or value == "":
        return None
    try:
        return db._validate_iso(str(value), field)
    except ValueError as exc:
        raise OpsError(str(exc)) from exc


def _screen(**fields: Any) -> None:
    for value in fields.values():
        if isinstance(value, str):
            try:
                db._refuse_sensitive(value)
            except ValueError as exc:
                raise OpsError(str(exc)) from exc


def _deadline_change(history_raw: Any, original: Any, old: Any, new: Any,
                     reason: str, moment: datetime) -> tuple[Any, list[dict[str, Any]]]:
    """Record a true deadline change (old date existed and differs)."""
    history = _json_list(history_raw)
    if old and new != old:
        history.append({"from": old, "to": new,
                        "reason": reason or "no reason recorded",
                        "at": _iso(moment)})
        return original or old, history
    return original, history


def register_task(task_id: str = "", title: str = "", details: str | None = None,
                  project_ref: str = "", due_at: str | None = None,
                  started_at: str | None = None, priority: str | None = None,
                  status: str | None = None, register_status: str | None = None,
                  percent_complete: int | None = None, dependencies: list | None = None,
                  work_completed: str | None = None, outstanding_work: str | None = None,
                  challenges: str | None = None, next_action: str | None = None,
                  deadline_reason: str = "", now: datetime | None = None) -> dict[str, Any]:
    """Create or update one register task with the directive's full field set."""
    moment = _aware(now) if now else datetime.now(timezone.utc)
    _screen(title=title or "", details=details or "", work_completed=work_completed or "",
            outstanding_work=outstanding_work or "", challenges=challenges or "",
            next_action=next_action or "")
    if priority is not None and priority not in db.TASK_PRIORITIES:
        raise OpsError(f"Task priority must be one of {', '.join(db.TASK_PRIORITIES)}.")
    if status is not None and status not in db.TASK_STATUSES:
        raise OpsError(f"Task status must be one of {', '.join(db.TASK_STATUSES)}.")
    stored_register = ""
    if register_status:
        stored_register = str(register_status).upper()
        if stored_register not in REGISTER_STATUSES:
            raise OpsError("Register status must be one of " + ", ".join(REGISTER_STATUSES) +
                           " (COMPLETED and OVERDUE are derived from the done state and deadline).")
    new_due = _validate_iso_or_error(due_at, "due_at") if due_at is not None else None
    new_started = _validate_iso_or_error(started_at, "started_at") if started_at is not None else None

    existing = db.get_task(task_id) if task_id else None
    if task_id and existing is None:
        raise OpsError(f"Unknown task '{task_id}' — nothing was changed.")
    project_id = ""
    if project_ref:
        try:
            project_id = db._canonical_project_id(str(project_ref)) or ""
        except ValueError as exc:
            raise OpsError(str(exc)) from exc
        if not project_id:
            raise OpsError(f"Unknown project '{project_ref}' — nothing was changed.")

    if existing is None:
        clean_title = str(title or "").strip()
        if not clean_title:
            raise OpsError("Task title must not be empty.")
        created = db.add_task(clean_title, details or "", project_id, new_due,
                              priority or "normal")
        existing = db.get_task(created["id"]) or created
        original_due, history = None, []
        if new_due:
            original_due = new_due
        base_status = existing.get("status") or "open"
    else:
        original_due, history = existing.get("original_due_at"), _json_list(existing.get("deadline_history"))
        base_status = existing.get("status") or "open"

    values: dict[str, Any] = {}
    if title and str(title).strip() != (existing.get("title") or ""):
        values["title"] = str(title).strip()
    if details is not None:
        values["details"] = details
    if project_ref:
        values["project_id"] = project_id
    if due_at is not None:
        original_due, history = _deadline_change(
            existing.get("deadline_history"), original_due, existing.get("due_at"),
            new_due, deadline_reason, moment)
        values["due_at"] = new_due
        values["original_due_at"] = original_due
        values["deadline_history"] = json.dumps(history)
    if started_at is not None:
        values["started_at"] = new_started
    if priority is not None:
        values["priority"] = priority
    target_status = status or base_status
    if status is not None:
        values["status"] = status
        if status == "done":
            values["completed_at"] = _iso(moment)
            if percent_complete is None:
                values["percent_complete"] = 100
        elif base_status == "done":
            values["completed_at"] = None
    if register_status:
        values["register_status"] = stored_register
    if percent_complete is not None:
        values["percent_complete"] = max(0, min(100, int(percent_complete)))
    if dependencies is not None:
        values["dependencies"] = json.dumps([str(d) for d in dependencies])
    for field, value in (("work_completed", work_completed),
                         ("outstanding_work", outstanding_work),
                         ("challenges", challenges), ("next_action", next_action)):
        if value is not None:
            values[field] = value
    if values or not existing:
        with db.connect() as conn:
            if values:
                values["updated_at"] = _iso(moment)
                sets = ", ".join(f"{k}=:{k}" for k in values)
                conn.execute(f"UPDATE tasks SET {sets} WHERE id=:id",
                             {**values, "id": existing["id"]})
    refreshed = db.get_task(existing["id"])
    if refreshed is None:
        raise OpsError("Task could not be re-read after saving — check the register.")
    enriched = enrich_task(refreshed, moment)
    if not task_id:
        action_text = "created"
    elif values:
        action_text = "updated"
    else:
        action_text = "reviewed (no changes)"
    record_activity(f"Task {action_text}: {enriched.get('title')}",
                    project_id=enriched.get("project_id") or "",
                    task_id=enriched["id"])
    return enriched


def _resolve_project(ref: str) -> dict[str, Any] | None:
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM projects WHERE id=? OR name=? LIMIT 1",
                           (ref, ref)).fetchone()
    return dict(row) if row else None


def register_project(project_ref: str = "", name: str = "", objective: str | None = None,
                     plan: str | None = None, status: str | None = None,
                     next_action: str | None = None, deadline_at: str | None = None,
                     started_at: str | None = None, percent_complete: int | None = None,
                     challenges: str | None = None, dependencies: list | None = None,
                     deadline_reason: str = "", now: datetime | None = None) -> dict[str, Any]:
    """Create or update one register project (objective, plan, timeline,
    recorded-or-computed progress, challenges, dependencies, next action)."""
    moment = _aware(now) if now else datetime.now(timezone.utc)
    _screen(name=name or "", objective=objective or "", plan=plan or "",
            challenges=challenges or "", next_action=next_action or "")
    new_deadline = (_validate_iso_or_error(deadline_at, "deadline_at")
                    if deadline_at is not None else None)
    new_started = (_validate_iso_or_error(started_at, "started_at")
                   if started_at is not None else None)
    ref = str(project_ref or name or "").strip()
    existing = _resolve_project(ref) if ref else None
    was_new = existing is None
    if ref and existing is None and not name:
        raise OpsError(f"Unknown project '{ref}' — nothing was changed.")
    if existing is None:
        clean_name = str(name or ref).strip()
        if not clean_name:
            raise OpsError("Project name must not be empty.")
        created = db.add_project(clean_name, objective or "", status or "unverified",
                                 next_action or "", new_deadline)
        existing = _resolve_project(created["id"]) or created
        values: dict[str, Any] = {}
        if new_deadline:
            values["original_deadline_at"] = new_deadline
    else:
        values = {}
        if objective is not None:
            values["objective"] = objective
        if status is not None:
            values["status"] = status
        if next_action is not None:
            values["next_action"] = next_action
    if plan is not None:
        values["plan"] = plan
    if started_at is not None:
        values["started_at"] = new_started
    if deadline_at is not None:
        original, history = _deadline_change(
            existing.get("deadline_history"), existing.get("original_deadline_at"),
            existing.get("deadline_at"), new_deadline, deadline_reason, moment)
        values["deadline_at"] = new_deadline
        values["original_deadline_at"] = original
        values["deadline_history"] = json.dumps(history)
    if percent_complete is not None:
        values["percent_complete"] = max(0, min(100, int(percent_complete)))
    if challenges is not None:
        values["challenges"] = challenges
    if dependencies is not None:
        values["dependencies"] = json.dumps([str(d) for d in dependencies])
    if values:
        values["updated_at"] = _iso(moment)
        sets = ", ".join(f"{k}=:{k}" for k in values)
        with db.connect() as conn:
            conn.execute(f"UPDATE projects SET {sets} WHERE id=:id",
                         {**values, "id": existing["id"]})
    refreshed = _resolve_project(existing["id"])
    if refreshed is None:
        raise OpsError("Project could not be re-read after saving — check the register.")
    tasks = _all_tasks(moment)
    percent, source = project_percent(refreshed, tasks)
    out = dict(refreshed)
    out["percent_complete"] = percent
    out["percent_source"] = source
    out["classification"] = classify_project(refreshed, tasks)
    out["dependencies"] = [str(d) for d in _json_list(refreshed.get("dependencies"))]
    out["deadline_history"] = _json_list(refreshed.get("deadline_history"))
    if was_new:
        action_text = "created"
    elif values:
        action_text = "updated"
    else:
        action_text = "reviewed (no changes)"
    record_activity(f"Project {action_text}: {out.get('name')}",
                    project_id=out.get("id") or "")
    return out


# --------------------------------------------------------------------------
# Business intelligence (recorded registers only)
# --------------------------------------------------------------------------

def _business_intelligence(now: datetime | None = None) -> dict[str, Any]:
    moment = _aware(now) if now else datetime.now(timezone.utc)
    radar_new = db.list_opportunities(status="new", limit=500)
    radar_all = db.list_opportunities(limit=500)
    grants_prep = [o for o in radar_all if o.get("kind") == "grant"
                   and str(o.get("status") or "").lower() not in ("won", "lost")]
    soon = moment + timedelta(days=14)
    prospects = []
    for opp in radar_all:
        if str(opp.get("status") or "").lower() in ("won", "lost"):
            continue
        due = _to_dt(opp.get("deadline_at"))
        if due and moment <= due <= soon:
            prospects.append({"title": opp.get("title", ""), "kind": opp.get("kind", ""),
                              "deadline_at": opp.get("deadline_at", "")})
    engine_rows: list[dict[str, Any]] = []
    engine_total = 0
    try:
        import wealthengine

        listing = wealthengine.list_opportunities(limit=500)
        engine_rows = listing.get("opportunities") or []
        engine_total = listing.get("count", len(engine_rows))
    except Exception:  # noqa: BLE001 - BI must never break the dashboard
        engine_rows, engine_total = [], 0
    under_investigation = [o for o in engine_rows if o.get("status") in ("active", "queued")]
    return {
        "opportunities_identified": len(radar_new) + engine_total,
        "radar_new": len(radar_new),
        "engine_total": engine_total,
        "under_investigation": len(under_investigation),
        "grants_in_preparation": len(grants_prep),
        "grant_titles": [str(o.get("title") or "") for o in grants_prep[:5]],
        "prospects_requiring_attention": prospects[:10],
        "radar_new_titles": [str(o.get("title") or "") for o in radar_new[:5]],
        "engine_active_titles": [str(o.get("title") or "") for o in under_investigation[:5]],
    }


# --------------------------------------------------------------------------
# Dashboard (§8 — recorded figures only)
# --------------------------------------------------------------------------

def dashboard(now: datetime | None = None, online: bool | None = None) -> dict[str, Any]:
    moment = _aware(now) if now else datetime.now(timezone.utc)
    is_online = probe_online() if online is None else online
    state = _state_get() or {}
    tasks = _all_tasks(moment)
    projects = _all_projects()
    active = _active_tasks(tasks)
    today = _today_wat(moment)
    completed_today = [t for t in tasks if t.get("status") == "done"
                       and _wat_day(t.get("completed_at")) == today]
    overdue = [t for t in active if t.get("classification") == "OVERDUE"]
    blocked = _blocked(tasks)
    try:
        awaiting = len(db.pending_approvals())
    except Exception:  # noqa: BLE001
        awaiting = 0
    scheduled_next = sorted(
        [t for t in active if _to_dt(t.get("due_at")) and _to_dt(t.get("due_at")) >= moment],
        key=lambda t: _to_dt(t.get("due_at")))[:5]

    project_rows = []
    active_projects = 0
    completed_projects = 0
    for project in projects:
        own = [t for t in tasks if t.get("project_id") == project.get("id")]
        classification = classify_project(project, own)
        if classification == "COMPLETED":
            completed_projects += 1
        else:
            active_projects += 1
        percent, source = project_percent(project, own)
        project_rows.append({
            "name": project.get("name", ""), "objective": project.get("objective", ""),
            "classification": classification, "percent_complete": percent,
            "percent_source": source, "deadline_at": project.get("deadline_at") or "",
            "next_action": project.get("next_action", ""),
            "tasks": {"total": len(own),
                      "completed": sum(1 for t in own if t.get("status") == "done"),
                      "overdue": sum(1 for t in own if t.get("classification") == "OVERDUE"),
                      "blocked": sum(1 for t in own
                                     if str(t.get("register_status") or "").upper() == "BLOCKED"
                                     and t.get("status") not in ("done", "cancelled"))},
        })

    pending = pending_sync_entries()
    risks = []
    if overdue:
        risks.append(f"{len(overdue)} overdue task(s) need intervention")
    if blocked:
        risks.append(f"{len(blocked)} blocked task(s) with unresolved dependencies")
    if awaiting:
        risks.append(f"{awaiting} approval(s) awaiting Sir")
    due48 = [t for t in active if _to_dt(t.get("due_at"))
             and moment <= _to_dt(t.get("due_at")) <= moment + timedelta(hours=48)]
    if due48:
        risks.append(f"{len(due48)} task(s) due within 48 hours")
    if pending:
        risks.append(f"{len(pending)} offline activit(ies) awaiting synchronisation")
    if not is_online:
        risks.append("currently OFFLINE — online-only work is queued, offline work continues")

    return {
        "generated_at": _iso(moment),
        "mode": "ONLINE" if is_online else "OFFLINE",
        "overall": {
            "active_projects": active_projects,
            "completed_projects": completed_projects,
            "active_tasks": len(active),
            "completed_tasks": sum(1 for t in tasks if t.get("status") == "done"),
            "overdue_tasks": len(overdue),
            "blocked_tasks": len(blocked),
            "awaiting_approval": awaiting,
        },
        "projects": project_rows,
        "execution": {
            "completed_today": [t.get("title", "") for t in completed_today],
            "in_progress": [t.get("title", "") for t in active
                            if t.get("classification") == "IN PROGRESS"][:10],
            "scheduled_next": [{"title": t.get("title", ""), "due_at": t.get("due_at", "")}
                               for t in scheduled_next],
            "awaiting_approval": awaiting,
        },
        "connectivity": {
            "online": is_online,
            "mode": "ONLINE" if is_online else "OFFLINE",
            "last_sync_at": state.get("last_sync_at") or "",
            "last_sync_status": state.get("last_sync_status") or "no synchronisation recorded yet",
            "pending_sync": len(pending),
        },
        "business_intelligence": _business_intelligence(moment),
        "risks": risks,
    }


# --------------------------------------------------------------------------
# Reports (§2 — verified vs planned, always distinguished)
# --------------------------------------------------------------------------

def _reason(task: dict[str, Any]) -> str:
    bits = [str(task.get("challenges") or "").strip()]
    if task.get("dependencies"):
        bits.append("depends on: " + "; ".join(task["dependencies"]))
    reason = " — ".join(b for b in bits if b)
    return reason or "no reason recorded"


def _task_line(task: dict[str, Any], projects: list[dict[str, Any]]) -> str:
    project_name = _project_name(task.get("project_id") or "", projects)
    scope = f"[{project_name}] " if project_name else ""
    due = f", due {_date_wat(task.get('due_at'))} {_clock_wat(task.get('due_at'))}" if task.get("due_at") else ""
    return f"- [{task.get('classification', '')}] {scope}{task.get('title', '')}{due}"


def _counts(tasks: list[dict[str, Any]], projects: list[dict[str, Any]]) -> dict[str, int]:
    active_projects = sum(1 for p in projects if classify_project(p) != "COMPLETED")
    active = _active_tasks(tasks)
    return {
        "active_projects": active_projects,
        "active_tasks": len(active),
        "overdue_tasks": sum(1 for t in active if t.get("classification") == "OVERDUE"),
        "blocked_tasks": len(_blocked(tasks)),
        "completed_tasks": sum(1 for t in tasks if t.get("status") == "done"),
    }


def _position_line(counts: dict[str, int]) -> str:
    if counts["overdue_tasks"]:
        return (f"Operational position: {counts['active_tasks']} task(s) active with "
                f"{counts['overdue_tasks']} overdue — intervention needed today.")
    if counts["blocked_tasks"]:
        return (f"Operational position: {counts['active_tasks']} task(s) active, "
                f"{counts['blocked_tasks']} blocked — dependencies need clearing.")
    if counts["active_tasks"] == 0:
        return ("Operational position: register is clear — no active tasks recorded. "
                "New authorised work should be registered so progress stays traceable.")
    return (f"Operational position: {counts['active_tasks']} active task(s) across "
            f"{counts['active_projects']} project(s), nothing overdue or blocked.")


def build_morning_report(now: datetime | None = None, online: bool | None = None) -> dict[str, Any]:
    moment = _aware(now) if now else datetime.now(timezone.utc)
    now_wat = wat_now(moment)
    today = now_wat.date().isoformat()
    yesterday = (now_wat.date() - timedelta(days=1)).isoformat()
    state = _state_get() or {}
    is_online = probe_online() if online is None else online
    tasks = _all_tasks(moment)
    projects = _all_projects()
    active = _active_tasks(tasks)
    counts = _counts(tasks, projects)
    try:
        awaiting = len(db.pending_approvals())
    except Exception:  # noqa: BLE001
        awaiting = 0

    completed_yesterday = [t for t in tasks if t.get("status") == "done"
                           and _wat_day(t.get("completed_at")) == yesterday]
    with db.connect() as conn:
        activity_yesterday = [dict(r) for r in conn.execute(
            "SELECT * FROM ops_activity_log ORDER BY ts DESC LIMIT 200").fetchall()]
    activity_yesterday = [a for a in activity_yesterday if _wat_day(a.get("ts")) == yesterday]

    ranked = sorted(active, key=lambda t: _rank_key(t))
    due_today = sorted([t for t in active if _wat_day(t.get("due_at")) == today],
                       key=lambda t: _to_dt(t.get("due_at")) or moment)
    bi = _business_intelligence(moment)
    snapshots = dashboard(moment, online=is_online)

    s2 = [f"- Completed (verified by completion timestamp): {t.get('title', '')}"
          for t in completed_yesterday]
    s2 += [f"- Activity logged: {a.get('action', '')} ({a.get('mode', '')})"
           for a in activity_yesterday[:8]]
    if not s2:
        s2 = ["(no completions or logged activities recorded for yesterday)"]

    s3 = []
    for project in projects:
        if classify_project(project) == "COMPLETED":
            continue
        own = [t for t in tasks if t.get("project_id") == project.get("id")]
        percent, source = project_percent(project, own)
        s3.append(f"- {project.get('name', '')}: {classify_project(project)}, {percent}% "
                  f"complete ({source}), deadline {_date_wat(project.get('deadline_at'))}, "
                  f"next: {project.get('next_action') or 'none recorded'}")
    if not s3:
        s3 = ["(no active projects recorded)"]

    s4 = [_task_line(t, projects) for t in ranked[:10]]
    if len(ranked) > 10:
        s4.append(f"- …and {len(ranked) - 10} more active task(s) in the register")
    if not s4:
        s4 = ["(no active tasks — nothing is competing for attention)"]

    s5 = [f"- {_clock_wat(t.get('due_at'))} — {t.get('title', '')}" for t in due_today]
    in_progress_no_time = [t for t in active if t.get("classification") == "IN PROGRESS"
                           and _wat_day(t.get("due_at")) != today]
    s5 += [f"- (in progress, no time today) {t.get('title', '')}" for t in in_progress_no_time[:5]]
    if not s5:
        s5 = ["(nothing scheduled today — tasks carry no dates for today)"]

    s6 = [f"- {t.get('title', '')}: {_reason(t)}" for t in active
          if t.get("classification") in ("OVERDUE", "BLOCKED")
          or str(t.get("register_status") or "").upper() == "BLOCKED"]
    if not s6:
        s6 = ["(no overdue or blocked tasks)"]

    s7 = [f"- Radar opportunity (new): {t}" for t in bi["radar_new_titles"]]
    s7 += [f"- Wealth Engine in investigation: {t}" for t in bi["engine_active_titles"]]
    s7 += [f"- Grant in preparation: {t}" for t in bi["grant_titles"]]
    s7 += [f"- Deadline within 14 days: {p['title']} ({p['kind']}, {_date_wat(p['deadline_at'])})"
           for p in bi["prospects_requiring_attention"][:5]]
    if not s7:
        s7 = ["(no new opportunities recorded)"]

    s9 = [f"- (expected today — not yet completed) {t.get('title', '')}, due "
          f"{_date_wat(t.get('due_at'))} {_clock_wat(t.get('due_at'))}" for t in due_today]
    if not s9:
        s9 = ["(no deliverables are scheduled for today; expected outcomes will be "
              "whatever is actively executed and verified by this evening)"]

    sections = [
        ("Executive Summary", [
            _position_line(counts),
            f"Connectivity: {'ONLINE' if is_online else 'OFFLINE'}; last sync "
            f"{state.get('last_sync_at') or 'never recorded'}; "
            f"{len(pending_sync_entries())} offline activit(ies) queued.",
            f"{awaiting} approval(s) awaiting Sir. Reports: morning 07:00 / evening 19:00 WAT.",
        ]),
        ("Previous Day's Activities", s2),
        ("Current Projects", s3),
        ("Today's Priorities", s4),
        ("Execution Schedule", s5),
        ("Pending Activities", s6),
        ("Opportunities Identified", s7),
        ("Potential Risks", snapshots["risks"] or ["(no risks detected in recorded registers)"]),
        ("Expected Deliverables", s9),
    ]
    return {
        "kind": "morning", "wat_date": today, "generated_at": _iso(moment),
        "sections": sections,
        "summary": {"counts": counts, "awaiting_approval": awaiting,
                    "expected_task_ids": [t.get("id", "") for t in due_today],
                    "expected_titles": [t.get("title", "") for t in due_today]},
    }


def build_evening_report(now: datetime | None = None, online: bool | None = None) -> dict[str, Any]:
    moment = _aware(now) if now else datetime.now(timezone.utc)
    now_wat = wat_now(moment)
    today = now_wat.date().isoformat()
    state = _state_get() or {}
    is_online = probe_online() if online is None else online
    tasks = _all_tasks(moment)
    projects = _all_projects()
    active = _active_tasks(tasks)
    counts = _counts(tasks, projects)
    completed_today = [t for t in tasks if t.get("status") == "done"
                       and _wat_day(t.get("completed_at")) == today]
    due_today_all = [t for t in tasks if _wat_day(t.get("due_at")) == today
                     and t.get("status") != "cancelled"]
    by_id = {t.get("id"): t for t in tasks}

    morning_row = _report_row("morning", today)
    morning_summary = {}
    if morning_row and morning_row.get("status") == "sent":
        try:
            morning_summary = json.loads(morning_row.get("summary_json") or "{}")
        except ValueError:
            morning_summary = {}
    s3 = []
    if morning_summary.get("expected_task_ids") is not None:
        delivered = not_done = 0
        for tid in morning_summary.get("expected_task_ids") or []:
            task = by_id.get(tid)
            if task is None:
                continue
            if task.get("status") == "done" and _wat_day(task.get("completed_at")) == today:
                s3.append(f"- Delivered as planned: {task.get('title', '')}")
                delivered += 1
            else:
                s3.append(f"- Not completed: {task.get('title', '')} "
                          f"(now {task.get('classification', '')})")
                not_done += 1
        s3.append(f"Plan adherence: {delivered} of {delivered + not_done} expected deliverable(s) completed today.")
    else:
        morning_status = morning_row.get("status") if morning_row else "not sent (server down at 07:00 WAT)"
        done_among_due = sum(1 for t in due_today_all if t.get("status") == "done")
        s3 = [f"Morning plan unavailable today (morning report: {morning_status}); progress is "
              f"assessed against tasks dated today instead.",
              f"{done_among_due} of {len(due_today_all)} task(s) dated today were completed."]

    outstanding = [t for t in active if _to_dt(t.get("due_at")) and _to_dt(t.get("due_at")) <= moment]
    s4 = [f"- {t.get('title', '')}: {_reason(t)}" for t in outstanding] or \
         ["(nothing outstanding is past its date)"]

    created_today_tasks = [t for t in tasks if _wat_day(t.get("created_at")) == today]
    created_today_projects = [p for p in projects if _wat_day(p.get("updated_at")) == today]
    with db.connect() as conn:
        activity_today = [dict(r) for r in conn.execute(
            "SELECT * FROM ops_activity_log ORDER BY ts DESC LIMIT 200").fetchall()]
        harvested_today = 0
        try:
            harvested_today = sum(
                1 for r in conn.execute("SELECT first_seen_at FROM harvested_ideas").fetchall()
                if _wat_day(r[0]) == today)
        except Exception:  # noqa: BLE001
            harvested_today = 0
    activity_today = [a for a in activity_today if _wat_day(a.get("ts")) == today]
    bi = _business_intelligence(moment)
    s5 = [f"- Task created: {t.get('title', '')}" for t in created_today_tasks[:8]]
    s5 += [f"- Project updated/created: {p.get('name', '')}" for p in created_today_projects[:5]]
    s5 += [f"- IdeaBrowser ideas first harvested today: {harvested_today}"] if harvested_today else []
    s5 += [f"- Logged activities today: {len(activity_today)}"]
    s5 += [f"- Opportunities identified (radar new): {', '.join(bi['radar_new_titles'])}"] \
        if bi["radar_new_titles"] else []

    blocked_now = _blocked(tasks)
    s6 = [f"- BLOCKED {t.get('title', '')}: {_reason(t)}" for t in blocked_now]
    s6 += [f"- OVERDUE {t.get('title', '')}: {_reason(t)}"
           for t in active if t.get("classification") == "OVERDUE"][:10]
    if not s6:
        s6 = ["(no blocked or overdue work at close of day)"]

    ranked = sorted(active, key=lambda t: _rank_key(t))
    s7 = [_task_line(t, projects) for t in ranked[:10]] or \
         ["(no active tasks carried into tomorrow)"]

    timeline_lines = []
    for task in tasks:
        for change in task.get("deadline_history") or []:
            if _wat_day(change.get("at")) == today:
                timeline_lines.append(
                    f"- Task {task.get('title', '')}: {_date_wat(change.get('from'))} → "
                    f"{_date_wat(change.get('to'))} ({change.get('reason', '')})")
    for project in projects:
        for change in _json_list(project.get("deadline_history")):
            if _wat_day(change.get("at")) == today:
                timeline_lines.append(
                    f"- Project {project.get('name', '')}: {_date_wat(change.get('from'))} → "
                    f"{_date_wat(change.get('to'))} ({change.get('reason', '')})")
    if not timeline_lines:
        timeline_lines = ["(no deadline changes recorded today)"]

    s9 = []
    for project in projects:
        if classify_project(project) != "COMPLETED" and project.get("next_action"):
            s9.append(f"- {project.get('name', '')}: {project.get('next_action')}")
    s9 += [f"- {t.get('title', '')}: {t.get('next_action')}" for t in ranked[:5] if t.get("next_action")]
    tomorrow = (now_wat.date() + timedelta(days=1)).isoformat()
    s9.append(f"- JARVIS continues the execution cycle overnight; next scheduled report: "
              f"morning, 07:00 WAT {tomorrow}.")

    sections = [
        ("Executive Summary", [
            f"Day close ({_date_wat(moment)}): {len(completed_today)} verified completion(s) today; "
            f"{counts['overdue_tasks']} overdue, {counts['blocked_tasks']} blocked at close "
            f"(recorded facts only).",
            f"Connectivity: {'ONLINE' if is_online else 'OFFLINE'}; pending sync: "
            f"{len(pending_sync_entries())}; last sync {state.get('last_sync_at') or 'never recorded'}.",
        ]),
        ("Completed Activities", [
            f"- {t.get('title', '')} (completed {_clock_wat(t.get('completed_at'))} WAT)"
            for t in completed_today] or ["(no verified completions recorded today)"]),
        ("Progress Report", s3),
        ("Outstanding Activities", s4),
        ("New Developments", s5 or ["(no developments recorded today)"]),
        ("Challenges", s6),
        ("Tomorrow's Priorities", s7),
        ("Updated Timelines", timeline_lines),
        ("Next Actions", s9),
    ]
    return {
        "kind": "evening", "wat_date": today, "generated_at": _iso(moment),
        "sections": sections,
        "summary": {"counts": counts,
                    "completed_task_ids": [t.get("id", "") for t in completed_today]},
    }


def render_report(report: dict[str, Any]) -> str:
    kind = str(report.get("kind") or "").title()
    wat_date = report.get("wat_date") or _today_wat()
    stamp = format_lagos(report.get("generated_at")) if report.get("generated_at") else ""
    lines = [f"OPS {kind.upper()} REPORT — {wat_date} (WAT)"]
    if stamp:
        lines.append(f"Generated {stamp}.")
    for number, (title, section_lines) in enumerate(report.get("sections") or [], start=1):
        lines.append("")
        lines.append(f"{number}. {title}")
        lines.extend(section_lines or ["(nothing recorded)"])
    text = "\n".join(lines)
    return text[:12000]


# --------------------------------------------------------------------------
# Report ledger + scheduling + proactive monitoring
# --------------------------------------------------------------------------

def _report_row(kind: str, wat_date: str) -> dict[str, Any] | None:
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM ops_reports WHERE kind=? AND wat_date=?",
                           (kind, wat_date)).fetchone()
    return dict(row) if row else None


def _insert_report(kind: str, wat_date: str, status: str, moment: datetime,
                   summary: dict[str, Any]) -> None:
    with db.connect() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO ops_reports(id,kind,wat_date,status,sent_at,summary_json) "
            "VALUES(?,?,?,?,?,?)",
            (db.new_id(), kind, wat_date, status, _iso(moment),
             json.dumps(summary, sort_keys=True)))


def reports_sent(limit: int = 14) -> list[dict[str, Any]]:
    with db.connect() as conn:
        rows = conn.execute("SELECT * FROM ops_reports ORDER BY wat_date DESC, kind DESC LIMIT ?",
                            (max(1, limit),)).fetchall()
    return [dict(r) for r in rows]


def monitor(now: datetime | None = None, force: bool = False) -> list[str]:
    """Proactive escalation (§7/§9): alert Sir when the overdue/blocked/
    due-in-48h sets change. Throttled to once per 30 minutes via ops_state;
    identical states never re-alert."""
    moment = _aware(now) if now else datetime.now(timezone.utc)
    state = _state_get() or {}
    last = _to_dt(state.get("last_monitor_at"))
    if last and not force and moment - last < timedelta(minutes=30):
        return []
    tasks = _all_tasks(moment)
    active = _active_tasks(tasks)
    fingerprint = {
        "overdue": sorted(t.get("id", "") for t in active if t.get("classification") == "OVERDUE"),
        "blocked": sorted(t.get("id", "") for t in active
                          if str(t.get("register_status") or "").upper() == "BLOCKED"),
        "due48": sorted(t.get("id", "") for t in active if _to_dt(t.get("due_at"))
                        and moment <= _to_dt(t.get("due_at")) <= moment + timedelta(hours=48)),
    }
    try:
        previous = json.loads(state.get("alert_fingerprint_json") or "{}")
    except ValueError:
        previous = {}
    by_id = {t.get("id"): t for t in tasks}
    alerts: list[str] = []
    for key, label in (("overdue", "OVERDUE tasks — deadline passed"),
                       ("blocked", "newly BLOCKED tasks"),
                       ("due48", "tasks due within 48 hours")):
        new_ids = [i for i in fingerprint[key] if i not in previous.get(key, [])]
        if new_ids:
            titles = "; ".join(str(by_id.get(i, {}).get("title") or "one task") for i in new_ids[:5])
            alerts.append(f"{label}: {titles}")
    if alerts:
        db.add_notification("ops_alert",
                            "Operations monitoring — action needed:\n" +
                            "\n".join(f"- {a}" for a in alerts))
    _state_set(last_monitor_at=_iso(moment),
               alert_fingerprint_json=json.dumps(fingerprint, sort_keys=True))
    return alerts


def run_due_ops(now: datetime | None = None, online: bool | None = None) -> dict[str, Any]:
    """The scheduled heartbeat: send due 07:00/19:00 WAT reports exactly
    once per WAT day, record missed ones honestly, auto-sync queued offline
    work when back online, and run throttled proactive monitoring."""
    moment = _aware(now) if now else datetime.now(timezone.utc)
    now_w = wat_now(moment)
    today = now_w.date().isoformat()
    yesterday = (now_w.date() - timedelta(days=1)).isoformat()
    # first_run must be checked before probing: a probe records the mode in
    # ops_state, which would otherwise disguise the very first run.
    first_run = _state_get() is None
    is_online = probe_online() if online is None else online
    actions: dict[str, Any] = {"online": is_online}
    if first_run:
        _state_set(mode="online" if is_online else "offline",
                   last_sync_status="operations command initialised")
    else:
        for kind in ("morning", "evening"):
            if _report_row(kind, yesterday) is None:
                _insert_report(kind, yesterday, "missed", moment,
                               {"reason": "no report was sent on its day — JARVIS was "
                                          "offline/down at the due time; recorded, not back-filled"})
                actions[f"{kind}_yesterday"] = "missed"

    if _report_row("morning", today) is None:
        if now_w.hour >= EVENING_HOUR:
            _insert_report("morning", today, "missed", moment,
                           {"reason": "morning window passed before JARVIS was up; "
                                      "the evening report carries the day instead"})
            actions["morning"] = "missed"
        elif now_w.hour >= MORNING_HOUR:
            report = build_morning_report(moment, online=is_online)
            db.add_notification("ops_morning_report", render_report(report))
            _insert_report("morning", today, "sent", moment, report["summary"])
            actions["morning"] = "sent"

    if now_w.hour >= EVENING_HOUR and _report_row("evening", today) is None:
        report = build_evening_report(moment, online=is_online)
        db.add_notification("ops_evening_report", render_report(report))
        _insert_report("evening", today, "sent", moment, report["summary"])
        actions["evening"] = "sent"

    pending = pending_sync_entries()
    if pending and is_online:
        actions["sync"] = sync_now(moment, online=True)
    elif pending and len(pending) != _pending_seen.get("n", -1):
        _state_set(last_sync_status=f"offline: {len(pending)} activit(ies) queued for sync")
        _pending_seen["n"] = len(pending)
        actions["pending_sync"] = len(pending)

    actions["alerts"] = monitor(moment)
    return actions
