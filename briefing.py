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

    recommended = _recommend(priorities, projects, due_now, stale)
    if recommended:
        notes.append(f"Suggested next step (from the register; verify before relying): {recommended}")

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
        "calendar": calendar,
        "email": email_section,
        "recommended_next": recommended,
        "notes": notes,
    }


def _recommend(
    priorities: list[dict[str, Any]],
    projects: list[dict[str, Any]],
    due_now: list[dict[str, Any]],
    stale: list[dict[str, Any]],
) -> str:
    if due_now:
        return f"Handle the due reminder: {due_now[0]['text']}."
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
