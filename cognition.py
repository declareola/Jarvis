"""OMEGA Mk II cognition core: situation awareness, deliberation council,
foresight prediction, autonomy governor, self-reliability model, and the
plan compiler/executor.

This is the layer that pushes JARVIS past a prompt-driven assistant toward
something closer to Stark's JARVIS in *cognition* — a fused world picture,
multi-lens deliberation with recorded dissent, lookahead risk prediction,
governed autonomy per domain, and honest self-knowledge of its own tool
reliability. What it does NOT do (and never claims): embody itself in
hardware, fabricate matter, or act beyond Sir's authority. Every computed
score here is a labelled heuristic over live registers.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from typing import Any

import db


class CognitionError(Exception):
    pass


def _now(now: datetime | None) -> datetime:
    if now is None:
        return datetime.now(timezone.utc)
    return now if now.tzinfo else now.replace(tzinfo=timezone.utc)


def _parse_dt(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _safe(fn, default):
    try:
        return fn()
    except Exception:  # noqa: BLE001 - one bad register must not blind the whole picture
        return default


def _days_until(when: datetime | None, now: datetime) -> int | None:
    return (when - now).days if when else None


# ---- Self-reliability model (from the live tool log) ----

def reliability_report(limit: int = 1000) -> dict[str, Any]:
    entries = _safe(lambda: db.list_log(limit), [])
    per_tool: dict[str, dict[str, Any]] = {}
    ok = failed = pending = 0
    for entry in entries:
        raw = entry.get("result") or ""
        bucket = per_tool.setdefault(entry["tool"], {"tool": entry["tool"], "runs": 0,
                                                     "success": 0, "failure": 0, "awaiting_approval": 0})
        bucket["runs"] += 1
        # Log results are stored as JSON text; some writers stored a JSON
        # string (double-encoded) or plain text. Classify all three forms.
        success = None
        parsed = None
        try:
            parsed = json.loads(raw)
        except (ValueError, TypeError):
            parsed = None
        if isinstance(parsed, dict):
            if parsed.get("approval_required"):
                bucket["awaiting_approval"] += 1
                pending += 1
            elif "ok" in parsed:
                success = bool(parsed.get("ok"))
        else:
            text_for_check = parsed if isinstance(parsed, str) else raw
            if '"approval_required": true' in text_for_check or '"approval_required":true' in text_for_check:
                bucket["awaiting_approval"] += 1
                pending += 1
            else:
                success = not (text_for_check.startswith("Refused")
                               or '"ok": false' in text_for_check
                               or '"ok":false' in text_for_check)
        if success is True:
            bucket["success"] += 1
            ok += 1
        elif success is False:
            bucket["failure"] += 1
            failed += 1
    decided = ok + failed
    tools_out = []
    for bucket in per_tool.values():
        denom = bucket["success"] + bucket["failure"]
        bucket["reliability_pct"] = round(100 * bucket["success"] / denom, 1) if denom else None
        tools_out.append(bucket)
    tools_out.sort(key=lambda b: (b["reliability_pct"] is None, b["reliability_pct"] or 0))
    return {
        "sampled_runs": len(entries),
        "success": ok, "failure": failed, "awaiting_approval": pending,
        "overall_reliability_pct": round(100 * ok / decided, 1) if decided else None,
        "least_reliable_tools": [t for t in tools_out if t["runs"] >= 3][:5],
        "most_used_tools": sorted(per_tool.values(), key=lambda b: -b["runs"])[:5],
        "note": "Computed from the recorded tool log. Approval-pending runs are "
                "neither successes nor failures — Sir has not decided yet.",
    }


# ---- Autonomy governor ----

AUTONOMY_LEVELS = {
    0: "observe — read and draft only; execution always needs Sir",
    1: "internal — act freely inside JARVIS (L1/L2)",
    2: "external-with-approval — consequential acts need Sir per action",
    3: "pre-approved — Sir has authorised this domain to act without per-action approval",
}

DEFAULT_POLICIES = {
    "radar_scans": (1, "Opportunity radar staging is internal."),
    "reporting": (1, "Reports and briefings are internal drafts."),
    "research": (1, "Research staging is internal and approval-free to collect."),
    "task_creation": (1, "Creating tasks inside JARVIS."),
    "email_drafts": (1, "Drafting is not sending."),
    "external_sending": (2, "Sending anything external needs Sir per action."),
    "publishing": (2, "Publishing needs Sir per action."),
    "financial_commitments": (0, "No financial commitment without Sir — prepare only."),
    "plan_execution": (1, "Plans execute internal steps; gated steps queue Sir approval."),
    "os_control": (2, "OS-level actions on PC/phone/node always need Sir per action; reads are internal."),
    "google_apps": (2, "Google writes (send/create/append) need Sir per action; reads internal once authorised."),
    "microsoft_apps": (2, "Microsoft reads internal once authorised."),
    "home_automation": (2, "Home Assistant service calls need Sir per action; entity reads internal."),
    "mqtt_iot": (2, "MQTT publishes need Sir per action; inbound hooks only record notifications."),
    "external_http": (2, "Generic HTTP calls need Sir per action (universal connector, metadata endpoints refused)."),
    "social_media": (2, "Social posts/uploads/deletes need Sir per action; platform app approvals may also gate."),
    "reverse_engineering": (2, "Captures/analyses run Sir-authorised local tools on his own software/accounts; outputs reviewed before any connector use."),
    "external_stack": (2, "n8n/Postiz sidecar actions and MCP-spawned control need Sir per action; doctor/status reads are free."),
    "sentinel_security": (1, "Sentinel status/scan/alert reads are free; lockdown itself is code-enforced and device-released only."),
    "wealth_engine": (2, "Pipeline records are internal; anything sent/applied/posted/spent stays approval-gated in its own tool."),
    "persistence_ui": (1, "Status/layout reads are free; backups and layout changes are internal, reversible records."),
    "idea_hunter": (2, "Daily public-page harvest is Sir-authorised; promoting/building and Google export pass the normal gates."),
    "ops_command": (2, "Proactive operations register, 07:00/19:00 WAT reports, monitoring and offline sync are Sir-authorised standing work; approvals still gate money, sends and irreversible actions."),
}


def seed_autonomy_policies() -> dict[str, Any]:
    seeded = 0
    existing = {p["domain"] for p in db.list_autonomy_policies()}
    for domain, (level, notes) in DEFAULT_POLICIES.items():
        if domain not in existing:
            db.set_autonomy_policy(domain, level, notes)
            seeded += 1
    return {"seeded": seeded, "policies": db.list_autonomy_policies(),
            "levels": AUTONOMY_LEVELS,
            "rule": "Raising a domain to level 3 is Sir's standing authorisation — the set tool is approval-gated."}


def autonomy_check(domain: str, needed_level: int) -> dict[str, Any]:
    policy = db.get_autonomy_policy(domain, default_level=1)
    level = int(policy.get("level", 1))
    needed = int(needed_level)
    if needed <= 1:
        allowed = level >= 1
        verdict = "allowed" if allowed else "blocked_observe_only"
        needs_approval = False
    elif needed == 2:
        needs_approval = level < 3
        allowed = level >= 3
        verdict = "allowed_preapproved" if allowed else "needs_sir_approval"
    else:
        needs_approval = level < 3
        allowed = level >= 3
        verdict = "allowed_preapproved" if allowed else "needs_sir_approval"
    return {"domain": domain, "policy_level": level, "needed_level": needed,
            "allowed": allowed, "needs_approval": needs_approval, "verdict": verdict,
            "rule": AUTONOMY_LEVELS[level]}


def set_autonomy_policy(domain: str, level: int, notes: str = "") -> dict[str, Any]:
    if domain not in DEFAULT_POLICIES and not re.fullmatch(r"[a-z0-9_]{2,40}", domain or ""):
        raise CognitionError("Domain must be lowercase words/underscores (2-40 chars).")
    return db.set_autonomy_policy(domain, int(level), notes)


# ---- Situation awareness (fused live picture) ----

def situation_report(now: datetime | None = None) -> dict[str, Any]:
    moment = _now(now)
    overdue_tasks = _safe(lambda: [t for t in db.list_tasks(status="open", limit=500)
                                   if t.get("due_at") and (_parse_dt(t["due_at"]) or moment) < moment
                                   and _parse_dt(t["due_at"])], [])
    due_7d = _safe(lambda: sum(1 for t in db.list_tasks(status="open", limit=500)
                               if _parse_dt(t.get("due_at")) and 0 <= (_parse_dt(t["due_at"]) - moment).days <= 7), 0)
    blocked_missions = _safe(lambda: len(db.list_missions(status="blocked", limit=200)), 0)
    active_missions = _safe(lambda: len(db.list_missions(status="active", limit=200)), 0)
    overdue_invoices = _safe(lambda: db.list_invoices(status="overdue", limit=200), [])
    overdue_amount = round(sum(float(i.get("amount") or 0) for i in overdue_invoices), 2)
    pending_approvals = _safe(lambda: len(db.pending_approvals()), 0)
    backlog = _safe(lambda: sum(1 for i in db.list_investigations(limit=300)
                                if "verif" in str(i.get("status", "")).lower()), 0)
    projects = _safe(lambda: db.list_projects(), [])
    stale_projects = [p["name"] for p in projects
                      if _parse_dt(p.get("updated_at")) and (moment - _parse_dt(p["updated_at"])).days > 14]
    closing_opps = _safe(lambda: [o for o in db.list_wealth_opportunities(limit=300)
                                  if o.get("deadline_at") and _parse_dt(o["deadline_at"])
                                  and 0 <= (_parse_dt(o["deadline_at"]) - moment).days <= 14], [])
    centre = _safe(lambda: __import__("wealth").wealth_command_centre(), {})
    reliability = reliability_report(500)
    try:
        import safety as safety_module

        safety_mode = safety_module.get_state()["mode"]
    except Exception:  # noqa: BLE001
        safety_mode = "unknown"

    score = 100
    score -= min(20, 3 * len(overdue_tasks))
    score -= min(20, 5 * len(overdue_invoices))
    score -= min(15, 5 * blocked_missions)
    score -= 25 if safety_mode != "normal" else 0
    score -= min(10, 2 * backlog)
    score -= min(10, 2 * len(stale_projects))
    score = max(0, score)

    alerts = []
    if safety_mode != "normal":
        alerts.append(f"Safety plane is in {safety_mode} mode — execution is restricted.")
    if overdue_tasks:
        alerts.append(f"{len(overdue_tasks)} overdue task(s).")
    if overdue_invoices:
        alerts.append(f"{len(overdue_invoices)} overdue invoice(s) totalling {overdue_amount} recorded.")
    if blocked_missions:
        alerts.append(f"{blocked_missions} blocked mission(s).")
    if closing_opps:
        soonest = min(closing_opps, key=lambda o: _parse_dt(o["deadline_at"]) or moment)
        alerts.append(f"{len(closing_opps)} wealth deadline(s) within 14 days — nearest: {soonest['name']}.")
    if stale_projects:
        alerts.append(f"{len(stale_projects)} project(s) untouched >14 days: {', '.join(stale_projects[:3])}.")

    return {
        "generated_at": moment.isoformat(),
        "situation_score": score,
        "score_note": "Heuristic index (100 = no penalties): deductions for overdue tasks/invoices, "
                      "blocked missions, non-normal safety mode, verification backlog, stale projects. "
                      "It prioritises attention; it is not a measurement of worth.",
        "safety_mode": safety_mode,
        "counts": {
            "overdue_tasks": len(overdue_tasks), "due_7d": due_7d,
            "blocked_missions": blocked_missions, "active_missions": active_missions,
            "overdue_invoices": len(overdue_invoices), "overdue_invoice_amount_recorded": overdue_amount,
            "pending_approvals": pending_approvals,
            "verification_backlog": backlog,
            "stale_projects": stale_projects,
            "opportunities_closing_14d": len(closing_opps),
            "projects_total": len(projects),
        },
        "wealth": (centre.get("dashboard_1_wealth_position") or {}).get(
            "verified_net_worth_mixed_currencies"),
        "reliability_pct": reliability["overall_reliability_pct"],
        "alerts": alerts,
        "top_alert": alerts[0] if alerts else "All registers quiet — no penalties applied.",
    }


# ---- Deliberation council (multi-lens, dissent recorded) ----

def _extract_amount(text: str) -> float | None:
    match = re.search(r"(\d[\d,.]*)\s*(billion|million|thousand|k)?\b", text or "", re.I)
    if not match:
        return None
    try:
        value = float(match.group(1).replace(",", ""))
    except ValueError:
        return None
    suffix = (match.group(2) or "").lower()
    if suffix == "billion":
        value *= 1_000_000_000
    elif suffix == "million":
        value *= 1_000_000
    elif suffix in ("thousand", "k"):
        value *= 1_000
    return value


def deliberate(topic: str, amount: float | None = None) -> dict[str, Any]:
    """Run a proposal past five specialist lenses against live registers.
    Stances are rule-based and explainable; dissent is always recorded."""
    text = (topic or "").lower()
    amount = amount if amount is not None else _extract_amount(topic)
    centre = _safe(lambda: __import__("wealth").wealth_command_centre(), {})
    collected = float((centre.get("dashboard_2_revenue") or {}).get("collected_from_invoices") or 0)
    overdue_invoices = _safe(lambda: len(db.list_invoices(status="overdue", limit=200)), 0)
    open_debts = _safe(lambda: sum(1 for d in db.list_debts(status="open", limit=200)), 0) \
        if hasattr(db, "list_debts") else 0
    overdue_tasks = _safe(lambda: sum(1 for t in db.list_tasks(status="open", limit=300)
                                      if _parse_dt(t.get("due_at")) and _parse_dt(t["due_at"]) < _now(None)), 0)
    backlog = _safe(lambda: sum(1 for i in db.list_investigations(limit=300)
                                if "verif" in str(i.get("status", "")).lower()), 0)
    try:
        import safety as safety_module

        mode = safety_module.get_state()["mode"]
    except Exception:  # noqa: BLE001
        mode = "unknown"

    lenses = []
    # Finance lens
    if amount and collected and amount > collected:
        lenses.append({"lens": "finance", "stance": "caution",
                       "reason": f"Amount ({amount:,.0f}) exceeds recorded collected invoice revenue ({collected:,.0f}); funding route must be evidenced."})
    elif overdue_invoices or open_debts:
        lenses.append({"lens": "finance", "stance": "caution",
                       "reason": f"{overdue_invoices} overdue invoice(s) and/or open debts on record — cash position needs attention first."})
    else:
        lenses.append({"lens": "finance", "stance": "support",
                       "reason": "No overdue invoices or open debts recorded against this."})
    # Risk lens
    if mode != "normal":
        lenses.append({"lens": "risk", "stance": "oppose", "reason": f"Safety plane is in {mode} mode."})
    else:
        lenses.append({"lens": "risk", "stance": "support", "reason": "Safety plane normal; no register-level blockers."})
    # Operations lens
    if overdue_tasks >= 5:
        lenses.append({"lens": "operations", "stance": "caution",
                       "reason": f"{overdue_tasks} overdue tasks already competing for Sir's execution capacity."})
    else:
        lenses.append({"lens": "operations", "stance": "support",
                       "reason": f"Execution load manageable ({overdue_tasks} overdue task(s) recorded)."})
    # Intelligence lens
    if backlog:
        lenses.append({"lens": "intelligence", "stance": "caution",
                       "reason": f"{backlog} investigation(s) await independent verification — do not build decisions on unverified claims."})
    else:
        lenses.append({"lens": "intelligence", "stance": "abstain",
                       "reason": "No verification backlog recorded; intelligence has no objection either way."})
    # Legal lens
    if any(w in text for w in ("sign", "contract", "commit", "equity", "partner", "agree")):
        lenses.append({"lens": "legal", "stance": "caution",
                       "reason": "Topic implies a binding commitment — qualified legal review required before signing (charter §18)."})
    else:
        lenses.append({"lens": "legal", "stance": "abstain",
                       "reason": "No commitment language detected; nothing for legal to object to."})

    support = sum(1 for l in lenses if l["stance"] == "support")
    caution = sum(1 for l in lenses if l["stance"] == "caution")
    oppose = [l for l in lenses if l["stance"] == "oppose"]
    dissent = [l for l in lenses if l["stance"] in ("caution", "oppose")]
    if oppose:
        consensus = "blocked"
        recommendation = "Do not proceed now: " + oppose[0]["reason"]
    elif caution >= 2:
        consensus = "conditional"
        recommendation = ("Proceed only after resolving: "
                          + "; ".join(l["reason"] for l in dissent)[:500])
    elif support >= 2:
        consensus = "favourable"
        recommendation = "Proceed — no lens blocks; keep the recorded cautions as watch-items."
    else:
        consensus = "undecided"
        recommendation = "Insufficient register support either way — gather evidence or Sir's direction."
    record = db.add_deliberation(topic, json.dumps(lenses), consensus, recommendation,
                                 json.dumps(dissent))
    return {"record": record, "lenses": lenses, "consensus": consensus,
            "recommendation": recommendation, "dissent": dissent,
            "amount_considered": amount,
            "rule": "Deliberation advises; Sir decides. Dissent is preserved, never averaged away."}


# ---- Foresight (lookahead predictors) ----

def foresight_report(now: datetime | None = None) -> dict[str, Any]:
    moment = _now(now)
    findings: list[dict[str, Any]] = []

    by_day: dict[str, list[str]] = {}
    for task in _safe(lambda: db.list_tasks(status="open", limit=500), []):
        when = _parse_dt(task.get("due_at"))
        if when and 0 <= (when - moment).days <= 30:
            by_day.setdefault(when.date().isoformat(), []).append(f"task: {task['title']}")
    for opp in _safe(lambda: db.list_wealth_opportunities(limit=300), []):
        when = _parse_dt(opp.get("deadline_at"))
        if when and 0 <= (when - moment).days <= 30:
            by_day.setdefault(when.date().isoformat(), []).append(f"opportunity: {opp['name']}")
    for day, items in sorted(by_day.items()):
        if len(items) >= 3:
            findings.append({"kind": "deadline_collision", "severity": "high",
                             "detail": f"{len(items)} deadlines collide on {day}.",
                             "items": items[:6],
                             "recommended_action": "Re-sequence or delegate before that day."})
    for project in _safe(lambda: db.list_projects(), []):
        updated = _parse_dt(project.get("updated_at"))
        if updated and (moment - updated).days > 14:
            findings.append({"kind": "stall_risk", "severity": "medium",
                             "detail": f"Project '{project['name']}' untouched for {(moment - updated).days} days.",
                             "recommended_action": "Confirm status/next deliverable or formally pause it."})
    overdue = _safe(lambda: db.list_invoices(status="overdue", limit=200), [])
    if overdue:
        total = round(sum(float(i.get("amount") or 0) for i in overdue), 2)
        findings.append({"kind": "cashflow_risk", "severity": "high",
                         "detail": f"{len(overdue)} overdue invoice(s) totalling {total} recorded.",
                         "recommended_action": "Chase payment or escalate per Sir's client policy."})
    for opp in _safe(lambda: db.list_wealth_opportunities(limit=300), []):
        when = _parse_dt(opp.get("deadline_at"))
        if when and 0 <= (when - moment).days <= 14:
            findings.append({"kind": "opportunity_expiry", "severity": "medium",
                             "detail": f"'{opp['name']}' closes in {(when - moment).days} day(s).",
                             "recommended_action": "Decide apply/skip now; preparation outlives the window."})
    pending_old = [a for a in _safe(lambda: db.pending_approvals(), [])
                   if _parse_dt(a.get("created_at")) and (moment - _parse_dt(a["created_at"])).days >= 2]
    if pending_old:
        findings.append({"kind": "approval_bottleneck", "severity": "medium",
                         "detail": f"{len(pending_old)} approval(s) pending 2+ days.",
                         "recommended_action": "Sir clears the Approvals queue; aged items hide risk."})
    severity_rank = {"high": 0, "medium": 1, "low": 2}
    findings.sort(key=lambda f: severity_rank.get(f["severity"], 3))
    return {"generated_at": moment.isoformat(), "findings": findings,
            "finding_count": len(findings),
            "top_finding": findings[0] if findings else None,
            "note": "Predictors are deterministic heuristics over recorded dates/statuses — "
                    "early warnings to review, not prophecies."}


# ---- Plan compiler & executor (7-stage protocol applied mechanically) ----

_PLAN_TEMPLATES = [
    (("morning", "daily", "today", "briefing", "plan my day"), [
        ("Gather today's briefing", "daily_briefing", {}),
        ("Review open tasks", "list_tasks", {}),
        ("Check wealth priorities", "daily_wealth_briefing", {}),
        ("Scan for proactive alerts", "proactive_scan", {}),
    ]),
    (("opportunit", "grant", "radar", "funding", "procurement"), [
        ("Scan the opportunity radar", "wealth_radar_scan", {"kind": "grants"}),
        ("List scored opportunities", "wealth_opportunity_list", {}),
        ("Review the daily wealth briefing", "daily_wealth_briefing", {}),
        ("Check the command centre", "wealth_command_centre", {}),
    ]),
    (("proposal", "client", "pitch", "sell"), [
        ("Review service portfolio", "commercialisation_list", {}),
        ("Review qualified leads", "list_leads", {}),
        ("Check wealth command centre", "wealth_command_centre", {}),
    ]),
    (("research", "investigat", "verify", "fact"), [
        ("Route the research task", "route_task", {"task": "research and verify"}),
        ("Check institute dashboard", "institute_dashboard", {}),
        ("Scan proactive alerts", "proactive_scan", {}),
    ]),
    (("weekly", "review", "report"), [
        ("Generate the weekly intel digest", "weekly_intel_report", {}),
        ("Review the wealth command centre", "wealth_command_centre", {}),
        ("Review the daily wealth briefing", "daily_wealth_briefing", {}),
    ]),
]
_DEFAULT_STEPS = [
    ("Take stock of the situation", "cognition_situation", {}),
    ("Gather the daily briefing", "daily_briefing", {}),
    ("Deliberate before acting", "deliberate_proposal", {"topic": "GOAL"}),
    ("Scan proactive alerts", "proactive_scan", {}),
]


def compile_plan(goal: str) -> dict[str, Any]:
    import governance
    import tools as tools_module

    text = (goal or "").lower()
    chosen = None
    for needles, steps in _PLAN_TEMPLATES:
        if any(n in text for n in needles):
            chosen = steps
            break
    if chosen is None:
        chosen = _DEFAULT_STEPS
    compiled = []
    for title, tool, arguments in chosen:
        args = {k: (goal if v == "GOAL" else v) for k, v in arguments.items()}
        spec = tools_module.TOOLS.get(tool) or {}
        level = governance.classify_tool(tool, bool(spec.get("approval")))
        compiled.append({
            "title": title, "tool": tool, "arguments": args,
            "level": level, "approval_required": bool(spec.get("approval")) or level >= 3,
            "domain": "plan_execution",
        })
    record = db.add_plan_record(goal, json.dumps(compiled))
    return {"plan": record, "steps": compiled,
            "protocol": ["understand", "plan", "research", "execute", "verify", "deliver", "record"],
            "rule": "Approval-gated steps are queued for Sir, never executed silently. "
                    "Internal steps run through the same safety gate as chat commands."}


def execute_plan(plan_id: str) -> dict[str, Any]:
    import tools as tools_module

    plan = db.get_plan_record(plan_id)
    if not plan:
        raise CognitionError("Plan not found. Compile a plan first.")
    try:
        steps = json.loads(plan.get("steps_json") or "[]")
    except ValueError:
        steps = []
    results = []
    for step in steps:
        tool = step["tool"]
        args = step.get("arguments") or {}
        check = autonomy_check(step.get("domain") or "plan_execution",
                               2 if step.get("approval_required") else 1)
        if not step.get("approval_required") and not check["allowed"]:
            results.append({"step": step["title"], "tool": tool, "status": "blocked_by_autonomy",
                            "detail": check["verdict"]})
            continue
        res = tools_module.execute_tool(tool, args, approved=not step.get("approval_required"))
        if res.get("approval_required"):
            results.append({"step": step["title"], "tool": tool, "status": "awaiting_sir_approval",
                            "approval_id": (res.get("data") or {}).get("approval_id"),
                            "detail": res.get("error")})
        elif res.get("ok"):
            results.append({"step": step["title"], "tool": tool, "status": "done"})
        else:
            results.append({"step": step["title"], "tool": tool, "status": "failed",
                            "detail": str(res.get("error") or res)[:300]})
    done = sum(1 for r in results if r["status"] == "done")
    awaiting = sum(1 for r in results if r["status"] == "awaiting_sir_approval")
    failed = sum(1 for r in results if r["status"] in ("failed", "blocked_by_autonomy"))
    status = "completed" if failed == 0 and awaiting == 0 else \
        "partial_awaiting_approval" if done else "incomplete"
    updated = db.update_plan_record(plan_id, {"status": status,
                                              "results_json": json.dumps(results)})
    return {"plan": updated, "results": results,
            "summary": {"done": done, "awaiting_approval": awaiting, "failed_or_blocked": failed},
            "rule": "Verify before completion: re-open the plan record and each step's "
                    "tool-log entry. Awaiting steps finish only when Sir approves them."}
