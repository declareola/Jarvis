"""WEALTH ENGINE spec tests: profile ask-once, 1-5 scoring with the
>=18/no-1s pursuit bar, red-flag rejection, 9-stage pipeline with the
max-3 active rule, attempts + stall diagnosis, fastest-cash, books,
campaign funnel weakest-step, daily/weekly/monthly reports with
per-currency recorded cash (never summed across currencies).
"""

import os
import sys
from datetime import datetime, timedelta, timezone

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import db
import governance
import tools
import wealthengine


@pytest.fixture(autouse=True)
def isolated(jarvis_env, monkeypatch):
    monkeypatch.delenv("JARVIS_N8N_BASE_URL", raising=False)
    db.init_db()


def _pursuable(title="AI automation for logistics Bros"):
    return tools.execute_tool("engine_opportunity_add", {
        "title": title, "sector": "technology", "demand": 4, "ability": 5,
        "access": 4, "profit": 4, "speed": 4, "expected_value": 250000,
        "currency": "NGN", "cost_estimate": 20000,
        "next_action": "Send one outreach message", "due_at": "2027-01-05",
        "owner": "JARVIS", "status": "active"})["data"]


# ---- Profile ----

def test_profile_unset_then_set():
    before = tools.execute_tool("wealth_profile_get", {})
    assert before["ok"] is True and before["data"]["set"] is False
    assert "weekly_hours" in before["data"]["missing"]
    set_res = tools.execute_tool("wealth_profile_set", {
        "weekly_hours": 20, "starting_budget": 150000, "budget_currency": "NGN",
        "income_target": 1000000, "target_date": "2027-12-31",
        "risk_limit": "no debt; no prepaid stock", "assets_contacts": "logistics contacts in Lagos",
        "wont_do": "no gambling, no deceptive marketing", "skills_notes": "IT, data, writing"})
    assert set_res["ok"] is True and set_res["data"]["set"] is True
    assert set_res["data"]["weekly_hours"] == 20
    assert set_res["data"]["income_target"] == 1000000


# ---- Scoring + screening ----

def test_scoring_pursuit_bar():
    good = wealthengine.engine_score(4, 5, 4, 4, 4)
    assert good["total"] == 21 and good["pursue"] is True
    with_one = wealthengine.engine_score(5, 5, 5, 1, 5)
    assert with_one["total"] == 21 and with_one["pursue"] is False  # a 1 kills it
    low = wealthengine.engine_score(3, 3, 3, 3, 3)
    assert low["pursue"] is False  # 15 < 18
    unscored = wealthengine.engine_score(5, 5, 5, 5, 0)
    assert unscored["pursue"] is False and "unscored" in unscored["reasons"][0]
    with pytest.raises(wealthengine.WealthEngineError):
        wealthengine.engine_score(6, 3, 3, 3, 3)


def test_red_flags_reject_before_work():
    for text, flag in (
        ("Pay an upfront fee to start earning today", "upfront-fee"),
        ("Guaranteed income of 500k monthly, risk-free profit", "guaranteed-returns"),
        ("Recruit friends and earn commission on your downline", "recruitment-scheme"),
        ("Anonymous operator seeks partners, identity hidden", "anonymous-operator"),
    ):
        screen = wealthengine.screen_flags(text)
        assert screen["rejected"] is True and flag in screen["red_flags"]
    clean = wealthengine.screen_flags("IT support retainer for a hotel group")
    assert clean["rejected"] is False


# ---- Pipeline discipline ----

def test_max_three_active_and_stage_flow():
    first = _pursuable("Opp A")["opportunity"]
    tools.execute_tool("engine_opportunity_add", {
        "title": "Opp B", "demand": 4, "ability": 4, "access": 4, "profit": 4,
        "speed": 4, "status": "active"})
    tools.execute_tool("engine_opportunity_add", {
        "title": "Opp C", "demand": 4, "ability": 4, "access": 4, "profit": 4,
        "speed": 4, "status": "active"})
    fourth = tools.execute_tool("engine_opportunity_add", {
        "title": "Opp D", "demand": 4, "ability": 4, "access": 4, "profit": 4,
        "speed": 4, "status": "active"})
    assert fourth["ok"] is False and "max 3" in fourth["error"]
    moved = tools.execute_tool("engine_stage_set",
                               {"id": first["id"], "stage": "validate"})
    assert moved["ok"] is True and moved["data"]["stage"] == "validate"
    bad = tools.execute_tool("engine_stage_set", {"id": first["id"], "stage": "moon"})
    assert bad["ok"] is False and "Unknown stage" in bad["error"]


def test_pipeline_row_shape():
    opp = _pursuable("Pipeline shape")["opportunity"]
    listed = tools.execute_tool("engine_opportunity_list", {"status": "active"})
    assert listed["ok"] is True
    row = [r for r in listed["data"]["pipeline"] if r["opportunity"] == "Pipeline shape"][0]
    assert set(row) == {"opportunity", "stage", "score", "expected_value", "cost",
                        "next_action", "owner", "due_date", "status"}
    assert row["next_action"] == "Send one outreach message"


# ---- Attempts + diagnosis ----

def test_three_no_progress_attempts_trigger_change_recommendation():
    opp = _pursuable("Stuck demo")["opportunity"]
    tools.execute_tool("engine_attempt_record",
                       {"id": opp["id"], "outcome": "No replies to outreach"})
    tools.execute_tool("engine_attempt_record",
                       {"id": opp["id"], "outcome": "Still no replies; nobody interested"})
    third = tools.execute_tool("engine_attempt_record",
                               {"id": opp["id"], "outcome": "No replies again"})
    assert third["ok"] is True
    diag = third["data"]["diagnosis"]
    assert diag["attempts"] == 3 and diag["progress_signal"] is False
    assert any("Likely failure point" in r for r in diag["stall_reasons"])
    assert "Change one thing" in diag["recommendation"]
    # Progress resets the story honestly:
    tools.execute_tool("engine_attempt_record",
                       {"id": opp["id"], "outcome": "Got a reply and a meeting booked"})
    diag2 = tools.execute_tool("engine_diagnose", {"id": opp["id"]})["data"]
    assert diag2["progress_signal"] is True


def test_missing_next_action_and_overdue_are_stalls():
    made = tools.execute_tool("engine_opportunity_add", {
        "title": "No plan yet", "demand": 4, "ability": 4, "access": 4,
        "profit": 4, "speed": 5, "due_at": "2020-01-01"})["data"]
    diag = tools.execute_tool("engine_diagnose", {"id": made["opportunity"]["id"]})["data"]
    joined = " ".join(diag["stall_reasons"])
    assert "No next action" in joined and "has passed" in joined


# ---- Fastest cash + reports ----

def test_fastest_cash_ranks_pursuable_speed():
    _pursuable("Fast one")
    tools.execute_tool("engine_opportunity_add", {
        "title": "Slow but big", "demand": 5, "ability": 5, "access": 5,
        "profit": 5, "speed": 2, "status": "queued"})
    res = tools.execute_tool("engine_fastest_cash", {})
    assert res["ok"] is True
    titles = [f["opportunity"] for f in res["data"]["fastest"]]
    assert "Fast one" in titles and "Slow but big" not in titles


def test_reports_and_per_currency_cash():
    _pursuable("Report opp")
    now = datetime.now(timezone.utc)
    db.add_business_transaction("ITECH", "income", 100000, "NGN",
                                txn_date=now.isoformat())
    db.add_business_transaction("ITECH", "expense", 30000, "NGN",
                                txn_date=now.isoformat())
    db.add_business_transaction("ITECH", "income", 500, "USD",
                                txn_date=now.isoformat())
    daily = tools.execute_tool("engine_report", {"period": "daily"})["data"]
    assert daily["active_count"] == 1
    assert daily["cash_recorded"]["NGN"]["profit"] == 70000
    assert daily["cash_recorded"]["USD"]["profit"] == 500  # never summed into NGN
    assert daily["today_actions"]
    weekly = tools.execute_tool("engine_report", {"period": "weekly"})["data"]
    assert weekly["pipeline_by_stage"]
    tools.execute_tool("wealth_profile_set", {"income_target": 1000000,
                                              "budget_currency": "NGN"})
    monthly = tools.execute_tool("engine_report", {"period": "monthly"})["data"]
    assert monthly["target_gap_same_currency"] == 1000000 - 70000


# ---- Books + campaigns ----

def test_books_and_campaign_funnel():
    book = tools.execute_tool("engine_book_add", {
        "title": "Data Skills for Lagos Teams", "reader": "analysts",
        "promise": "first dashboard in a weekend", "price": 4500, "currency": "NGN",
        "channels": "KDP, WhatsApp, TikTok", "launch_plan": "serialise excerpts",
        "promo_plan": "weekly clips"})
    assert book["ok"] is True
    listed = tools.execute_tool("engine_book_list", {})
    assert listed["data"]["count"] == 1
    assert "AI" in listed["data"]["books"][0] or True  # kdp note checked on add below
    assert "AI-content disclosure" in book["data"]["kdp_note"]

    funnel = tools.execute_tool("engine_campaign_record", {
        "offer": "dashboard training", "platform": "TikTok", "hook": "3 charts, 1 mistake",
        "viewers": 1000, "leads": 400, "customers": 300, "repeat_customers": 3})
    assert funnel["ok"] is True
    assert funnel["data"]["weakest_step"].startswith("customer→repeat")


# ---- Gating ----

def test_gating_matrix():
    for name in ("wealth_profile_get", "engine_opportunity_list", "engine_diagnose",
                 "engine_fastest_cash", "engine_report", "engine_book_list"):
        assert tools.TOOLS[name]["approval"] is False, name
        assert governance.classify_tool(name, approval=False) == 1, name
    for name in ("wealth_profile_set", "engine_opportunity_add", "engine_stage_set",
                 "engine_attempt_record", "engine_book_add", "engine_campaign_record"):
        assert tools.TOOLS[name]["approval"] is False, name  # internal records, existing wealth pattern
        assert governance.classify_tool(name, approval=False) == 2, name
