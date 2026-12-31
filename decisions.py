"""Counterfactual decision engine: options scored on expected value with
best/expected/worst cases side by side, recorded so outcomes can be reviewed
against the reasoning. Arithmetic is transparent; feelings and probabilities
remain Sir's input."""

from __future__ import annotations

from typing import Any

from security import utc_iso


class DecisionError(Exception):
    pass


def _normalise_options(options: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not isinstance(options, list) or not options:
        raise DecisionError("Provide at least one option.")
    if len(options) > 12:
        raise DecisionError("Keep the option list to 12 or fewer.")
    normalised = []
    for index, option in enumerate(options):
        if not isinstance(option, dict) or not str(option.get("name") or "").strip():
            raise DecisionError(f"Option {index + 1} needs a name.")
        probability = float(option.get("probability") or 0)
        probability = max(0.0, min(probability, 1.0))
        normalised.append({
            "name": str(option["name"])[:120],
            "probability": probability,
            "gain": float(option.get("gain") or 0),
            "loss": float(option.get("loss") or 0),
            "cost": float(option.get("cost") or 0),
            "best_case": float(option.get("best_case") or 0),
            "worst_case": float(option.get("worst_case") or 0),
            "notes": str(option.get("notes") or "")[:300],
        })
    return normalised


def evaluate(title: str, options: list[dict[str, Any]], save: bool = True) -> dict[str, Any]:
    import db
    import json as _json

    normalised = _normalise_options(options)
    evaluated = []
    for option in normalised:
        expected = option["probability"] * option["gain"] - (1 - option["probability"]) * option["loss"] - option["cost"]
        evaluated.append({
            **option,
            "expected_value": round(expected, 2),
            "expected_case": round(option["probability"] * option["best_case"]
                                   + (1 - option["probability"]) * option["worst_case"] - option["cost"], 2),
            "best_case_net": round(option["best_case"] - option["cost"], 2),
            "worst_case_net": round(-option["worst_case"] - option["cost"], 2),
        })
    ranked = sorted(evaluated, key=lambda o: -o["expected_value"])
    recommendation = ranked[0]["name"] if ranked else ""
    record = None
    if save:
        record = db.add_decision_record(title=title[:200], options_json=_json.dumps(evaluated),
                                        recommendation=recommendation)
    return {
        "title": title, "generated_at": utc_iso(),
        "options_evaluated": evaluated, "ranked_by_expected_value": [o["name"] for o in ranked],
        "recommendation": recommendation, "record_id": record["id"] if record else None,
        "note": "Expected value = p·gain − (1−p)·loss − cost. Probabilities are Sir's estimates; revisit them when facts change.",
    }


def review_outcome(record_id: str, outcome: str) -> dict[str, Any]:
    import db

    updated = db.update_decision_record(record_id, {"outcome": outcome[:1000], "status": "reviewed"})
    if not updated:
        raise DecisionError("Decision record not found.")
    return {"record": updated,
            "note": "Outcome recorded against the original reasoning — compare what was expected with what happened."}
