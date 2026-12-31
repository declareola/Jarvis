"""Daily briefing (V3): one structured view of Sir's day, no model required.

Aggregates the priority register, due reminders, pending approvals, stale
projects, and — only when configured — today's calendar and recent email.
A section that is not configured or that fails is reported plainly in
`notes`; the briefing itself never fails for a missing integration and
never invents one.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

import db
from config import CONFIG, LAGOS_TZ
from security import format_lagos, parse_utc, utc_iso

LAGOS = ZoneInfo(LAGOS_TZ)
STALE_DAYS = 14


def briefing_time_today(now: datetime | None = None) -> tuple[datetime, datetime]:
    """Return (start of today in Lagos as UTC, start of tomorrow as UTC)."""
    moment = (now or datetime.now(timezone.utc)).astimezone(LAGOS)
    start_lagos = moment.replace(hour=0, minute=0, second=0, microsecond=0)
    return (
        start_lagos.astimezone(timezone.utc),
        (start_lagos + timedelta(days=1)).astimezone(timezone.utc),
    )


def briefing_is_due(now_lagos: datetime, configured: str) -> bool:
    """True once the configured Lagos briefing time has passed today."""
    if not re.fullmatch(r"\d{1,2}:\d{2}", (configured or "").strip()):
        return False
    hour_text, minute_text = configured.strip().split(":")
    try:
        due_hour, due_minute = int(hour_text), int(minute_text)
    except ValueError:
        return False
    if due_hour > 23 or due_minute > 59:
        return False
    due_today = now_lagos.replace(hour=due_hour, minute=due_minute, second=0, microsecond=0)
    return now_lagos >= due_today


def _project_age_days(project: dict[str, Any], now: datetime) -> int:
    try:
        updated = parse_utc(project["updated_at"])
    except (ValueError, KeyError, TypeError):
        return 0
    return max(0, (now - updated).days)


def build_briefing(now: datetime | None = None, calendar_days: int = 7) -> dict[str, Any]:
    moment = now or datetime.now(timezone.utc)
    day_start, day_end = briefing_time_today(moment)
    notes: list[str] = []

    priorities = db.list_priorities()
    if not priorities:
        notes.append("No top-three priorities are set yet. Add them in the Briefing view; JARVIS asks before recommending new work when the register is empty.")

    reminders = db.list_reminders("pending")
    due_now = [r for r in reminders if parse_utc(r["due_at"]) <= moment]
    due_today = [r for r in reminders if day_start <= parse_utc(r["due_at"]) < day_end]
    upcoming = [r for r in reminders if parse_utc(r["due_at"]) > moment][:5]
    for row in due_now + due_today + upcoming:
        row["due_lagos"] = format_lagos(row["due_at"])

    from db import pending_approvals

    approvals = [
        {
            "id": row["id"],
            "tool": row["tool"],
            "created_at": row["created_at"],
        }
        for row in pending_approvals()
    ]

    projects = db.list_projects()
    stale: list[dict[str, Any]] = []
    active: list[dict[str, Any]] = []
    for project in projects:
        age = _project_age_days(project, moment)
        entry = {**project, "days_since_update": age, "stale": age > STALE_DAYS}
        (stale if age > STALE_DAYS else active).append(entry)
    stale.sort(key=lambda item: -item["days_since_update"])

    # Mission Control registers: tasks, missions, equipment and automation.
    all_tasks = db.list_tasks(limit=200)
    open_tasks = [t for t in all_tasks if t["status"] in {"open", "in_progress"}]
    overdue_tasks: list[dict[str, Any]] = []
    tasks_due_today: list[dict[str, Any]] = []
    upcoming_tasks: list[dict[str, Any]] = []
    for task in open_tasks:
        if not task.get("due_at"):
            continue
        due = parse_utc(task["due_at"])
        item = {**task, "due_lagos": format_lagos(task["due_at"])}
        if due < moment:
            overdue_tasks.append(item)
        elif day_start <= due < day_end:
            tasks_due_today.append(item)
        elif due > moment:
            upcoming_tasks.append(item)
    upcoming_tasks.sort(key=lambda t: t["due_at"])

    missions = db.list_missions(limit=100)
    active_missions: list[dict[str, Any]] = []
    blocked_missions: list[dict[str, Any]] = []
    for mission in missions:
        if mission["status"] != "active":
            continue
        detail = db.get_mission(mission["id"]) or mission
        next_step = next((s for s in detail.get("steps", []) if s["status"] in {"pending", "in_progress"}), None)
        item = {"id": mission["id"], "title": mission["title"], "specialist": mission["specialist"],
                "progress": detail.get("progress"), "next_step": next_step}
        active_missions.append(item)
        if (detail.get("progress") or {}).get("blocked_steps"):
            blocked_missions.append(item)
    if overdue_tasks:
        notes.append(f"{len(overdue_tasks)} task(s) are overdue. See Mission Control.")
    if blocked_missions:
        notes.append(f"{len(blocked_missions)} active mission(s) have blocked steps.")

    assets = db.list_assets(limit=200)
    maintenance_due = [
        {**a, "maintenance_due_lagos": format_lagos(a["maintenance_due_at"])}
        for a in assets if a.get("maintenance_due_at") and parse_utc(a["maintenance_due_at"]) <= moment and a["status"] != "maintenance"
    ]
    offline_assets = [a for a in assets if a["status"] == "offline"]
    if maintenance_due:
        notes.append(f"Maintenance is due on {len(maintenance_due)} equipment item(s): {', '.join(a['name'] for a in maintenance_due[:3])}.")

    recent_runs = db.list_workflow_runs(limit=20)
    failed_runs = [r for r in recent_runs if r["status"] == "failed"]
    if failed_runs:
        notes.append(f"{len(failed_runs)} recent workflow run(s) failed. See Mission Control.")

    calendar: dict[str, Any] = {"configured": CONFIG.calendar_configured, "source": CONFIG.calendar_source, "today": [], "upcoming": [], "error": None}
    if CONFIG.calendar_configured:
        try:
            import integrations

            events, _warnings, _source = integrations.get_calendar_events(days=calendar_days, now=moment)
            calendar["today"] = [
                event for event in events if day_start <= parse_utc(event["start"]) < day_end
            ][:20]
            calendar["upcoming"] = events[:20]
            calendar["warnings"] = _warnings
        except Exception as exc:  # noqa: BLE001 - one broken feed must not break the whole briefing
            calendar["error"] = str(exc)
            notes.append(f"Calendar could not be loaded: {calendar['error']}")
    else:
        notes.append("Calendar is not configured. Set JARVIS_CALENDAR_ICS_URL, JARVIS_CALENDAR_ICS_FILE, or GOOGLE_ACCESS_TOKEN to include today's events.")

    email_section: dict[str, Any] = {"configured": CONFIG.email_read_configured, "recent": [], "error": None}
    if CONFIG.email_read_configured:
        try:
            import integrations

            messages, _warnings, _source = integrations.read_email_messages("", limit=5)
            email_section["recent"] = [
                {"from": m["from"], "subject": m["subject"], "date": m["date"]} for m in messages
            ]
            email_section["source"] = _source
            email_section["warnings"] = _warnings
        except Exception as exc:  # noqa: BLE001
            email_section["error"] = str(exc)
            notes.append(f"Email could not be loaded: {email_section['error']}")
    else:
        notes.append("Email is not configured. Set GOOGLE_ACCESS_TOKEN for Gmail, or the JARVIS_IMAP_* settings.")

    # Breaking news: unseen breaking stories first, then the latest headlines.
    try:
        import news as news_module

        news_section = news_module.news_brief()
    except Exception as exc:  # noqa: BLE001 - news must never break the briefing
        news_section = {"breaking": [], "latest": [], "breaking_count": 0, "has_breaking": False,
                        "configured": False, "error": f"News unavailable ({exc.__class__.__name__})"}
    if news_section.get("has_breaking"):
        notes.append(
            f"{news_section['breaking_count']} breaking news item(s) since last seen: "
            + "; ".join(item["title"][:80] for item in news_section["breaking"][:2])
        )
    elif not news_section.get("configured"):
        notes.append("Breaking-news monitoring is off. Set JARVIS_NEWS_FEEDS (or leave the defaults) and JARVIS_NEWS_ENABLED=1 to follow current headlines.")

    # Operating-partner registers: life, money, opportunities, business, legal.
    partner: dict[str, Any] = {}
    try:
        import personal as personal_module

        dash = personal_module.life_dashboard(moment)
        partner["life"] = {
            "overdue_commitments": dash["commitments"]["overdue"][:5],
            "dates_next_14d": [d for d in dash["important_dates_next_30d"] if d["days_until"] <= 14][:5],
            "conflicts": dash["conflicts"][:5],
            "goals_without_progress": len(dash["goals"]["no_progress_yet"]),
            "habits_below_target": [h["name"] for h in dash["habits"] if not h["target_met_this_week"]][:5],
        }
        if partner["life"]["overdue_commitments"]:
            notes.append(f"{len(partner['life']['overdue_commitments'])} commitment(s) to others are overdue. See Mission Control.")
    except Exception as exc:  # noqa: BLE001 - a partner register must not break the briefing
        partner["life"] = {"error": f"Life register unavailable ({exc.__class__.__name__})"}
    try:
        import finance as finance_module

        over_budgets = [b for b in finance_module.budget_status(moment) if b["over_budget"]]
        partner["finance"] = {
            "over_budget": over_budgets[:5],
            "overdue_invoices": [i for i in db.list_invoices(status="overdue", limit=20)][:5],
            "subscriptions_due_7d": finance_module.subscriptions_due(7, moment)[:5],
            "open_debts_total": len([d for d in db.list_debts(limit=200) if d["status"] == "open"]),
        }
        if over_budgets:
            notes.append(f"{len(over_budgets)} budget categor(ies) exceeded this period: {', '.join(b['category'] for b in over_budgets[:3])}.")
        if partner["finance"]["overdue_invoices"]:
            notes.append(f"{len(partner['finance']['overdue_invoices'])} overdue invoice(s) need follow-up.")
    except Exception as exc:  # noqa: BLE001
        partner["finance"] = {"error": f"Finance register unavailable ({exc.__class__.__name__})"}
    try:
        import opportunities as opportunities_module

        closing = opportunities_module.deadline_alerts(14, moment)
        partner["opportunities_closing_14d"] = closing[:5]
        if closing:
            notes.append(f"{len(closing)} opportunit(ies) close within 14 days — nearest: {closing[0]['title']}.")
    except Exception as exc:  # noqa: BLE001
        partner["opportunities_closing_14d"] = []
        partner["opportunities_error"] = f"Opportunities unavailable ({exc.__class__.__name__})"
    try:
        import business as business_module

        pipeline = business_module.pipeline_report(moment)
        partner["business"] = {"followups_due": pipeline["followups_due"][:5],
                               "stale_leads": len(pipeline["stale_leads_14d"])}
    except Exception:  # noqa: BLE001
        partner["business"] = {}
    try:
        import legal as legal_module

        partner["legal_due_14d"] = legal_module.compliance_alerts(14, moment)[:5]
    except Exception:  # noqa: BLE001
        partner["legal_due_14d"] = []
    try:
        import intel as intel_module

        dash = intel_module.institute_dashboard()
        partner["intel"] = {
            "verification_backlog": len(dash["verification_backlog"]),
            "active_investigations": sum(
                dash["investigations_by_status"].get(s, 0)
                for s in ("assigned", "collecting", "analysing", "in_verification")),
            "watch_reviews_overdue": len(dash["watch_overdue"]),
            "products_in_verification": dash["products_by_status"].get("in_verification", 0),
        }
        if partner["intel"]["verification_backlog"]:
            notes.append(f"{partner['intel']['verification_backlog']} investigation(s) await independent verification before publication.")
        if partner["intel"]["watch_reviews_overdue"]:
            notes.append(f"{partner['intel']['watch_reviews_overdue']} intelligence watch topic(s) are overdue for review.")
    except Exception:  # noqa: BLE001
        partner["intel"] = {}
    try:
        import governance as governance_module
        import robotics as robotics_module
        import safety as safety_module

        safety_state = safety_module.get_state()
        partner["omega"] = {
            "safety_mode": safety_state["mode"],
            "safety_reason": safety_state.get("reason") or "",
            "escalated_conflicts": governance_module.escalated_open_count(),
            "improvement_proposals_proposed": len(governance_module.list_improvements(status="proposed")),
            "robots_registered": len(robotics_module.list_robots()),
            "active_robot_missions": len(db.list_robot_missions(status="active", limit=500)),
            "robot_faults": len(robotics_module.faults(moment)),
        }
        if safety_state["mode"] == "emergency_stop":
            notes.append("Emergency stop is ENGAGED — only safety actions, protective aborts and read-only monitoring are permitted.")
        elif safety_state["mode"] == "safe_mode":
            notes.append("Safe mode is on — consequential (Level 3/4) commands are refused.")
        if partner["omega"]["escalated_conflicts"]:
            notes.append(f"{partner['omega']['escalated_conflicts']} agent conflict(s) escalated unresolved — see the OMEGA conflict register.")
    except Exception:  # noqa: BLE001
        partner["omega"] = {}
    proactive_alerts: list[dict[str, Any]] = []
    try:
        import proactive as proactive_module

        proactive_alerts = proactive_module.collect_alerts(moment)
        critical = [a for a in proactive_alerts if a["priority"] == "critical"]
        if critical:
            notes.append(f"{len(critical)} critical proactive alert(s): first — {critical[0]['title']}.")
        partner["proactive"] = {"total": len(proactive_alerts),
                                "critical": len(critical),
                                "top": proactive_alerts[:5]}
    except Exception:  # noqa: BLE001
        partner["proactive"] = {"total": 0, "critical": 0, "top": []}

    # Communication protocol (§5): structured recommendations derived from the
    # live alerts/registers — action, reason, priority, owner, info still
    # required. Explanation in chat follows the same protocol.
    recommended_actions: list[dict[str, Any]] = []
    for alert in proactive_alerts[:2]:
        recommended_actions.append({
            "action": alert["title"], "reason": alert.get("detail") or "Act on the alert before it escalates.",
            "priority": "immediate" if alert["priority"] == "critical" else "medium",
            "owner": "Sir", "information_required": "None — sourced from live registers."})
    for commitment in (partner.get("life", {}).get("overdue_commitments") or [])[:1]:
        recommended_actions.append({
            "action": f"Clear the overdue commitment: {commitment['title']}",
            "reason": "Commitments to others are overdue; they carry reputational cost if left.",
            "priority": "immediate", "owner": "Sir",
            "information_required": commitment.get("person") and f"With {commitment['person']}." or "None recorded."})
    if (partner.get("intel") or {}).get("verification_backlog"):
        recommended_actions.append({
            "action": f"Assign independent verification for {partner['intel']['verification_backlog']} investigation(s)",
            "reason": "Publication is blocked until a different role verifies (§11 of the Institute protocol).",
            "priority": "medium", "owner": "Chief Intelligence Editor",
            "information_required": "Verifier role assignments."})
    for budget in (partner.get("finance", {}).get("over_budget") or [])[:1]:
        recommended_actions.append({
            "action": f"Review the {budget['category']} budget ({budget.get('percent_used')}% used)",
            "reason": "Category spend has exceeded its budget this period.",
            "priority": "medium", "owner": "Sir",
            "information_required": "Sir's decision: raise the budget or cut spend."})
    recommended_actions = recommended_actions[:4]
    # Reporting standard (§H): separate what proceeds on register evidence
    # from the decisions that are Sir's alone (information still required
    # is a decision/approval from Sir, not merely an execution step).
    decisions_for_sir = [a["action"] for a in recommended_actions
                         if str(a.get("information_required") or "").startswith("Sir")]

    recommended = _recommend(priorities, projects, due_now, stale, overdue_tasks, blocked_missions,
                             news_section, partner.get("proactive", {}))
    if recommended:
        notes.append(f"Suggested next step (from the register; verify before relying): {recommended}")

    # Billionaire 2027: top scored opportunity + approaching deadlines only —
    # the full command centre lives at GET /api/wealth/command-centre.
    wealth_section: dict[str, Any] = {"configured": True, "top_opportunity": None,
                                       "deadlines_30d": 0, "error": None}
    try:
        import wealth as wealth_module

        daily = wealth_module.daily_wealth_briefing(moment)
        wealth_section["top_opportunity"] = (daily["top_opportunities"][0]
                                             if daily["top_opportunities"] else None)
        wealth_section["deadlines_30d"] = daily["counts"]["deadlines_30d"]
        wealth_section["opportunity_count"] = daily["counts"]["total_opportunities"]
    except Exception as exc:  # noqa: BLE001 - wealth section must never break the briefing
        wealth_section = {"configured": False, "top_opportunity": None,
                          "deadlines_30d": 0, "error": str(exc)}

    return {
        "generated_at": utc_iso(moment),
        "generated_lagos": format_lagos(moment),
        "date_lagos": moment.astimezone(LAGOS).strftime("%A %d %B %Y"),
        "priorities": priorities,
        "reminders": {"due_now": due_now, "due_today": due_today, "upcoming": upcoming},
        "pending_approvals": approvals,
        "pending_approval_count": len(approvals),
        "stale_projects": stale,
        "active_projects": active[:10],
        "project_count": len(projects),
        "tasks": {
            "stats": db.task_stats(),
            "overdue": overdue_tasks[:10],
            "due_today": tasks_due_today[:10],
            "upcoming": upcoming_tasks[:5],
        },
        "missions": {
            "active": active_missions[:10],
            "blocked": blocked_missions[:10],
            "blocked_step_count": sum(int((m.get("progress") or {}).get("blocked_steps") or 0) for m in active_missions),
        },
        "equipment": {
            "total": len(assets),
            "offline": offline_assets[:10],
            "maintenance_due": maintenance_due[:10],
        },
        "automation": {
            "enabled_workflows": sum(1 for w in db.list_workflows(limit=200) if w.get("enabled")),
            "recent_failed_runs": len(failed_runs),
        },
        "news": news_section,
        "partner": partner,
        "calendar": calendar,
        "email": email_section,
        "recommended_next": recommended,
        "recommended_actions": recommended_actions,
        "decisions_for_sir": decisions_for_sir,
        "wealth": wealth_section,
        "notes": notes,
    }


def _recommend(
    priorities: list[dict[str, Any]],
    projects: list[dict[str, Any]],
    due_now: list[dict[str, Any]],
    stale: list[dict[str, Any]],
    overdue_tasks: list[dict[str, Any]] | None = None,
    blocked_missions: list[dict[str, Any]] | None = None,
    news_section: dict[str, Any] | None = None,
    proactive_summary: dict[str, Any] | None = None,
) -> str:
    if proactive_summary and proactive_summary.get("critical"):
        top = (proactive_summary.get("top") or [{}])[0]
        return f"Handle the critical alert first: {top.get('title', 'proactive alert')}."
    if news_section and news_section.get("has_breaking"):
        first = news_section["breaking"][0]
        return f"Review the breaking news first: {first['title']} ({first.get('source', '')})."
    if due_now:
        return f"Handle the due reminder: {due_now[0]['text']}."
    if overdue_tasks:
        return f"Clear the overdue task: {overdue_tasks[0]['title']}."
    if blocked_missions:
        blocked = blocked_missions[0]
        return f"Unblock mission '{blocked['title']}': {((blocked.get('progress') or {}).get('blocked_steps') or 0)} step(s) blocked."
    if priorities:
        top = priorities[0]
        project_name = top.get("project_name") or ""
        if project_name:
            project = next((p for p in projects if p["name"] == project_name), None)
            nxt = (project or {}).get("next_action") or ""
            return f"Priority 1 is {top['title']}{'; next action recorded: ' + nxt if nxt else ''}."
        return f"Priority 1 is {top['title']}."
    for project in projects:
        if project.get("next_action") and project.get("status") != "completed":
            return f"{project['name']}: {project['next_action']}."
    if stale:
        return f"Check the stale project {stale[0]['name']} before relying on its recorded status."
    return ""
