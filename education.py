"""Education & intellectual development: a skills register with levels,
gap analysis, study sessions, a reading list and deterministic learning-path
plans. JARVIS tracks the journey and proposes the next step; teaching itself
happens in chat with the Mentor specialist."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any

from security import format_lagos, parse_utc, utc_iso


def skill_gap_report() -> dict[str, Any]:
    import db

    skills = db.list_skills(limit=200)
    gaps = []
    for skill in skills:
        gap = int(skill.get("target") or 0) - int(skill.get("level") or 0)
        if gap > 0:
            gaps.append({**skill, "gap": gap})
    return {
        "generated_at": utc_iso(),
        "skills_tracked": len(skills),
        "skills_with_gaps": gaps,
        "at_target": [s for s in skills if int(s.get("level") or 0) >= int(s.get("target") or 0)],
        "note": "Levels are Sir's own 0-5 scale (0 none, 5 expert); JARVIS never re-scores them silently.",
    }


def learning_path(skill_name: str, weeks: int = 6) -> dict[str, Any]:
    import db

    skill = next((s for s in db.list_skills(limit=200) if s["name"].lower() == skill_name.lower()), None)
    if not skill:
        raise ValueError(f"Skill '{skill_name}' is not on the register. Add it with upsert_skill first.")
    gap = max(0, int(skill.get("target") or 0) - int(skill.get("level") or 0))
    weeks = max(1, min(int(weeks or 6), 52))
    plan = []
    for week in range(1, weeks + 1):
        focus_level = int(skill["level"]) + round(gap * week / weeks)
        plan.append({
            "week": week,
            "focus": f"Build {skill['name']} toward level {min(focus_level, int(skill['target']))}",
            "actions": [
                "Two focused study sessions (log them with log_study_session)",
                "One practical exercise or artefact",
                "Teach-back: explain the week's core idea to JARVIS in chat",
            ],
        })
    return {"skill": skill, "gap_levels": gap, "weeks": weeks, "plan": plan,
            "generated_at": utc_iso()}


def study_report(now: datetime | None = None) -> dict[str, Any]:
    import db

    moment = now or datetime.now(timezone.utc)
    sessions = db.list_study_sessions(limit=500)
    def minutes_since(days: int) -> int:
        return sum(int(s["minutes"]) for s in sessions if parse_utc(s["logged_at"]) >= moment - timedelta(days=days))
    by_topic: dict[str, int] = defaultdict(int)
    for session in sessions:
        by_topic[session["topic"]] += int(session["minutes"])
    # Current weekly streak: consecutive ISO weeks (ending this week) with a session.
    weeks_with = {parse_utc(s["logged_at"]).strftime("%G-%V") for s in sessions}
    streak = 0
    cursor = moment
    while cursor.strftime("%G-%V") in weeks_with:
        streak += 1
        cursor = cursor - timedelta(days=7)
    return {
        "generated_at": utc_iso(moment), "generated_lagos": format_lagos(moment),
        "sessions_total": len(sessions),
        "minutes_last_7d": minutes_since(7), "minutes_last_30d": minutes_since(30),
        "minutes_by_topic": dict(sorted(by_topic.items(), key=lambda kv: -kv[1])),
        "current_week_streak": streak,
        "reading": {"want": len(db.list_reading_items(status="want")),
                    "reading": len(db.list_reading_items(status="reading")),
                    "finished": len(db.list_reading_items(status="finished"))},
    }
