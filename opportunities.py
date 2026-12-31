"""Opportunity Intelligence: find funding, tenders, grants, jobs, partnerships
and market openings; score them against Sir's actual project profile; brief
them; and track deadlines. Discovery uses the configured web search when one
exists — otherwise it fails plainly and suggests queries instead of
inventing opportunities. Nothing is ever applied for automatically."""

from __future__ import annotations

import math
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from security import parse_utc, utc_iso

KIND_WEIGHTS = {
    "grant": 22, "funding": 20, "tender": 18, "contract": 16, "business": 14,
    "partnership": 12, "job": 10, "speaking": 10, "publishing": 10,
    "investment": 12, "market": 12, "technology": 8,
}

DEFAULT_QUERIES = {
    "grant": ["NGO grant funding opportunity Nigeria apply", "grant call proposals 2026 eligibility"],
    "tender": ["tender procurement notice Nigeria technology services", "request for proposal consultancy 2026"],
    "funding": ["startup funding opportunity open application 2026", "social enterprise funding Nigeria"],
    "job": ["technology consultancy jobs Nigeria openings", "programme officer jobs NGO Nigeria"],
    "speaking": ["speaker invitation conference technology 2026", "call for speakers Nigeria tech"],
    "business": ["emerging market opportunity Nigeria technology", "new industry trend Nigeria demand"],
}


class OpportunityError(Exception):
    pass


def _profile_terms() -> set[str]:
    import db

    terms: set[str] = set()
    for project in db.list_projects():
        for token in re.findall(r"[a-z]{4,}", f"{project['name']} {project.get('objective', '')}".lower()):
            terms.add(token)
    for memory in db.list_memories(category="profile"):
        for token in re.findall(r"[a-z]{4,}", memory["content"].lower()):
            terms.add(token)
    return terms


def score_opportunity(kind: str, title: str, description: str = "",
                      deadline_at: str | None = None, value_estimate: float | None = None,
                      now: datetime | None = None) -> tuple[float, list[str]]:
    moment = now or datetime.now(timezone.utc)
    reasons: list[str] = []
    score = KIND_WEIGHTS.get(kind, 10)
    reasons.append(f"Category base ({kind}): {score}")
    if deadline_at:
        try:
            days = (parse_utc(deadline_at) - moment).days
        except Exception:  # noqa: BLE001
            days = None
        if days is not None:
            if days < 0:
                score -= 30; reasons.append("Deadline already passed (−30)")
            elif days <= 14:
                score += 18; reasons.append(f"Deadline in {days} day(s): act soon (+18)")
            elif days <= 45:
                score += 10; reasons.append(f"Deadline in {days} day(s) (+10)")
            elif days <= 120:
                score += 4; reasons.append(f"Deadline in {days} day(s) (+4)")
    if value_estimate and value_estimate > 0:
        value_points = min(25, int(5 * math.log10(value_estimate + 1)))
        score += value_points
        reasons.append(f"Stated value ≈ {value_estimate:,.0f}: +{value_points}")
    text = f"{title} {description}".lower()
    hits = sorted(t for t in _profile_terms() if t in text)
    if hits:
        fit = min(20, 4 * len(hits))
        score += fit
        reasons.append(f"Matches Sir's project/profile terms ({', '.join(hits[:6])}): +{fit}")
    return round(max(0.0, min(100.0, float(score))), 1), reasons


def scan_opportunities(kind: str = "grant", queries: list[str] | None = None) -> dict[str, Any]:
    """Search for opportunities of a kind and store new finds, scored."""
    import db
    from config import CONFIG

    if not CONFIG.search_configured:
        raise OpportunityError(
            "Web search is not configured (set JARVIS_SEARXNG_URL or BRAVE_SEARCH_API_KEY), "
            f"so JARVIS cannot scan for {kind} opportunities yet. Suggested queries: "
            + "; ".join(DEFAULT_QUERIES.get(kind, DEFAULT_QUERIES["business"]))
        )
    import tools as tools_module

    search_queries = queries or DEFAULT_QUERIES.get(kind, DEFAULT_QUERIES["business"])
    existing_urls = {o["source_url"] for o in db.list_opportunities(limit=500) if o.get("source_url")}
    added: list[dict[str, Any]] = []
    warnings: list[str] = []
    for query in search_queries[:4]:
        result = tools_module._search_web({"query": query})
        payload = result.get("data") or {}
        for hit in payload.get("results") or []:
            url = str(hit.get("url") or "")
            title = str(hit.get("title") or "").strip()
            if not title or (url and url in existing_urls):
                continue
            snippet = str(hit.get("snippet") or "")
            value = _guess_value(snippet)
            score, _reasons = score_opportunity(kind, title, snippet, value_estimate=value)
            stored = db.add_opportunity(
                title=title, kind=kind, description=snippet[:600], source_url=url,
                value_estimate=value, score=score,
                eligibility_notes="From web scan — eligibility not yet checked against Sir's profile.")
            added.append(stored)
            if url:
                existing_urls.add(url)
        warnings.extend(str(w) for w in (result.get("warnings") or []))
    return {"kind": kind, "queries": search_queries, "found": len(added),
            "opportunities": added, "warnings": warnings}


def _guess_value(text: str) -> float | None:
    match = re.search(r"(?:₦|ngn|naira|usd|\$)\s*([\d,.]+)\s*(million|m|billion|b|thousand|k)?", text, re.I)
    if not match:
        return None
    try:
        value = float(match.group(1).replace(",", ""))
    except ValueError:
        return None
    suffix = (match.group(2) or "").lower()
    if suffix in {"million", "m"}:
        value *= 1_000_000
    elif suffix in {"billion", "b"}:
        value *= 1_000_000_000
    elif suffix in {"thousand", "k"}:
        value *= 1_000
    return value


def brief(opportunity_id: str) -> dict[str, Any]:
    import db

    opportunity = db.get_opportunity(opportunity_id)
    if not opportunity:
        raise OpportunityError("Opportunity not found.")
    score, reasons = score_opportunity(
        opportunity["kind"], opportunity["title"], opportunity.get("description", ""),
        deadline_at=opportunity.get("deadline_at"), value_estimate=opportunity.get("value_estimate"))
    projects = db.list_projects()
    checklist = [
        "Confirm eligibility criteria on the official source (not summaries).",
        "Compare required documents/track record against the organisation profile below.",
        "Check deadline in Africa/Lagos and any registration steps needed first.",
        "Verify the funder/employer through its official domain before sharing any documents.",
        "Draft the application with record_learning-style facts only — never invent credentials.",
    ]
    draft_outline = (
        f"Application draft outline for: {opportunity['title']}\n"
        f"1) Who we are (from project register): {'; '.join(p['name'] for p in projects) or '(no projects registered)'}\n"
        "2) The problem this opportunity must solve for the funder/employer.\n"
        "3) Proposed work, timeline and measurable outcomes.\n"
        "4) Budget summary (figures to be confirmed by Sir before any submission).\n"
        "5) Evidence/attachments checklist.\n"
        "DRAFT ONLY — nothing is submitted without Sir's explicit approval."
    )
    return {
        "opportunity": opportunity, "score": score, "score_reasons": reasons,
        "organisation_profile": [{"name": p["name"], "objective": p.get("objective", ""), "status": p.get("status", "")} for p in projects],
        "eligibility_checklist": checklist,
        "application_draft_outline": draft_outline,
        "generated_at": utc_iso(),
    }


def deadline_alerts(days: int = 14, now: datetime | None = None) -> list[dict[str, Any]]:
    import db

    moment = now or datetime.now(timezone.utc)
    out = []
    for opportunity in db.list_opportunities(limit=300):
        if opportunity["status"] in {"won", "lost", "dismissed"} or not opportunity.get("deadline_at"):
            continue
        deadline = parse_utc(opportunity["deadline_at"])
        if moment - timedelta(days=1) <= deadline <= moment + timedelta(days=days):
            out.append({**opportunity, "days_until_deadline": (deadline.date() - moment.date()).days})
    return sorted(out, key=lambda x: x["deadline_at"])
