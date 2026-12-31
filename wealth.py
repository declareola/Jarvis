"""BILLIONAIRE 2027 charter (Writing 2): opportunity radar, 100-point scoring,
four commercial gates, grant office, commercialisation of existing projects,
and the wealth command centre.

Hard rules from the charter, enforced in code:
- Every opportunity stays visible to the principal; nothing is submitted,
  sent, signed or paid without approval (tools are approval-gated in tools.py).
- Amounts are labelled verified/estimate/unknown — never invented.
- The billionaire currency (NGN 1bn vs USD 1bn) is NOT assumed; both are
  shown as unconfirmed scenarios until Sir confirms.
- A proposal is not a contract; a valuation is not liquid wealth.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any

import db

OPP_WEIGHTS = {
    "eligibility": 15,
    "market_demand": 15,
    "commercial_value": 15,
    "execution_probability": 15,
    "speed_to_revenue": 10,
    "capital_efficiency": 10,   # 10 = needs almost no capital; 0 = heavy capital
    "scalability": 10,
    "strategic_value": 5,
    "competitive_advantage": 5,
}

GATES = ["demand", "competence", "economics", "validation"]

RADAR_SOURCES = {
    "nigeria": [
        ("Bank of Industry", "https://www.boi.ng/"),
        ("BOI intervention programmes", "https://iprogrammes.boi.ng/"),
        ("NITDA", "https://nitda.gov.ng/"),
        ("FMCIDE", "https://fmcide.gov.ng/"),
        ("iDICE Startup Bridge", "https://idicestartupbridge.ng/"),
        ("SMEDAN", "https://smedan.gov.ng/"),
        ("Bureau of Public Enterprises", "https://www.bpe.gov.ng/"),
    ],
    "international": [
        "World Bank", "African Development Bank", "United Nations agencies",
        "European Union funding programmes", "UK/US development institutions",
        "International foundations", "Corporate innovation funds",
    ],
}

_RADAR_QUERIES = {
    "procurement": [
        "Nigeria government procurement IT services tender",
        "Bank of Industry intervention funding application Nigeria",
        "NITDA technology contract Nigeria",
    ],
    "grants": [
        "Nigeria innovation grant application 2027 technology",
        "Africa SME grant funding technology startup",
        "iDICE startup bridge funding Nigeria",
    ],
    "commercial": [
        "business intelligence consulting demand Nigeria enterprise",
        "AI implementation services SME Africa market",
    ],
    "partnership": [
        "technology partner Nigeria enterprise software partnership",
    ],
}

# Assignment A data — facts as supplied in the charter, each labelled.
PRINCIPAL_PROFILE = {
    "name": "Olabode Johnson Ilesanmi",
    "country": "Nigeria",
    "timezone": "Africa/Lagos",
    "education": [
        {"qualification": "BSc Computer Science", "institution": "Madonna University, Okija",
         "year": 2014, "class": "Second Class Upper"},
        {"qualification": "Data Analysis (3MTT)", "year": 2024},
        {"qualification": "Cisco Data Analytics Essentials", "year": 2024},
        {"qualification": "English for IT 1", "year": 2024},
    ],
    "employment_history_supplied": [
        {"role": "IT Manager", "organisation": "Always Petroleum & Energy Services",
         "from": "2020-08", "to": "present (per supplied history — verify current status)"},
        {"role": "IT Administrator", "organisation": "Motech Nigeria",
         "from": "2020-01", "to": "2020-07"},
    ],
    "businesses_confirmed": [
        {"name": "ITECH GROUPS NIGERIA",
         "status": "Sir's new business (Sir-confirmed). Pre-revenue at charter time; "
                   "all income/expenses are recorded in the business measurement "
                   "ledger (business_transactions) so 'how much has been made' is "
                   "provable from records, per currency."},
    ],
    "billionaire_target": {
        "amount": 1_000_000_000, "currency": "USD",
        "definition": "USD 1 billion supportable personal net worth",
        "confirmed_by": "Sir (chat instruction, Dec 2026)",
        "target_date": "2027-12-31",
    },
    "facts_requiring_confirmation": [
        "Current employment status and contractual constraints on outside work",
        "Verified starting net worth in NGN and USD (seed wealth positions with sources)",
        "Existing registered legal entities, IP registrations and bank accounts",
        "ITECH GROUPS NIGERIA registration/tax details as they are formalised",
    ],
}

# Assignment B seed: existing projects to commercialise (charter Part 3).
EXISTING_PROJECTS = [
    ("AfriScope AI", "AI research/intelligence product work in progress.",
     "Enterprises needing Africa market intelligence.", "C", 2),
    ("Decision Layer", "Decision-support product concept/development.",
     "Executives and SMEs needing structured decision support.", "C", 3),
    ("PAIOS", "Personal AI operating system (JARVIS itself).",
     "Professionals seeking a private AI chief-of-staff.", "C", 4),
    ("Enterprise / Strategic Intelligence Institute",
     "Strategic intelligence research capability (now JSII).",
     "Institutions needing investigative/strategic intelligence services.", "B", 1),
    ("Prime Time World (@prime_time_world)", "Media/content brand with audience.",
     "Sponsors and media buyers.", "B", 2),
    ("OLAR Couture", "Fashion label: Infinity Hour, AṣọKan, Àárọ̀ Dawn, Amọ̀ Wúrà collections.",
     "Fashion buyers, boutiques, export.", "A", 2),
    ("Publishing / IP", "Books: Bio-Harmonization: The Bureau Protocol; The Voice of Foolishness.",
     "Readers, publishers, institutional buyers.", "D", 3),
    ("IT / Technology Consulting",
     "Demonstrated IT management and administration experience.",
     "SMEs needing IT management, automation and BI.", "A", 1),
    ("ITECH GROUPS NIGERIA",
     "Sir's new business (Sir-confirmed); pre-revenue at charter time. "
     "Income/expenses tracked in the business measurement ledger.",
     "Business clients — first paying customers to validate.",
     "B", 1),
]

# Candidate service portfolio (charter §12) with competence class per the
# three-class model: demonstrated / developing / potential.
SERVICE_PORTFOLIO = [
    ("Business intelligence dashboards", "demonstrated",
     "SMEs and institutions drowning in raw data"),
    ("Executive reporting", "demonstrated",
     "Executives needing decision-ready reporting"),
    ("Data analytics consulting", "demonstrated",
     "Organisations needing analysis and insight"),
    ("IT operations consulting", "demonstrated",
     "SMEs without in-house IT leadership"),
    ("Business process automation", "developing",
     "SMEs with repetitive manual workflows"),
    ("AI implementation for SMEs", "developing",
     "SMEs wanting practical AI adoption"),
    ("Enterprise intelligence reports", "potential",
     "Institutions needing strategic intelligence products"),
    ("Technology strategy consulting", "developing",
     "Boards and founders planning technology investment"),
    ("Workflow optimisation", "developing",
     "Operations-heavy businesses"),
    ("Grant research and proposal development", "developing",
     "SMEs and nonprofits pursuing funding"),
    ("Digital transformation assessments", "potential",
     "Institutions beginning transformation programmes"),
    ("Custom decision-support solutions", "developing",
     "Organisations with complex recurring decisions"),
]

GRANT_STAGES = ["discovery", "eligibility", "application_strategy",
                "document_preparation", "budget_development", "review",
                "approval", "submission", "tracking"]

GRANT_DOCUMENTS = [
    "executive_summary", "organisation_profile", "applicant_biography",
    "problem_statement", "needs_assessment", "project_justification",
    "objectives", "theory_of_change", "implementation_plan",
    "work_breakdown_structure", "monitoring_evaluation_framework",
    "key_performance_indicators", "risk_register", "sustainability_strategy",
    "project_budget", "budget_justification", "governance_structure",
    "supporting_documentation", "cover_letter",
]

GRANT_INTEGRITY_RULES = [
    "Never fabricate registration, partnerships, awards, beneficiaries or financial records.",
    "Never inflate readiness or invent matching funds.",
    "Never misrepresent the applicant's legal form; if no suitable entity exists, "
    "recommend the correct lawful structure.",
    "Never pay an unofficial agent promising guaranteed approval.",
    "Submission happens only after explicit approval (Stage 7 -> 8).",
]


class WealthError(Exception):
    pass


def score_opportunity(scores: dict[str, Any]) -> dict[str, Any]:
    """Score an opportunity /100. Missing criteria score 0 and are named."""
    clean: dict[str, float] = {}
    missing: list[str] = []
    for key, weight in OPP_WEIGHTS.items():
        if key not in (scores or {}):
            missing.append(key)
            continue
        try:
            clean[key] = max(0.0, min(float(weight), float(scores[key])))
        except (TypeError, ValueError):
            missing.append(key)
    total = round(sum(clean.values()), 1)
    return {"scores": clean, "total": total, "max": sum(OPP_WEIGHTS.values()),
            "missing_criteria": missing,
            "explanation": ("capital_efficiency: 10 means almost no capital needed, "
                            "0 means heavy capital. A large funding amount alone does "
                            "not raise the score — eligibility and execution carry it.")}


def assess_gates(gates: dict[str, Any]) -> dict[str, Any]:
    """Four mandatory commercial gates: demand, competence, economics, validation."""
    result = {}
    for gate in GATES:
        value = str((gates or {}).get(gate, "unknown")).lower()
        result[gate] = value if value in ("pass", "fail") else "unknown"
    overall = ("fail" if "fail" in result.values()
               else "pass" if all(v == "pass" for v in result.values())
               else "incomplete")
    return {"gates": result, "overall": overall,
            "rule": "Do not recommend substantial development before validation passes."}


def classify_project(market_size: str = "unknown", paying_customers: str = "unknown",
                     scalability: str = "unknown", ip: str = "unknown",
                     recurring: str = "unknown") -> str:
    """Charter portfolio classes A-F from evidence words."""
    def has(text: str, *words: str) -> bool:
        return any(w in (text or "").lower() for w in words)

    if has(paying_customers, "yes", "paying", "customers") and has(scalability, "low"):
        return "A"
    if has(ip, "book", "copyright", "patent", "licence", "license") and has(scalability, "low"):
        return "D"
    if has(market_size, "large") and has(scalability, "high", "scalable"):
        return "C"
    if has(recurring, "yes", "retainer", "subscription") or has(paying_customers, "pipeline"):
        return "B"
    if has(market_size, "none", "no market") or has(paying_customers, "none"):
        return "F"
    return "unassessed"


def seed_charter_data() -> dict[str, Any]:
    """Idempotently seed existing-project assessments and the service portfolio."""
    existing_names = {a["project_name"] for a in db.list_commercialisation_assessments(limit=500)}
    seeded = 0
    for name, what, buyer, classification, priority in EXISTING_PROJECTS:
        if name in existing_names:
            continue
        db.add_commercialisation_assessment(
            project_name=name, what_exists=what, buyer=buyer,
            price_hypothesis="", price_label="unknown",
            delivery_route="To be validated with Sir (charter Assignment B).",
            first_customer_step="Identify first paying customer; validate demand before building.",
            classification=classification, priority=priority,
            notes="Seeded from Billionaire 2027 charter profile; Sir to confirm details and pricing.")
        seeded += 1
    return {"seeded_assessments": seeded,
            "total_assessments": len(db.list_commercialisation_assessments()),
            "service_portfolio": [
                {"service": s, "competence_class": c, "buyer_segment": b}
                for s, c, b in SERVICE_PORTFOLIO],
            "note": "Services are candidates to validate, not advertised offers."}


def set_target(amount: float | None, currency: str, target_date: str | None = "2027-12-31",
               confirmed: bool = False) -> dict[str, Any]:
    return db.set_wealth_target(amount, currency, target_date, confirmed)


def _positions_summary() -> dict[str, Any]:
    positions = db.list_wealth_positions(limit=500)
    assets = [p for p in positions if p["kind"] == "asset"]
    liabilities = [p for p in positions if p["kind"] == "liability"]
    def total(rows: list[dict[str, Any]], verified_only: bool) -> float:
        return sum(float(p["amount"]) for p in rows
                   if (p["verified"] == 1 or not verified_only) and float(p["amount"]) >= 0)
    return {
        "asset_count": len(assets), "liability_count": len(liabilities),
        "verified_net_worth_mixed_currencies": round(
            total(assets, True) - total(liabilities, True), 2),
        "all_recorded_net_worth_mixed_currencies": round(
            total(assets, False) - total(liabilities, False), 2),
        "warning": ("Currencies are summed as recorded (mixed currencies) — separate NGN and USD "
                    "positions before treating this as a true net worth."),
        "positions": positions,
    }


def business_performance(business_name: str) -> dict[str, Any]:
    """'How much has been made' — computed ONLY from recorded transactions,
    separately per currency (currencies are never summed together)."""
    rows = db.list_business_transactions(business_name=business_name, limit=2000)
    by_currency: dict[str, dict[str, Any]] = {}
    monthly: dict[tuple[str, str], dict[str, Any]] = {}
    for row in rows:
        currency = row.get("currency") or "(unspecified)"
        bucket = by_currency.setdefault(currency, {
            "currency": currency, "income": 0.0, "expenses": 0.0, "net": 0.0, "count": 0})
        amount = float(row.get("amount") or 0)
        if row["kind"] == "income":
            bucket["income"] += amount
        else:
            bucket["expenses"] += amount
        bucket["count"] += 1
        month = str(row.get("txn_date") or row.get("created_at") or "")[:7] or "unknown"
        mkey = (month, currency)
        mbucket = monthly.setdefault(mkey, {"month": month, "currency": currency,
                                            "income": 0.0, "expenses": 0.0, "net": 0.0})
        if row["kind"] == "income":
            mbucket["income"] += amount
        else:
            mbucket["expenses"] += amount
    for bucket in list(by_currency.values()) + list(monthly.values()):
        bucket["income"] = round(bucket["income"], 2)
        bucket["expenses"] = round(bucket["expenses"], 2)
        bucket["net"] = round(bucket["income"] - bucket["expenses"], 2)
    return {
        "business": business_name,
        "transaction_count": len(rows),
        "status": "recording" if rows else "no_transactions_recorded",
        "by_currency": sorted(by_currency.values(), key=lambda b: b["currency"]),
        "monthly": sorted(monthly.values(), key=lambda m: (m["month"], m["currency"])),
        "note": ("Measurement counts only transactions recorded in the ledger. "
                 "Record every payment in and out so the figure stays provable; "
                 "amounts are reported per currency and never summed across currencies."
                 if rows else
                 "Nothing recorded yet — this is the honest zero baseline. "
                 "Record the first transaction and measurement begins."),
    }


def measured_businesses() -> list[str]:
    """Businesses with a measurement presence (ITECH always tracked)."""
    names = {"ITECH GROUPS NIGERIA"}
    for row in db.list_business_transactions(limit=2000):
        if row.get("business_name"):
            names.add(row["business_name"])
    return sorted(names)


def wealth_command_centre() -> dict[str, Any]:
    """The five charter dashboards, computed only from recorded registers."""
    positions = _positions_summary()
    target = db.get_wealth_target()
    opportunities = db.list_wealth_opportunities(limit=500)
    by_status: dict[str, int] = {}
    for opp in opportunities:
        by_status[opp["status"]] = by_status.get(opp["status"], 0) + 1
    invoices = db.list_invoices(limit=500) if hasattr(db, "list_invoices") else []
    collected = sum(float(i.get("amount") or 0) for i in invoices
                    if str(i.get("status", "")).lower() in ("paid", "settled"))
    outstanding = sum(float(i.get("amount") or 0) for i in invoices
                      if str(i.get("status", "")).lower() not in ("paid", "settled", "cancelled"))
    gap = None
    if target and target.get("amount") and target.get("confirmed") == 1:
        gap = round(float(target["amount"]) - positions["verified_net_worth_mixed_currencies"], 2)
    return {
        "dashboard_1_wealth_position": {
            "verified_net_worth_mixed_currencies": positions["verified_net_worth_mixed_currencies"],
            "warning": positions["warning"],
            "positions": positions["positions"],
        },
        "dashboard_2_revenue": {
            "collected_from_invoices": collected,
            "outstanding_from_invoices": outstanding,
            "invoice_count": len(invoices),
            "businesses_measured": [business_performance(name)
                                    for name in measured_businesses()],
            "note": "Revenue is not profit; per-business net comes only from the "
                    "business transaction ledger (income minus recorded expenses, per currency).",
        },
        "dashboard_3_opportunities": {
            "total": len(opportunities), "by_status": by_status,
            "top_scored": opportunities[:5],
        },
        "dashboard_4_projects": {
            "assessments": db.list_commercialisation_assessments(),
        },
        "dashboard_5_wealth_target": {
            "target": target or {"status": "not_set",
                                 "note": "Sir to confirm NGN 1bn vs USD 1bn and the net-worth definition."},
            "gap_to_target": gap,
            "unconfirmed_scenarios": [
                {"definition": "NGN 1,000,000,000 net worth", "status": "unconfirmed"},
                {"definition": "USD 1,000,000,000 net worth", "status": "unconfirmed"},
            ],
        },
        "honesty_note": "Every figure comes from a recorded register; empty registers show as zero, "
                        "not as achievements.",
    }


def radar_scan(kind: str = "grants", queries: list[str] | None = None) -> dict[str, Any]:
    """Search official-source-indexed queries and stage scored opportunities."""
    from config import CONFIG

    if not CONFIG.search_configured:
        raise WealthError(
            "Web search is not configured (set JARVIS_SEARXNG_URL or BRAVE_SEARCH_API_KEY), "
            "so the opportunity radar cannot scan yet. Official sources to monitor manually: "
            + ", ".join(name for name, _ in RADAR_SOURCES["nigeria"]))
    import tools as tools_module

    search_queries = queries or _RADAR_QUERIES.get(kind, _RADAR_QUERIES["grants"])
    known_urls = {o["source_url"] for o in db.list_wealth_opportunities(limit=500)
                  if o.get("source_url")}
    added: list[dict[str, Any]] = []
    warnings: list[str] = []
    for query in search_queries[:4]:
        result = tools_module._search_web({"query": query})
        payload = result.get("data") or {}
        for hit in payload.get("results") or []:
            url = str(hit.get("url") or "")
            title = str(hit.get("title") or "").strip()
            if not title or (url and url in known_urls):
                continue
            snippet = str(hit.get("snippet") or "")
            stored = db.add_wealth_opportunity(
                name=title, source_url=url, opp_type=kind,
                amount_label="unknown",
                eligibility="From radar scan — eligibility not yet checked.",
                notes=snippet[:400])
            scored = score_opportunity({})
            db.update_wealth_opportunity(stored["id"], {
                "scores_json": json.dumps(scored["scores"]),
                "total_score": scored["total"]})
            added.append(db.get_wealth_opportunity(stored["id"]) or stored)
            if url:
                known_urls.add(url)
        warnings.extend(str(w) for w in (result.get("warnings") or []))
    return {"kind": kind, "queries": search_queries, "found": len(added),
            "opportunities": added, "warnings": warnings,
            "note": "An announcement is not proof of an open application window — "
                    "verify on the official portal before acting."}


def prepare_grant_package(opportunity_id: str, project_name: str) -> dict[str, Any]:
    """Stage 1-6 grant package skeleton. Submission (Stage 8) is approval-gated."""
    opp = db.get_wealth_opportunity(opportunity_id)
    if not opp:
        raise WealthError("Opportunity not found. Run a radar scan or add it manually first.")
    package = {
        "opportunity": opp, "project": project_name,
        "stages": GRANT_STAGES,
        "current_stage": "document_preparation",
        "documents_to_prepare": [
            {"document": doc, "status": "not_started",
             "guidance": "Draft from verified facts only; label estimates explicitly."}
            for doc in GRANT_DOCUMENTS],
        "integrity_rules": GRANT_INTEGRITY_RULES,
        "approval_gate": ("Present the complete application to Sir (Stage 7). "
                          "Submit only after explicit approval (Stage 8)."),
    }
    db.update_wealth_opportunity(opportunity_id, {
        "stage": "document_preparation",
        "notes": (opp.get("notes") or "") +
                 f"\nGrant package prepared for {project_name}: "
                 f"{len(GRANT_DOCUMENTS)} documents to draft."})
    return package


def value_business(revenue: float, operating_costs: float, recurring_revenue: float = 0,
                    customer_count: int = 0, debt: float = 0,
                    multiple: float | None = None) -> dict[str, Any]:
    """Scenario valuation. A multiple must be supplied — never invented."""
    profit = round(revenue - operating_costs, 2)
    base = {"revenue": revenue, "operating_costs": operating_costs, "profit": profit,
            "recurring_revenue": recurring_revenue,
            "recurring_share_pct": round(100 * recurring_revenue / revenue, 1) if revenue else 0,
            "customer_count": customer_count, "debt": debt}
    if multiple is None:
        return {**base, "valuation": None,
                "note": "No valuation multiple supplied, so no company value is claimed. "
                        "Supply a multiple from comparable transactions to model scenarios."}
    scenarios = {}
    for label, factor in (("conservative", 0.7), ("base", 1.0), ("optimistic", 1.3)):
        value = revenue * multiple * factor
        scenarios[label] = {"gross_value": round(value, 2),
                            "after_debt": round(value - debt, 2)}
    return {**base, "multiple_used": multiple, "assumption_label": "supplied_by_caller",
            "scenarios": scenarios,
            "rule": "Paper valuation is not liquid wealth; only realised proceeds are cash."}


def daily_wealth_briefing(now: datetime | None = None) -> dict[str, Any]:
    """Charter §23 daily briefing: top 3 opportunities + deadlines + actions."""
    now = now or datetime.now(timezone.utc)
    opps = db.list_wealth_opportunities(limit=500)
    scored = [o for o in opps if o.get("total_score") is not None]
    scored.sort(key=lambda o: float(o.get("total_score") or 0), reverse=True)
    upcoming, soon = [], []
    for opp in opps:
        deadline = opp.get("deadline_at")
        if deadline:
            try:
                when = datetime.fromisoformat(str(deadline).replace("Z", "+00:00"))
            except ValueError:
                continue
            if when.tzinfo is None:
                when = when.replace(tzinfo=timezone.utc)
            days = (when - now).days
            if 0 <= days <= 30:
                soon.append({"id": opp["id"], "name": opp["name"], "deadline_at": deadline,
                             "days_remaining": days})
    top = []
    for opp in scored[:3]:
        top.append({
            "name": opp["name"], "organisation": opp["organisation"],
            "what_it_is": opp["name"],
            "amount": opp.get("amount_estimate"), "amount_label": opp.get("amount_label"),
            "why_it_matters": opp.get("notes") or "See opportunity record.",
            "qualification_gaps": opp.get("gaps") or "Not yet assessed.",
            "score": opp.get("total_score"),
            "risks": "Eligibility and deadline must be verified on the official portal.",
            "next_action": "Sir reviews; JARVIS prepares application only after approval.",
        })
    return {"title": "JARVIS DAILY WEALTH INTELLIGENCE",
            "top_opportunities": top, "approaching_deadlines": soon,
            "counts": {"total_opportunities": len(opps),
                       "scored": len(scored), "deadlines_30d": len(soon)},
            "note": "Three strongest only — no flood of low-quality announcements."}


def wealth_strategy(annual_profit_scenarios: list[float] | None = None) -> dict[str, Any]:
    """Assignment D skeleton: current position vs the billionaire definitions.
    Sir confirmed USD (Dec 2026); the register row is the source of truth, so
    an unconfirmed/absent register still shows honestly as unconfirmed."""
    centre = wealth_command_centre()
    position = centre["dashboard_1_wealth_position"]
    current = position["verified_net_worth_mixed_currencies"]
    target_row = db.get_wealth_target()
    confirmed_currency = ""
    if target_row and target_row.get("confirmed") == 1 and target_row.get("amount"):
        confirmed_currency = str(target_row.get("currency") or "").upper()
    scenarios = []
    for label, currency, target in (("NGN 1 billion", "NGN", 1_000_000_000),
                                    ("USD 1 billion", "USD", 1_000_000_000)):
        if confirmed_currency == currency:
            status = "CONFIRMED by Sir — the active target definition"
        elif confirmed_currency:
            status = "not chosen (Sir confirmed the other currency)"
        else:
            status = "unconfirmed — Sir to confirm"
        scenarios.append({
            "definition": label, "status": status,
            "target_amount": target, "currency": currency,
            "gap_from_recorded_verified_net_worth": round(target - current, 2),
            "warning": "Recorded net worth mixes currencies; confirm currency split first.",
        })
    return {"starting_position": position, "target_scenarios": scenarios,
            "annual_profit_scenarios_supplied": annual_profit_scenarios or [],
            "ownership_first_rule": ("Employment and consulting fees alone are unlikely to reach "
                                     "billionaire scale; prioritise ownership assets, recurring "
                                     "revenue and IP that can appreciate."),
            "honesty_note": "No guarantee is made or implied; scenarios use supplied figures only."}


def first_assignment_status() -> dict[str, Any]:
    """Assignments A-F readiness, from live registers (never overstated)."""
    centre = wealth_command_centre()
    return {
        "A_principal_profile": {"prepared": True,
                                "facts_requiring_confirmation": PRINCIPAL_PROFILE["facts_requiring_confirmation"]},
        "B_commercialisation": {"assessments": len(db.list_commercialisation_assessments()),
                                "seeded": seed_charter_data()["seeded_assessments"]},
        "C_opportunity_research": {"recorded": len(db.list_wealth_opportunities(limit=500)),
                                   "note": "Counts only verified/sourced records; targets of ten are "
                                           "not manufactured."},
        "D_billionaire_strategy": wealth_strategy(),
        "E_first_commercial_actions": {
            "candidate_services": [s for s, c, _ in SERVICE_PORTFOLIO if c == "demonstrated"],
            "note": "Validate delivery competence and capacity with Sir before advertising any service."},
        "F_infrastructure": {"command_centre": centre["dashboard_3_opportunities"],
                             "radar_sources": RADAR_SOURCES["nigeria"]},
    }
