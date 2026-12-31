"""Autonomous business operations: pipeline health, follow-up discipline,
invoice chasing lists, supplier spend, and automation recommendations from
actual workflow history. JARVIS operates the registers and proposes the next
actions; customer-facing sends still go through the existing approval tools."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any

from security import parse_utc, utc_iso

STAGES = ("new", "contacted", "qualified", "proposal", "won", "lost")


def pipeline_report(now: datetime | None = None) -> dict[str, Any]:
    import db

    moment = now or datetime.now(timezone.utc)
    leads = db.list_leads(limit=500)
    by_stage: dict[str, int] = Counter()
    pipeline_value: dict[str, float] = defaultdict(float)
    for lead in leads:
        stage = lead.get("stage") or "new"
        by_stage[stage] += 1
        if stage not in {"won", "lost"} and lead.get("value"):
            pipeline_value[lead.get("currency") or "NGN"] += float(lead["value"])

    def is_stale(lead: dict[str, Any]) -> bool:
        stamp = lead.get("last_contact_at") or lead.get("updated_at") or lead.get("created_at")
        return bool(stamp) and parse_utc(stamp) < moment - timedelta(days=14) and lead["stage"] not in {"won", "lost"}

    followups_due = [
        lead for lead in leads
        if lead.get("next_followup_at") and parse_utc(lead["next_followup_at"]) <= moment
        and lead["stage"] not in {"won", "lost"}
    ]
    stale = [lead for lead in leads if is_stale(lead)]
    return {
        "generated_at": utc_iso(moment),
        "leads_total": len(leads),
        "by_stage": {stage: by_stage.get(stage, 0) for stage in STAGES},
        "open_pipeline_value": {k: round(v, 2) for k, v in sorted(pipeline_value.items())},
        "followups_due": followups_due,
        "stale_leads_14d": stale[:20],
        "won_value": round(sum(float(l["value"] or 0) for l in leads if l["stage"] == "won"), 2),
        "close_rate_percent": round(100 * by_stage.get("won", 0) / max(by_stage.get("won", 0) + by_stage.get("lost", 0), 1), 1)
        if (by_stage.get("won", 0) + by_stage.get("lost", 0)) else None,
    }


def supplier_spend() -> dict[str, Any]:
    """Spend per account label from the finance register (supplier names live
    in expense titles/accounts when recorded that way)."""
    import db

    suppliers = db.list_suppliers(limit=200)
    expenses = db.list_expenses(limit=2000)
    spend: dict[str, float] = defaultdict(float)
    for expense in expenses:
        if expense["kind"] != "income" and expense.get("account"):
            spend[expense["account"]] += float(expense["amount"])
    return {
        "suppliers": suppliers,
        "spend_by_account": {k: round(v, 2) for k, v in sorted(spend.items(), key=lambda kv: -kv[1])},
        "note": "Spend is grouped by the account label on expense entries.",
    }


def automation_recommendations() -> list[dict[str, Any]]:
    """Repetitive manual patterns JARVIS already sees -> schedule proposals."""
    import db

    runs = db.list_workflow_runs(limit=100)
    workflows = {w["id"]: w for w in db.list_workflows(limit=200)}
    recommendations: list[dict[str, Any]] = []
    by_workflow: Counter = Counter(str(r["workflow_id"]) for r in runs)
    for workflow_id, count in by_workflow.most_common(5):
        workflow = workflows.get(workflow_id)
        if not workflow:
            continue
        definition = workflow.get("definition") or {}
        if definition.get("schedule"):
            continue
        recommendations.append({
            "priority": "medium" if count >= 5 else "low",
            "title": f"Schedule the '{workflow['name']}' workflow",
            "evidence": f"Run {count} time(s) recently without a schedule.",
            "action": "Add a schedule (daily/weekly/every N hours) via update_workflow if the pattern repeats on a cadence.",
        })
    stale_tasks = [t for t in db.list_tasks(limit=300) if t["status"] == "open"]
    if len(stale_tasks) >= 10:
        recommendations.append({
            "priority": "low", "title": "Weekly register hygiene",
            "evidence": f"{len(stale_tasks)} open tasks on the register.",
            "action": "Run the weekly review and clear or re-date stale open tasks.",
        })
    return recommendations


def operations_report(now: datetime | None = None) -> dict[str, Any]:
    return {
        "generated_at": utc_iso(now or datetime.now(timezone.utc)),
        "pipeline": pipeline_report(now),
        "suppliers": supplier_spend(),
        "automation_recommendations": automation_recommendations(),
    }
