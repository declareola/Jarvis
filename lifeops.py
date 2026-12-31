"""Life operations from Writing 1 specialists 07/08/15/16 + meeting & email
intelligence: pricing economics, CV matching, household inventory, meal
planning, itinerary building, meeting processing and email triage.

Everything here is computation over supplied or recorded data. Drafts are
returned for approval; nothing is sent, booked or bought.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from typing import Any

import db


class LifeOpsError(Exception):
    pass


# ---- Pricing (Writing 1 #07 / charter economics gate) ----

def price_analysis(unit_cost: float, price: float, fixed_monthly: float = 0,
                   expected_units: int = 1) -> dict[str, Any]:
    if price <= 0:
        raise LifeOpsError("Price must be above zero.")
    if unit_cost < 0:
        raise LifeOpsError("Unit cost cannot be negative.")
    contribution = round(price - unit_cost, 2)
    margin_pct = round(100 * contribution / price, 1)
    break_even = None
    if contribution > 0:
        break_even = -(-int(fixed_monthly) // int(contribution)) if fixed_monthly else 0
    monthly_profit = round(contribution * expected_units - fixed_monthly, 2)
    sensitivity = []
    for delta in (-0.2, -0.1, 0.0, 0.1, 0.2):
        p = round(price * (1 + delta), 2)
        sensitivity.append({
            "price_change_pct": int(delta * 100), "price": p,
            "contribution_per_unit": round(p - unit_cost, 2),
            "monthly_profit_at_expected_units": round((p - unit_cost) * expected_units - fixed_monthly, 2),
        })
    return {"unit_cost": unit_cost, "price": price,
            "contribution_per_unit": contribution, "margin_pct": margin_pct,
            "fixed_monthly": fixed_monthly, "break_even_units": break_even,
            "monthly_profit_at_expected_units": monthly_profit,
            "sensitivity": sensitivity,
            "verdict": ("loss_making" if contribution <= 0 else
                        "thin" if margin_pct < 20 else "healthy"),
            "note": "Assumes unit cost and volume as supplied; validate against real delivery costs."}


# ---- Career (Writing 1 #08) ----

def cv_match(job_id: str, cv_text: str) -> dict[str, Any]:
    job = db.get_job_application(job_id)
    if not job:
        raise LifeOpsError("Job application not found.")
    try:
        requirements = json.loads(job.get("requirements_json") or "{}")
    except json.JSONDecodeError:
        requirements = {}
    needed: list[str] = []
    for value in requirements.values():
        if isinstance(value, list):
            needed.extend(str(v) for v in value)
        elif value:
            needed.append(str(value))
    cv_lower = (cv_text or "").lower()
    matched = [r for r in needed if r.lower() in cv_lower]
    gaps = [r for r in needed if r.lower() not in cv_lower]
    coverage = round(100 * len(matched) / len(needed), 1) if needed else None
    result = {"job_id": job_id, "requirements_total": len(needed),
              "matched": len(matched), "coverage_pct": coverage,
              "gaps": gaps,
              "rule": "Gaps are named honestly; credentials are never invented to close them."}
    db.update_job_application(job_id, {
        "cv_match_json": json.dumps(result),
        "gaps_json": json.dumps(gaps)})
    return result


# ---- Household (Writing 1 #15) ----

def household_report(now: datetime | None = None, expiry_days: int = 14,
                     low_qty: float = 1) -> dict[str, Any]:
    now = now or datetime.now(timezone.utc)
    items = db.list_household_items(limit=500)
    expiring, low = [], []
    for item in items:
        if float(item.get("quantity") or 0) <= low_qty:
            low.append(item)
        expiry = item.get("expiry_at")
        if expiry:
            try:
                when = datetime.fromisoformat(str(expiry).replace("Z", "+00:00"))
            except ValueError:
                continue
            if when.tzinfo is None:
                when = when.replace(tzinfo=timezone.utc)
            if when - now <= timedelta(days=expiry_days):
                expiring.append({**item, "days_to_expiry": (when - now).days})
    return {"total_items": len(items), "low_stock": low, "expiring_soon": expiring,
            "note": "Quantities come from Sir's records; JARVIS does not invent stock levels."}


# ---- Meal planning (Writing 1 #15) ----

_MEAL_BANK = [
    {"name": "Jollof rice with chicken", "ingredients": ["rice", "tomatoes", "onions", "chicken", "oil", "spices"], "allergens": []},
    {"name": "Egusi soup with pounded yam", "ingredients": ["egusi", "spinach", "palm oil", "meat", "yam"], "allergens": ["nuts"]},
    {"name": "Fried plantain and eggs", "ingredients": ["plantain", "eggs", "oil"], "allergens": ["egg"]},
    {"name": "Oats with banana", "ingredients": ["oats", "banana", "milk"], "allergens": ["gluten", "dairy"]},
    {"name": "Grilled fish with vegetables", "ingredients": ["fish", "vegetables", "lemon"], "allergens": ["fish"]},
    {"name": "Bean porridge", "ingredients": ["beans", "palm oil", "onions"], "allergens": []},
    {"name": "Pasta with tomato sauce", "ingredients": ["pasta", "tomatoes", "garlic"], "allergens": ["gluten"]},
    {"name": "Vegetable soup and rice", "ingredients": ["vegetables", "rice", "stock"], "allergens": []},
    {"name": "Meat pie snack plate", "ingredients": ["flour", "minced meat", "potato"], "allergens": ["gluten"]},
    {"name": "Fruit and yoghurt breakfast", "ingredients": ["fruit", "yoghurt"], "allergens": ["dairy"]},
]


def plan_meals(household_size: int, days: int, budget: float | None = None,
               allergies: list[str] | None = None, prices: dict[str, float] | None = None,
               name: str = "") -> dict[str, Any]:
    allergies = [a.lower() for a in (allergies or [])]
    available = [m for m in _MEAL_BANK
                 if not (set(m["allergens"]) & set(allergies))]
    excluded = [m["name"] for m in _MEAL_BANK if m["name"] not in {a["name"] for a in available}]
    meals = []
    for day in range(days):
        meal = available[day % len(available)]
        meals.append({"day": day + 1, "meal": meal["name"],
                      "ingredients": meal["ingredients"],
                      "servings": household_size})
    shopping: dict[str, float] = {}
    for meal in meals:
        for ingredient in meal["ingredients"]:
            shopping[ingredient] = shopping.get(ingredient, 0) + household_size
    cost = None
    if prices:
        cost = round(sum(prices.get(item, 0) * qty for item, qty in shopping.items()), 2)
    result = {"name": name or f"Meal plan ({days} days, household of {household_size})",
              "household_size": household_size, "days": days, "meals": meals,
              "shopping_list": [{"item": k, "servings_needed": v} for k, v in sorted(shopping.items())],
              "excluded_for_allergies": excluded,
              "estimated_cost": cost, "cost_label": "estimate" if cost is not None else "unknown",
              "budget": budget,
              "budget_warning": (f"Estimate {cost} exceeds budget {budget}."
                                 if cost is not None and budget is not None and cost > budget
                                 else None),
              "note": "Rotation template; swap meals freely. Costs only computed from prices supplied."}
    stored = db.add_meal_plan(result["name"], household_size, days,
                              json.dumps(meals), json.dumps(result["shopping_list"]),
                              cost, json.dumps(allergies))
    return {**result, "meal_plan_id": stored["id"]}


# ---- Travel (Writing 1 #16) ----

def _parse_dt(value: str) -> datetime:
    when = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return when if when.tzinfo else when.replace(tzinfo=timezone.utc)


def build_itinerary(trip_name: str, legs: list[dict[str, Any]],
                    stays: list[dict[str, Any]] | None = None,
                    buffer_minutes: int = 90) -> dict[str, Any]:
    """Validate connections/buffers and total costs. Bookings stay approval-gated."""
    warnings: list[str] = []
    ordered = sorted(legs, key=lambda leg: str(leg.get("departure_at") or ""))
    timeline = []
    total_cost = 0.0
    for index, leg in enumerate(ordered):
        cost = float(leg.get("cost") or 0)
        total_cost += cost
        entry = {"leg": leg.get("label") or f"Leg {index + 1}",
                 "from": leg.get("from") or "", "to": leg.get("to") or "",
                 "departure_at": leg.get("departure_at"),
                 "arrival_at": leg.get("arrival_at"), "cost": cost}
        if index:
            prev = ordered[index - 1]
            try:
                gap = (_parse_dt(str(leg.get("departure_at")))
                       - _parse_dt(str(prev.get("arrival_at")))).total_seconds() / 60
                entry["connection_minutes"] = int(gap)
                if gap < 0:
                    warnings.append(f"Leg {index + 1} departs before the previous leg arrives.")
                elif gap < buffer_minutes:
                    warnings.append(f"Tight connection before leg {index + 1}: "
                                    f"{int(gap)} min (< {buffer_minutes} min buffer).")
            except (TypeError, ValueError):
                warnings.append(f"Leg {index + 1} times could not be parsed; check manually.")
        timeline.append(entry)
    checklist = ["Documents and IDs", "Payment confirmations", "Offline copies of itinerary",
                 "Chargers and adapters", "Medications", "Arrival transport plan"]
    stored = db.add_itinerary(trip_name, legs_json=json.dumps(timeline),
                              stays_json=json.dumps(stays or []),
                              costs_json=json.dumps({"total_estimate": round(total_cost, 2),
                                                     "label": "estimate"}),
                              buffers_json=json.dumps({"required_minutes": buffer_minutes}),
                              checklist_json=json.dumps(checklist))
    return {"itinerary_id": stored["id"], "trip_name": trip_name, "legs": timeline,
            "stays": stays or [], "total_cost_estimate": round(total_cost, 2),
            "cost_label": "estimate", "warnings": warnings, "checklist": checklist,
            "approval_gate": "No booking or payment is made here; Sir approves externally (L3)."}


# ---- Meetings (Writing 1 #02) ----

_OWNER_RE = re.compile(r"^([A-Z][a-z]+(?:\s[A-Z][a-z]+)?)\s+(will|to|shall|must)\b")


def process_meeting(text: str, title: str = "", attendees: list[str] | None = None,
                    meeting_at: str | None = None, create_tasks: bool = False) -> dict[str, Any]:
    import textintel

    try:
        brief = textintel.meeting_brief(text, title=title or "Meeting")
    except textintel.TextIntelError as exc:
        raise LifeOpsError(str(exc)) from exc
    meeting = db.add_meeting(title or brief["title"], meeting_at=meeting_at,
                             attendees_json=json.dumps(attendees or []),
                             source_kind="notes",
                             summary=brief["summary"],
                             brief_json=json.dumps(brief))
    # Owner-phrased sentences ("John will draft X by Friday") that the generic
    # extractor misses become explicit candidates, merged without duplication.
    merged = list(brief["action_items"])
    seen_texts = {a["text"].lower() for a in merged}
    for sentence in re.split(r"(?<=[.!?])\s+", text.strip()):
        sentence = sentence.strip()
        if not sentence or sentence.lower() in seen_texts:
            continue
        if _OWNER_RE.match(sentence) or re.search(
                r"\bby\s+(monday|tuesday|wednesday|thursday|friday|saturday|sunday|tomorrow)\b",
                sentence, re.I):
            merged.append({"text": sentence, "due_hint": None,
                           "source": "owner/deadline sentence"})
            seen_texts.add(sentence.lower())
    brief = {**brief, "action_items": merged}

    actions = []
    task_ids = []
    for item in merged:
        owner_match = _OWNER_RE.match(item["text"])
        owner = owner_match.group(1) if owner_match else ""
        row = db.add_meeting_action(
            meeting["id"], item["text"], owner=owner,
            deadline_hint=item.get("due_hint") or "")
        actions.append({**row, "owner": owner})
        if create_tasks:
            try:
                task = db.add_task(item["text"][:200],
                                   details=f"From meeting '{title or brief['title']}'"
                                           + (f"; owner: {owner}" if owner else "")
                                           + (f"; due hint: {item['due_hint']}"
                                              if item.get("due_hint") else ""),
                                   priority="normal")
                task_ids.append(task["id"])
            except ValueError:
                pass  # explicit date hints stay in the action record; tasks carry the hint text
    return {"meeting": meeting, "brief": brief, "actions": actions,
            "tasks_created": task_ids,
            "note": "Actions are extracted from the notes as written; owners/deadlines "
                    "not stated in the text are left blank, never guessed."}


# ---- Email intelligence (Writing 1 #01) ----

_URGENT_WORDS = ("urgent", "asap", "deadline", "overdue", "action required",
                 "expires", "payment due", "legal", "court", "embassy", "visa")


def triage_emails(limit: int = 10) -> dict[str, Any]:
    """Prioritise recent email. Reading only — drafting/sending stays approval-gated."""
    from integrations import IntegrationError, read_email_messages

    try:
        messages, warnings, source = read_email_messages(limit=limit)
    except IntegrationError as exc:
        raise LifeOpsError(str(exc)) from exc
    scored = []
    for message in messages:
        blob = f"{message.get('subject', '')} {message.get('snippet', '')}".lower()
        hits = [w for w in _URGENT_WORDS if w in blob]
        needs_reply = any(w in blob for w in ("please reply", "your response",
                                              "kindly respond", "awaiting"))
        score = (50 if hits else 0) + (30 if needs_reply else 0)
        if message.get("unread"):
            score += 20
        priority = "high" if score >= 50 else "normal" if score >= 20 else "low"
        scored.append({**message, "priority": priority, "score": score,
                       "signals": hits + (["reply requested"] if needs_reply else [])})
    scored.sort(key=lambda m: -m["score"])
    return {"source": source, "count": len(scored), "emails": scored,
            "warnings": warnings,
            "rule": "Triage only. Replies are drafted for approval; nothing is sent, "
                    "forwarded, archived or deleted here."}
