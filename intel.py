"""JARVIS Strategic Intelligence Institute (JSII).

The permanent investigative-intelligence division described in
docs/JARVIS_Strategic_Investigative_Intelligence.pdf: six bureaus under a
Chief Intelligence Editor, a strict evidence protocol (seven evidence
classes, source-independence counting, contradiction evidence, calibrated
confidence), independent verification before publication, correction
history, an early-warning watchlist, and the Personal Strategic Advantage
Engine that turns intelligence into professional authority.

Boundaries are structural, not advisory: investigations may only target
public subjects (public figures, institutions, companies, proposals, laws,
policies, markets, topics) and lawful sources. There is no facility here to
break into accounts, bypass access restrictions, obtain private
communications, impersonate anyone, or secretly track individuals — the
subject-type gate refuses those requests outright, and the secret-content
gate keeps sensitive material out of the registers.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlparse

import db
from security import utc_iso


class IntelError(Exception):
    pass


BUREAUS: dict[str, dict[str, str]] = {
    "investigative": {
        "name": "Bureau of Investigative Intelligence",
        "remit": "People, institutions, organisations, public records and investigations.",
        "desks": "investigative journalists, forensic analysts, fact-checkers",
    },
    "policy": {
        "name": "Bureau of Policy and Governance",
        "remit": "Politics, public policy, legislation, institutions and governance.",
        "desks": "legal researchers, political analysts, policy analysts",
    },
    "economic_financial": {
        "name": "Bureau of Economic and Financial Intelligence",
        "remit": "Banking, finance, investments, macroeconomics and economic development.",
        "desks": "financial analysts, economic analysts",
    },
    "corporate_market": {
        "name": "Bureau of Corporate and Market Intelligence",
        "remit": "Businesses, competitors, markets, industries and commercial strategies.",
        "desks": "corporate analysts, procurement/tender researchers",
    },
    "geopolitical_foresight": {
        "name": "Bureau of Geopolitical and Strategic Foresight",
        "remit": "International developments, emerging risks, scenarios and opportunities.",
        "desks": "geopolitical analysts, strategic consultants",
    },
    "advisory_decision": {
        "name": "Bureau of Strategic Advisory and Decision Science",
        "remit": "Decision modelling, strategic recommendations, implementation and evaluation.",
        "desks": "strategic consultants, decision analysts",
    },
}

# Public, lawful subject types only. Anything else is refused at the door.
SUBJECT_TYPES = (
    "person_public", "institution", "company", "proposal", "law", "policy", "market", "topic",
)
SUBJECT_TO_BUREAU = {
    "person_public": "investigative",
    "institution": "investigative",
    "company": "corporate_market",
    "proposal": "policy",
    "law": "policy",
    "policy": "policy",
    "market": "corporate_market",
    "topic": "geopolitical_foresight",
}
SOURCE_PLAN: dict[str, list[str]] = {
    "person_public": [
        "Official appointment and gazette records", "Corporate registry directorships",
        "Court judgments and regulatory decisions naming the person",
        "Published speeches, interviews and statements (with dates)",
        "Verified qualifications from issuing institutions",
    ],
    "institution": [
        "Annual reports and audited financial statements", "Board/leadership records",
        "Regulator and auditor reports", "Procurement and contract awards",
        "Legislative oversight records and published controversies",
    ],
    "company": [
        "Corporate registry filings and ownership structure", "Published financial statements",
        "Regulatory disclosures and sanctions", "Competitor and market-share reporting",
        "Customer sentiment from public reviews",
    ],
    "proposal": [
        "The proposal document itself and its sponsor", "Evidence cited for the claimed problem",
        "Financial beneficiaries and cost bearers named in the record",
        "Independent assessments and alternatives considered",
    ],
    "law": [
        "The gazetted statutory text (primary)", "Bill passage history",
        "Regulator circulars and implementation guidance", "Court interpretation to date",
    ],
    "policy": [
        "Official policy documents and budgets", "Previous interventions and their evaluations",
        "Implementation-capacity evidence", "International experience from comparable jurisdictions",
    ],
    "market": [
        "Regulator and statistics-agency releases", "Company filings in the sector",
        "Trade and pricing data from public sources", "Independent analyst reporting",
    ],
    "topic": [
        "Primary documents from the relevant authorities", "Multiple independent reporting lines",
        "Academic and institutional research", "Historical records for context",
    ],
}

EVIDENCE_CLASSES = (
    "verified_fact", "corroborated_fact", "official_allegation", "third_party_allegation",
    "analytical_inference", "unverified", "unknown",
)
CLASS_LABELS = {
    "verified_fact": "Verified fact (reliable primary evidence)",
    "corroborated_fact": "Corroborated fact (independent confirmation)",
    "official_allegation": "Official allegation (identifiable authority)",
    "third_party_allegation": "Third-party allegation (external claim)",
    "analytical_inference": "Analytical inference (derived conclusion)",
    "unverified": "Unverified (further investigation required)",
    "unknown": "Unknown (insufficient evidence)",
}
STANCES = ("supports", "challenges", "contextual")
SOURCE_KINDS = (
    "primary_official", "primary_document", "secondary_reporting", "press_release",
    "academic", "social", "opinion", "other",
)
PRIMARY_KINDS = {"primary_official", "primary_document"}
RELIABILITY_LEVELS = ("high", "medium", "low", "unknown")
DEPTHS = ("rapid", "full", "forensic")
PRODUCT_TYPES = (
    "daily_intelligence_brief", "weekly_strategic_report", "investigative_dossier",
    "policy_intelligence_paper", "political_economy_report", "corporate_intelligence_report",
    "banking_intelligence_report", "market_opportunity_report", "regulatory_intelligence_alert",
    "competitive_intelligence_brief", "executive_decision_brief", "strategic_foresight_report",
    "investment_research_report", "public_interest_investigation", "development_report",
)
INVESTIGATION_STATUSES = (
    "assigned", "collecting", "analysing", "in_verification", "verified", "published", "closed",
)
BOUNDARY = (
    "Lawful-access boundary: public sources only. No breaking into accounts, no bypassing access "
    "restrictions, no private communications, no impersonation, no secret tracking of individuals. "
    "Investigations respect privacy, data-protection and defamation law; contested legal questions "
    "go to qualified counsel."
)
FIVE_QUESTIONS = (
    "What is happening?", "What evidence explains it?", "Why does it matter?",
    "What developments should we monitor?", "What actions or strategic options follow from the evidence?",
)


def _moment(now: datetime | None) -> datetime:
    return now or datetime.now(timezone.utc)


def _norm_claim(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", (text or "").lower())).strip()


def _group_of(item: dict[str, Any]) -> str:
    group = (item.get("independent_group") or "").strip().lower()
    if group:
        return group
    url = item.get("source_url") or ""
    if url:
        host = urlparse(url if "://" in url else f"https://{url}").netloc.lower()
        return host or url.lower()
    return (item.get("source_name") or "unsourced").strip().lower()


def route_bureau(subject_type: str) -> str:
    return SUBJECT_TO_BUREAU.get(subject_type, "investigative")


def _deliverables(depth: str) -> list[str]:
    base = [
        "Source register with reliability assessment (§12)",
        "Evidence ledger linking every conclusion to its source",
        "Contradiction search: evidence challenging the preliminary conclusion",
        "Chronology of events",
        "Confidence assessment (calibrated, §17.12)",
        "Unresolved questions and further-investigation requirements",
    ]
    if depth == "rapid":
        return ["Rapid brief answering the five strategic questions", *base[:3]]
    if depth == "forensic":
        return [
            "Full dossier with document-authenticity assessment",
            "Independent verification by a separate role (§11)",
            "Correction history maintained from first publication",
            *base,
        ]
    return ["Investigative dossier (full §12 anatomy)", *base]


def open_investigation(title: str, subject_type: str, subject_name: str = "", question: str = "",
                       depth: str = "full", bureau: str = "", impact: str = "standard",
                       priority: int = 3, investigator_role: str = "",
                       conflict_of_interest: str = "", deadline_at: str | None = None) -> dict[str, Any]:
    if subject_type not in SUBJECT_TYPES:
        raise IntelError(
            f"Subject type '{subject_type}' is not a lawful public subject. Allowed: "
            f"{', '.join(SUBJECT_TYPES)}. Private-individual tracking, account access and "
            "non-public records are outside the Institute's boundary.")
    if depth not in DEPTHS:
        raise IntelError(f"Depth must be one of: {', '.join(DEPTHS)}.")
    if impact not in ("standard", "high"):
        raise IntelError("Impact must be 'standard' or 'high'.")
    chosen_bureau = bureau or route_bureau(subject_type)
    if chosen_bureau not in BUREAUS:
        raise IntelError(f"Unknown bureau '{chosen_bureau}'. Known: {', '.join(BUREAUS)}.")
    investigation = db.add_investigation(
        title=title, bureau=chosen_bureau, subject_type=subject_type,
        subject_name=subject_name, question=question, depth=depth, impact=impact,
        priority=max(1, min(5, int(priority))), investigator_role=investigator_role,
        conflict_of_interest=conflict_of_interest, deadline_at=deadline_at)
    return {
        "investigation": investigation,
        "bureau": BUREAUS[chosen_bureau],
        "assignment": {
            "chief_intelligence_editor": "supervises evidence standards, independence and publication approval",
            "lead_desk": BUREAUS[chosen_bureau]["desks"],
            "independent_verification": "a separate role must verify before publication (§11)",
            "depth": depth,
            "deliverables": _deliverables(depth),
        },
        "lawful_source_plan": SOURCE_PLAN.get(subject_type, []),
        "evidence_requirements": [
            "Primary-source preference: legislation, official records, filings, court documents (§17.2)",
            "Source independence: corroboration needs ≥2 independent source families (§17.1)",
            "Contradiction search is mandatory for full/forensic depth (§17.3)",
            "Classify every item into the seven-class evidence protocol (§12)",
        ],
        "five_strategic_questions": list(FIVE_QUESTIONS),
        "boundary": BOUNDARY,
    }


def _require_investigation(investigation_id: str) -> dict[str, Any]:
    investigation = db.get_investigation(investigation_id)
    if not investigation:
        raise IntelError(f"Investigation {investigation_id} not found.")
    return investigation


def _claim_groups(items: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    groups: dict[str, dict[str, Any]] = {}
    for item in items:
        key = _norm_claim(item["claim"])
        entry = groups.setdefault(key, {
            "claim": item["claim"], "items": [], "groups": set(), "classes": set(), "ids": [],
        })
        entry["items"].append(item)
        entry["groups"].add(_group_of(item))
        entry["classes"].add(item["classification"])
        entry["ids"].append(item["id"])
    return groups


def ledger(investigation_id: str) -> dict[str, Any]:
    investigation = _require_investigation(investigation_id)
    items = db.list_evidence(investigation_id, limit=500)
    by_class = {c: 0 for c in EVIDENCE_CLASSES}
    by_stance = {s: 0 for s in STANCES}
    sourced = 0
    primary = 0
    groups = _claim_groups(items)
    for item in items:
        by_class[item["classification"]] = by_class.get(item["classification"], 0) + 1
        by_stance[item["stance"]] = by_stance.get(item["stance"], 0) + 1
        if item.get("source_name") or item.get("source_url"):
            sourced += 1
        if item.get("source_kind") in PRIMARY_KINDS:
            primary += 1
    findings = []
    single_group_claims = []
    for entry in groups.values():
        strong = entry["classes"] & {"verified_fact", "corroborated_fact"}
        if strong:
            findings.append({
                "claim": entry["claim"], "classes": sorted(entry["classes"]),
                "independent_groups": len(entry["groups"]), "groups": sorted(entry["groups"]),
                "corroborated": len(entry["groups"]) >= 2, "evidence_ids": entry["ids"],
            })
        elif len(entry["groups"]) < 2:
            single_group_claims.append({"claim": entry["claim"], "classes": sorted(entry["classes"]),
                                        "independent_groups": len(entry["groups"])})
    contradictions = [i for i in items if i["stance"] == "challenges"]
    all_groups = {_group_of(i) for i in items}
    return {
        "investigation_id": investigation_id,
        "title": investigation["title"],
        "status": investigation["status"],
        "evidence_total": len(items),
        "by_classification": by_class,
        "by_stance": by_stance,
        "sourced_items": sourced,
        "primary_source_items": primary,
        "primary_source_share": round(primary / len(items), 2) if items else 0.0,
        "independent_groups_total": len(all_groups),
        "findings": findings,
        "contradictions": contradictions,
        "single_group_claims": single_group_claims,
        "unresolved": [i for i in items if i["classification"] in {"unverified", "unknown"}],
        "note": ("Corroboration counts distinct independent source families per claim: ten "
                 "outlets repeating one press release are ONE group (§17.1). Claims are matched "
                 "on normalised text."),
    }


def assess_confidence(investigation_id: str) -> dict[str, Any]:
    investigation = _require_investigation(investigation_id)
    data = ledger(investigation_id)
    reasons: list[str] = []
    score = 0
    corroborated = [f for f in data["findings"] if f["corroborated"]]
    if corroborated:
        score += 2
        reasons.append(f"{len(corroborated)} finding(s) corroborated by ≥2 independent source families (+2).")
    if len(corroborated) >= 3:
        score += 1
        reasons.append("Three or more corroborated findings (+1).")
    if any("verified_fact" in f["classes"] for f in data["findings"]):
        score += 1
        reasons.append("At least one verified fact from reliable primary evidence (+1).")
    if data["primary_source_share"] >= 0.5 and data["evidence_total"] >= 3:
        score += 1
        reasons.append(f"Primary-source share {data['primary_source_share']:.0%} meets the ≥50% preference (+1).")
    if data["contradictions"]:
        score -= 1
        reasons.append(f"{len(data['contradictions'])} contradiction item(s) on record — conclusions must address them (−1).")
    weak = data["by_classification"]["unverified"] + data["by_classification"]["unknown"]
    if data["evidence_total"] and weak / data["evidence_total"] > 0.5:
        score -= 1
        reasons.append("More than half the ledger is unverified/unknown (−1).")
    if data["independent_groups_total"] <= 1 and data["evidence_total"] > 1:
        reasons.append("Only one independent source family overall — confidence is capped at medium (§17.1).")
    if data["evidence_total"] == 0:
        level = "unknown"
        reasons.append("No evidence collected yet.")
    elif score >= 4 and data["independent_groups_total"] >= 2:
        level = "high"
    elif score >= 2:
        level = "medium"
    else:
        level = "low"
    if data["evidence_total"] < 3 and level == "high":
        level = "medium"
        reasons.append("Fewer than three evidence items — capped at medium.")
    return {
        "investigation_id": investigation_id, "level": level, "score": score,
        "recorded_confidence": investigation["confidence"],
        "reasons": reasons,
        "note": "Calibration is deterministic from the ledger (corroboration, primary share, contradictions). JARVIS records uncertainty rather than presenting speculation as fact (§17.12).",
    }


def _assemble_dossier(investigation: dict[str, Any], product_type: str,
                      title: str) -> tuple[dict[str, Any], list[str]]:
    investigation_id = investigation["id"]
    data = ledger(investigation_id)
    items = db.list_evidence(investigation_id, limit=500)
    dated = sorted((i for i in items if i.get("event_at")), key=lambda i: i["event_at"])
    undated = [i for i in items if not i.get("event_at")]
    chronology = [
        {"event_at": i["event_at"], "claim": i["claim"], "classification": i["classification"],
         "source": i.get("source_name") or i.get("source_url") or ""}
        for i in dated
    ] + [
        {"event_at": None, "claim": i["claim"], "classification": i["classification"],
         "source": i.get("source_name") or i.get("source_url") or ""}
        for i in undated
    ]
    sources = db.list_intel_sources(limit=300)
    used_names = {(i.get("source_name") or "").lower() for i in items if i.get("source_name")}
    confidence = assess_confidence(investigation_id)
    gaps: list[str] = []
    if data["single_group_claims"]:
        gaps.append(f"{len(data['single_group_claims'])} claim(s) rest on a single source family — seek independent confirmation.")
    if data["primary_source_share"] < 0.34 and data["evidence_total"] >= 3:
        gaps.append("Primary-source share below one third — prefer official records and primary documents (§17.2).")
    if investigation["depth"] in {"full", "forensic"} and not data["contradictions"]:
        gaps.append("No contradiction evidence recorded yet — the §17.3 contradiction search is mandatory at this depth.")
    bureau = BUREAUS.get(investigation["bureau"], {})

    # --- Communication protocol structure (docs/COMMUNICATION_PROTOCOL.md) ---
    # Follow-up questions: only material gaps, derived from the ledger/gaps —
    # never asking for what the registers already hold (§4).
    follow_up_questions: list[str] = []
    for finding in data["findings"]:
        if not finding["corroborated"]:
            follow_up_questions.append(
                f"Can an independent second source family confirm: \"{finding['claim'][:90]}\"? "
                "It rests on one family, so it cannot yet be treated as corroborated.")
    for item in data["contradictions"][:2]:
        follow_up_questions.append(
            f"What evidence resolves this contradiction: \"{item['claim'][:90]}\" "
            f"({item.get('source_name') or 'unsourced'})?")
    for item in data["unresolved"][:3]:
        follow_up_questions.append(
            f"How should this be settled: \"{item['claim'][:90]}\" (currently {item['classification']})?")
    if investigation["impact"] == "high" and not (investigation.get("conflict_of_interest") or "").strip():
        follow_up_questions.append(
            "What conflict-of-interest disclosure should be recorded before verification? "
            "High-impact work requires it (§17.11).")
    if not investigation.get("verification_verdict"):
        follow_up_questions.append(
            "Who is assigned as independent verifier (a role other than the investigator)? "
            "Publication is blocked until then (§11).")
    follow_up_questions = follow_up_questions[:5]

    # Structured recommendations (§5): action / reason / expected outcome /
    # priority / owner / information required — derived from gaps and status.
    owner_default = investigation.get("investigator_role") or bureau.get("name", "bureau desk")
    recommendations: list[dict[str, Any]] = []
    if not investigation.get("verification_verdict"):
        recommendations.append({
            "action": "Complete independent verification by a role other than the investigator",
            "reason": "Publication standard (§11): current findings are unverified by an independent role.",
            "expected_outcome": "A pass / conditional / fail verdict with issues on record.",
            "priority": "immediate", "owner": "fact-checker / editor desk",
            "information_required": "Verifier role assignment."})
    if data["single_group_claims"]:
        recommendations.append({
            "action": f"Seek independent confirmation for {len(data['single_group_claims'])} single-family claim(s)",
            "reason": "Corroboration requires ≥2 independent source families (§17.1); these findings are single-source.",
            "expected_outcome": "Upgraded (or honestly downgraded) confidence on the affected claims.",
            "priority": "immediate", "owner": owner_default,
            "information_required": "A second independent family per claim, or acceptance of single-source limits."})
    if data["contradictions"]:
        recommendations.append({
            "action": "Address the contradiction evidence explicitly in the findings",
            "reason": "Open contradictions cap confidence (§17.12) and may change the conclusion.",
            "expected_outcome": "Findings that survive the strongest counter-evidence, or a revised conclusion.",
            "priority": "immediate", "owner": owner_default,
            "information_required": "Evidence resolving or outweighing the contradiction items."})
    if investigation["depth"] in {"full", "forensic"} and not data["contradictions"]:
        recommendations.append({
            "action": "Run the contradiction search",
            "reason": "Mandatory at full/forensic depth (§17.3): actively seek evidence against the preliminary conclusion.",
            "expected_outcome": "Either counter-evidence on record (tested) or a defensible 'none found' statement.",
            "priority": "immediate", "owner": owner_default,
            "information_required": "Searches targeted at the preliminary conclusion, not only at supporting sources."})
    if data["primary_source_share"] < 0.34 and data["evidence_total"] >= 3:
        recommendations.append({
            "action": "Replace secondary reporting with primary documents where findings rest on them",
            "reason": "Primary-source preference (§17.2); primary share is below one third.",
            "expected_outcome": "Findings traceable to official records, filings or original documents.",
            "priority": "medium", "owner": owner_default,
            "information_required": "Primary documents for the claims currently resting on reporting."})
    if data["unresolved"]:
        recommendations.append({
            "action": f"Resolve {len(data['unresolved'])} unverified/unknown item(s) before relying on them",
            "reason": "Unverified material cannot support findings; it caps confidence while unresolved.",
            "expected_outcome": "Each item classified with a real source, or explicitly carried as unknown.",
            "priority": "medium", "owner": owner_default,
            "information_required": f"Evidence for: \"{data['unresolved'][0]['claim'][:90]}\""})
    if investigation.get("next_steps"):
        recommendations.append({
            "action": investigation["next_steps"],
            "reason": "Recorded next step from the investigation register.",
            "expected_outcome": "Progress recorded against the investigation objective.",
            "priority": "medium", "owner": owner_default,
            "information_required": "None recorded."})
    _prio = {"immediate": 0, "medium": 1, "long_term": 2}
    recommendations = sorted(recommendations, key=lambda r: _prio.get(r["priority"], 9))[:6]

    what_why_how = {
        "what": {
            "happened": investigation["question"] or investigation["title"],
            "central_issue": investigation["question"] or investigation["title"],
            "established": [f["claim"] for f in data["findings"]],
            "affected": investigation.get("subject_name") or investigation["title"],
        },
        "why": {
            "explanation_evidence": [i["claim"] for i in items
                                     if i["classification"] in {"verified_fact", "corroborated_fact"}][:10],
            "consequences": {
                "financial": [i["claim"] for i in items if i.get("source_kind") in PRIMARY_KINDS][:5],
                "legal": [i["claim"] for i in items if i["source_kind"] == "primary_official"][:5],
                "stakeholder": [i["claim"] for i in items if i["classification"] == "analytical_inference"][:5],
            },
            "contradictions_open": len(data["contradictions"]),
        },
        "how": {
            "investigated": f"Depth: {investigation['depth']}; bureau: {bureau.get('name', investigation['bureau'])}; "
                            f"{data['evidence_total']} evidence item(s) across {data['independent_groups_total']} independent source families.",
            "verified": investigation["verification_verdict"] or "not yet independently verified",
            "conclusions_basis": (f"{len(data['findings'])} finding(s); confidence {confidence['level']} — "
                                  + "; ".join(confidence["reasons"][:3])),
            "next": "See structured recommendations and follow-up questions.",
        },
    }

    # Reporting standard (docs/REPORTING_STANDARD.md §B/§9): an explicit
    # judgement — conclusion, confidence basis, corroboration counts and
    # limitations in one place — plus a compact risk assessment derived
    # from the ledger's open items. Findings first; numbers explained.
    corroborated_count = sum(1 for f in data["findings"] if f.get("corroborated"))
    single_family = sum(1 for f in data["findings"] if f.get("independent_groups") == 1)
    judgement = (
        f"Confidence {confidence['level']} (score {confidence['score']}) — "
        f"{corroborated_count} of {len(data['findings'])} finding(s) corroborated across "
        f"{data['independent_groups_total']} independent source families from "
        f"{data['evidence_total']} evidence item(s); {len(data['contradictions'])} open "
        f"contradiction(s); verification: "
        f"{investigation['verification_verdict'] or 'not yet independently verified'}. "
        f"Limitations: {'; '.join(gaps[:2]) if gaps else 'no structural gaps flagged'}."
    )
    risk_assessment = {
        "open_contradictions": len(data["contradictions"]),
        "unresolved_items": len(data["unresolved"]),
        "single_family_findings": single_family,
        "impact": investigation.get("impact") or "standard",
        "note": ("Risk scales with open contradictions, unresolved items and single-family "
                 "findings; each follow-up question names what would close its gap."),
    }

    dossier = {
        "title": title or f"Dossier: {investigation['title']}",
        "investigation_id": investigation_id,
        "product_type": product_type,
        "bureau": bureau.get("name", investigation["bureau"]),
        "executive_summary": (
            f"Objective: {investigation['question'] or investigation['title']}. "
            f"Ledger: {data['evidence_total']} evidence item(s), {len(data['findings'])} finding(s), "
            f"{len(data['contradictions'])} contradiction item(s). Confidence: {confidence['level']}."
        ),
        "investigation_objective": investigation["question"] or investigation["title"],
        "scope_and_methodology": {
            "depth": investigation["depth"],
            "method": (
                "Lawful open sources only (§9); primary-source preference; independence counted by "
                "source family; contradiction search; calibrated confidence."
            ),
            "boundary": BOUNDARY,
        },
        "subjects_and_institutions": {
            "subject_type": investigation["subject_type"],
            "subject_name": investigation["subject_name"],
            "title": investigation["title"],
        },
        "source_register": [s for s in sources if (s["name"] or "").lower() in used_names] or
                            [{"note": "No registered sources match this ledger yet; register sources with register_intel_source."}],
        "evidence_by_classification": {
            CLASS_LABELS[c]: [i for i in items if i["classification"] == c] for c in EVIDENCE_CLASSES
        },
        "chronology": chronology,
        "findings": data["findings"],
        "contradictions": data["contradictions"],
        "financial_implications": {
            "prompt": "Assess from ledger evidence only; show figures, calculations and assumptions (§17.5).",
            "related_evidence": [i["claim"] for i in items if i.get("source_kind") in PRIMARY_KINDS][:10],
        },
        "legal_implications": {
            "prompt": "Distinguish statutory text from interpretation; contested questions go to qualified counsel.",
            "related_evidence": [i["claim"] for i in items if i["source_kind"] == "primary_official"][:10],
        },
        "stakeholder_implications": {
            "prompt": "Who benefits, who bears costs, which institutions are responsible — from evidence, not assumption.",
            "related_evidence": [i["claim"] for i in items if i["classification"] == "analytical_inference"][:10],
        },
        "alternative_explanations": [i["claim"] for i in data["contradictions"]] or
                                    ["None recorded — contradiction search outstanding (see gaps)."],
        "confidence_assessment": confidence,
        "judgement": judgement,
        "risk_assessment": risk_assessment,
        "unresolved_questions": [i["claim"] for i in data["unresolved"]],
        "strategic_implications": {"five_questions": list(FIVE_QUESTIONS)},
        "what_why_how": what_why_how,
        "follow_up_questions": follow_up_questions,
        "recommendations": recommendations,
        "further_investigation_requirements": gaps,
        "verification": {
            "status": investigation["verification_verdict"] or "not verified",
            "required_before_publication": True,
            "independence": "Verifier role must differ from investigator role (§11).",
        },
        "conflict_of_interest": investigation["conflict_of_interest"] or "None recorded.",
        "correction_history": [],
    }
    return dossier, gaps


def build_dossier(investigation_id: str, product_type: str = "investigative_dossier",
                  title: str = "") -> dict[str, Any]:
    investigation = _require_investigation(investigation_id)
    if product_type not in PRODUCT_TYPES:
        raise IntelError(f"Unknown product type '{product_type}'. Known: {', '.join(PRODUCT_TYPES)}.")
    dossier, gaps = _assemble_dossier(investigation, product_type, title)
    product = db.add_intel_product(
        title=dossier["title"], product_type=product_type, investigation_id=investigation_id,
        confidence=dossier["confidence_assessment"]["level"], summary=dossier["executive_summary"],
        conflict_of_interest=investigation["conflict_of_interest"])
    return {"product": product, "dossier": dossier, "gaps": gaps}


def _esc(value: Any) -> str:
    import html as _html

    return _html.escape(str(value if value is not None else ""))


def export_intel_product(product_id: str) -> dict[str, Any]:
    """Render a product (with its live evidence ledger) to a printable HTML
    file in the first approved folder and record body_path. HTML is used
    because no PDF library is bundled; it prints/saves cleanly to PDF from
    any browser, and the content is identical either way."""
    product = db.get_intel_product(product_id)
    if not product:
        raise IntelError(f"Intelligence product {product_id} not found.")
    from config import CONFIG

    if not CONFIG.approved_dirs:
        raise IntelError("No approved folder configured (JARVIS_APPROVED_DIRS) — exports have "
                         "nowhere safe to be written.")
    investigation = db.get_investigation(product["investigation_id"]) if product.get("investigation_id") else None
    if investigation:
        dossier, gaps = _assemble_dossier(investigation, product["product_type"], product["title"])
    else:
        dossier, gaps = {
            "title": product["title"], "product_type": product["product_type"],
            "executive_summary": product["summary"],
            "investigation_objective": "", "findings": [], "contradictions": [],
            "chronology": [], "unresolved_questions": [],
            "confidence_assessment": {"level": product["confidence"], "reasons": []},
            "conflict_of_interest": product["conflict_of_interest"] or "None recorded.",
            "evidence_by_classification": {},
        }, []
    confidence = dossier.get("confidence_assessment") or {}
    findings_html = "".join(
        f"<li><strong>{_esc(f['claim'])}</strong> — class {', '.join(_esc(c) for c in f['classes'])}, "
        f"independent groups: {f['independent_groups']}{' (corroborated)' if f['corroborated'] else ''}.</li>"
        for f in dossier.get("findings", [])) or "<li>None recorded.</li>"
    contradictions_html = "".join(
        f"<li>{_esc(c['claim'])} <em>({_esc(c['classification'])}, {_esc(c.get('source_name') or c.get('source_url') or 'unsourced')})</em></li>"
        for c in dossier.get("contradictions", [])) or "<li>None recorded.</li>"
    chronology_html = "".join(
        f"<li>{_esc(c['event_at'] or 'date unknown')} — {_esc(c['claim'])}</li>"
        for c in dossier.get("chronology", [])) or "<li>No dated events.</li>"
    unresolved_html = "".join(f"<li>{_esc(q)}</li>" for q in dossier.get("unresolved_questions", [])) or "<li>None.</li>"
    corrections = json.loads(product.get("correction_history") or "[]")
    corrections_html = "".join(
        f"<li>{_esc(c.get('at'))} — {_esc(c.get('correction'))} <em>({_esc(c.get('by_role') or 'editor')})</em></li>"
        for c in corrections if isinstance(c, dict)) or "<li>No corrections issued.</li>"
    www = dossier.get("what_why_how") or {}
    def _list_html(values: Any) -> str:
        vals = [v for v in (values or []) if v]
        return "".join(f"<li>{_esc(v)}</li>" for v in vals) or "<li>None recorded.</li>"
    findings_explained_html = "".join(
        "<li><strong>Establishes:</strong> " + _esc(f["claim"])
        + f"<br><strong>Why it matters:</strong> rests on {_esc(f['independent_groups'])} independent "
          f"source famil{'y' if f['independent_groups'] == 1 else 'ies'}"
        + (" — corroborated." if f["corroborated"] else " — not yet corroborated.")
        + "<br><strong>Limitations:</strong> " + _esc("Single-source; seek a second independent family before relying on it."
                                                      if not f["corroborated"] else "None structural; keep sources cited.")
        + "<br><strong>Action:</strong> " + _esc("May be relied on with sources cited." if f["corroborated"]
                                                  else "Independent confirmation required before reliance.")
        + "</li>"
        for f in dossier.get("findings", [])) or "<li>None recorded.</li>"
    followups_html = _list_html(dossier.get("follow_up_questions"))
    risk = dossier.get("risk_assessment") or {}
    risk_html = "".join(f"<li>{_esc(str(k).replace('_', ' ').title())}: {_esc(str(v))}</li>"
                        for k, v in risk.items() if k != "note") or "<li>None recorded.</li>"
    if risk.get("note"):
        risk_html += f"<li><em>{_esc(str(risk['note']))}</em></li>"
    recommendations_html = "".join(
        f"<li><strong>[{_esc(r.get('priority', 'medium'))}] {_esc(r.get('action', ''))}</strong>"
        f"<br>Reason: {_esc(r.get('reason', ''))}"
        f"<br>Expected outcome: {_esc(r.get('expected_outcome', ''))}"
        f"<br>Owner: {_esc(r.get('owner', '—'))} · Still required: {_esc(r.get('information_required', '—'))}</li>"
        for r in (dossier.get("recommendations") or []) if isinstance(r, dict)) or "<li>None recorded.</li>"
    html_doc = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>{_esc(dossier['title'])}</title>
<style>body{{font-family:Georgia,serif;max-width:820px;margin:40px auto;padding:0 20px;color:#1a1a1a;line-height:1.55}}
h1{{font-size:26px}} h2{{font-size:18px;border-bottom:1px solid #ccc;padding-bottom:4px;margin-top:28px}}
.meta{{color:#555;font-size:13px}} li{{margin:4px 0}} .box{{background:#f6f6f0;border:1px solid #ddd;padding:12px 16px}}</style>
</head><body>
<h1>{_esc(dossier['title'])}</h1>
<p class="meta">Product type: {_esc(dossier.get('product_type', ''))} · Status: {_esc(product['status'])} ·
Confidence: {_esc(confidence.get('level', product['confidence']))} · Exported {utc_iso()}</p>
<h2>Executive summary</h2><div class="box">{_esc(dossier.get('executive_summary', ''))}</div>
<h2>Investigation objective</h2><p>{_esc(dossier.get('investigation_objective') or '—')}</p>
<h2>Findings</h2><ul>{findings_html}</ul>
<h2>Contradictions</h2><ul>{contradictions_html}</ul>
<h2>Chronology</h2><ul>{chronology_html}</ul>
<h2>Risk assessment</h2><ul>{risk_html}</ul>
<h2>What, why and how</h2>
<p><strong>What happened / central issue:</strong> {_esc((www.get('what') or {}).get('happened') or '—')}<br>
<strong>Established:</strong> {_esc('; '.join((www.get('what') or {}).get('established') or [])) or '—'}<br>
<strong>Who or what is affected:</strong> {_esc((www.get('what') or {}).get('affected') or '—')}</p>
<p><strong>Why it matters — evidence for the explanation:</strong> {_esc('; '.join((www.get('why') or {}).get('explanation_evidence') or [])) or '—'}<br>
<strong>Contradictions open:</strong> {_esc((www.get('why') or {}).get('contradictions_open', 0))}</p>
<p><strong>How JARVIS investigated:</strong> {_esc((www.get('how') or {}).get('investigated') or '—')}<br>
<strong>How conclusions were reached:</strong> {_esc((www.get('how') or {}).get('conclusions_basis') or '—')}<br>
<strong>Verification status:</strong> {_esc((www.get('how') or {}).get('verified') or '—')}</p>
<h2>Findings explained — meaning, limits and action</h2><ul>{findings_explained_html}</ul>
<h2>Follow-up questions for Sir</h2><ul>{followups_html}</ul>
<h2>Recommendations</h2><ul>{recommendations_html}</ul>
<h2>Judgement</h2><p>{_esc(dossier.get('judgement') or '—')}</p>
<h2>Confidence assessment</h2><ul>{''.join(f"<li>{_esc(r)}</li>" for r in confidence.get('reasons', [])) or '<li>No reasons recorded.</li>'}</ul>
<h2>Unresolved questions</h2><ul>{unresolved_html}</ul>
<h2>Further investigation requirements</h2><ul>{''.join(f"<li>{_esc(g)}</li>" for g in gaps) or '<li>None flagged.</li>'}</ul>
<h2>Conflict of interest</h2><p>{_esc(dossier.get('conflict_of_interest') or 'None recorded.')}</p>
<h2>Correction history</h2><ul>{corrections_html}</ul>
<p class="meta">Evidence-before-conclusions protocol (§12): classifications and independence counts are
computed from the live ledger at export time. Public lawful sources only.</p>
</body></html>"""
    folder = CONFIG.approved_dirs[0] / "intel-exports"
    folder.mkdir(parents=True, exist_ok=True)
    safe_type = re.sub(r"[^a-z0-9_]+", "-", product["product_type"].lower())
    dest = folder / f"{safe_type}-{product['id']}.html"
    dest.write_text(html_doc, encoding="utf-8")
    updated = db.update_intel_product(product_id, {"body_path": str(dest)})
    return {"product": updated, "path": str(dest), "size": dest.stat().st_size,
            "format": "HTML (print/save to PDF from any browser)"}


def collect_evidence(investigation_id: str, query: str = "", limit: int = 5) -> dict[str, Any]:
    """Stage web-search hits into the ledger as UNVERIFIED items for human
    classification. Nothing collected here is treated as fact: every item
    needs a reviewer to classify it with its real source before it can
    support a finding. Fails plainly without a search provider."""
    investigation = _require_investigation(investigation_id)
    from config import CONFIG

    if not CONFIG.search_configured:
        raise IntelError(
            "Web search is not configured (set JARVIS_SEARXNG_URL or BRAVE_SEARCH_API_KEY), "
            "so evidence cannot be collected yet. Configure search, or add evidence manually "
            "with add_evidence.")
    import tools as tools_module

    effective_query = query or " ".join(
        part for part in (investigation.get("subject_name", ""), investigation.get("question", "")) if part).strip()
    if not effective_query:
        effective_query = investigation["title"]
    known_urls = {e["source_url"] for e in db.list_evidence(investigation_id, limit=500) if e.get("source_url")}
    result = tools_module._search_web({"query": effective_query})
    payload = result.get("data") or {}
    added: list[dict[str, Any]] = []
    warnings: list[str] = []
    for hit in (payload.get("results") or [])[:max(1, min(int(limit), 10))]:
        url = str(hit.get("url") or "")
        title = str(hit.get("title") or "").strip()
        if not title or (url and url in known_urls):
            continue
        snippet = str(hit.get("snippet") or "")
        try:
            stored = db.add_evidence_item(
                investigation_id=investigation_id, claim=title, classification="unverified",
                stance="contextual", source_name="", source_url=url,
                source_kind="secondary_reporting", reliability="unknown",
                independent_group="", excerpt=snippet[:500])
        except Exception as exc:  # noqa: BLE001 - one sensitive-looking hit must not lose the batch
            warnings.append(f"Hit '{title[:50]}' skipped ({exc.__class__.__name__}).")
            continue
        added.append(stored)
        if url:
            known_urls.add(url)
    warnings.extend(str(w) for w in (result.get("warnings") or []))
    return {
        "investigation_id": investigation_id, "query": effective_query,
        "found": len(added), "evidence": added, "warnings": warnings,
        "note": ("All collected items are staged as UNVERIFIED/contextual — classify each one "
                 "(add_evidence/update_evidence) with its real source kind and independence "
                 "group before it can support any finding."),
    }


def build_weekly_report() -> dict[str, Any]:
    """Compose this week's strategic intelligence digest as a draft product
    from live register figures (dashboard, verification backlog, watchlist)."""
    moment = datetime.now(timezone.utc)
    dash = institute_dashboard()
    watch = watchlist_scan(moment)
    lines = [
        f"Active investigations: {sum(dash['investigations_by_status'].get(s, 0) for s in ('assigned', 'collecting', 'analysing', 'in_verification'))} "
        f"across {sum(1 for b in dash['bureaus'].values() if b['active'])} bureau(s).",
        f"Verification backlog: {len(dash['verification_backlog'])} investigation(s) awaiting independent review.",
        f"Watch topics overdue for review: {len(watch['overdue'])}"
        + (": " + "; ".join(t["topic"] for t in watch["overdue"][:5]) if watch["overdue"] else "."),
        f"Evidence ledger: {dash['evidence_total']} item(s), primary-source share {dash['primary_source_share']:.0%}.",
        "Products pipeline: " + ", ".join(f"{s} {n}" for s, n in dash["products_by_status"].items() if n) + ".",
    ]
    title = f"Weekly Strategic Intelligence Report — {moment.date().isoformat()}"
    product = db.add_intel_product(
        title=title, product_type="weekly_strategic_report", investigation_id=None,
        confidence="unknown", summary=" ".join(lines))
    # Communication protocol (§4/§5): material questions + structured actions.
    follow_up_questions: list[str] = []
    for item in dash["verification_backlog"][:3]:
        follow_up_questions.append(
            f"Who verifies \"{item['title'][:70]}\" independently? Its publication is blocked until then (§11).")
    for topic in watch["overdue"][:2]:
        follow_up_questions.append(
            f"Has anything changed on \"{topic['topic'][:70]}\"? Its early-warning review is overdue.")
    weekly_recommendations: list[dict[str, Any]] = []
    if dash["verification_backlog"]:
        weekly_recommendations.append({
            "action": f"Clear the verification backlog ({len(dash['verification_backlog'])} investigation(s))",
            "reason": "Independent verification gates publication (§11); backlog stalls finished work.",
            "expected_outcome": "Backlog items pass/conditional/fail with issues on record.",
            "priority": "immediate", "owner": "fact-checker / editor desk",
            "information_required": "Verifier role assignments."})
    if watch["overdue"]:
        weekly_recommendations.append({
            "action": f"Review {len(watch['overdue'])} overdue watch topic(s)",
            "reason": "Early-warning indicators go stale; overdue reviews hide emerging risk (§10).",
            "expected_outcome": "Each topic reviewed, re-dated or closed with reasons.",
            "priority": "immediate", "owner": "Bureau of Geopolitical and Strategic Foresight",
            "information_required": "Current source checks per topic."})
    if dash["products_by_status"].get("verified"):
        weekly_recommendations.append({
            "action": f"Publish {dash['products_by_status']['verified']} verified product(s) awaiting approval",
            "reason": "Verified work should reach its audience while it is still timely.",
            "expected_outcome": "Products published with correction history intact.",
            "priority": "medium", "owner": "Chief Intelligence Editor",
            "information_required": "Sir's publication approval per product."})
    # Reporting standard: an explicit weekly judgement before the detail.
    judgement = (
        f"Verification backlog {len(dash['verification_backlog'])}; overdue watch topics "
        f"{len(watch['overdue'])}; evidence ledger {dash['evidence_total']} item(s) at "
        f"{dash['primary_source_share']:.0%} primary-source share; products pipeline: "
        + (", ".join(f"{s} {n}" for s, n in dash["products_by_status"].items() if n) or "empty") + ". "
        + ("Material gaps outstanding — see follow-up questions." if follow_up_questions
           else "No material gaps outstanding this week."))
    return {"product": product, "lines": lines, "judgement": judgement,
            "follow_up_questions": follow_up_questions[:5],
            "recommendations": weekly_recommendations,
            "note": "Draft digest counted live from the registers; JARVIS expands it with analysis in chat. Publish requires the normal verification path for any investigation-backed claims."}


def maybe_weekly_intel_report(now: datetime | None = None) -> dict[str, Any] | None:
    """Scheduler hook (mirrors the learning review): at most one weekly
    strategic report per 6 days, tracked by the products themselves."""
    moment = _moment(now)
    for product in db.list_intel_products(product_type="weekly_strategic_report", limit=100):
        try:
            created = db.parse_utc(product["created_at"])
        except Exception:  # noqa: BLE001
            continue
        if moment - created < timedelta(days=6):
            return None
    report = build_weekly_report()
    return {"product_id": report["product"]["id"], "title": report["product"]["title"]}


def verify_investigation(investigation_id: str, verifier_role: str, notes: str = "") -> dict[str, Any]:
    investigation = _require_investigation(investigation_id)
    if not verifier_role.strip():
        raise IntelError("Independent verification requires a verifier role (e.g. 'fact-checker', 'legal desk').")
    investigator = (investigation.get("investigator_role") or "").strip().lower()
    if investigator and verifier_role.strip().lower() == investigator:
        raise IntelError(
            "Independent verification (§11): the verifier must differ from the investigator. "
            "Assign a fact-checker, legal desk or editor role to verify.")
    data = ledger(investigation_id)
    confidence = assess_confidence(investigation_id)
    issues: list[str] = []
    if data["evidence_total"] == 0:
        issues.append("Ledger is empty — nothing to verify.")
    untraced = [i for i in db.list_evidence(investigation_id, limit=500)
                if i["classification"] in {"verified_fact", "corroborated_fact"}
                and not (i.get("source_name") or i.get("source_url"))]
    if untraced:
        issues.append(f"{len(untraced)} finding item(s) lack a traceable source (name/URL required).")
    if not any(f["corroborated"] for f in data["findings"]):
        issues.append("No finding is corroborated by ≥2 independent families — treat conclusions as single-source.")
    if data["contradictions"] and confidence["level"] == "high":
        issues.append("Contradictions on record while confidence is 'high' — recalibrate before publication.")
    if investigation["impact"] == "high" and not (investigation.get("conflict_of_interest") or "").strip():
        issues.append("High-impact investigation without a conflict-of-interest disclosure (§17.11).")
    if issues and (data["evidence_total"] == 0 or untraced):
        verdict = "fail"
    elif issues:
        verdict = "conditional"
    else:
        verdict = "pass"
    new_status = "verified" if verdict in {"pass", "conditional"} else "analysing"
    db.update_investigation(investigation_id, {
        "status": new_status, "verifier_role": verifier_role.strip(),
        "verification_verdict": verdict, "verification_notes": notes,
        "confidence": confidence["level"],
    })
    if verdict in {"pass", "conditional"}:
        for product in db.list_intel_products(limit=300):
            if product.get("investigation_id") == investigation_id and product["status"] in {"draft", "in_verification"}:
                db.update_intel_product(product["id"], {"status": "verified"})
    return {
        "investigation_id": investigation_id, "verdict": verdict,
        "verifier_role": verifier_role.strip(), "issues": issues,
        "confidence": confidence["level"],
        "status_after": new_status,
        "note": ("Verification is independent of the original investigation team; repetition of one "
                 "source by many outlets is not corroboration (§11, §17.1)."),
    }


def publish_product(product_id: str) -> dict[str, Any]:
    product = db.get_intel_product(product_id)
    if not product:
        raise IntelError(f"Intelligence product {product_id} not found.")
    if product["status"] != "verified":
        raise IntelError(
            f"Product is '{product['status']}'; only independently verified products may be "
            "published (§11). Run verify_investigation first.")
    published_at = utc_iso()
    updated = db.update_intel_product(product_id, {"status": "published", "published_at": published_at})
    inv_id = product.get("investigation_id")
    if inv_id and db.get_investigation(inv_id):
        db.update_investigation(inv_id, {"status": "published"})
    return {"product": updated, "published_at": published_at}


def correct_product(product_id: str, correction: str, corrected_by_role: str = "") -> dict[str, Any]:
    product = db.get_intel_product(product_id)
    if not product:
        raise IntelError(f"Intelligence product {product_id} not found.")
    if not correction.strip():
        raise IntelError("A correction note is required (§17.10).")
    try:
        history = json.loads(product.get("correction_history") or "[]")
        if not isinstance(history, list):
            history = []
    except (TypeError, ValueError):
        history = []
    history.append({"at": utc_iso(), "correction": correction.strip(),
                    "by_role": corrected_by_role.strip()})
    fields: dict[str, Any] = {"correction_history": json.dumps(history)}
    if product["status"] == "published":
        fields["status"] = "corrected"
    return {"product": db.update_intel_product(product_id, fields), "corrections": len(history)}


def watchlist_scan(now: datetime | None = None, within_days: int = 7) -> dict[str, Any]:
    moment = _moment(now)
    overdue: list[dict[str, Any]] = []
    due_soon: list[dict[str, Any]] = []
    for topic in db.list_watch_topics(status="monitoring", limit=300):
        if not topic.get("review_due_at"):
            continue
        due = db.parse_utc(topic["review_due_at"])
        entry = {**topic, "days_until_review": (due.date() - moment.date()).days}
        if due < moment:
            overdue.append(entry)
        elif due <= moment + timedelta(days=within_days):
            due_soon.append(entry)
    return {"overdue": overdue, "due_within_days": due_soon, "within_days": within_days,
            "monitoring_total": len(db.list_watch_topics(status="monitoring", limit=300))}


def advantage_report() -> dict[str, Any]:
    positions = db.list_advantage_positions(limit=300)
    by_area: dict[str, Any] = {}
    for area in ("professional", "intellectual", "commercial"):
        rows = [p for p in positions if p["area"] == area]
        by_area[area] = {
            "total": len(rows),
            "published": sum(1 for p in rows if p["status"] == "published"),
            "established": sum(1 for p in rows if p["status"] == "established"),
            "developing": sum(1 for p in rows if p["status"] == "developing"),
        }
    gaps = [f"No published/established {area} positioning yet — §13 positions authority before commercial offers."
            for area, stats in by_area.items() if stats["published"] + stats["established"] == 0]
    open_opps = [o for o in db.list_opportunities(limit=300)
                 if o["status"] not in {"won", "lost", "dismissed"}]
    return {
        "by_area": by_area,
        "gaps": gaps,
        "open_opportunities": len(open_opps),
        "positions_total": len(positions),
        "note": ("The advantage engine converts intelligence into professional authority, authority "
                 "into trusted relationships, and relationships into legitimate commercial "
                 "opportunities (§13). Opportunities remain Sir's to pursue — nothing is contacted "
                 "or submitted automatically."),
    }


def institute_dashboard() -> dict[str, Any]:
    investigations = db.list_investigations(limit=500)
    products = db.list_intel_products(limit=500)
    evidence = db.list_evidence(limit=1000)
    by_status: dict[str, int] = {}
    by_bureau: dict[str, int] = {}
    for inv in investigations:
        by_status[inv["status"]] = by_status.get(inv["status"], 0) + 1
        by_bureau[inv["bureau"]] = by_bureau.get(inv["bureau"], 0) + 1
    backlog = [i for i in investigations
               if i["status"] == "in_verification" or i["verification_verdict"] == "fail"]
    watch = watchlist_scan()
    primary = sum(1 for e in evidence if e["source_kind"] in PRIMARY_KINDS)
    return {
        "bureaus": {k: {"name": v["name"], "active": by_bureau.get(k, 0)} for k, v in BUREAUS.items()},
        "investigations_by_status": by_status,
        "verification_backlog": backlog,
        "products_by_status": {s: sum(1 for p in products if p["status"] == s)
                               for s in ("draft", "in_verification", "verified", "published", "corrected")},
        "evidence_total": len(evidence),
        "primary_source_share": round(primary / len(evidence), 2) if evidence else 0.0,
        "watch_overdue": watch["overdue"],
        "watch_due_7d": watch["due_within_days"],
        "advantage": advantage_report()["by_area"],
        "note": "All figures are counted live from the Institute registers (§15) — no invented performance numbers.",
    }
