"""Operating-partner divisions: life, finance, opportunities, reputation,
negotiation/legal, digital twin, business ops, education, science, health,
cyber defence, project ownership, proactive monitoring, decisions,
collaboration lenses and evolution reporting."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import briefing
import cyber
import db
import decisions
import education
import finance
import legal as legal_module
import negotiation as negotiation_module
import opportunities as opportunities_module
import personal
import projectowner
import proactive
import reputation
import science
import twin
from fastapi.testclient import TestClient
from main import app
from security import utc_iso
from tools import execute_approved, execute_tool

HEADERS = {"X-Jarvis-Token": "test-token"}


def _approve(prepared):
    assert prepared.get("approval_required") is True, prepared
    approval_id = prepared["data"]["approval_id"]
    db.resolve_approval(approval_id, True)
    return execute_approved(approval_id)


def _now(days=0):
    return datetime.now(timezone.utc) + timedelta(days=days)


def _iso(days=0):
    return utc_iso(_now(days))


# ---- Personal life ----

def test_life_registers_dashboard_and_performance(jarvis_env):
    goal = execute_tool("create_life_goal", {
        "title": "Grow consultancy revenue", "area": "business", "horizon": "6 months",
        "target_date": _iso(120),
    })
    assert goal["ok"] is True, goal
    goal_id = goal["data"]["goal"]["id"]
    prepared = execute_tool("update_life_goal", {"id": goal_id, "progress": 25})
    assert _approve(prepared)["ok"] is True
    assert db.get_life_goal(goal_id)["progress"] == 25

    habit_created = execute_tool("create_habit", {"name": "Morning exercise", "cadence": "daily", "target_per_week": 5})
    habit_id = habit_created["data"]["habit"]["id"]
    db.log_habit(habit_id, _iso(0))
    db.log_habit(habit_id, _iso(-1))
    stats = personal.habit_stats(db.get_habit(habit_id))
    assert stats["current_streak_days"] == 2 and stats["total_logs"] == 2

    commitment = db.add_commitment("Send proposal to client", "Ada", due_at=_iso(-1))
    assert commitment["status"] == "open"
    db.add_commitment("Present to board", "Ada", due_at=_iso(2))
    db.add_task("Same-day task", "", "", _iso(2), "high")  # collides with the board commitment day

    dated = db.add_important_date("Anniversary", _now(5).month, _now(5).day, "yearly", "Family")
    upcoming = personal.upcoming_dates(30)
    assert upcoming and upcoming[0]["id"] == dated["id"] and upcoming[0]["days_until"] == 5

    dash = personal.life_dashboard()
    assert dash["goals"]["count"] == 1
    assert dash["commitments"]["overdue"]
    assert dash["conflicts"], dash["conflicts"]

    perf = personal.performance_assessment()
    assert any("Habit adherence" in line for line in perf["lines"])


def test_life_api(jarvis_env):
    with TestClient(app) as client:
        created = client.post("/api/life/goals", headers=HEADERS, json={"title": "API goal", "area": "personal"})
        assert created.status_code == 200, created.text
        goal_id = created.json()["goal"]["id"]
        patched = client.patch(f"/api/life/goals/{goal_id}", headers=HEADERS, json={"progress": 10})
        assert patched.status_code == 409  # approval gate: preview returned, nothing changed yet
        pending = [a for a in db.pending_approvals() if a["tool"] == "update_life_goal"]
        assert pending
        decision = client.post(f"/api/approvals/{pending[0]['id']}/decision",
                               headers=HEADERS, json={"approve": True})
        assert decision.json()["ok"] is True
        dash = client.get("/api/life/dashboard", headers=HEADERS)
        assert dash.status_code == 200 and dash.json()["goals"]["count"] == 1


# ---- Finance ----

def test_finance_picture_budgets_and_forecast(jarvis_env):
    db.add_expense("Client payment", 1000, "NGN", "income", "consulting", _iso(-40))
    db.add_expense("Client payment 2", 1200, "NGN", "income", "consulting", _iso(-10))
    # Dated today (not -5d) so it always lands inside the current monthly
    # budget period — the -5 offset fell in the previous month on the 1st.
    db.add_expense("Servers", 300, "NGN", "expense", "operations", _iso(0))
    db.add_expense("Hosting subscription", 100, "NGN", "expense", "tools", _iso(-2),
                   subscription=True, renewal_at=_iso(3))
    db.add_budget("operations", 200, "monthly", "NGN")
    invoice = db.add_invoice("INV-1", "Consulting", "Ada Ltd", 500, "NGN", "overdue", _iso(-30), _iso(-1))
    db.add_debt("Equipment loan", "Bank", 4000, "NGN", _iso(30))

    budgets = finance.budget_status()
    assert budgets and budgets[0]["spent_this_period"] == 300 and budgets[0]["over_budget"] is True

    picture = finance.cash_picture()
    assert picture["actual_income_total"]["NGN"] == 2200
    assert picture["projected_income_unpaid_invoices"]["NGN"] == 500
    assert picture["committed_debts"]["NGN"] == 4000
    assert len(picture["overdue_invoices"]) == 1

    subs = finance.subscriptions_due(14)
    assert len(subs) == 1 and subs[0]["title"] == "Hosting subscription"

    forecast = finance.cashflow_forecast(periods=2)
    assert "income" in forecast or "months_observed" in forecast

    overview = execute_tool("finance_overview", {})
    assert overview["ok"] is True and overview["data"]["counts"]["expense_entries"] >= 2

    updated = execute_tool("update_invoice", {"id": "INV-1", "status": "paid"})
    assert _approve(updated)["ok"] is True
    assert db.get_invoice(invoice["id"])["status"] == "paid"


def test_cashflow_forecast_uses_trailing_window(jarvis_env):
    # Regression from the five-case live run: the forecast window stepped
    # FORWARD from the current month, so historical income fell outside it
    # and no series was produced. It must be the trailing six months.
    for days_ago in (150, 100, 40):
        db.add_expense(f"Fee {days_ago}d ago", 900, "NGN", "income", "consulting", _iso(-days_ago))
    forecast = finance.cashflow_forecast(periods=2)
    assert forecast["months_observed"][-1] == _now().strftime("%Y-%m")
    assert "income" in forecast  # >=2 nonzero trailing months -> series forecast present


# ---- Opportunities ----

def test_opportunity_scoring_brief_and_plain_scan_failure(jarvis_env):
    project = db.add_project("HarbourWatch", "Harbour safety technology for port authorities", "active", "Ship pilot")
    assert project is not None
    score, reasons = opportunities_module.score_opportunity(
        "grant", "Harbour safety innovation grant", "Funding for port safety technology",
        deadline_at=_iso(10), value_estimate=5_000_000)
    assert score >= 30 and reasons

    scan = execute_tool("scan_opportunities", {"kind": "grant"})
    assert scan["ok"] is False  # no search provider in tests: plain failure, nothing invented

    created = execute_tool("create_opportunity", {
        "title": "Harbour safety innovation grant", "kind": "grant",
        "description": "Funding for port safety technology pilots", "deadline_at": _iso(10),
        "value_estimate": 5_000_000, "source_url": "https://example.org/grant",
    })
    assert created["ok"] is True, created
    opp_id = created["data"]["opportunity"]["id"]
    assert created["data"]["opportunity"]["score"] >= 30

    brief = opportunities_module.brief(opp_id)
    assert "DRAFT ONLY" in brief["application_draft_outline"]
    assert any(p["name"] == "HarbourWatch" for p in brief["organisation_profile"])
    alerts = opportunities_module.deadline_alerts(14)
    assert alerts and alerts[0]["id"] == opp_id


# ---- Reputation ----

def test_reputation_register_and_flags(jarvis_env):
    brand = db.add_brand("PrimeTime", "@primetime", "Energetic football voice")
    assert brand["name"] == "PrimeTime"
    scan = execute_tool("scan_brand_mentions", {"brand_id": brand["id"]})
    assert scan["ok"] is False  # no search provider configured in tests

    db.add_mention("PrimeTime accused in unpaid invoice scam", "https://example.com/a", "web",
                   sentiment=reputation.sentiment_for("PrimeTime accused in unpaid invoice scam"),
                   brand_id=brand["id"])
    db.add_mention("Official PrimeTime page — verify your account to claim free money",
                   "https://primetime-verify.example.com", "web", brand_id=brand["id"],
                   flagged=reputation.is_suspicious("verify your account free money", "https://x.example.com"))
    report = reputation.reputation_report(brand["id"])
    section = report["brands"][0]
    assert section["by_sentiment"]["negative"] >= 1
    assert section["flagged_suspicious"]


# ---- Negotiation & legal ----

def test_negotiation_tools_and_contract_scan(jarvis_env):
    thresholds = negotiation_module.thresholds({"build": 40000, "support": 10000}, 20)
    assert thresholds["total_cost"] == 50000 and thresholds["target_price"] == 60000
    assert thresholds["walk_away_price"] == 52500

    compared = negotiation_module.compare_offers([
        {"name": "CheapRisky", "price": 100, "risk_flags": ["high: unlimited liability"]},
        {"name": "Safe", "price": 95, "risk_flags": []},
    ])
    assert compared["best_by_risk_adjusted_value"] == "Safe"

    sim = negotiation_module.simulate_counterparty(100, 60, rounds=3, concession_rate=0.25)
    assert sim["expected_settlement"] < 100 and len(sim["path"]) == 3

    scan = legal_module.scan_contract_text(
        "This agreement shall auto-renew unless cancelled. Liability is unlimited. "
        "All intellectual property is assigned to the client. Confidentiality applies for 3 years.")
    assert scan["high_risk_count"] >= 2
    assert any("uto-renew" in f["note"] for f in scan["findings"])

    record = db.add_negotiation("Consultancy contract", "ClientCo", "₦60k target", "₦45k offered")
    analysis = negotiation_module.analyse_position(record["id"], "Auto-renew clause with unlimited liability.")
    assert analysis["contract_scan"] and analysis["talking_points"]
    assert analysis["gaps_to_close"]  # leverage/thresholds intentionally unset


# ---- Digital twin ----

def test_twin_simulation_comparison_and_variance(jarvis_env):
    steps = [
        {"name": "Design", "duration_minutes": 120, "cost_per_hour": 50, "staff": 1},
        {"name": "Review", "duration_minutes": 30, "cost_per_hour": 40, "staff": 2},
        {"name": "Build", "duration_minutes": 240, "cost_per_hour": 45, "staff": 3},
    ]
    result = twin.simulate(steps, cycles=2)
    assert result["total_minutes_per_cycle"] == 390
    assert result["bottleneck"] == "Build"
    assert result["total_cost"] == round(result["total_cost_per_cycle"] * 2, 2)

    compared = twin.compare_alternatives({
        "current": steps,
        "automated": [steps[0], steps[2]],
    })
    assert compared["fastest"] == "automated"

    variance = twin.variance_report(result, actual_minutes=450, actual_cost=result["total_cost_per_cycle"] * 1.1)
    assert variance["minutes_variance_percent"] > 0


# ---- Business operations ----

def test_business_pipeline_and_leads(jarvis_env):
    lead = execute_tool("add_lead", {
        "name": "Ada Obi", "organization": "Ports Ltd", "stage": "proposal",
        "value": 250000, "next_followup_at": _iso(-1), "last_contact_at": _iso(-20),
    })
    assert lead["ok"] is True, lead
    db.add_lead("Won client", stage="won", value=100000)
    db.add_lead("Lost client", stage="lost", value=50000)

    import business

    report = business.pipeline_report()
    assert report["by_stage"]["proposal"] == 1
    assert report["followups_due"]
    assert report["stale_leads_14d"]
    assert report["close_rate_percent"] == round(100 * 1 / 2, 1)
    assert report["open_pipeline_value"]["NGN"] == 250000

    supplier = execute_tool("add_supplier", {"name": "CloudHost Ltd", "category": "hosting", "rating": 5})
    assert supplier["ok"] is True


# ---- Education, science, health ----

def test_education_skills_study_and_reading(jarvis_env):
    db.upsert_skill("Python", 3, 5)
    db.upsert_skill("Public speaking", 4, 4)
    gaps = education.skill_gap_report()
    assert gaps["skills_with_gaps"][0]["name"] == "Python" and gaps["skills_with_gaps"][0]["gap"] == 2
    assert gaps["at_target"]

    path = education.learning_path("Python", weeks=4)
    assert len(path["plan"]) == 4 and path["plan"][-1]["week"] == 4

    db.add_study_session("Python decorators", 45, _iso(0))
    db.add_study_session("Python decorators", 30, _iso(-7))
    report = education.study_report()
    assert report["minutes_last_7d"] == 45
    assert report["current_week_streak"] >= 1

    book = execute_tool("add_reading", {"title": "Deep Work", "author": "Cal Newport"})
    assert book["ok"] is True
    reading_id = book["data"]["reading"]["id"]
    prepared = execute_tool("update_reading", {"id": reading_id, "status": "finished"})
    assert _approve(prepared)["ok"] is True
    assert db.list_reading_items(status="finished")


def test_science_and_health_engines(jarvis_env):
    plan = science.hypothesis_template("Does morning exercise improve focus?", ["exercise_minutes", "focus_score"])
    assert "null_hypothesis" in plan and len(plan["experiment_plan"]) >= 5

    feasibility = science.feasibility_assessment("Drone survey of harbour", {"data_availability": True, "cost": False})
    assert feasibility["passed"] == 1 and feasibility["unanswered"]

    repro = science.reproducibility_review(["raw data.csv", "analysis.py"])
    assert repro["likely_present"] and repro["likely_missing"]

    from tools import execute_tool as _et

    health = _et("log_health", {"kind": "sleep", "value": 7.5, "unit": "h"})
    assert health["ok"] is True and "does not diagnose" in health["data"]["guardrail"]
    bad = _et("log_health", {"kind": "diagnosis", "value": 1})
    assert bad["ok"] is False
    db.add_health_log("sleep", 5.0, "h", _iso(-1))
    summary = execute_tool("health_summary", {})
    assert summary["ok"] is True and "sleep" in summary["data"]["trends"]


# ---- Cyber defence ----

def test_cyber_defence_tools(jarvis_env):
    lure = cyber.check_phishing(
        "URGENT: Your account will be suspended. Verify your account immediately to unlock it.",
        "https://paypa1-secure-login.example.com/verify")
    assert lure["risk_score"] >= 50 and lure["verdict"] == "likely phishing"

    strength = cyber.password_strength("correct horse battery staple")
    assert strength["band"] in {"good", "strong"}
    assert "correct horse" not in str(strength)

    item = db.add_inventory_item("Email account", "account", "2FA on", _iso(-1))
    report = cyber.inventory_report()
    assert report["items_total"] == 1 and report["reviews_overdue"]

    db.add_security_event("auth_lockout", "Client 1.2.3.4 locked out after 5 failed token attempts.")
    correlation = cyber.incident_correlation(hours=24)
    assert correlation["signals"]

    verify = execute_tool("backup_verify", {})
    assert verify["ok"] is True  # plain report either way; no crash without backups


def test_password_strength_endpoint_never_echoes(jarvis_env):
    with TestClient(app) as client:
        resp = client.post("/api/cyber/password-strength", headers=HEADERS,
                           json={"password": "Tr0ub4dor&3xtraLong"})
        assert resp.status_code == 200
        assert "Tr0ub4dor" not in resp.text
        assert resp.json()["band"] in {"good", "strong"}


# ---- Project ownership ----

def test_project_stall_recovery_and_closure(jarvis_env):
    project = db.add_project("Old harbour app", "Legacy reporting tool", "active", "Rewrite reports")
    with db.connect() as conn:
        conn.execute("UPDATE projects SET updated_at=? WHERE id=?", (_iso(-30), project["id"]))

    stalled = projectowner.stalled_projects(_now())
    assert any(p["id"] == project["id"] and p["days_stale"] >= 30 for p in stalled)

    recovery = projectowner.recovery_plan(project["id"], _now())
    assert recovery["days_stale"] >= 30 and recovery["recovery_steps"]

    checklist = projectowner.closure_checklist(project["id"])
    assert checklist["ready_to_close"] is False

    lifecycle = execute_tool("project_lifecycle", {})
    assert lifecycle["ok"] is True and lifecycle["data"]["projects_total"] >= 1


# ---- Proactive, decisions, collaboration, evolution ----

def test_proactive_alerts_and_dedupe(jarvis_env):
    db.add_commitment("Overdue promise", "Ada", due_at=_iso(-2))
    db.add_invoice("INV-9", "Work", "Client", 100, "NGN", "overdue", _iso(-10), _iso(-1))

    alerts = proactive.collect_alerts(_now())
    kinds = {a["kind"] for a in alerts}
    assert {"commitment_overdue", "invoice_overdue"} <= kinds

    first = proactive.scan_and_notify(_now())
    assert first["notifications_sent"] >= 2
    second = proactive.scan_and_notify(_now())
    assert second["notifications_sent"] == 0 and second["dedupe_suppressed"] >= 2

    via_tool = execute_tool("situational_alerts", {})
    assert via_tool["ok"] is True and via_tool["data"]["count"] >= 2


def test_decision_engine_and_outcome(jarvis_env):
    result = decisions.evaluate("Take the contract?", [
        {"name": "Accept", "probability": 0.8, "gain": 100, "loss": 30, "cost": 10,
         "best_case": 150, "worst_case": 40},
        {"name": "Decline", "probability": 0.5, "gain": 20, "loss": 0, "cost": 0,
         "best_case": 40, "worst_case": 0},
    ])
    assert result["recommendation"] == "Accept"
    assert result["record_id"]
    accept = next(o for o in result["options_evaluated"] if o["name"] == "Accept")
    assert accept["expected_value"] == 0.8 * 100 - 0.2 * 30 - 10

    reviewed = execute_tool("review_decision_outcome", {"id": result["record_id"], "outcome": "Signed; delivered on time."})
    assert _approve(reviewed)["ok"] is True
    records = execute_tool("list_decision_records", {})
    assert records["data"]["decisions"][0]["status"] == "reviewed"


def test_collaboration_and_evolution(jarvis_env):
    import collab
    import evolution

    project = db.add_project("HarbourWatch analytics", "Analytics for harbour fees", "active", "Build dashboard")
    assert project is not None
    panel = collab.review_panel("HarbourWatch pricing", "evidence pack", lenses=["finance", "research", "bogus"])
    assert [p["lens"] for p in panel["panel"]] == ["finance", "research"]

    evidence = collab.register_evidence("HarbourWatch analytics")
    assert "HarbourWatch" in evidence["evidence"]

    report = evolution.evolution_report()
    assert report["capability_map"]["total"] == 29
    assert report["capability_map"]["present_count"] == 29
    assert "tool_reliability" in report and "dependencies" in report
    rates = evolution.completion_rates()
    assert "tasks" in rates


def test_partner_briefing_and_api(jarvis_env):
    db.add_commitment("Briefing commitment", "Ada", due_at=_iso(-1))
    db.add_invoice("INV-B", "Briefing work", "Client", 50, "NGN", "overdue", _iso(-5), _iso(-1))
    # _iso(0): inside the current monthly budget period on ANY day of the
    # month (_iso(-1) is last month's expense on the 1st — a boundary flake).
    db.add_expense("Servers", 999, "NGN", "expense", "operations", _iso(0))
    db.add_budget("operations", 100, "monthly", "NGN")

    data = briefing.build_briefing()
    assert data["partner"]["life"]["overdue_commitments"]
    assert data["partner"]["finance"]["over_budget"]
    assert data["partner"]["proactive"]["total"] >= 1

    with TestClient(app) as client:
        dash = client.get("/api/life/dashboard", headers=HEADERS)
        assert dash.status_code == 200

        pool = client.post("/api/finance/expenses", headers=HEADERS, json={
            "title": "API sale", "amount": 500, "kind": "income", "category": "consulting"})
        assert pool.status_code == 200, pool.text

        overview = client.get("/api/finance/overview", headers=HEADERS)
        assert overview.json()["actual_income_total"]["NGN"] == 500

        scan = client.post("/api/opportunities/scan", headers=HEADERS, json={"kind": "grant"})
        assert scan.status_code == 400  # no search provider in tests: plain failure

        evo = client.get("/api/evolution/report", headers=HEADERS)
        assert evo.json()["capability_map"]["present_count"] == 29

        alerts = client.get("/api/proactive/alerts", headers=HEADERS)
        assert alerts.status_code == 200 and alerts.json()["count"] >= 1

        twin_resp = client.post("/api/twin/simulate", headers=HEADERS, json={
            "steps": [{"name": "Only step", "duration_minutes": 60, "cost_per_hour": 100, "staff": 1}]})
        assert twin_resp.json()["total_cost_per_cycle"] == 100

        health = client.get("/api/health")
        assert "operating_partner" in health.json()["checks"]
