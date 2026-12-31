"""Strategic Intelligence Institute (JSII): bureau routing, lawful-subject
gate, evidence ledger with source-independence counting, calibrated
confidence, dossier anatomy (§12), independent verification and the
publication gate (§11), correction history (§17.10), watchlist foresight,
the Personal Strategic Advantage Engine (§13), proactive/briefing
integration and the /api/intel surface."""

from __future__ import annotations

from datetime import timedelta

import briefing
import db
import intel
import proactive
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


def _iso(days=0):
    return utc_iso()


def _open(**kw):
    args = {"title": "Central bank circular 2026", "subject_type": "law",
            "subject_name": "CBN circular", "question": "What does the new circular require of banks?"}
    args.update(kw)
    result = execute_tool("open_investigation", args)
    assert result["ok"] is True, result
    return result["data"]


def _evidence(inv_id, claim, classification="verified_fact", group="gazette", kind="primary_official",
              stance="supports", source_name="Official Gazette", **kw):
    result = execute_tool("add_evidence", {
        "investigation_id": inv_id, "claim": claim, "classification": classification,
        "stance": stance, "source_name": source_name, "source_kind": kind,
        "independent_group": group, **kw})
    assert result["ok"] is True, result
    return result["data"]["evidence"]


# ---- Assignment & boundaries ----

def test_open_investigation_routing_and_scaffold(jarvis_env):
    data = _open()
    inv = data["investigation"]
    assert inv["bureau"] == "policy"  # law → Policy and Governance
    assert inv["status"] == "assigned"
    assert data["bureau"]["name"] == "Bureau of Policy and Governance"
    assert data["lawful_source_plan"]
    assert len(data["five_strategic_questions"]) == 5
    assert "Lawful-access boundary" in data["boundary"]
    assert any("independence" in r.lower() for r in data["evidence_requirements"])

    company = _open(title="Rival fintech", subject_type="company", subject_name="RivalFin")
    assert company["investigation"]["bureau"] == "corporate_market"
    person = _open(title="Minister profile", subject_type="person_public", subject_name="A Minister")
    assert person["investigation"]["bureau"] == "investigative"
    topic = _open(title="Oil price shock", subject_type="topic", subject_name="Oil markets")
    assert topic["investigation"]["bureau"] == "geopolitical_foresight"


def test_private_subject_and_bad_depth_refused(jarvis_env):
    sneaky = execute_tool("open_investigation", {
        "title": "Track my neighbour", "subject_type": "private_individual"})
    assert sneaky["ok"] is False
    assert "not a lawful public subject" in sneaky["error"]
    bad_depth = execute_tool("open_investigation", {
        "title": "X", "subject_type": "topic", "depth": "maximum"})
    assert bad_depth["ok"] is False
    assert db.list_investigations() == []


# ---- Evidence ledger & independence ----

def test_ledger_independence_counting(jarvis_env):
    inv = _open()["investigation"]
    _evidence(inv["id"], "Banks must raise minimum capital to NGN 500bn",
              group="pr-wire", kind="press_release", source_name="Wire story")
    _evidence(inv["id"], "Banks must raise minimum capital to NGN 500bn",
              group="pr-wire", kind="press_release", source_name="Another outlet repeating it")
    ledger = intel.ledger(inv["id"])
    finding = next(f for f in ledger["findings"] if "capital" in f["claim"].lower())
    # Ten outlets repeating one release are ONE independent family (§17.1).
    assert finding["independent_groups"] == 1 and finding["corroborated"] is False

    _evidence(inv["id"], "Banks must raise minimum capital to NGN 500bn")
    ledger = intel.ledger(inv["id"])
    finding = next(f for f in ledger["findings"] if "capital" in f["claim"].lower())
    assert finding["independent_groups"] == 2 and finding["corroborated"] is True
    assert ledger["by_classification"]["verified_fact"] == 3
    assert ledger["primary_source_share"] == 0.33


def test_ledger_unknown_investigation_plain_failure(jarvis_env):
    result = execute_tool("investigation_ledger", {"id": "missing-id"})
    assert result["ok"] is False and "not found" in result["error"]


# ---- Confidence calibration ----

def test_confidence_capped_for_single_family(jarvis_env):
    inv = _open()["investigation"]
    for n in range(3):
        _evidence(inv["id"], f"Claim number {n} about the circular", group="only-wire",
                  kind="primary_document", source_name="Wire")
    assessed = intel.assess_confidence(inv["id"])
    assert assessed["level"] != "high"  # one family can never be 'high' (§17.1)
    assert any("capped at medium" in r for r in assessed["reasons"])


def test_confidence_high_requires_corroboration(jarvis_env):
    inv = _open()["investigation"]
    for n in range(3):
        _evidence(inv["id"], f"Requirement {n} applies to all commercial banks")
        _evidence(inv["id"], f"Requirement {n} applies to all commercial banks",
                  group="regulator-site", source_name="Regulator website")
    assessed = intel.assess_confidence(inv["id"])
    assert assessed["level"] == "high", assessed

    empty = _open(title="Fresh file", subject_type="topic")["investigation"]
    assert intel.assess_confidence(empty["id"])["level"] == "unknown"


# ---- Dossier anatomy (§12) ----

def test_dossier_anatomy_and_gaps(jarvis_env):
    inv = _open(depth="full")["investigation"]
    _evidence(inv["id"], "Compliance deadline is 90 days from gazetting")
    _evidence(inv["id"], "Industry group disputes the deadline is workable",
              classification="third_party_allegation", stance="challenges",
              group="industry-association", kind="secondary_reporting",
              source_name="Industry association statement")
    result = execute_tool("build_dossier", {"id": inv["id"]})
    assert result["ok"] is True, result
    dossier = result["data"]["dossier"]
    for section in ("executive_summary", "investigation_objective", "scope_and_methodology",
                    "subjects_and_institutions", "source_register", "evidence_by_classification",
                    "chronology", "findings", "contradictions", "financial_implications",
                    "legal_implications", "stakeholder_implications", "alternative_explanations",
                    "confidence_assessment", "unresolved_questions", "strategic_implications",
                    "recommendations", "further_investigation_requirements"):
        assert section in dossier, section
    assert dossier["findings"] and dossier["contradictions"]
    product = result["data"]["product"]
    assert product["status"] == "draft" and product["investigation_id"] == inv["id"]
    # Contradiction evidence exists here, so no contradiction-search gap.
    assert not any("contradiction search" in g.lower() for g in result["data"]["gaps"])


def test_dossier_flags_missing_contradiction_search(jarvis_env):
    inv = _open(depth="forensic", title="Deep file")["investigation"]
    _evidence(inv["id"], "The award was published in the gazette")
    result = execute_tool("build_dossier", {"id": inv["id"]})
    assert any("contradiction" in g.lower() for g in result["data"]["gaps"])


# ---- Verification & publication gate (§11) ----

def test_verification_independence_and_publish_flow(jarvis_env):
    inv = _open(investigator_role="investigative journalist")["investigation"]
    _evidence(inv["id"], "Banks must publish audited liquidity ratios quarterly")
    _evidence(inv["id"], "Banks must publish audited liquidity ratios quarterly",
              group="parliament-record", source_name="Parliament record")
    _evidence(inv["id"], "Quarterly reporting starts next quarter")
    dossier = execute_tool("build_dossier", {"id": inv["id"]})["data"]
    product = dossier["product"]

    # Publishing an unverified draft fails plainly, even after approval.
    refused = _approve(execute_tool("publish_intel_product", {"id": product["id"]}))
    assert refused["ok"] is False and "independently verified" in refused["error"]

    # The investigator cannot verify their own work (§11).
    same = execute_tool("verify_investigation", {
        "id": inv["id"], "verifier_role": "investigative journalist"})
    assert same["ok"] is False and "differ from the investigator" in same["error"]

    verdict = execute_tool("verify_investigation", {
        "id": inv["id"], "verifier_role": "fact-checker"})
    assert verdict["ok"] is True and verdict["data"]["verdict"] == "pass", verdict
    assert db.get_investigation(inv["id"])["status"] == "verified"
    assert db.get_intel_product(product["id"])["status"] == "verified"

    published = _approve(execute_tool("publish_intel_product", {"id": product["id"]}))
    assert published["ok"] is True, published
    assert db.get_intel_product(product["id"])["status"] == "published"
    assert db.get_intel_product(product["id"])["published_at"]

    corrected = _approve(execute_tool("correct_intel_product", {
        "id": product["id"], "correction": "Effective date corrected from Q3 to Q4 per gazette corrigendum.",
        "corrected_by_role": "fact-checker"}))
    assert corrected["ok"] is True
    assert corrected["data"]["corrections"] == 1
    assert db.get_intel_product(product["id"])["status"] == "corrected"


def test_high_impact_requires_coi_disclosure(jarvis_env):
    inv = _open(impact="high", investigator_role="legal desk")["investigation"]
    _evidence(inv["id"], "The regulation takes effect immediately")
    verdict = execute_tool("verify_investigation", {"id": inv["id"], "verifier_role": "fact-checker"})
    assert verdict["data"]["verdict"] == "conditional"
    assert any("conflict-of-interest" in i for i in verdict["data"]["issues"])


# ---- Watchlist, advantage engine, source register ----

def test_watchlist_scan_and_advantage_report(jarvis_env):
    past = (db_parse_now() - timedelta(days=3)).isoformat()
    soon = (db_parse_now() + timedelta(days=2)).isoformat()
    db.add_watch_topic("New banking secrecy bill", bureau="policy",
                       why_it_matters="Affects deposit data handling", review_due_at=past)
    db.add_watch_topic("FX unification signals", bureau="economic_financial", review_due_at=soon)
    scan = intel.watchlist_scan()
    assert len(scan["overdue"]) == 1 and scan["overdue"][0]["topic"] == "New banking secrecy bill"
    assert len(scan["due_within_days"]) == 1

    report = intel.advantage_report()
    assert report["by_area"]["commercial"]["published"] == 0
    assert report["gaps"]
    recorded = execute_tool("record_advantage_position", {
        "area": "professional", "subject": "Nigerian banking regulation",
        "viewpoint": "Implementation lag, not drafting, is the binding constraint.",
        "status": "published"})
    assert recorded["ok"] is True
    report = intel.advantage_report()
    assert report["by_area"]["professional"]["published"] == 1


def db_parse_now():
    from datetime import datetime, timezone

    return datetime.now(timezone.utc)


def test_source_register_and_secret_refusal(jarvis_env):
    source = execute_tool("register_intel_source", {
        "name": "SRC-07 industry contact", "kind": "other", "confidential": True,
        "handling_notes": "Codename only; notes held offline by Sir.", "independence_group": "src07"})
    assert source["ok"] is True, source
    listed = execute_tool("list_intel_sources", {})
    assert listed["data"]["sources"][0]["confidential"] == 1

    bad = execute_tool("register_intel_source", {"name": "password is swordfish42"})
    assert bad["ok"] is False  # secret-looking material never enters the register


# ---- Proactive, briefing, dashboard, API ----

def test_intel_proactive_alerts_and_briefing(jarvis_env):
    inv = _open(title="Overdue probe", deadline_at=utc_iso(db_parse_now() - timedelta(days=1)))["investigation"]
    _evidence(inv["id"], "Something verifiable happened")
    alerts = proactive.collect_alerts()
    kinds = {a["kind"]: a for a in alerts}
    assert kinds["investigation_deadline"]["priority"] == "critical"
    assert "contradiction_search_missing" in kinds  # full depth, no challenges evidence

    data = briefing.build_briefing()
    intel_section = data["partner"]["intel"]
    assert intel_section["active_investigations"] >= 1

    dash = intel.institute_dashboard()
    assert dash["bureaus"]["policy"]["active"] >= 1
    assert dash["evidence_total"] >= 1


def test_intel_api(jarvis_env):
    with TestClient(app) as client:
        opened = client.post("/api/intel/investigations", headers=HEADERS, json={
            "title": "Port concession review", "subject_type": "institution",
            "subject_name": "Port Authority", "question": "Who benefits from the concession terms?"})
        assert opened.status_code == 200, opened.text
        inv = opened.json()["investigation"]
        assert inv["bureau"] == "investigative"

        added = client.post(f"/api/intel/investigations/{inv['id']}/evidence", headers=HEADERS, json={
            "claim": "Concession awarded without open tender", "classification": "official_allegation",
            "source_name": "Auditor-General report", "source_kind": "primary_official"})
        assert added.status_code == 200, added.text

        ledger_resp = client.get(f"/api/intel/investigations/{inv['id']}/ledger", headers=HEADERS)
        assert ledger_resp.json()["evidence_total"] == 1

        dossier = client.post(f"/api/intel/investigations/{inv['id']}/dossier", headers=HEADERS, json={})
        product_id = dossier.json()["product"]["id"]

        # Publication gates at the approval screen first (409 + pending approval)…
        publish = client.post(f"/api/intel/products/{product_id}/publish", headers=HEADERS)
        assert publish.status_code == 409
        pending = [a for a in db.pending_approvals() if a["tool"] == "publish_intel_product"]
        decision = client.post(f"/api/approvals/{pending[0]['id']}/decision",
                               headers=HEADERS, json={"approve": True})
        # …and approving still fails plainly: the product is not verified (§11).
        assert decision.json()["ok"] is False
        assert db.get_intel_product(product_id)["status"] == "draft"

        verified = client.post(f"/api/intel/investigations/{inv['id']}/verify", headers=HEADERS,
                               json={"verifier_role": "fact-checker"})
        assert verified.status_code == 200, verified.text
        publish2 = client.post(f"/api/intel/products/{product_id}/publish", headers=HEADERS)
        assert publish2.status_code == 409  # approval gate again — now approvable
        pending = [a for a in db.pending_approvals() if a["tool"] == "publish_intel_product"]
        decision2 = client.post(f"/api/approvals/{pending[-1]['id']}/decision",
                                headers=HEADERS, json={"approve": True})
        assert decision2.json()["ok"] is True
        assert db.get_intel_product(product_id)["status"] == "published"

        dash = client.get("/api/intel/dashboard", headers=HEADERS)
        assert dash.json()["products_by_status"]["published"] == 1

        denied = client.get("/api/intel/dashboard")
        assert denied.status_code == 401


# ---- Export, collection, weekly report ----

def test_export_intel_product_html(jarvis_env):
    inv = _open()["investigation"]
    _evidence(inv["id"], "Banks must publish audited liquidity ratios quarterly")
    _evidence(inv["id"], "Banks must publish audited liquidity ratios quarterly",
              group="parliament-record", source_name="Parliament record")
    product = execute_tool("build_dossier", {"id": inv["id"]})["data"]["product"]

    exported = _approve(execute_tool("export_intel_product", {"id": product["id"]}))
    assert exported["ok"] is True, exported
    path = exported["data"]["path"]
    assert path.endswith(".html") and "intel-exports" in path
    from pathlib import Path

    html = Path(path).read_text(encoding="utf-8")
    assert "Banks must publish audited liquidity ratios" in html
    assert "Confidence" in html and "Contradictions" in html
    assert "corroborated" in html  # two independent families
    assert db.get_intel_product(product["id"])["body_path"] == path

    missing = _approve(execute_tool("export_intel_product", {"id": "no-such-product"}))
    assert missing["ok"] is False


def test_collect_evidence_stages_unverified(jarvis_env, monkeypatch):
    import tools as tools_module
    from config import CONFIG

    inv = _open()["investigation"]
    # No search provider in the test env: plain failure, nothing staged.
    refused = execute_tool("collect_evidence", {"investigation_id": inv["id"]})
    assert refused["ok"] is False and "not configured" in refused["error"]
    assert db.list_evidence(inv["id"]) == []

    monkeypatch.setattr(CONFIG, "searxng_url", "http://searxng.test")
    monkeypatch.setattr(tools_module, "_search_web", lambda args: {
        "ok": True,
        "data": {"results": [
            {"title": "Central bank issues new circular", "url": "https://news.example/a",
             "snippet": "The circular raises capital requirements."},
            {"title": "Central bank issues new circular", "url": "https://news.example/a",
             "snippet": "duplicate URL must be skipped"},
        ]},
        "warnings": [],
    })
    collected = execute_tool("collect_evidence", {"investigation_id": inv["id"], "limit": 5})
    assert collected["ok"] is True, collected
    assert collected["data"]["found"] == 1
    item = collected["data"]["evidence"][0]
    assert item["classification"] == "unverified" and item["stance"] == "contextual"
    # Staged items never corroborate anything until a human classifies them.
    ledger_data = intel.ledger(inv["id"])
    assert ledger_data["findings"] == []


def test_weekly_intel_report_once_per_week(jarvis_env):
    first = intel.maybe_weekly_intel_report()
    assert first is not None and first["product_id"]
    assert intel.maybe_weekly_intel_report() is None  # same week: no duplicate
    manual = execute_tool("weekly_intel_report", {})
    assert manual["ok"] is True
    assert manual["data"]["product"]["product_type"] == "weekly_strategic_report"
    assert any("Verification backlog" in line for line in manual["data"]["lines"])


# ---- Communication protocol (§1-§8, docs/COMMUNICATION_PROTOCOL.md) ----

def test_communication_protocol_in_every_prompt(jarvis_env):
    from core_prompt import build_system_prompt
    from specialists import specialist_addendum

    general = build_system_prompt("what is happening with the tender?")
    assert "INVESTIGATIVE COMMUNICATION PROTOCOL" in general
    assert "What is happening? Why does it matter? How should we respond?" in general
    assert "Never present an inference as an established fact" in general
    assert "follow-up questions" in general
    # Even with the full charter toggled on, the protocol is appended.
    chartered = build_system_prompt("hello", include_full_charter=True)
    assert "INVESTIGATIVE COMMUNICATION PROTOCOL" in chartered
    # Specialist prompts carry the short reminder tail; general does not need it twice.
    assert "COMMUNICATION PROTOCOL REMINDER" in specialist_addendum("finance")
    assert "COMMUNICATION PROTOCOL REMINDER" not in specialist_addendum("general")


def test_dossier_protocol_structure(jarvis_env):
    inv = _open(investigator_role="legal researcher")["investigation"]
    _evidence(inv["id"], "Banks must raise minimum capital to NGN 500bn")
    _evidence(inv["id"], "Rumoured merger talks between two banks",
              classification="unverified", group="rumour-site", kind="secondary_reporting",
              source_name="Rumour site")
    result = execute_tool("build_dossier", {"id": inv["id"]})["data"]
    dossier = result["dossier"]

    www = dossier["what_why_how"]
    assert set(www) == {"what", "why", "how"}
    assert www["what"]["established"]  # the verified claim
    assert "independent" in www["how"]["investigated"].lower()
    assert www["how"]["verified"] == "not yet independently verified"

    questions = dossier["follow_up_questions"]
    assert any("second source family" in q for q in questions)
    assert any("independent verifier" in q for q in questions)
    assert len(questions) <= 5

    recs = dossier["recommendations"]
    assert recs and recs[0]["priority"] == "immediate"
    for rec in recs:
        assert {"action", "reason", "expected_outcome", "priority", "owner",
                "information_required"} <= set(rec)
    assert any("verification" in r["action"].lower() for r in recs)


def test_export_contains_protocol_sections(jarvis_env):
    inv = _open(investigator_role="legal researcher")["investigation"]
    _evidence(inv["id"], "Banks must raise minimum capital to NGN 500bn")
    product = execute_tool("build_dossier", {"id": inv["id"]})["data"]["product"]
    exported = _approve(execute_tool("export_intel_product", {"id": product["id"]}))
    assert exported["ok"] is True
    from pathlib import Path

    html = Path(exported["data"]["path"]).read_text(encoding="utf-8")
    for section in ("What, why and how", "Findings explained", "Follow-up questions for Sir",
                    "Recommendations", "Limitations"):
        assert section in html, section


def test_weekly_report_protocol_fields(jarvis_env):
    inv = _open(title="Backlog probe", investigator_role="legal researcher")["investigation"]
    db.update_investigation(inv["id"], {"status": "in_verification"})
    report = intel.build_weekly_report()
    assert any("verifies" in q for q in report["follow_up_questions"])
    assert report["recommendations"] and report["recommendations"][0]["priority"] == "immediate"


def test_briefing_recommended_actions(jarvis_env):
    db.add_commitment("Send the retainer today", "Ada", due_at=_iso(-1))
    data = briefing.build_briefing()
    actions = data["recommended_actions"]
    assert actions, "expected at least one structured recommendation"
    assert any("retainer" in a["action"].lower() and a["priority"] == "immediate" for a in actions)
    for action in actions:
        assert {"action", "reason", "priority", "owner", "information_required"} <= set(action)


# ---- Reporting standard (docs/REPORTING_STANDARD.md) ----

def test_reporting_standard_in_every_prompt(jarvis_env):
    from core_prompt import build_system_prompt
    from specialists import specialist_addendum

    general = build_system_prompt("what is happening with the tender?")
    assert "INTELLIGENCE REPORTING AND INVESTIGATIVE REASONING STANDARD" in general
    assert "successful API call, passing test" in general
    assert "findings" in general.lower()
    chartered = build_system_prompt("hello", include_full_charter=True)
    assert "INTELLIGENCE REPORTING AND INVESTIGATIVE REASONING STANDARD" in chartered
    assert "REPORTING STANDARD REMINDER" in specialist_addendum("finance")
    assert "REPORTING STANDARD REMINDER" not in specialist_addendum("general")


def test_dossier_judgement_risk_and_export_sections(jarvis_env):
    inv = _open(investigator_role="legal researcher")["investigation"]
    _evidence(inv["id"], "Banks must raise minimum capital to NGN 500bn")
    result = execute_tool("build_dossier", {"id": inv["id"]})["data"]
    dossier = result["dossier"]

    judgement = dossier["judgement"]
    assert "Confidence" in judgement and "corroborated" in judgement
    assert "Limitations" in judgement
    risk = dossier["risk_assessment"]
    assert risk["single_family_findings"] == 1
    assert risk["open_contradictions"] == 0
    assert "unresolved_items" in risk

    product = result["product"]
    exported = _approve(execute_tool("export_intel_product", {"id": product["id"]}))
    assert exported["ok"] is True
    from pathlib import Path

    html = Path(exported["data"]["path"]).read_text(encoding="utf-8")
    for section in ("<h2>Judgement</h2>", "<h2>Risk assessment</h2>", "<h2>Confidence assessment</h2>"):
        assert section in html, section


def test_weekly_report_judgement(jarvis_env):
    report = intel.build_weekly_report()
    assert report["judgement"]
    assert "backlog" in report["judgement"].lower()
    assert "primary-source share" in report["judgement"]


def test_briefing_decisions_for_sir(jarvis_env):
    db.add_expense("Servers", 300, "NGN", "expense", "operations", _iso(-5))
    db.add_budget("operations", 200, "monthly", "NGN")
    data = briefing.build_briefing()
    actions = data["recommended_actions"]
    budget_review = [a for a in actions if "operations budget" in a["action"].lower()]
    assert budget_review, "expected a structured budget-review recommendation"
    assert budget_review[0]["information_required"].startswith("Sir")
    assert any("operations budget" in d.lower() for d in data["decisions_for_sir"])
