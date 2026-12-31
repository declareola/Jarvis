"""Digital identity & reputation: a register of brands (ventures with their
own voice), mentions found about them, and conservative flags for
impersonation-style content. Scanning uses the configured web search; without
one it fails plainly. Mentions are Sir's evidence — JARVIS does not contact
anyone about them."""

from __future__ import annotations

import re
from typing import Any

NEGATIVE_TERMS = ("scam", "fraud", "complaint", "fake", "unpaid", "stolen", "lawsuit", "exposed", "warning")
POSITIVE_TERMS = ("award", "praised", "excellent", "trusted", "recommended", "partnership", "launched")
SUSPICIOUS_TERMS = ("official page", "free money", "verify your account", "login to claim", "giveaway", "airdrop")


class ReputationError(Exception):
    pass


def sentiment_for(text: str) -> str:
    lowered = text.lower()
    negative = sum(1 for term in NEGATIVE_TERMS if term in lowered)
    positive = sum(1 for term in POSITIVE_TERMS if term in lowered)
    if negative > positive:
        return "negative"
    if positive > negative:
        return "positive"
    return "neutral"


def is_suspicious(title: str, url: str) -> bool:
    text = f"{title} {url}".lower()
    return any(term in text for term in SUSPICIOUS_TERMS)


def scan_brand(brand_id: str) -> dict[str, Any]:
    """Web-search the brand name/handles and record new mentions."""
    import db
    from config import CONFIG

    brand = db.get_brand(brand_id)
    if not brand:
        raise ReputationError("Brand not found.")
    if not CONFIG.search_configured:
        raise ReputationError(
            "Web search is not configured (JARVIS_SEARXNG_URL or BRAVE_SEARCH_API_KEY), "
            f"so mentions of '{brand['name']}' cannot be scanned yet.")
    import tools as tools_module

    queries = [brand["name"]]
    for handle in re.findall(r"@?[\w.]{3,}", brand.get("handles") or ""):
        queries.append(handle)
    known_urls = {m["url"] for m in db.list_mentions(limit=500, brand_id=brand_id) if m.get("url")}
    added: list[dict[str, Any]] = []
    warnings: list[str] = []
    for query in queries[:3]:
        result = tools_module._search_web({"query": query})
        payload = result.get("data") or {}
        for hit in (payload.get("results") or [])[:10]:
            url = str(hit.get("url") or "")
            title = str(hit.get("title") or "").strip()
            if not title or (url and url in known_urls):
                continue
            snippet = str(hit.get("snippet") or "")
            try:
                stored = db.add_mention(
                    title=title, url=url, source="web search", sentiment=sentiment_for(f"{title} {snippet}"),
                    brand_id=brand_id, flagged=is_suspicious(title, url))
            except Exception as exc:  # noqa: BLE001 - one bad hit must not lose the rest of the scan
                warnings.append(f"Mention for '{title[:60]}' could not be stored ({exc.__class__.__name__}).")
                continue
            if stored:
                added.append(stored)
        warnings.extend(str(w) for w in (result.get("warnings") or []))
    flagged = [m for m in added if m.get("flagged")]
    return {"brand": brand, "found": len(added), "mentions": added,
            "flagged_suspicious": flagged, "warnings": warnings,
            "note": "Flagged items look like impersonation lures; verify on the official site before acting."}


def reputation_report(brand_id: str = "") -> dict[str, Any]:
    import db

    brands = db.list_brands(limit=100)
    if brand_id:
        brands = [b for b in brands if b["id"] == brand_id]
    sections = []
    for brand in brands:
        mentions = db.list_mentions(limit=200, brand_id=brand["id"])
        sections.append({
            "brand": brand,
            "mentions_total": len(mentions),
            "by_sentiment": {
                "positive": sum(1 for m in mentions if m["sentiment"] == "positive"),
                "neutral": sum(1 for m in mentions if m["sentiment"] == "neutral"),
                "negative": sum(1 for m in mentions if m["sentiment"] == "negative"),
            },
            "flagged_suspicious": [m for m in mentions if m.get("flagged")],
            "negative_unreviewed": [m for m in mentions if m["sentiment"] == "negative"][:5],
        })
    return {"brands": sections,
            "note": "Register evidence only. Absence of mentions can mean 'not scanned yet', not 'clean'."}
