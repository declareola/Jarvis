"""Central intelligence: mission planning, executive plan, weekly review (departments 01, 02, 07, 15).

Deterministic planning templates plus evidence pulled from the registers
JARVIS already keeps. JARVIS proposes the plan and can track it; Sir still
approves anything that changes files, sends, deletes or acts in the world.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

import db
from security import format_lagos, parse_utc, utc_iso


class PlanningError(Exception):
    pass


_TEMPLATES: tuple[tuple[tuple[str, ...], list[dict[str, str]]], ...] = (
    (("research", "investigate", "verify", "fact", "sources"), [
        {"title": "Frame the research question", "detail": "One question, what would change Sir's mind, and what counts as enough evidence.", "specialist": "research"},
        {"title": "Gather primary sources", "detail": "Search the web and local documents; fetch full pages for the claims that matter.", "specialist": "research"},
        {"title": "Cross-check and note gaps", "detail": "Compare sources, flag disagreements, and state plainly what could not be verified.", "specialist": "research"},
        {"title": "Write findings and recommendation", "detail": "Short brief with citations, then one recommended next action.", "specialist": "research"},
    ]),
    (("build", "develop", "software", "app", "website", "system", "tool"), [
        {"title": "Define scope and success test", "detail": "Smallest useful version and how Sir will know it works.", "specialist": "tech"},
        {"title": "Design data and architecture", "detail": "Modules, storage, interfaces and failure behaviour before code.", "specialist": "tech"},
        {"title": "Build the core path", "detail": "Implement the narrow end-to-end slice first.", "specialist": "tech"},
        {"title": "Test against the spec", "detail": "Automated tests plus the real user path; report failures plainly.", "specialist": "tech"},
        {"title": "Document and name the deployment path", "detail": "README, configuration, risks and how it ships or runs locally.", "specialist": "tech"},
    ]),
    (("publish", "book", "manuscript", "content", "video", "article", "post"), [
        {"title": "Draft the piece", "detail": "Sir's voice first: plain, direct, no invented claims.", "specialist": "author"},
        {"title": "Fact-check every checkable claim", "detail": "Verify names, dates, numbers and quotations against sources.", "specialist": "research"},
        {"title": "Prepare assets and metadata", "detail": "Covers, captions, descriptions and platform requirements.", "specialist": "author"},
        {"title": "Run the publishing checklist", "detail": "Format, proof, links and approvals before anything goes live.", "specialist": "general"},
        {"title": "Publish and review results", "detail": "Record what shipped and what the first numbers say.", "specialist": "general"},
    ]),
    (("business", "market", "revenue", "pricing", "customer", "product idea"), [
        {"title": "Test demand", "detail": "Who pays, why, and what evidence exists today.", "specialist": "business"},
        {"title": "Test delivery", "detail": "Can Sir deliver it reliably with available time and tools?", "specialist": "business"},
        {"title": "Test distribution", "detail": "How buyers actually find it, channel by channel.", "specialist": "business"},
        {"title": "Test economics", "detail": "Price, cost, margin and break-even, with assumptions stated.", "specialist": "business"},
        {"title": "Decision gate", "detail": "Build, partner, defer or drop — one recommendation with reasons.", "specialist": "business"},
    ]),
    (("event", "launch", "conference", "wedding", "campaign"), [
        {"title": "Lock date, venue and owners", "detail": "One accountable owner per workstream.", "specialist": "operations"},
        {"title": "Plan logistics and budget", "detail": "Suppliers, costs, contingencies and deadlines.", "specialist": "operations"},
        {"title": "Prepare communications", "detail": "Invites, reminders and day-of instructions.", "specialist": "author"},
        {"title": "Rehearse and check risks", "detail": "Walk the run-sheet; name the top failure modes.", "specialist": "operations"},
        {"title": "Execute and review", "detail": "Run the day, record incidents, then review within 48 hours.", "specialist": "general"},
    ]),
)


def build_mission_plan(objective: str, specialist: str = "general") -> list[dict[str, str]]:
    text = (objective or "").lower()
    for hints, steps in _TEMPLATES:
        if any(hint in text for hint in hints):
            plan = [dict(step) for step in steps]
            chosen = (specialist or "general").strip().lower()
            if chosen != "general":
                # The mission owner's specialist leads the framing and reporting steps.
                plan[0]["specialist"] = chosen
                plan[-1]["specialist"] = chosen
            return plan
    chosen = (specialist or "general").strip().lower() or "general"
    return [
        {"title": "Define the outcome", "detail": "What done looks like, in one sentence Sir can verify.", "specialist": chosen},
        {"title": "Gather the inputs", "detail": "Documents, data and decisions this mission depends on.", "specialist": chosen},
        {"title": "Execute the first concrete step", "detail": "Smallest valuable action, done and recorded.", "specialist": chosen},
        {"title": "Verify the result", "detail": "Check the output against the definition of done.", "specialist": "research"},
        {"title": "Report and decide the next step", "detail": "Plain report to Sir with one recommendation.", "specialist": chosen},
    ]


def create_mission(title: str, objective: str = "", specialist: str = "general", project: str = "",
                   steps: list[dict[str, Any]] | None = None, auto_plan: bool = True) -> dict[str, Any]:
    mission = db.add_mission(title, objective or title, specialist, project)
    chosen_steps = steps or []
    if not chosen_steps and auto_plan:
        chosen_steps = build_mission_plan(objective or title, specialist)
    for step in chosen_steps:
        if not isinstance(step, dict) or not str(step.get("title") or "").strip():
            continue
        db.add_mission_step(
            mission["id"], str(step["title"]).strip(),
            str(step.get("specialist") or specialist or "general"),
            str(step.get("detail") or ""),
        )
    db.update_mission(mission["id"], {"status": "active"})
    return db.get_mission(mission["id"]) or mission


def mission_brief(mission_id: str) -> dict[str, Any]:
    mission = db.get_mission(mission_id)
    if not mission:
        raise PlanningError("Mission not found.")
    steps = mission.get("steps") or []
    blockers = [s for s in steps if s["status"] == "blocked"]
    next_step = next((s for s in steps if s["status"] in {"pending", "in_progress"}), None)
    risks: list[str] = []
    if blockers:
        risks.append(f"{len(blockers)} step(s) are blocked: {', '.join(s['title'] for s in blockers[:3])}.")
    if mission.get("project_name"):
        project = db.get_project(mission["project_name"])
        if project:
            age = (datetime.now(timezone.utc) - parse_utc(project["updated_at"])).days
            if age > 14:
                risks.append(f"Linked project '{project['name']}' record is {age} days old; verify status before relying on it.")
            if project.get("deadline_at") and parse_utc(project["deadline_at"]) < datetime.now(timezone.utc):
                risks.append(f"Linked project '{project['name']}' deadline has passed ({format_lagos(project['deadline_at'])}).")
    if not steps:
        risks.append("This mission has no steps yet.")
    return {
        "mission": mission, "progress_percent": mission["progress"]["percent"],
        "next_step": next_step, "blocked_steps": blockers, "risks": risks,
        "summary": (
            f"Mission '{mission['title']}' is {mission['status']}, "
            f"{mission['progress']['done_steps']}/{mission['progress']['total_steps']} steps done "
            f"({mission['progress']['percent']}%). "
            + (f"Next: {next_step['title']} ({next_step['specialist']})." if next_step else "No pending step.")
        ),
    }


def executive_plan() -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    overview = db.executive_overview()
    focus: list[dict[str, Any]] = []

    def add(kind: str, title: str, detail: str, urgency: str = "normal") -> None:
        focus.append({"kind": kind, "title": title, "detail": detail, "urgency": urgency})

    due_reminders = [r for r in db.list_reminders("pending") if parse_utc(r["due_at"]) <= now]
    for reminder in due_reminders[:5]:
        add("reminder", reminder["text"], f"Due {format_lagos(reminder['due_at'])}.", "high")
    for task in overview["overdue_tasks"]:
        add("task", task["title"], f"Task overdue since {format_lagos(task['due_at'])} ({task['priority']}).", "high")
    for mission in overview["missions"]["active_missions"]:
        detail = db.get_mission(mission["id"]) or {}
        next_step = next((s for s in detail.get("steps", []) if s["status"] in {"pending", "in_progress"}), None)
        blocked = [s for s in detail.get("steps", []) if s["status"] == "blocked"]
        if blocked:
            add("mission", mission["title"], f"Blocked: {blocked[0]['title']}.", "high")
        elif next_step:
            add("mission", mission["title"], f"Next step: {next_step['title']} ({next_step['specialist']}).")
    priorities = db.list_priorities()
    if priorities:
        top = priorities[0]
        add("priority", f"Priority 1: {top['title']}",
            f"Project: {top['project_name']}." if top.get("project_name") else "Top of Sir's register.")
    projects = db.list_projects()
    for project in projects:
        age = (now - parse_utc(project["updated_at"])).days
        if project.get("deadline_at") and parse_utc(project["deadline_at"]) <= now + timedelta(days=7):
            add("project", project["name"], f"Deadline {format_lagos(project['deadline_at'])}; next: {project.get('next_action') or 'not recorded'}.", "high")
        elif age > 14:
            add("project", project["name"], f"Record is {age} days old; verify before relying on it.")
    for asset in overview["assets"]["maintenance_due"]:
        add("equipment", asset["name"], f"Maintenance due {format_lagos(asset['maintenance_due_at'])} at {asset.get('location') or 'location not recorded'}.", "high")
    rank = {"high": 0, "normal": 1}
    focus.sort(key=lambda item: rank.get(item["urgency"], 2))
    return {
        "generated_at": utc_iso(), "generated_lagos": format_lagos(),
        "focus_now": focus[:12], "overview": overview,
        "priorities": priorities,
        "note": "Ordered by urgency from the registers. JARVIS recommends; Sir decides.",
    }


def _within(value: str | None, cutoff: datetime) -> bool:
    if not value:
        return False
    try:
        return parse_utc(value) >= cutoff
    except (TypeError, ValueError):
        return False


def weekly_review() -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=7)
    tasks = db.list_tasks(limit=500)
    missions = db.list_missions(limit=200)
    decisions = [d for d in db.list_decisions() if _within(d["created_at"], cutoff)]
    projects = [p for p in db.list_projects() if _within(p["updated_at"], cutoff)]
    runs = [r for r in db.list_workflow_runs(limit=200) if _within(r["started_at"], cutoff)]
    reports = [r for r in db.list_research_reports(limit=200) if _within(r["created_at"], cutoff)]
    assets = db.list_assets(limit=200)
    events: list[dict[str, Any]] = []
    for asset in assets:
        for event in db.list_asset_events(asset["id"], limit=20):
            if _within(event["created_at"], cutoff):
                events.append({"asset": asset["name"], **event})
    stats = db.tool_log_stats(limit=2000)
    completed = [t for t in tasks if t["status"] == "done" and _within(t.get("completed_at") or t["updated_at"], cutoff)]
    still_open = [t for t in tasks if t["status"] in {"open", "in_progress"}]
    lines = [
        f"Completed {len(completed)} task(s); {len(still_open)} remain open.",
        f"Recorded {len(decisions)} decision(s) and updated {len(projects)} project record(s).",
        f"Workflows: {len(runs)} run(s), {sum(1 for r in runs if r['status']=='failed')} failed.",
        f"Research reports saved: {len(reports)}. Equipment events: {len(events)}.",
        f"Tool log sample: {stats['failures_sampled']} failure-like result(s) in {stats['sampled']} entries.",
    ]
    return {
        "generated_at": utc_iso(), "period": "last 7 days",
        "completed_tasks": completed, "open_tasks": still_open[:20],
        "decisions": decisions[:20], "updated_projects": projects[:20],
        "workflow_runs": runs[:20], "research_reports": reports[:20],
        "equipment_events": events[:20], "tool_log": stats,
        "summary_lines": lines,
    }


def risk_register() -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    risks: list[dict[str, Any]] = []

    def add(category: str, title: str, likelihood: str, impact: str, evidence: str, mitigation: str) -> None:
        risks.append({"category": category, "title": title, "likelihood": likelihood, "impact": impact,
                      "evidence": evidence, "mitigation": mitigation})

    overview = db.executive_overview()
    if overview["tasks"]["overdue"]:
        add("schedule", "Overdue tasks slip further", "high", "medium",
            f"{overview['tasks']['overdue']} task(s) past due.", "Reschedule or complete overdue tasks in Mission Control today.")
    for project in db.list_projects():
        age = (now - parse_utc(project["updated_at"])).days
        if project.get("deadline_at") and parse_utc(project["deadline_at"]) < now:
            add("project", f"Deadline missed: {project['name']}", "occurred", "high",
                f"Deadline was {format_lagos(project['deadline_at'])}.", "Reset the deadline with Sir and record the new next action.")
        elif age > 30:
            add("project", f"Stale project record: {project['name']}", "high", "medium",
                f"No update for {age} days.", "Verify status, next action and deadline with Sir.")
    if overview["missions"]["blocked_steps"]:
        add("execution", "Blocked mission steps stall outcomes", "high", "medium",
            f"{overview['missions']['blocked_steps']} step(s) blocked.", "Name the blocker owner and remove one blocker per active mission.")
    for asset in overview["assets"]["maintenance_due"]:
        add("equipment", f"Maintenance due: {asset['name']}", "high", "medium",
            f"Due {format_lagos(asset['maintenance_due_at'])}.", "Book maintenance and record the outcome as an equipment event.")
    if overview["assets"]["offline"]:
        add("equipment", "Equipment offline", "medium", "medium",
            f"{overview['assets']['offline']} asset(s) marked offline.", "Check power/connectivity, then update status or record a fault event.")
    if not db.list_backups():
        add("data", "No database backup", "occurred", "high", "No backups exist yet.", "Back up now in Settings and repeat weekly.")
    stats = db.tool_log_stats()
    if stats["failures_sampled"] >= 3:
        add("systems", "Repeated tool failures", "medium", "medium",
            f"{stats['failures_sampled']} failure-like results recently.", "Group failures by tool in the action log and fix the top cause.")
    return {"generated_at": utc_iso(), "count": len(risks), "risks": risks,
            "note": "Risks are derived from register evidence only; likelihood/impact are JARVIS's qualitative read for Sir to judge."}
