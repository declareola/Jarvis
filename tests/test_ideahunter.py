"""IDEA HUNTER tests: homepage-card + detail parsing of the observed
public IdeaBrowser structure, metric→verdict mapping (Wealth Engine
bar), dedupe, daily-hunt once/day, shortlist ranking with red-flag
exclusion, promote → engine opportunity + build/marketing plan,
Google export artifact + plain steps when unauthorised, gating,
paywall boundary (only ideabrowser.com public URLs are ever fetched).

Hermetic: stubbed opener with fixtures shaped like the real pages;
no network (sandbox egress can't reach the site — stated in docs).
"""

import io
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import appsync
import connectivity
import db
import governance
import ideabrowser
import tools
import wealthengine
from config import CONFIG

HOME_FIXTURE = """
<html><body>
<h1>Platform that runs beginner hobby cohorts for adults new to a city</h1>
<p>IB Index 6.8 SaaS $2M-$3M ARR 162K/mo</p>
<div class="card">
  <h3><a href="/idea/ai-thing-for-teams-that-saves-meetings">AI Thing for Teams That Saves Meetings</a></h3>
  <p>Teams waste hours in meetings. B2B · SaaS IB Index 6.5 33K/mo $300K-$600K ARR Pain 7</p>
</div>
<div class="card">
  <h3><a href="/idea/guaranteed-income-scheme-for-everyone">Guaranteed Income Scheme for Everyone</a></h3>
  <p>B2C · SaaS IB Index 5.0 10K/mo $100K-$200K ARR</p>
</div>
</body></html>
"""

DETAIL_FIXTURE = """
<html><body>
<h1>AI Thing for Teams That Saves Meetings</h1>
<p>B2B · SaaS IB Index 6.5 33K/mo $300K-$600K ARR</p>
<h2>The pitch</h2><p>Meetings eat calendars. This turns notes into decisions.</p>
<h2>Who it's for</h2><p>Remote team leads.</p>
<h2>What it demands</h2><ul><li>Technical</li><li>Content</li></ul>
<h2>The reality</h2>
<p>First revenue</p><p>30-60 days</p>
<p>Capital in</p><p>$2K-$10K</p>
<p>Difficulty</p><p>Moderate</p>
<h2>At a glance</h2>
<p>Pricing</p><p>$19/mo</p>
<p>Year one</p><p>$40K-$80K</p>
<h2>What you sell</h2><p>Team plan $19/mo</p>
<h2>Biggest risk</h2><p>Retention after novelty fades.</p>
<p>Pain</p><p>8/10 severity</p>
</body></html>
"""


class FakeResp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def _opener_factory():
    calls = []

    def opener(req, timeout=25):
        url = req.full_url
        calls.append(url)
        if "/idea/" in url:
            return FakeResp(DETAIL_FIXTURE.encode())
        return FakeResp(HOME_FIXTURE.encode())

    opener.calls = calls
    return opener


@pytest.fixture(autouse=True)
def isolated(jarvis_env, monkeypatch):
    monkeypatch.delenv("JARVIS_POSTIZ_API_KEY", raising=False)
    db.init_db()


# ---- Parsing ----

def test_parse_homepage_cards():
    ideas = ideabrowser.parse_homepage(HOME_FIXTURE)
    by_slug = {i["slug"]: i for i in ideas}
    assert any(i["access_level"] == "public_today" for i in ideas)
    card = by_slug["ai-thing-for-teams-that-saves-meetings"]
    assert card["title"] == "AI Thing for Teams That Saves Meetings"
    assert card["ib_index"] == 6.5
    assert card["arr_range"] == "$300K-$600K ARR"
    assert card["downloads_text"] == "33K/mo"
    assert card["category"] == "B2B · SaaS"
    assert card["url"].startswith("https://www.ideabrowser.com/idea/")


def test_parse_detail_sections():
    details = ideabrowser.parse_detail(DETAIL_FIXTURE)
    assert details["ib_index"] == 6.5
    assert details["arr_range"] == "$300K-$600K ARR"
    assert details["first_revenue"] == "30-60 days"
    assert details["difficulty"] == "Moderate"
    assert details["pain_score"] == 8
    assert details["pricing"] == "$19/mo"
    assert "Technical" in details["demands"] and "Content" in details["demands"]
    assert "decisions" in details["pitch"]
    assert details["access_level"] == "public_detail"


def test_fetch_refuses_non_ideabrowser_urls():
    with pytest.raises(ideabrowser.IdeaHuntError, match="Refusing"):
        ideabrowser._fetch_html("https://example.com/idea/x")


# ---- Verdict mapping ----

def test_verdict_mapping_and_pursuit_bar():
    idea = {"title": "AI Thing for Teams That Saves Meetings", "category": "B2B · SaaS",
            "arr_range": "$2M-$3M ARR", "downloads_text": "162K/mo"}
    details = {"arr_range": "$2M-$3M ARR", "first_revenue": "30-60 days",
               "pain_score": 8, "downloads_text": "162K/mo",
               "demands": "Technical Content", "category": "B2B · SaaS",
               "pitch": "A real product with real demand."}
    verdict = ideabrowser.verdict_for(idea, details)
    assert verdict["scores"]["profit"] == 5
    assert verdict["scores"]["speed"] == 4
    assert verdict["scores"]["demand"] == 5
    assert verdict["pursue"] is True and verdict["red_flags"] == []
    flagged = ideabrowser.verdict_for(
        {"title": "Guaranteed income scheme for everyone"}, {})
    assert flagged["red_flags"] and flagged["pursue"] is False


# ---- Hunt / dedupe / daily ----

def test_hunt_stores_and_dedupes():
    opener = _opener_factory()
    first = ideabrowser.hunt(opener)
    assert first["fetched"] >= 3 and first["new"] >= 3
    second = ideabrowser.hunt(opener)
    assert second["new"] == 0  # deduped by slug
    listed = tools.execute_tool("ideabrowser_ideas_list", {})
    assert listed["ok"] is True and listed["data"]["count"] >= 3
    titles = [i["title"] for i in listed["data"]["ideas"]]
    assert "AI Thing for Teams That Saves Meetings" in titles


def test_daily_hunt_runs_once_per_day():
    opener = _opener_factory()
    first = ideabrowser.daily_hunt(opener)
    assert first["skipped"] is False
    second = ideabrowser.daily_hunt(opener)
    assert second["skipped"] is True and "already hunted" in second["reason"]
    assert len(opener.calls) == 1  # exactly one homepage fetch


def test_shortlist_excludes_red_flagged():
    ideabrowser.hunt(_opener_factory())
    res = tools.execute_tool("ideabrowser_shortlist", {"limit": 5})
    assert res["ok"] is True
    titles = [s["title"] for s in res["data"]["shortlist"]]
    assert "Guaranteed Income Scheme for Everyone" not in titles


# ---- Promote: build + market plan into the Wealth Engine ----

def test_promote_creates_engine_opportunity_with_plan():
    opener = _opener_factory()
    ideabrowser.hunt(opener)
    out = ideabrowser.promote("ai-thing-for-teams-that-saves-meetings", opener)
    assert out["engine_opportunity_id"]
    assert out["build_plan"] and out["marketing_hooks"] is not None
    assert "honest_note" in out
    opps = wealthengine.list_opportunities(status="active")
    assert any(o["title"] == "AI Thing for Teams That Saves Meetings"
               for o in opps["opportunities"])
    # Detail page was fetched exactly once, only from ideabrowser.com:
    assert all(u.startswith("https://www.ideabrowser.com") for u in opener.calls)


def test_promote_refuses_red_flagged():
    opener = _opener_factory()
    ideabrowser.hunt(opener)
    with pytest.raises(ideabrowser.IdeaHuntError, match="Rejected"):
        ideabrowser.promote("guaranteed-income-scheme-for-everyone", opener)


# ---- Google export ----

def test_export_google_artifact_and_plain_steps(monkeypatch):
    ideabrowser.hunt(_opener_factory())
    monkeypatch.setattr(appsync, "google_status",
                        lambda: {"authorised": False, "detail": "not connected"})
    out = ideabrowser.export_google()
    assert out["ideas"] >= 3 and out["google_sheet_appended"] == 0
    assert os.path.exists(out["artifact"])
    assert any("connect_google" in s for s in out["steps"])
    gated = tools.execute_tool("idea_export_google", {})
    assert gated["ok"] is False and gated.get("approval_required") is True


def test_export_google_appends_when_configured(monkeypatch):
    ideabrowser.hunt(_opener_factory())
    monkeypatch.setattr(appsync, "google_status", lambda: {"authorised": True})
    (CONFIG.data_dir / "ideahunt_google.json").write_text(
        '{"spreadsheet_id": "sheet-123", "range": "A1"}')
    appended = {}

    def fake_append(sid, rng, rows):
        appended["sid"] = sid
        appended["rows"] = rows
        return {"updated_rows": len(rows)}

    monkeypatch.setattr(appsync, "gsheets_append", fake_append)
    approved = tools.execute_tool("idea_export_google", {}, approved=True)
    assert approved["ok"] is True
    assert approved["data"]["google_sheet_appended"] >= 3
    assert appended["sid"] == "sheet-123"


# ---- Surfaces + gating ----

def test_surface_and_gating():
    report = connectivity.connectivity_report()
    match = [s for s in report["surfaces"] if s["surface"] == "idea_hunter"]
    assert len(match) == 1
    for name in ("ideabrowser_ideas_list", "ideabrowser_shortlist"):
        assert tools.TOOLS[name]["approval"] is False, name
        assert governance.classify_tool(name, approval=False) == 1, name
    assert tools.TOOLS["ideabrowser_hunt"]["approval"] is False
    assert tools.TOOLS["idea_export_google"]["approval"] is True
    assert governance.classify_tool("idea_export_google", approval=True) == 3
