"""Negotiation & decision preparation: position analysis, acceptable-
threshold arithmetic, counterparty scenario simulation, offer comparison and
talking points. Deterministic and evidence-based — JARVIS prepares Sir's
position; Sir negotiates."""

from __future__ import annotations

import re
from typing import Any

import legal as legal_module

DISCLAIMER = ("Preparation aid only. Thresholds are arithmetic from the figures Sir supplies; "
              "market and counterparty judgements remain Sir's.")


def thresholds(costs: dict[str, float], target_margin_percent: float) -> dict[str, Any]:
    total_cost = sum(float(v) for v in costs.values())
    margin = max(0.0, min(target_margin_percent, 95.0))
    floor_price = total_cost * (1 + margin / 100.0)
    walk_away = total_cost * 1.05  # hard floor: 5% over full cost
    return {
        "costs": {k: float(v) for k, v in costs.items()}, "total_cost": round(total_cost, 2),
        "target_margin_percent": margin,
        "target_price": round(floor_price, 2),
        "walk_away_price": round(walk_away, 2),
        "note": DISCLAIMER,
    }


def compare_offers(offers: list[dict[str, Any]]) -> dict[str, Any]:
    """Offers: [{name, price, terms:{...}, risk_flags:[...]}]. Rank by price
    adjusted for flagged risks (each high-risk flag docks 8%)."""
    ranked = []
    for offer in offers:
        price = float(offer.get("price") or 0)
        flags = [str(f) for f in (offer.get("risk_flags") or [])]
        high = sum(1 for f in flags if str(f).lower().startswith("high"))
        adjusted = price * (1 - 0.08 * high) if price else 0
        ranked.append({**offer, "risk_adjusted_score": round(adjusted, 2),
                       "higher_is_better": None})
    ranked.sort(key=lambda o: -o["risk_adjusted_score"])
    return {"offers_ranked": ranked, "best_by_risk_adjusted_value": ranked[0]["name"] if ranked else None,
            "note": "Ranking is indicative; terms quality must still be read contract by contract."}


def simulate_counterparty(opening: float, floor: float, rounds: int = 3,
                          concession_rate: float = 0.15) -> dict[str, Any]:
    """Geometric-concession simulation of a price negotiation."""
    opening = float(opening); floor = float(floor)
    rounds = max(1, min(rounds, 10))
    rate = max(0.0, min(concession_rate, 0.9))
    path = []
    gap = opening - floor
    current = opening
    for step in range(1, rounds + 1):
        gap *= (1 - rate)
        current = floor + gap
        path.append({"round": step, "conceded_price": round(current, 2)})
    return {"opening": opening, "floor": floor, "concession_rate": rate,
            "path": path, "expected_settlement": round(current, 2) if path else opening,
            "note": "Toy model: assumes steady mutual concessions; real dynamics vary."}


def analyse_position(negotiation_id: str, contract_text: str = "") -> dict[str, Any]:
    import db

    record = db.get_negotiation(negotiation_id)
    if not record:
        raise ValueError("Negotiation not found.")
    leverage_points = [line.strip("-• ") for line in (record.get("leverage") or "").splitlines() if line.strip()]
    gaps: list[str] = []
    if not record.get("our_position"):
        gaps.append("Our opening position is not recorded.")
    if not record.get("their_offer"):
        gaps.append("Counterparty's current offer is not recorded.")
    if not leverage_points:
        gaps.append("Leverage points are not recorded — list strengths, alternatives (BATNA) and deadlines.")
    if not record.get("threshold_notes"):
        gaps.append("Walk-away thresholds are not recorded — set them with the thresholds() calculator.")
    contract_scan = legal_module.scan_contract_text(contract_text, title=record["title"]) if contract_text else None
    talking_points = [
        f"Open with our position: {record.get('our_position') or '(to be set by Sir)'}",
        "Anchor on value and outcomes before price; trade concessions, never give them.",
        "Ask what the counterparty values most (timeline, certainty, references) and price that.",
    ]
    if contract_scan and contract_scan["findings"]:
        talking_points.append(f"Address the {contract_scan['high_risk_count']} high-risk clause(s) flagged in the contract scan before signing.")
    for point in leverage_points[:3]:
        talking_points.append(f"Leverage: {point}")
    return {
        "negotiation": record, "disclaimer": DISCLAIMER,
        "gaps_to_close": gaps, "leverage_points": leverage_points,
        "contract_scan": contract_scan, "talking_points": talking_points,
        "next_steps": ["Record thresholds (walk-away price) before the meeting.",
                       "Rehearse concessions: each move must buy something.",
                       "Record the outcome afterwards with update_negotiation."],
    }
