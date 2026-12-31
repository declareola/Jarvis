"""Autonomous project ownership: lifecycle oversight for the project/mission
registers — stalled-work detection with recovery plans, dependency views,
deliverable verification and closure checklists. A project stays in JARVIS's
awareness (briefing, proactive alerts) even when nobody mentions it."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from security import format_lagos, parse_utc, utc_iso

STALL_DAYS = 14


def stalled_projects(now: datetime | None = None, stall_days: int = STALL_DAYS) -> list[dict[str, Any]]:
    import db

    moment = now or datetime.now(timezone.utc)
    out = []
    for project in db.list_projects():
        if project.get("status") in {"completed", "archived", "cancelled"}:
            continue
        age = (moment - parse_utc(project["updated_at"])).days
        if age >= stall_days:
            out.append({**project, "days_stale": age})
    return sorted(out, key=lambda p: -p["days_stale"])


def recovery_plan(project_id: str, now: datetime | None = None) -> dict[str, Any]:
    import db

    project = db.get_project(project_id)
    if not project:
        raise ValueError("Project not found.")
    moment = now or datetime.now(timezone.utc)
    age = (moment - parse_utc(project["updated_at"])).days
    missions = [m for m in db.list_missions(limit=200) if m.get("project_id") == project["id"]]
    tasks = [t for t in db.list_tasks(limit=300) if t.get("project_id") == project["id"]]
    steps = [
        "Confirm with Sir: is the objective still correct, changed, or finished?",
        "Re-read the recorded next action and mark it done, replaced, or blocked with a reason.",
        "Break the next action into a task with a date (Mission Control) so it re-enters the briefing.",
        "If blocked on a person/supplier, record a commitment with a follow-up date.",
        "Update the project register (status + next action) in the same sitting.",
    ]
    if not project.get("next_action"):
        steps.insert(0, "Record a concrete next action — the register currently has none.")
    return {
        "project": project, "days_stale": age, "related_missions": len(missions),
        "related_open_tasks": sum(1 for t in tasks if t["status"] in {"open", "in_progress"}),
        "recovery_steps": steps, "generated_at": utc_iso(moment),
        "note": "JARVIS proposes; resuming, pausing or closing the project is Sir's decision.",
    }


def lifecycle_report(now: datetime | None = None) -> dict[str, Any]:
    import db

    moment = now or datetime.now(timezone.utc)
    projects = db.list_projects()
    by_status: dict[str, int] = {}
    for project in projects:
        by_status[project.get("status") or "unknown"] = by_status.get(project.get("status") or "unknown", 0) + 1
    overdue_deadlines = [
        p for p in projects
        if p.get("deadline_at") and parse_utc(p["deadline_at"]) < moment and p.get("status") not in {"completed", "archived"}
    ]
    return {
        "generated_at": utc_iso(moment), "generated_lagos": format_lagos(moment),
        "projects_total": len(projects), "by_status": by_status,
        "stalled": stalled_projects(moment),
        "overdue_deadlines": overdue_deadlines,
        "missions": db.executive_overview()["missions"],
        "note": "Stalled = not updated within 14 days and not completed/archived.",
    }


def closure_checklist(project_id: str) -> dict[str, Any]:
    import db

    project = db.get_project(project_id)
    if not project:
        raise ValueError("Project not found.")
    tasks = [t for t in db.list_tasks(limit=300) if t.get("project_id") == project["id"]]
    commitments = [c for c in db.list_commitments(limit=200) if c.get("project_id") == project["id"]]
    checklist = [
        {"item": "All tasks closed or explicitly cancelled", "done": all(t["status"] in {"done", "cancelled"} for t in tasks)},
        {"item": "Commitments to others honoured or renegotiated", "done": all(c["status"] != "open" for c in commitments)},
        {"item": "Decisions record written (decisions register)", "done": bool(db.list_decisions(project["id"]))},
        {"item": "Final progress note recorded on the project", "done": project.get("status") == "completed"},
        {"item": "Backup taken after closure", "done": bool(db.list_backups())},
    ]
    return {"project": project, "checklist": checklist,
            "ready_to_close": all(c["done"] for c in checklist)}
