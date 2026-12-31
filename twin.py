"""Digital-twin simulation: a process is modelled as steps with durations,
costs and staffing. JARVIS simulates a change before recommending it —
totals, the bottleneck step, and side-by-side comparison of alternatives.
Simulation-vs-actual variance closes the loop when real numbers arrive."""

from __future__ import annotations

from typing import Any


class TwinError(Exception):
    pass


def _validate_steps(steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not isinstance(steps, list) or not steps:
        raise TwinError("A twin model needs at least one step.")
    if len(steps) > 50:
        raise TwinError("Keep twin models to 50 steps or fewer.")
    cleaned = []
    for index, step in enumerate(steps):
        if not isinstance(step, dict) or not str(step.get("name") or "").strip():
            raise TwinError(f"Step {index + 1} needs a name.")
        cleaned.append({
            "name": str(step["name"])[:120],
            "duration_minutes": max(0.0, float(step.get("duration_minutes") or 0)),
            "cost_per_hour": max(0.0, float(step.get("cost_per_hour") or 0)),
            "staff": max(1, int(step.get("staff") or 1)),
            "parallel": bool(step.get("parallel")),
        })
    return cleaned


def simulate(steps: list[dict[str, Any]], cycles: int = 1) -> dict[str, Any]:
    """Serial steps add up; a step marked parallel overlaps the previous one
    (its duration counts only if longer than the step before it)."""
    model = _validate_steps(steps)
    cycles = max(1, min(int(cycles or 1), 1000))
    total_minutes = 0.0
    total_cost = 0.0
    per_step = []
    previous_minutes = 0.0
    for step in model:
        minutes = step["duration_minutes"]
        cost = minutes / 60.0 * step["cost_per_hour"] * step["staff"]
        if step["parallel"] and per_step:
            effective = max(0.0, minutes - previous_minutes)
        else:
            effective = minutes
        total_minutes += effective
        total_cost += cost
        previous_minutes = minutes
        per_step.append({**step, "cost": round(cost, 2), "effective_minutes": round(effective, 2)})
    bottleneck = max(per_step, key=lambda s: s["effective_minutes"]) if per_step else None
    return {
        "steps": per_step, "cycles": cycles,
        "total_minutes_per_cycle": round(total_minutes, 2),
        "total_cost_per_cycle": round(total_cost, 2),
        "total_minutes": round(total_minutes * cycles, 2),
        "total_cost": round(total_cost * cycles, 2),
        "bottleneck": bottleneck["name"] if bottleneck else None,
        "note": "Deterministic model from Sir's figures; parallel steps overlap the previous step.",
    }


def compare_alternatives(alternatives: dict[str, list[dict[str, Any]]], cycles: int = 1) -> dict[str, Any]:
    if not isinstance(alternatives, dict) or not alternatives:
        raise TwinError("Provide at least one named alternative.")
    results = {}
    for name, steps in alternatives.items():
        results[str(name)[:80]] = simulate(steps, cycles=cycles)
    cheapest = min(results, key=lambda k: results[k]["total_cost"])
    fastest = min(results, key=lambda k: results[k]["total_minutes"])
    return {"alternatives": results, "cheapest": cheapest, "fastest": fastest,
            "note": "Compare cost and time together; the cheapest is not always fastest."}


def variance_report(simulated: dict[str, Any], actual_minutes: float, actual_cost: float) -> dict[str, Any]:
    sim_minutes = float(simulated.get("total_minutes_per_cycle") or 0)
    sim_cost = float(simulated.get("total_cost_per_cycle") or 0)
    def pct(actual: float, expected: float) -> float | None:
        return round(100 * (actual - expected) / expected, 1) if expected else None
    return {
        "simulated_minutes": sim_minutes, "actual_minutes": float(actual_minutes),
        "minutes_variance_percent": pct(float(actual_minutes), sim_minutes),
        "simulated_cost": sim_cost, "actual_cost": float(actual_cost),
        "cost_variance_percent": pct(float(actual_cost), sim_cost),
        "note": "Positive variance means reality took longer/cost more than the model predicted.",
    }
