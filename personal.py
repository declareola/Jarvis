"""Personal Life Intelligence: goals, habits, commitments, important dates,
conflict detection and productivity/performance views. Everything here reads
the registers JARVIS already keeps; nothing is inferred about Sir's life
beyond what the registers record."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from security import format_lagos, parse_utc, utc_iso


def _day(dt: datetime) -> str:
    return dt.date().isoformat()


def habit_stats(habit: dict[str, Any], now: datetime | None = None) -> dict[str, Any]:
    import db

    moment = now or datetime.now(timezone.utc)
    logs = db.list_habit_logs(habit["id"], limit=400)
    days = sorted({_day(parse_utc(log["logged_at"])) for log in logs})
    # Current daily streak: consecutive days ending today or yesterday.
    streak = 0
    cursor = moment.date()
    day_set = set(days)
    if cursor.isoformat() not in day_set:
        cursor = cursor - timedelta(days=1)
    while cursor.isoformat() in day_set:
        streak += 1
        cursor = cursor - timedelta(days=1)
    week_start = moment.date() - timedelta(days=moment.weekday())
    this_week = sum(1 for d in days if week_start.isoformat() <= d <= moment.date().isoformat())
    last_7 = sum(1 for log in logs if parse_utc(log["logged_at"]) >= moment - timedelta(days=7))
    last_30 = sum(1 for log in logs if parse_utc(log["logged_at"]) >= moment - timedelta(days=30))
    return {
        **habit, "total_logs": len(logs), "active_days": len(days),
        "current_streak_days": streak, "this_week_days": this_week,
        "target_met_this_week": this_week >= int(habit.get("target_per_week") or 0),
        "logs_last_7d": last_7, "logs_last_30d": last_30,
        "last_logged_at": logs[0]["logged_at"] if logs else None,
    }


def next_occurrence(item: dict[str, Any], now: datetime | None = None) -> dict[str, Any]:
    moment = now or datetime.now(timezone.utc)
    month, day = int(item["month"]), int(item["day"])
    year = moment.year
    candidate = datetime(year, month, day, tzinfo=timezone.utc)
    if item.get("recurrence") == "once":
        return {"date": candidate, "days_until": (candidate.date() - moment.date()).days, "overdue": candidate < moment}
    if candidate.date() < moment.date():
        candidate = datetime(year + 1, month, day, tzinfo=timezone.utc)
    return {"date": candidate, "days_until": (candidate.date() - moment.date()).days, "overdue": False}


def upcoming_dates(days: int = 30, now: datetime | None = None) -> list[dict[str, Any]]:
    import db

    moment = now or datetime.now(timezone.utc)
    out = []
    for item in db.list_important_dates(limit=200):
        nxt = next_occurrence(item, moment)
        if nxt["days_until"] <= days:
            out.append({**item, "next_date": _day(nxt["date"]), "days_until": nxt["days_until"],
                        "overdue": nxt["overdue"]})
    return sorted(out, key=lambda x: x["days_until"])


def detect_conflicts(now: datetime | None = None) -> list[dict[str, Any]]:
    """Same-day collisions across tasks, commitments, invoices, trips, legal."""
    import db

    moment = now or datetime.now(timezone.utc)
    by_day: dict[str, list[dict[str, Any]]] = {}

    def add(when: str | None, kind: str, title: str) -> None:
        if not when:
            return
        try:
            day = _day(parse_utc(when))
        except Exception:  # noqa: BLE001
            return
        if parse_utc(when) >= moment - timedelta(days=1):
            by_day.setdefault(day, []).append({"kind": kind, "title": title, "when": when})

    for task in db.list_tasks(limit=200):
        if task["status"] in {"open", "in_progress"}:
            add(task.get("due_at"), "task", task["title"])
    for item in db.list_commitments(status="open", limit=200):
        add(item.get("due_at"), "commitment", item["title"])
    for invoice in db.list_invoices(limit=200):
        if invoice["status"] in {"sent", "overdue"}:
            add(invoice.get("due_at"), "invoice due", f"{invoice['number']} ({invoice['client']})")
    for trip in db.list_trips(limit=50):
        add(trip.get("starts_at"), "trip starts", f"{trip['title']} — {trip['destination']}")
    for matter in db.list_legal_matters(status="open", limit=100):
        add(matter.get("deadline_at"), "legal deadline", matter["title"])

    return [{"date": day, "items": items} for day, items in sorted(by_day.items()) if len(items) >= 2]


def life_dashboard(now: datetime | None = None) -> dict[str, Any]:
    import db

    moment = now or datetime.now(timezone.utc)
    goals = db.list_life_goals(status="active", limit=100)
    habits = [habit_stats(h, moment) for h in db.list_habits(limit=100)]
    commitments = db.list_commitments(status="open", limit=200)
    overdue_commitments = [c for c in commitments if c.get("due_at") and parse_utc(c["due_at"]) < moment]
    due_soon_commitments = [
        c for c in commitments
        if c.get("due_at") and moment <= parse_utc(c["due_at"]) <= moment + timedelta(days=7)
    ]
    stale_goals = [
        g for g in goals
        if float(g.get("progress") or 0) == 0 and (moment - parse_utc(g["created_at"])).days >= 14
    ]
    tasks = db.list_tasks(limit=300)
    done_7d = sum(1 for t in tasks if t["status"] == "done" and parse_utc(t["updated_at"]) >= moment - timedelta(days=7))
    study_minutes_7d = sum(
        int(s["minutes"]) for s in db.list_study_sessions(limit=200)
        if parse_utc(s["logged_at"]) >= moment - timedelta(days=7)
    )
    return {
        "generated_at": utc_iso(moment), "generated_lagos": format_lagos(moment),
        "goals": {
            "active": goals, "count": len(goals),
            "no_progress_yet": stale_goals,
            "due_within_30d": [g for g in goals if g.get("target_date") and moment <= parse_utc(g["target_date"]) <= moment + timedelta(days=30)],
        },
        "habits": habits,
        "commitments": {"overdue": overdue_commitments, "due_next_7d": due_soon_commitments,
                        "open_total": len(commitments)},
        "important_dates_next_30d": upcoming_dates(30, moment),
        "conflicts": detect_conflicts(moment),
        "productivity_7d": {"tasks_completed": done_7d, "study_minutes": study_minutes_7d},
        "trips_upcoming": [t for t in db.list_trips(limit=50)
                           if t.get("starts_at") and parse_utc(t["starts_at"]) >= moment][:5],
    }


def performance_assessment(now: datetime | None = None) -> dict[str, Any]:
    """Weekly self-assessment from register evidence only."""
    import db

    moment = now or datetime.now(timezone.utc)
    dashboard = life_dashboard(moment)
    habits = dashboard["habits"]
    adherence = [h["this_week_days"] / max(int(h.get("target_per_week") or 1), 1) for h in habits]
    lines = [
        f"Tasks completed (7d): {dashboard['productivity_7d']['tasks_completed']}",
        f"Study minutes (7d): {dashboard['productivity_7d']['study_minutes']}",
        f"Active goals: {dashboard['goals']['count']} ({len(dashboard['goals']['no_progress_yet'])} with no progress recorded in 14+ days)",
        f"Open commitments: {dashboard['commitments']['open_total']} ({len(dashboard['commitments']['overdue'])} overdue)",
    ]
    if habits:
        lines.append(f"Habit adherence this week: {round(100 * sum(adherence) / len(adherence))}% across {len(habits)} habit(s)")
    lines.append(f"Commitment conflicts (same-day collisions): {len(dashboard['conflicts'])}")
    return {"generated_at": utc_iso(moment), "lines": lines,
            "habit_adherence_percent": round(100 * sum(adherence) / len(adherence)) if adherence else None,
            "dashboard": dashboard}
