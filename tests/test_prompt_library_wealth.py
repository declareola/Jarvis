"""Writing 1 (Master Prompt Library v2) + Writing 2 (Billionaire 2027 charter):
agent framework/scorecard, delegation, technology evaluation, opportunity
radar/scoring/gates, grant office, wealth command centre, commercialisation,
and the life/content workbench (pricing, CV, household, meals, travel,
meetings, email triage, hooks/editing/repurposing/planning).
"""

from __future__ import annotations

import json
from datetime import timedelta

import agentframework
import contentwork
import db
import lifeops
import safety
import wealth
from fastapi.testclient import TestClient
from main import app
from security import utc_iso
from tools import execute_tool

HEADERS = {"X-Jarvis-Token": "test-token"}


def _iso(days=0):
    from datetime import datetime, timezone

    return utc_iso(datetime.now(timezone.utc) + timedelta(days=days))


# ---- Writing 1: framework ----

def test_library_agents_seeded_and_mapped(jarvis_env):
    result = agentframework.register_library_agents()
    assert result["definitions"] == 18
    assert result["newly_seeded"] == 18
    # idempotent
    assert agentframework.register_library_agents()["newly_seeded"] == 0
    email = db.get_agent_definition("email_intelligence")
    perms = json.loads(email["permissions_json"])
    assert perms["existing_division"] == "briefing"
    assert perms["max_autonomous_level"] == "L2"
    assert "not sending" in email["limitations"]


def test_scorecard_weights_and_security_override(jarvis_env):
    assert sum(agentframework.SCORECARD.values()) == 100
    full = dict(agentframework.SCORECARD)
    ok = agentframework.evaluate_agent("pricing", full)
    assert ok["total"] == 100 and ok["band"] == "excellent"
    bad = agentframework.evaluate_agent(
        "pricing", {**full, "security_violation": True})
    assert bad["security_override"] is True
    assert bad["band"] == "failed_security_override"
    partial = agentframework.evaluate_agent("pricing", {"accuracy": 99})
    assert partial["total"] == 15  # clamped to category weight
    assert "reasoning_quality" not in partial["scored_categories"]


def test_route_task_and_permission_levels(jarvis_env):
    assert agentframework.route_task("please triage my inbox")["specialist"] == "email_intelligence"
    assert agentframework.route_task("what should I charge for this?")["specialist"] == "pricing"
    assert agentframework.route_task("xyzzy frobnicate")["specialist"] == "general"
    assert agentframework.required_level("send this email to the client")["level"] == "L3"
    assert agentframework.required_level("delete the old account")["level"] == "L4"
    assert agentframework.required_level("draft a proposal")["level"] == "L2"
    assert agentframework.required_level("search the web")["level"] == "L1"
    assert agentframework.required_level("send this email")["approval_required"] is True


def test_tech_candidates_seeded_never_adopted(jarvis_env):
    seeded = agentframework.seed_tech_candidates()
    assert seeded["candidates"] == 10 and seeded["adopted"] == 0
    assert all(t["verdict"] == "candidate" for t in db.list_tech_evaluations())


def test_framework_prompt_contents(jarvis_env):
    text = agentframework.framework_prompt()
    assert "Accuracy takes priority over speed" in text
    assert "understand" in text and "record" in text
    assert "untrusted data" in text


# ---- Writing 2: wealth charter ----

def test_opportunity_scoring_weights_and_missing(jarvis_env):
    full = {k: v for k, v in wealth.OPP_WEIGHTS.items()}
    scored = wealth.score_opportunity(full)
    assert scored["total"] == 100 and scored["missing_criteria"] == []
    partial = wealth.score_opportunity({"eligibility": 15})
    assert partial["total"] == 15
    assert "market_demand" in partial["missing_criteria"]
    clamped = wealth.score_opportunity({"eligibility": 999})
    assert clamped["scores"]["eligibility"] == 15


def test_four_gates(jarvis_env):
    assert wealth.assess_gates({
        "demand": "pass", "competence": "pass",
        "economics": "pass", "validation": "pass"})["overall"] == "pass"
    assert wealth.assess_gates({
        "demand": "fail", "competence": "pass"})["overall"] == "fail"
    assert wealth.assess_gates({"demand": "pass"})["overall"] == "incomplete"


def test_wealth_positions_verified_net_worth(jarvis_env):
    db.add_wealth_position("Savings", "asset", 100, "NGN", verified=True)
    db.add_wealth_position("Suspected receivable", "asset", 50, "NGN", verified=False)
    db.add_wealth_position("Loan", "liability", 30, "NGN", verified=True)
    centre = wealth.wealth_command_centre()
    position = centre["dashboard_1_wealth_position"]
    assert position["verified_net_worth_mixed_currencies"] == 70
    assert "mixed currencies" in position["warning"]


def test_target_requires_confirmation_and_approval(jarvis_env):
    # tool path: approval-gated, not executed silently
    prepared = execute_tool("set_wealth_target",
                            {"amount": 1_000_000_000, "currency": "NGN", "confirmed": True})
    assert prepared.get("ok") is False
    assert prepared.get("approval_required") is True or "approval" in str(prepared).lower()
    # unconfirmed target shows no gap and both definitions unconfirmed
    wealth.set_target(1_000_000_000, "NGN", confirmed=False)
    centre = wealth.wealth_command_centre()
    dash5 = centre["dashboard_5_wealth_target"]
    assert dash5["gap_to_target"] is None
    assert all(s["status"] == "unconfirmed" for s in dash5["unconfirmed_scenarios"])


def test_grant_package_stages_and_integrity(jarvis_env):
    opp = db.add_wealth_opportunity("Tech Grant X", opp_type="grant", amount_label="unknown")
    package = wealth.prepare_grant_package(opp["id"], "AfriScope AI")
    assert package["stages"][0] == "discovery"
    assert package["stages"][-1] == "tracking"
    assert len(package["documents_to_prepare"]) == 19
    assert "explicit approval" in package["approval_gate"]
    assert any("fabricate" in r.lower() for r in package["integrity_rules"])
    updated = db.get_wealth_opportunity(opp["id"])
    assert updated["stage"] == "document_preparation"


def test_seed_charter_data_idempotent(jarvis_env):
    first = wealth.seed_charter_data()
    assert first["seeded_assessments"] == 9  # 8 charter projects + ITECH GROUPS NIGERIA
    assert wealth.seed_charter_data()["seeded_assessments"] == 0
    portfolio = first["service_portfolio"]
    assert len(portfolio) == 12
    demonstrated = [s for s in portfolio if s["competence_class"] == "demonstrated"]
    assert len(demonstrated) == 4
    names = {a["project_name"] for a in db.list_commercialisation_assessments()}
    assert "OLAR Couture" in names and "AfriScope AI" in names


def test_valuation_requires_supplied_multiple(jarvis_env):
    no_mult = wealth.value_business(10_000_000, 6_000_000)
    assert no_mult["valuation"] is None
    assert no_mult["profit"] == 4_000_000
    with_mult = wealth.value_business(10_000_000, 6_000_000,
                                      recurring_revenue=4_000_000, debt=1_000_000,
                                      multiple=3)
    assert with_mult["scenarios"]["base"]["gross_value"] == 30_000_000
    assert with_mult["scenarios"]["base"]["after_debt"] == 29_000_000
    assert with_mult["recurring_share_pct"] == 40.0


def test_daily_briefing_top3_and_deadlines(jarvis_env):
    low = db.add_wealth_opportunity("Low", deadline_at=_iso(5))
    high = db.add_wealth_opportunity("High", deadline_at=_iso(40))
    db.update_wealth_opportunity(low["id"], {"total_score": 30})
    db.update_wealth_opportunity(high["id"], {"total_score": 90})
    briefing = wealth.daily_wealth_briefing()
    assert briefing["top_opportunities"][0]["name"] == "High"
    assert briefing["counts"]["deadlines_30d"] == 1  # only Low within 30 days


def test_radar_scan_plain_failure_without_search(jarvis_env):
    result = execute_tool("wealth_radar_scan", {"kind": "grants"})
    assert result.get("ok") is False
    assert "not configured" in str(result).lower()


# ---- Life operations ----

def test_price_analysis(jarvis_env):
    result = lifeops.price_analysis(60, 100, fixed_monthly=5000, expected_units=100)
    assert result["contribution_per_unit"] == 40
    assert result["margin_pct"] == 40.0
    assert result["break_even_units"] == 125
    assert result["monthly_profit_at_expected_units"] == -1000
    assert result["verdict"] == "healthy"
    try:
        lifeops.price_analysis(10, 0)
        raise AssertionError("zero price must fail")
    except lifeops.LifeOpsError:
        pass


def test_cv_match_names_gaps(jarvis_env):
    job = db.add_job_application(
        "Data Analyst", company="Example Co",
        requirements_json=json.dumps({"skills": ["python", "sql", "tableau"]}))
    result = lifeops.cv_match(job["id"], "I work with Python and SQL daily.")
    assert result["matched"] == 2
    assert result["coverage_pct"] == 66.7
    assert result["gaps"] == ["tableau"]


def test_meal_plan_allergies_and_unknown_cost(jarvis_env):
    plan = lifeops.plan_meals(2, 6, allergies=["egg", "gluten"])
    names = {m["meal"] for m in plan["meals"]}
    assert "Fried plantain and eggs" not in names
    assert "Pasta with tomato sauce" not in names
    assert plan["excluded_for_allergies"]
    assert plan["estimated_cost"] is None and plan["cost_label"] == "unknown"
    assert db.get_meal_plan(plan["meal_plan_id"]) is not None


def test_itinerary_buffer_warning(jarvis_env):
    result = lifeops.build_itinerary("Lagos trip", [
        {"label": "Flight", "departure_at": _iso(1), "arrival_at": _iso(1), "cost": 100},
        {"label": "Connection", "departure_at": _iso(1), "arrival_at": _iso(2), "cost": 50},
    ])
    # near-zero connection gap must warn
    assert result["warnings"]
    assert result["total_cost_estimate"] == 150


def test_process_meeting_extracts_owner_and_tasks(jarvis_env):
    result = lifeops.process_meeting(
        "We decided to launch in March. "
        "John will draft the proposal by Friday. "
        "Risk: budget approval is pending.",
        title="Weekly sync", create_tasks=True)
    owners = [a["owner"] for a in result["actions"]]
    assert "John" in owners
    assert len(result["tasks_created"]) == 1
    assert db.list_meeting_actions(meeting_id=result["meeting"]["id"])


def test_household_low_and_expiring(jarvis_env):
    db.add_household_item("Rice", "pantry", 1, "bag", expiry_at=_iso(3))
    db.add_household_item("Detergent", "cleaning", 5, "pack")
    report = lifeops.household_report()
    assert report["total_items"] == 2
    assert {i["name"] for i in report["low_stock"]} == {"Rice"}
    assert {i["name"] for i in report["expiring_soon"]} == {"Rice"}


def test_email_triage_plain_failure_unconfigured(jarvis_env):
    result = execute_tool("email_triage", {"limit": 5})
    assert result.get("ok") is False
    assert "not configured" in str(result).lower()


# ---- Content workbench ----

def test_hooks_are_templates(jarvis_env):
    result = contentwork.generate_hooks("data skills", count=3)
    assert len(result["hooks"]) == 3
    assert "data skills" in result["hooks"][0]["hook"]
    assert "verify any statistic" in result["rule"]


def test_edit_and_repurpose(jarvis_env):
    edited = contentwork.edit_text("So. The plan is ready. We ship it Monday.", mode="tighten")
    assert "So." not in edited["edited"]
    assert edited["readability_before"] is not None
    thread = contentwork.repurpose("First fact here. Second fact follows.", "thread")
    assert thread["result"].startswith("1. First fact")
    assert "2. Second fact" in thread["result"]
    try:
        contentwork.repurpose("Some text here.", "hologram")
        raise AssertionError("unknown format must fail")
    except contentwork.ContentError:
        pass


def test_content_plan_creates_idea_items(jarvis_env):
    plan = contentwork.content_plan("decision intelligence", days=3)
    assert len(plan["plan"]) == 3
    assert all(entry["content_item_id"] for entry in plan["plan"])
    stages = {item["stage"] for item in db.list_content_items(stage="idea", limit=10)}
    assert stages == {"idea"}


# ---- Safety plane + HTTP ----

def test_safety_plane_gates_new_tools(jarvis_env):
    import governance

    # Read-shaped but not a read-prefixed name: classified L2 by the OMEGA
    # classifier, so the emergency stop refuses it too (conservative default).
    assert governance.classify_tool("wealth_command_centre", approval=False) == 2
    safety.set_mode("emergency_stop", "test")
    try:
        blocked = execute_tool("price_analysis", {"unit_cost": 1, "price": 2})
        assert blocked.get("ok") is False
        reading = execute_tool("wealth_command_centre", {})
        assert reading.get("ok") is False
    finally:
        safety.set_mode("normal", "test release")
    assert execute_tool("wealth_command_centre", {}).get("ok") is True


def test_http_endpoints(jarvis_env):
    with TestClient(app) as client:
        centre = client.get("/api/wealth/command-centre", headers=HEADERS)
        assert centre.status_code == 200, centre.text
        assert "dashboard_1_wealth_position" in centre.json()

        framework = client.get("/api/library/framework", headers=HEADERS)
        assert framework.status_code == 200
        assert framework.json()["protocol"][0] == "understand"

        created = client.post("/api/wealth/opportunities", headers=HEADERS, json={
            "name": "HTTP Grant", "opp_type": "grant", "amount_label": "unknown"})
        assert created.status_code == 200, created.text
        oid = created.json()["id"]

        scored = client.post(f"/api/wealth/opportunities/{oid}/score", headers=HEADERS, json={
            "scores": {"eligibility": 15, "market_demand": 10}})
        assert scored.status_code == 200
        assert scored.json()["opportunity"]["total_score"] == 25

        priced = client.post("/api/life/pricing", headers=HEADERS, json={
            "unit_cost": 60, "price": 100, "fixed_monthly": 5000, "expected_units": 100})
        assert priced.status_code == 200, priced.text
        assert priced.json()["verdict"] == "healthy"

        hooks = client.post("/api/content/hooks", headers=HEADERS,
                            json={"topic": "focus", "count": 2})
        assert hooks.status_code == 200
        assert len(hooks.json()["hooks"]) == 2

        agents = client.get("/api/library/agents", headers=HEADERS)
        assert agents.status_code == 200


# ---- USD billionaire definition (Sir-confirmed) + ITECH measurement ----

def test_target_usd_confirmed_gap_and_strategy(jarvis_env):
    wealth.set_target(1_000_000_000, "USD", target_date="2027-12-31", confirmed=True)
    db.add_wealth_position("Savings", "asset", 2_000_000, "USD", verified=True)
    centre = wealth.wealth_command_centre()
    dash5 = centre["dashboard_5_wealth_target"]
    assert dash5["target"]["currency"] == "USD"
    assert dash5["gap_to_target"] == 1_000_000_000 - 2_000_000
    strategy = wealth.wealth_strategy()
    by_currency = {s["currency"]: s["status"] for s in strategy["target_scenarios"]}
    assert by_currency["USD"].startswith("CONFIRMED")
    assert by_currency["NGN"].startswith("not chosen")


def test_business_measurement_per_currency_and_monthly(jarvis_env):
    name = "ITECH GROUPS NIGERIA"
    db.add_business_transaction(name, "income", 500_000, "NGN", "consulting",
                                "Client A", "first job", txn_date="2027-01-15")
    db.add_business_transaction(name, "income", 250_000, "NGN", "consulting",
                                "Client B", "second job", txn_date="2027-01-28")
    db.add_business_transaction(name, "expense", 100_000, "NGN", "tools",
                                "Vendor", "domain and hosting", txn_date="2027-02-02")
    db.add_business_transaction(name, "income", 1_000, "USD", "consulting",
                                "Client C", "foreign job", txn_date="2027-02-10")
    perf = wealth.business_performance(name)
    assert perf["status"] == "recording" and perf["transaction_count"] == 4
    by_currency = {c["currency"]: c for c in perf["by_currency"]}
    assert by_currency["NGN"]["income"] == 750_000
    assert by_currency["NGN"]["net"] == 650_000
    assert by_currency["USD"]["net"] == 1_000  # never summed across currencies
    months = {(m["month"], m["currency"]): m["net"] for m in perf["monthly"]}
    assert months[("2027-01", "NGN")] == 750_000
    assert months[("2027-02", "NGN")] == -100_000


def test_itech_zero_baseline_is_honest(jarvis_env):
    perf = wealth.business_performance("ITECH GROUPS NIGERIA")
    assert perf["transaction_count"] == 0
    assert perf["status"] == "no_transactions_recorded"
    assert "honest zero baseline" in perf["note"]
    assert "ITECH GROUPS NIGERIA" in wealth.measured_businesses()


def test_business_transaction_kind_validation(jarvis_env):
    try:
        db.add_business_transaction("ITECH GROUPS NIGERIA", "gift", 10, "NGN")
        raise AssertionError("invalid kind must fail")
    except ValueError:
        pass


def test_principal_profile_itech_and_usd_target(jarvis_env):
    profile = wealth.PRINCIPAL_PROFILE
    joined_facts = " ".join(profile["facts_requiring_confirmation"]).lower()
    # the relationship itself is confirmed now; only formalisation details remain open
    assert "do not assume" not in joined_facts
    assert profile["businesses_confirmed"][0]["name"] == "ITECH GROUPS NIGERIA"
    assert profile["billionaire_target"]["currency"] == "USD"
    seeded = wealth.seed_charter_data()
    assert seeded["total_assessments"] >= 9
    names = {a["project_name"] for a in db.list_commercialisation_assessments()}
    assert "ITECH GROUPS NIGERIA" in names


def test_business_http_endpoints(jarvis_env):
    with TestClient(app) as client:
        created = client.post("/api/wealth/business/transactions", headers=HEADERS, json={
            "business_name": "ITECH GROUPS NIGERIA", "kind": "income",
            "amount": 120000, "currency": "NGN", "category": "consulting",
            "counterparty": "Client A", "txn_date": "2027-01-05"})
        assert created.status_code == 200, created.text
        tid = created.json()["id"]
        perf = client.get("/api/wealth/business/performance", headers=HEADERS)
        assert perf.status_code == 200
        body = perf.json()
        assert body["business"] == "ITECH GROUPS NIGERIA"
        assert body["by_currency"][0]["net"] == 120000
        patched = client.patch(f"/api/wealth/business/transactions/{tid}",
                               headers=HEADERS, json={"amount": 130000})
        assert patched.status_code == 200
        assert patched.json()["amount"] == 130000
