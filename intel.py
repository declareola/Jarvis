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


def build_dossier(investigation_id: str, product_type: str = "investigative_dossier",
                  title: str = "") -> dict[str, Any]:
    investigation = _require_investigation(investigation_id)
    if product_type not in PRODUCT_TYPES:
        raise IntelError(f"Unknown product type '{product_type}'. Known: {', '.join(PRODUCT_TYPES)}.")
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
        "unresolved_questions": [i["claim"] for i in data["unresolved"]],
        "strategic_implications": {"five_questions": list(FIVE_QUESTIONS)},
        "recommendations": ([investigation["next_steps"]] if investigation.get("next_steps") else
                            ["Analyst recommendations to be drafted from the findings above; nothing here is pre-decided."]),
        "further_investigation_requirements": gaps,
        "verification": {
            "status": investigation["verification_verdict"] or "not verified",
            "required_before_publication": True,
            "independence": "Verifier role must differ from investigator role (§11).",
        },
        "conflict_of_interest": investigation["conflict_of_interest"] or "None recorded.",
        "correction_history": [],
    }
    product = db.add_intel_product(
        title=dossier["title"], product_type=product_type, investigation_id=investigation_id,
        confidence=confidence["level"], summary=dossier["executive_summary"],
        conflict_of_interest=investigation["conflict_of_interest"])
    return {"product": product, "dossier": dossier, "gaps": gaps}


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
