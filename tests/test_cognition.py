"""Mk II cognition core tests: reliability model, autonomy governor,
situation awareness, foresight, deliberation council, plan compilation
and execution — all hermetic (registers isolated to tmp_path)."""

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import cognition
import db
import tools


@pytest.fixture(autouse=True)
def isolated(jarvis_env):
    db.init_db()


def _log(tool, result, approved=0):
    db.add_log(tool, {}, result, approved=approved)


# ---- Reliability model ----

def test_reliability_splits_success_failure_pending():
    _log("good_tool", json.dumps({"ok": True}))
    _log("good_tool", json.dumps({"ok": True}))
    _log("good_tool", json.dumps({"ok": True}))
    _log("bad_tool", json.dumps({"ok": False}))
    _log("bad_tool", json.dumps({"ok": True}))
    _log("bad_tool", json.dumps({"ok": False}))
    _log("waiting_tool", {"approval_required": True, "approval_id": "a1"})
    report = cognition.reliability_report()
    assert report["sampled_runs"] == 7
    assert report["success"] == 4 and report["failure"] == 2
    assert report["awaiting_approval"] == 1
    assert report["overall_reliability_pct"] == round(100 * 4 / 6, 1) == 66.7
    bad = next(t for t in report["least_reliable_tools"] if t["tool"] == "bad_tool")
    assert bad["reliability_pct"] == 33.3
    good = next(t for t in report["most_used_tools"] if t["tool"] == "good_tool")
    assert good["reliability_pct"] == 100.0


def test_reliability_pending_never_counts_as_failure():
    _log("gated", {"approval_required": True, "approval_id": "a1"})
    report = cognition.reliability_report()
    assert report["failure"] == 0
    assert report["overall_reliability_pct"] is None  # nothing decided yet


def test_reliability_tool_exposed():
    _log("x_tool", json.dumps({"ok": True}))
    res = tools.execute_tool("reliability_report", {})
    assert res["ok"] is True
    assert res["data"]["sampled_runs"] == 1


# ---- Autonomy governor ----

def test_autonomy_defaults_seeded_and_levels():
    seeded = cognition.seed_autonomy_policies()
    assert seeded["seeded"] >= 9
    policies = {p["domain"]: p["level"] for p in seeded["policies"]}
    assert policies["financial_commitments"] == 0
    assert policies["external_sending"] == 2
    assert policies["plan_execution"] == 1
    # Idempotent: second seed adds nothing.
    assert cognition.seed_autonomy_policies()["seeded"] == 0


def test_autonomy_check_verdicts():
    cognition.seed_autonomy_policies()
    # L1 need under default policy (level 1) -> allowed
    check = cognition.autonomy_check("task_creation", 1)
    assert check["allowed"] is True and check["verdict"] == "allowed"
    # L2 need under level-2 policy -> needs Sir approval
    check = cognition.autonomy_check("external_sending", 2)
    assert check["allowed"] is False and check["needs_approval"] is True
    # everything blocked at level 0 for L1 need
    check = cognition.autonomy_check("financial_commitments", 1)
    assert check["allowed"] is False and check["verdict"] == "blocked_observe_only"
    # unknown domain -> default level 1
    check = cognition.autonomy_check("something_new", 2)
    assert check["policy_level"] == 1 and check["needs_approval"] is True


def test_autonomy_set_tool_is_approval_gated():
    cognition.seed_autonomy_policies()
    res = tools.execute_tool("autonomy_policy_set",
                             {"domain": "publishing", "level": 3})
    assert res["ok"] is False and res.get("approval_required") is True
    # Not silently applied.
    assert db.get_autonomy_policy("publishing")["level"] == 2
    # Seeded list tool is free.
    res = tools.execute_tool("autonomy_policy_list", {})
    assert res["ok"] is True and len(res["data"]["policies"]) >= 9


def test_autonomy_set_validates_domain():
    with pytest.raises(cognition.CognitionError):
        cognition.set_autonomy_policy("Bad Domain!", 1)


# ---- Situation awareness ----

def test_situation_clean_state_scores_high():
    cognition.seed_autonomy_policies()
    report = cognition.situation_report()
    assert report["situation_score"] == 100
    assert report["counts"]["overdue_tasks"] == 0
    assert report["counts"]["pending_approvals"] == 0
    assert report["alerts"] == []


def test_situation_penalties_apply():
    cognition.seed_autonomy_policies()
    db.add_task("Old task", due_at="2026-01-01T09:00:00+00:00")
    report = cognition.situation_report()
    assert report["counts"]["overdue_tasks"] == 1
    assert report["situation_score"] == 97
    assert any("1 overdue task" in a for a in report["alerts"])


# ---- Foresight ----

def test_foresight_clean_state_no_findings():
    report = cognition.foresight_report()
    assert report["finding_count"] == 0


def test_foresight_detects_collision_and_expiry():
    from datetime import datetime, timedelta, timezone

    soon = (datetime.now(timezone.utc) + timedelta(days=3)).date().isoformat()
    cognition.seed_autonomy_policies()
    for i in range(3):
        db.add_task(f"Due soon {i}", due_at=f"{soon}T09:00:00+00:00")
    report = cognition.foresight_report()
    kinds = [f["kind"] for f in report["findings"]]
    assert "deadline_collision" in kinds


def test_foresight_detects_cashflow_risk():
    cognition.seed_autonomy_policies()
    db.add_invoice("INV-1", "Work", client="Acme", amount=5000, currency="NGN",
                   status="overdue")
    report = cognition.foresight_report()
    kinds = [f["kind"] for f in report["findings"]]
    assert "cashflow_risk" in kinds


# ---- Deliberation council ----

def test_deliberate_clean_registers_favourable_or_undecided():
    cognition.seed_autonomy_policies()
    result = cognition.deliberate("Expand the studio team next quarter")
    assert len(result["lenses"]) == 5
    assert result["consensus"] in ("favourable", "undecided", "conditional")
    assert "record" in result


def test_deliberate_finance_caution_when_amount_exceeds_revenue():
    cognition.seed_autonomy_policies()
    # Seed one collected invoice so the comparator sees revenue.
    db.add_invoice("INV-2", "Work", client="Acme", amount=1000, currency="USD",
                   status="paid")
    result = cognition.deliberate("Buy equipment for 50000 USD")
    finance = next(l for l in result["lenses"] if l["lens"] == "finance")
    assert finance["stance"] == "caution"
    assert result["amount_considered"] == 50000


def test_deliberate_commitment_gets_legal_caution_and_dissent_recorded():
    cognition.seed_autonomy_policies()
    result = cognition.deliberate("Sign a contract committing equity to a partner")
    legal = next(l for l in result["lenses"] if l["lens"] == "legal")
    assert legal["stance"] == "caution"
    assert any(l["lens"] == "legal" for l in result["dissent"])
    listed = db.list_deliberations()
    assert len(listed) == 1 and json.loads(listed[0]["lenses_json"])


def test_deliberate_tool_exposed():
    res = tools.execute_tool("deliberate_proposal",
                             {"topic": "Hire a contractor next month"})
    assert res["ok"] is True
    assert "consensus" in res["data"]


# ---- Plan compiler & executor ----

def test_compile_plan_templates_and_levels():
    res = tools.execute_tool(
        "compile_plan", {"goal": "Plan my morning: briefing, tasks and priorities"})
    assert res["ok"] is True
    steps = res["data"]["steps"]
    assert steps and steps[0]["tool"] == "daily_briefing"
    assert all("level" in s for s in steps)


def test_compile_plan_default_template_deliberates():
    res = tools.execute_tool("compile_plan", {"goal": "Something entirely novel"})
    assert res["ok"] is True
    tools_used = [s["tool"] for s in res["data"]["steps"]]
    assert "deliberate_proposal" in tools_used
    assert "cognition_situation" in tools_used


def test_execute_plan_runs_internal_steps_and_records():
    cognition.seed_autonomy_policies()
    res = tools.execute_tool(
        "compile_plan", {"goal": "Plan my morning"})
    plan_id = res["data"]["plan"]["id"]
    executed = tools.execute_tool("execute_plan", {"plan_id": plan_id})
    assert executed["ok"] is True
    statuses = [r["status"] for r in executed["data"]["results"]]
    assert statuses  # at least one step ran
    assert executed["data"]["summary"]["done"] >= 1
    stored = db.get_plan_record(plan_id)
    assert stored["status"] in ("completed", "partial_awaiting_approval", "incomplete")
    assert json.loads(stored["results_json"])


def test_execute_plan_unknown_plan_fails_plainly():
    res = tools.execute_tool("execute_plan", {"plan_id": "no-such-plan"})
    assert res["ok"] is False
    assert "not found" in res["error"]


def test_cognition_endpoints_wired():
    from fastapi.testclient import TestClient

    import main as main_module

    client = TestClient(main_module.create_app())
    situ = client.get("/api/cognition/situation")
    assert situ.status_code in (200, 401)  # auth enforced or open in test env
    delib = client.post("/api/cognition/deliberate",
                        json={"topic": "Test topic for council"})
    assert delib.status_code in (200, 401, 422)
    plans = client.get("/api/cognition/plans")
    assert plans.status_code in (200, 401)


def test_autonomy_table_migration_adds_created_at(jarvis_env):
    """A DB created from the pre-fix schema (no created_at) must heal on
    init_db instead of failing every autonomy call with OperationalError."""
    with db.connect() as conn:
        conn.execute("DROP TABLE autonomy_policies")
        conn.execute("CREATE TABLE autonomy_policies (id TEXT PRIMARY KEY, "
                     "domain TEXT NOT NULL UNIQUE, level INTEGER NOT NULL DEFAULT 1, "
                     "notes TEXT NOT NULL DEFAULT '', updated_at TEXT NOT NULL)")
        conn.execute("INSERT INTO autonomy_policies VALUES "
                     "('x1','legacy_domain',1,'','2026-01-01T00:00:00Z')")
    db.init_db()
    policies = db.list_autonomy_policies()
    assert policies and policies[0]["created_at"] == "2026-01-01T00:00:00Z"
    # Seeding works after migration too.
    assert cognition.seed_autonomy_policies()["seeded"] >= 9


# ---- Emotive speech filter (frontend) ----

APP_JS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                      "frontend", "app.js")


def _app_js():
    with open(APP_JS, encoding="utf-8") as fh:
        return fh.read()


def test_emotive_filter_present_and_wired():
    js = _app_js()
    assert "function emotiveFilter" in js
    assert "emotiveFilter(clean)" in js or "emotiveFilter(String" in js or "filtered" in js
    for token in ("percent", "naira", "&gt;", "&lt;"):
        assert token in js


def test_no_new_consequential_tools_unlocked():
    """The Mk II surface must not create any unapproved consequential path:
    autonomy_policy_set stays approval-gated, everything else read/internal."""
    for name, spec in tools.TOOLS.items():
        if name.startswith("cognition_") or name in (
                "deliberate_proposal", "deliberation_list", "autonomy_policy_list",
                "reliability_report", "compile_plan", "execute_plan", "plan_list"):
            assert spec.get("approval") is False, name
    assert tools.TOOLS["autonomy_policy_set"]["approval"] is True
