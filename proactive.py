"""Proactive & situational intelligence: one scan across every register that
turns deadlines, stalls, overruns and silences into prioritised alerts with
dedupe, so Sir hears about things before they become emergencies. Alerts are
notifications (the channel the UI already polls); identical alerts are not
repeated within the dedupe window."""

from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone
from typing import Any

from security import parse_utc, utc_iso

_last_scan_at: float = 0.0
SCAN_INTERVAL_SECONDS = 3600  # hourly deep scan from the scheduler; manual scans anytime

# Lower = more urgent. Financial impact and deadline proximity drive ordering.
PRIORITY_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3}


def collect_alerts(now: datetime | None = None) -> list[dict[str, Any]]:
    import db

    moment = now or datetime.now(timezone.utc)
    alerts: list[dict[str, Any]] = []

    def alert(priority: str, kind: str, title: str, detail: str, ref: str = "") -> None:
        alerts.append({"priority": priority, "kind": kind, "title": title,
                       "detail": detail, "ref": ref})

    # Deadlines: opportunities, legal, project deadlines, commitments, tasks
    try:
        import opportunities as opp_module

        for opp in opp_module.deadline_alerts(14, moment):
            days = opp["days_until_deadline"]
            alert("critical" if days <= 3 else "high", "opportunity_deadline",
                  f"Opportunity deadline {'today' if days == 0 else f'in {days}d'}: {opp['title']}",
                  f"Kind: {opp['kind']} · score {opp['score']}", opp["id"])
    except Exception:  # noqa: BLE001 - one broken register must not silence the rest
        pass
    try:
        import legal as legal_module

        for matter in legal_module.compliance_alerts(14, moment):
            alert("high", "legal_deadline", f"Legal/compliance item due: {matter['title']}",
                  f"Kind: {matter.get('kind', '')}", str(matter.get("id") or ""))
    except Exception:  # noqa: BLE001
        pass
    for project in db.list_projects():
        if project.get("deadline_at") and project.get("status") not in {"completed", "archived"}:
            deadline = parse_utc(project["deadline_at"])
            if deadline < moment:
                alert("critical", "project_overdue", f"Project deadline passed: {project['name']}",
                      "Deadline was " + str(project["deadline_at"]), project["id"])
    for commitment in db.list_commitments(status="open", limit=200):
        if commitment.get("due_at") and parse_utc(commitment["due_at"]) < moment:
            alert("high", "commitment_overdue", f"Overdue commitment: {commitment['title']}",
                  f"Promised to: {commitment.get('person') or '—'}", commitment["id"])
    overview = db.executive_overview()
    for task in overview.get("overdue_tasks") or []:
        alert("medium", "task_overdue", f"Overdue task: {task['title']}", "", str(task["id"]))

    # Stalled projects
    try:
        import projectowner

        for project in projectowner.stalled_projects(moment):
            alert("high", "project_stalled",
                  f"Stalled project: {project['name']} ({project['days_stale']}d unchanged)",
                  "Run recovery_plan to restart it.", project["id"])
    except Exception:  # noqa: BLE001
        pass

    # Money: over-budget categories, overdue invoices, renewing subscriptions
    try:
        import finance

        for budget in finance.budget_status(moment):
            if budget["over_budget"]:
                alert("high", "budget_exceeded",
                      f"Budget exceeded: {budget['category']}",
                      f"Spent {budget['spent_this_period']} of {budget['amount']} {budget['currency']} this {budget['period']}.")
        for sub in finance.subscriptions_due(7, moment):
            alert("medium", "subscription_renewing", f"Subscription renews soon: {sub['title']}",
                  f"{sub['amount']} {sub['currency']} in {sub['days_until_renewal']}d", str(sub["id"]))
    except Exception:  # noqa: BLE001
        pass
    for invoice in db.list_invoices(status="overdue", limit=100):
        alert("high", "invoice_overdue", f"Overdue invoice {invoice['number']}: {invoice['client']}",
              f"{invoice['amount']} {invoice['currency']}", str(invoice["id"]))

    # Business silence: leads gone quiet, proposals unanswered
    stale_cutoff = moment - timedelta(days=14)
    for lead in db.list_leads(limit=300):
        if lead["stage"] in {"won", "lost"}:
            continue
        stamp = lead.get("last_contact_at") or lead.get("updated_at")
        if (lead.get("next_followup_at") and parse_utc(lead["next_followup_at"]) <= moment) or (
            stamp and parse_utc(stamp) < stale_cutoff
        ):
            priority = "high" if lead["stage"] == "proposal" else "medium"
            alert(priority, "lead_silent", f"Lead needs follow-up: {lead['name']} ({lead['stage']})",
                  lead.get("organization") or "", str(lead["id"]))

    # Security: lockouts in the last day
    recent_events = [e for e in db.list_security_events(limit=50)
                     if parse_utc(e["created_at"]) >= moment - timedelta(days=1)]
    lockouts = [e for e in recent_events if e["kind"] == "auth_lockout"]
    if lockouts:
        alert("critical", "auth_lockout", f"{len(lockouts)} token lockout(s) in the last 24h",
              "Someone may be guessing the session token. Check the security events.")

    # News: competitors/brands mentioned in fresh headlines
    try:
        import news as news_module

        terms = [b["name"].lower() for b in db.list_brands(limit=50)]
        if terms:
            for item in db.list_news(limit=50):
                if any(term in item["title"].lower() for term in terms):
                    alert("medium", "brand_in_news", f"Brand in the news: {item['title']}",
                          item.get("source") or "", str(item["id"]))
                    break
        brief = news_module.news_brief()
        if brief.get("has_breaking"):
            alert("high", "breaking_news", f"{brief['breaking_count']} breaking item(s) unseen",
                  brief["breaking"][0]["title"] if brief["breaking"] else "")
    except Exception:  # noqa: BLE001
        pass

    # Strategic Intelligence Institute: deadlines, verification backlog, watchlist, contradiction gaps
    try:
        import intel as intel_module

        for inv in db.list_investigations(limit=300):
            if inv["status"] in {"published", "closed", "verified"}:
                continue
            if inv.get("deadline_at"):
                deadline = db.parse_utc(inv["deadline_at"])
                if deadline < moment:
                    alert("critical", "investigation_deadline", f"Investigation deadline passed: {inv['title']}",
                          f"Bureau {inv['bureau']} · status {inv['status']} · confidence {inv['confidence']}.", inv["id"])
                elif deadline <= moment + timedelta(days=3):
                    alert("high", "investigation_deadline_soon", f"Investigation due within 3 days: {inv['title']}",
                          f"Bureau {inv['bureau']} · status {inv['status']}.", inv["id"])
            if inv["status"] == "in_verification":
                alert("medium", "verification_backlog", f"Awaiting independent verification: {inv['title']}",
                      "Publication is blocked until a different role verifies (§11).", inv["id"])
            if inv["status"] not in {"published", "closed", "verified"} and inv["depth"] in {"full", "forensic"}:
                items = db.list_evidence(inv["id"], limit=200)
                if items and not any(e["stance"] == "challenges" for e in items):
                    alert("low", "contradiction_search_missing",
                          f"No contradiction evidence yet: {inv['title']}",
                          "Full/forensic investigations require an active search for challenging evidence (§17.3).",
                          inv["id"])
        watch = intel_module.watchlist_scan(moment)
        for topic in watch["overdue"]:
            alert("medium", "intel_watch_overdue", f"Watch topic review overdue: {topic['topic']}",
                  topic.get("why_it_matters") or "Early-warning review is due.", topic["id"])
    except Exception:  # noqa: BLE001 - Institute alerts must never break the scan
        pass

    # OMEGA: safety plane, robot fleet faults, escalated agent conflicts
    try:
        import governance as governance_module
        import robotics as robotics_module
        import safety as safety_module

        state = safety_module.get_state()
        if state["mode"] == "emergency_stop":
            alert("critical", "safety_emergency_stop", "Emergency stop engaged",
                  state.get("reason") or "All non-safety commands are refused until Sir releases the stop.")
        elif state["mode"] == "safe_mode":
            alert("high", "safety_safe_mode", "Safe mode is on",
                  state.get("reason") or "Level 3/4 commands are refused while safe mode is on.")
        for fault in robotics_module.faults(moment):
            alert(fault["priority"], fault["kind"], fault["title"], fault["detail"], fault["ref"])
        escalated = governance_module.escalated_open_count()
        if escalated:
            alert("high", "agent_conflict_escalated",
                  f"{escalated} agent conflict(s) escalated unresolved",
                  "Consequential disagreements need Sir's ruling; see the conflict register.", "")
    except Exception:  # noqa: BLE001 - OMEGA alerts must never break the scan
        pass

    alerts.sort(key=lambda a: (PRIORITY_ORDER.get(a["priority"], 9), a["title"]))
    return alerts


def scan_and_notify(now: datetime | None = None, dedupe_hours: int = 20) -> dict[str, Any]:
    import db

    moment = now or datetime.now(timezone.utc)
    alerts = collect_alerts(moment)
    cutoff = utc_iso(moment - timedelta(hours=max(dedupe_hours, 1)))
    try:
        recent = db.list_notifications(since=cutoff, limit=500)
    except Exception:  # noqa: BLE001
        recent = []
    seen_keys = {(n["kind"], n["message"]) for n in recent}
    sent = 0
    suppressed = 0
    for item in alerts:
        message = f"[{item['priority'].upper()}] {item['title']}" + (f" — {item['detail']}" if item["detail"] else "")
        message = message[:400]
        kind = f"proactive_{item['kind']}"
        if (kind, message) in seen_keys:
            suppressed += 1
            continue
        try:
            db.add_notification(kind, message)
            seen_keys.add((kind, message))
            sent += 1
        except Exception:  # noqa: BLE001
            continue
    return {"generated_at": utc_iso(moment),
            "alerts": alerts, "alert_count": len(alerts),
            "notifications_sent": sent, "dedupe_suppressed": suppressed}


def scan_due(now: datetime | None = None) -> dict[str, Any] | None:
    """Scheduler hook: full situational scan at most hourly."""
    global _last_scan_at
    moment = time.monotonic()
    if _last_scan_at and (moment - _last_scan_at) < SCAN_INTERVAL_SECONDS:
        return None
    _last_scan_at = moment
    try:
        return scan_and_notify(now)
    except Exception:  # noqa: BLE001 - the loop must survive a failed scan
        return None


def reset_scan_clock() -> None:
    global _last_scan_at
    _last_scan_at = 0.0
