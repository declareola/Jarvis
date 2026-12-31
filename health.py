"""Personal health & wellbeing intelligence: an organised, private register
of sleep/activity/medication/appointment entries with trend summaries.
JARVIS organises and reminds — it never diagnoses, prescribes, or changes
medication. Medical decisions stay with Sir and his clinicians."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from security import format_lagos, parse_utc, utc_iso

GUARDRAIL = ("Organisational summaries only. JARVIS does not diagnose conditions, "
             "recommend treatment, or alter medication. Discuss concerns with a qualified clinician.")

KINDS = {"sleep", "activity", "medication", "appointment", "weight", "water", "note", "mood"}


def log_entry(kind: str, value: float | None = None, unit: str = "", notes: str = "",
              logged_at: str | None = None) -> dict[str, Any]:
    import db

    if kind not in KINDS:
        raise ValueError(f"kind must be one of {sorted(KINDS)}.")
    entry = db.add_health_log(kind=kind, value=value, unit=unit, logged_at=logged_at, notes=notes)
    return {"entry": entry, "guardrail": GUARDRAIL}


def _average(rows: list[dict[str, Any]], since: datetime) -> float | None:
    values = [float(r["value"]) for r in rows if r.get("value") is not None and parse_utc(r["logged_at"]) >= since]
    return round(sum(values) / len(values), 2) if values else None


def wellbeing_summary(now: datetime | None = None) -> dict[str, Any]:
    import db

    moment = now or datetime.now(timezone.utc)
    out: dict[str, Any] = {"generated_at": utc_iso(moment), "generated_lagos": format_lagos(moment),
                           "guardrail": GUARDRAIL, "trends": {}}
    for kind in ("sleep", "activity", "mood", "water", "weight"):
        rows = db.list_health_logs(limit=365, kind=kind)
        if not rows:
            continue
        out["trends"][kind] = {
            "entries_30d": sum(1 for r in rows if parse_utc(r["logged_at"]) >= moment - timedelta(days=30)),
            "avg_last_7d": _average(rows, moment - timedelta(days=7)),
            "avg_last_30d": _average(rows, moment - timedelta(days=30)),
            "latest": rows[0],
        }
    out["medication_today"] = [r for r in db.list_health_logs(limit=200, kind="medication")
                               if parse_utc(r["logged_at"]).date() == moment.date()]
    out["upcoming_appointments"] = [
        r for r in db.list_health_logs(limit=200, kind="appointment")
        if parse_utc(r["logged_at"]) >= moment
    ][:10]
    # Preventive reminders derived from register staleness only.
    reminders = []
    sleep_rows = db.list_health_logs(limit=5, kind="sleep")
    if sleep_rows and _average(sleep_rows, moment - timedelta(days=7)) is not None:
        avg = _average(sleep_rows, moment - timedelta(days=7))
        if avg is not None and avg < 6:
            reminders.append("Sleep entries average under 6h this week — consider protecting wind-down time (organisational note, not medical advice).")
    out["organisational_notes"] = reminders
    return out
