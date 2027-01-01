"""WEALTH ENGINE — Sir's opportunity hunter, built to the spec in
docs/WEALTH_ENGINE.md on top of the existing wealth registers.

The measure is cash collected and profit, never activity. This module
adds what the Billionaire-2027 charter layer did not have:

- Sir's hunter **profile** (hours, budget, target, risk limit,
  assets/contacts, won't-do lines) — asked once, remembered.
- The **9-stage pipeline** (verify → plan → validate → build → reach →
  close → deliver → collect → grow) with max-3 active execution,
  every live row carrying one next action + date + owner.
- Spec scoring: demand/ability/access/profit/speed each 1–5;
  **pursue ≥18 with no 1s**. Red-flag screening rejects upfront-fee,
  guaranteed-return, recruitment-scheme, anonymous-operator and
  unlawful offers before they enter the queue.
- Honest attempts + stall diagnosis (three no-progress attempts →
  recommend change/pause/close with evidence; never call a failing
  idea a success).
- Books income stream + social funnel campaigns (viewer → lead →
  customer → repeat; improve the weakest step first).
- Daily/weekly/monthly reports; monthly money is **recorded**
  business_transactions per currency (never summed across currencies,
  never estimated as earned).

Boundaries (spec): approval before sending/applying/posting/spending/
signing/accepting (those stay in the gated tool layer); never invent
demand, credentials, testimonials, prices or completed actions;
promise effort and evidence, never guaranteed income.
"""

from __future__ import annotations

import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import db
from security import utc_iso

STAGES = ("verify", "plan", "validate", "build", "reach", "close",
          "deliver", "collect", "grow")
SECTORS = ("employment", "services", "contracts", "technology", "trade",
           "real_economy", "creative", "finance_health_education",
           "funding", "passive_recurring", "partnerships", "investments")
MAX_ACTIVE = 3
PURSUIT_THRESHOLD = 18

_FLAG_PATTERNS = (
    ("upfront-fee", re.compile(r"(?i)(upfront\s+fee|pay\s+(a\s+)?fee\s+to\s+(start|join|apply)|registration\s+fee\s+required|pay\s+before\s+you\s+(earn|start))")),
    ("guaranteed-returns", re.compile(r"(?i)(guaranteed\s+(income|returns?|profit|earnings)|risk[- ]free\s+profit|double\s+your\s+money)")),
    ("recruitment-scheme", re.compile(r"(?i)(recruit\s+(others|friends|people).{0,40}(earn|income|commission)|pyramid|multi[- ]level\s+marketing\s+opportunity|downline)")),
    ("anonymous-operator", re.compile(r"(?i)(anonymous|untraceable|no\s+company\s+name|identity\s+hidden|secret\s+operator)")),
    ("unlawful", re.compile(r"(?i)(illegal|bypass\s+the\s+law|evade\s+(tax|customs)|counterfeit|fake\s+documents|money\s+mule)")),
)
_PROGRESS_WORDS = ("reply", "replied", "meeting", "met with", "deposit", "paid", "payment",
                   "shortlist", "signed", "booked", "pre-order", "preorder", "yes", "accepted", "won")
_STALL_SIGNALS = {
    "demand": ("no demand", "no replies", "nobody", "no interest", "not interested"),
    "price": ("too expensive", "price too", "budget", "cannot afford", "too costly"),
    "channel": ("could not reach", "wrong channel", "no contact", "unreachable", "spam"),
    "message": ("unclear", "confused", "did not understand", "wrong message"),
    "trust": ("does not trust", "no trust", "scam concerns", "verify your credibility"),
    "delivery": ("could not deliver", "late delivery", "quality", "missed deadline"),
}


class WealthEngineError(Exception):
    pass


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _parse_dt(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _uid() -> str:
    return uuid.uuid4().hex[:16]


# ---- Sir's hunter profile ----

def profile_set(weekly_hours: float | None = None, starting_budget: float | None = None,
                budget_currency: str = "", income_target: float | None = None,
                target_date: str = "", risk_limit: str = "",
                assets_contacts: str = "", wont_do: str = "",
                skills_notes: str = "") -> dict[str, Any]:
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO wealth_profile(id,weekly_hours,starting_budget,budget_currency,"
            "income_target,target_date,risk_limit,assets_contacts,wont_do,skills_notes,updated_at) "
            "VALUES (1,?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(id) DO UPDATE SET weekly_hours=excluded.weekly_hours,"
            "starting_budget=excluded.starting_budget,budget_currency=excluded.budget_currency,"
            "income_target=excluded.income_target,target_date=excluded.target_date,"
            "risk_limit=excluded.risk_limit,assets_contacts=excluded.assets_contacts,"
            "wont_do=excluded.wont_do,skills_notes=excluded.skills_notes,updated_at=excluded.updated_at",
            (weekly_hours, starting_budget, budget_currency or "NGN", income_target,
             target_date, risk_limit, assets_contacts, wont_do, skills_notes, utc_iso()))
    return profile_get()


def profile_get() -> dict[str, Any]:
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM wealth_profile WHERE id=1").fetchone()
    if row is None:
        return {"set": False,
                "missing": ["weekly_hours", "starting_budget", "income_target",
                            "target_date", "risk_limit", "assets_contacts", "wont_do"],
                "note": ("Ask Sir once, then remember: weekly hours, starting budget, "
                         "income target + date, risk limit, assets/contacts, and anything "
                         "he will not do for faith or principle.")}
    keys = ("weekly_hours", "starting_budget", "budget_currency", "income_target",
            "target_date", "risk_limit", "assets_contacts", "wont_do", "skills_notes",
            "updated_at")
    profile = {k: row[k] for k in keys}
    profile["set"] = True
    profile["note"] = ("Skills are advantages, never limits: where an opportunity needs a "
                       "skill Sir lacks, the plan must say learn / hire / partner.")
    return profile


# ---- Scoring + screening ----

def screen_flags(title: str, offer: str = "", buyer: str = "") -> dict[str, Any]:
    text = f"{title} {offer} {buyer}"
    flags = [name for name, pattern in _FLAG_PATTERNS if pattern.search(text)]
    return {"rejected": bool(flags), "red_flags": flags,
            "rule": ("Reject upfront-fee jobs, guaranteed returns, recruitment schemes, "
                     "anonymous operators and anything unlawful — before any work.")}


def engine_score(demand: Any = 0, ability: Any = 0, access: Any = 0,
                 profit: Any = 0, speed: Any = 0) -> dict[str, Any]:
    """Spec scoring: each 1–5 (0 = unscored). Pursue ≥18 with no 1s."""
    components = {"demand": demand, "ability": ability, "access": access,
                  "profit": profit, "speed": speed}
    clean: dict[str, int] = {}
    for key, value in components.items():
        try:
            number = int(value)
        except (TypeError, ValueError):
            raise WealthEngineError(f"{key} score must be an integer 0-5.") from None
        if number < 0 or number > 5:
            raise WealthEngineError(f"{key} score must be between 0 and 5 (got {value}).")
        clean[key] = number
    total = sum(clean.values())
    unscored = [k for k, v in clean.items() if v == 0]
    ones = [k for k, v in clean.items() if v == 1]
    pursue = not unscored and not ones and total >= PURSUIT_THRESHOLD
    reasons = []
    if unscored:
        reasons.append(f"unscored: {', '.join(unscored)}")
    if ones:
        reasons.append(f"a 1 kills pursuit ({', '.join(ones)}) — fix or drop it")
    if total < PURSUIT_THRESHOLD and not unscored:
        reasons.append(f"total {total} < {PURSUIT_THRESHOLD}")
    return {"scores": clean, "total": total, "pursue": pursue,
            "reasons": reasons or ["meets the ≥18 / no-1s pursuit bar"]}


# ---- Pipeline ----

def _row_to_dict(row: Any) -> dict[str, Any]:
    return dict(row)


def _get(opportunity_id: str) -> dict[str, Any]:
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM engine_opportunities WHERE id=?",
                           (opportunity_id,)).fetchone()
    if row is None:
        raise WealthEngineError(f"No engine opportunity '{opportunity_id}'.")
    return _row_to_dict(row)


def list_opportunities(status: str = "", stage: str = "", limit: int = 100) -> dict[str, Any]:
    query = "SELECT * FROM engine_opportunities WHERE 1=1"
    params: list[Any] = []
    if status:
        query += " AND status=?"; params.append(status)
    if stage:
        query += " AND stage=?"; params.append(stage)
    query += " ORDER BY engine_score DESC, due_at ASC LIMIT ?"
    params.append(max(1, min(int(limit or 100), 500)))
    with db.connect() as conn:
        rows = [_row_to_dict(r) for r in conn.execute(query, params).fetchall()]
    return {"count": len(rows), "opportunities": rows,
            "pipeline": [pipeline_row(r) for r in rows]}


def pipeline_row(opp: dict[str, Any]) -> dict[str, str]:
    return {
        "opportunity": opp.get("title", ""),
        "stage": opp.get("stage", ""),
        "score": f"{opp.get('engine_score', 0)}/25",
        "expected_value": (f"{opp.get('expected_value')} {opp.get('currency','')}".strip()
                           if opp.get("expected_value") is not None else "unknown"),
        "cost": (f"{opp.get('cost_estimate')} {opp.get('currency','')}".strip()
                 if opp.get("cost_estimate") is not None else "unknown"),
        "next_action": opp.get("next_action", "") or "(MISSING — set one: every live opportunity has one next action and a date)",
        "owner": opp.get("owner", ""),
        "due_date": opp.get("due_at") or "",
        "status": opp.get("status", ""),
    }


def opportunity_add(title: str, sector: str = "", demand: Any = 0, ability: Any = 0,
                    access: Any = 0, profit: Any = 0, speed: Any = 0,
                    expected_value: float | None = None, currency: str = "NGN",
                    cost_estimate: float | None = None, next_action: str = "",
                    due_at: str = "", owner: str = "JARVIS", buyer: str = "",
                    offer: str = "", price_notes: str = "", stop_limit: str = "",
                    status: str = "queued") -> dict[str, Any]:
    if not (title or "").strip():
        raise WealthEngineError("opportunity_add needs a title.")
    if sector and sector not in SECTORS:
        raise WealthEngineError(f"Unknown sector '{sector}'. Use one of: {', '.join(SECTORS)}.")
    if status not in ("queued", "active", "paused", "closed"):
        raise WealthEngineError("status must be queued/active/paused/closed.")
    scored = engine_score(demand, ability, access, profit, speed)
    flags = screen_flags(title, offer, buyer)
    if status == "active":
        _assert_active_slot()
    created = utc_iso()
    opp_id = _uid()
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO engine_opportunities(id,title,sector,stage,status,score_demand,"
            "score_ability,score_access,score_profit,score_speed,engine_score,expected_value,"
            "currency,cost_estimate,next_action,owner,due_at,stop_limit,buyer,offer,price_notes,"
            "red_flags,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (opp_id, title, sector, "verify", status, scored["scores"]["demand"],
             scored["scores"]["ability"], scored["scores"]["access"],
             scored["scores"]["profit"], scored["scores"]["speed"], scored["total"],
             expected_value, currency or "NGN", cost_estimate, next_action, owner or "JARVIS",
             due_at or None, stop_limit, buyer, offer, price_notes,
             ", ".join(flags["red_flags"]), created, created))
    opp = _get(opp_id)
    return {"opportunity": opp, "screen": flags, "scoring": scored,
            "pursue_recommendation": bool(scored["pursue"] and not flags["rejected"]),
            "note": ("Red-flagged: do not pursue." if flags["rejected"] else
                     "Expected value is an estimate until cash lands in business_transactions.")}


def _assert_active_slot() -> None:
    with db.connect() as conn:
        count = conn.execute(
            "SELECT COUNT(*) FROM engine_opportunities WHERE status='active'").fetchone()[0]
    if count >= MAX_ACTIVE:
        raise WealthEngineError(
            f"Already {count} opportunities in active execution (max {MAX_ACTIVE}). "
            "Queue this one — others wait in a ranked queue.")


def stage_set(opportunity_id: str, stage: str, status: str = "") -> dict[str, Any]:
    if stage not in STAGES:
        raise WealthEngineError(f"Unknown stage '{stage}'. Use one of: {', '.join(STAGES)}.")
    opp = _get(opportunity_id)
    if status and status not in ("queued", "active", "paused", "closed"):
        raise WealthEngineError("status must be queued/active/paused/closed.")
    if status == "active" and opp["status"] != "active":
        _assert_active_slot()
    fields = {"stage": stage, "updated_at": utc_iso()}
    if status:
        fields["status"] = status
    _update(opportunity_id, fields)
    return _get(opportunity_id)


def _update(opportunity_id: str, fields: dict[str, Any]) -> None:
    assignments = ", ".join(f"{k}=?" for k in fields)
    with db.connect() as conn:
        conn.execute(f"UPDATE engine_opportunities SET {assignments} WHERE id=?",
                     (*fields.values(), opportunity_id))


def attempt_record(opportunity_id: str, outcome: str, note: str = "") -> dict[str, Any]:
    _get(opportunity_id)
    if not (outcome or "").strip():
        raise WealthEngineError("attempt_record needs an outcome (what actually happened).")
    attempt_id = _uid()
    with db.connect() as conn:
        conn.execute("INSERT INTO engine_attempts(id,opportunity_id,outcome,note,created_at) "
                     "VALUES (?,?,?,?,?)", (attempt_id, opportunity_id, outcome, note, utc_iso()))
    return {"attempt_id": attempt_id, "opportunity_id": opportunity_id,
            "outcome": outcome, "diagnosis": diagnose(opportunity_id)}


def _attempts(opportunity_id: str) -> list[dict[str, Any]]:
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT outcome,note,created_at FROM engine_attempts WHERE opportunity_id=? "
            "ORDER BY created_at ASC", (opportunity_id,)).fetchall()
    return [_row_to_dict(r) for r in rows]


def _has_progress(attempts: list[dict[str, Any]]) -> bool:
    text = " ".join(f"{a['outcome']} {a['note']}".lower() for a in attempts)
    return any(word in text for word in _PROGRESS_WORDS)


def diagnose(opportunity_id: str) -> dict[str, Any]:
    """'Why is this stuck?' — evidence-first stall analysis."""
    opp = _get(opportunity_id)
    attempts = _attempts(opportunity_id)
    reasons: list[str] = []
    if not (opp.get("next_action") or "").strip():
        reasons.append("No next action recorded — every live opportunity has one next action and a date.")
    due = _parse_dt(opp.get("due_at"))
    if due is not None and due < _now() and opp["status"] in ("active", "queued"):
        reasons.append(f"Next-action due date {opp['due_at']} has passed.")
    progress = _has_progress(attempts)
    if len(attempts) >= 3 and not progress:
        text = " ".join(f"{a['outcome']} {a['note']}".lower() for a in attempts)
        likely = [dim for dim, words in _STALL_SIGNALS.items() if any(w in text for w in words)]
        reasons.append(
            f"{len(attempts)} attempts with no progress signal "
            f"(reply/meeting/deposit/shortlist/payment). Likely failure point: "
            f"{', '.join(likely) or 'unclear from outcomes — inspect demand, offer, price, channel, message, trust, delivery'}.")
    if opp.get("red_flags"):
        reasons.append(f"Red-flagged at intake ({opp['red_flags']}) — do not pursue.")
    if not reasons:
        recommendation = "Moving — keep the current approach; finish JARVIS's part before asking Sir for anything."
    elif opp.get("red_flags") or (len(attempts) >= 3 and not progress):
        recommendation = ("Change one thing (demand/offer/price/channel/message/trust/delivery) "
                          "and test again — or pause/close. Evidence above; never call a failing idea a success.")
    else:
        recommendation = "Fix the missing next action/date first, then re-test."
    if opp.get("stop_limit") and "stop" in opp["stop_limit"].lower() and len(attempts) >= 3:
        recommendation += f" Stop limit noted: {opp['stop_limit']}."
    return {"opportunity_id": opportunity_id, "title": opp["title"], "stage": opp["stage"],
            "status": opp["status"], "attempts": len(attempts), "progress_signal": progress,
            "stall_reasons": reasons, "recommendation": recommendation}


# ---- Fastest lawful cash (30 days) ----

def fastest_cash_30(now: datetime | None = None, limit: int = 5) -> dict[str, Any]:
    now = now or _now()
    horizon = now + timedelta(days=30)
    with db.connect() as conn:
        rows = [_row_to_dict(r) for r in conn.execute(
            "SELECT * FROM engine_opportunities WHERE status IN ('active','queued') "
            "AND score_speed >= 4 ORDER BY score_speed DESC, engine_score DESC").fetchall()]
    ranked = []
    for opp in rows:
        due = _parse_dt(opp.get("due_at"))
        scored = engine_score(opp["score_demand"], opp["score_ability"], opp["score_access"],
                              opp["score_profit"], opp["score_speed"])
        if not scored["pursue"] or opp.get("red_flags"):
            continue
        if due is not None and due > horizon and opp["stage"] in ("verify", "plan"):
            continue
        ranked.append({**pipeline_row(opp),
                       "why_fast": f"speed {opp['score_speed']}/5 · score {opp['engine_score']}/25 · stage {opp['stage']}"})
    return {"window_days": 30, "count": len(ranked[:limit]), "fastest": ranked[: int(limit or 5)],
            "rule": ("Estimates until cash is recorded. Investments are explained, never "
                     "executed by JARVIS; Sir decides and executes.")}


# ---- Books + campaigns ----

def book_add(title: str, reader: str = "", promise: str = "", cover_notes: str = "",
             description: str = "", keywords: str = "", price: float | None = None,
             currency: str = "NGN", channels: str = "", launch_plan: str = "",
             promo_plan: str = "", status: str = "concept") -> dict[str, Any]:
    if not (title or "").strip():
        raise WealthEngineError("book_add needs a title.")
    book_id = _uid()
    created = utc_iso()
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO engine_books(id,title,reader,promise,cover_notes,description,keywords,"
            "price,currency,channels,launch_plan,promo_plan,status,created_at,updated_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (book_id, title, reader, promise, cover_notes, description, keywords, price,
             currency or "NGN", channels, launch_plan, promo_plan, status, created, created))
    return {"book_id": book_id, "title": title,
            "kdp_note": "Follow KDP rules including AI-content disclosure; books are one income stream among many."}


def book_list(limit: int = 50) -> dict[str, Any]:
    with db.connect() as conn:
        rows = [_row_to_dict(r) for r in conn.execute(
            "SELECT * FROM engine_books ORDER BY created_at DESC LIMIT ?",
            (max(1, min(int(limit or 50), 200)),)).fetchall()]
    return {"count": len(rows), "books": rows}


def campaign_record(offer: str, platform: str = "", audience: str = "", hook: str = "",
                    asset: str = "", call_to_action: str = "", timing: str = "",
                    viewers: int = 0, leads: int = 0, customers: int = 0,
                    repeat_customers: int = 0) -> dict[str, Any]:
    """Record/update one campaign funnel row (upsert by offer+platform)."""
    if not (offer or "").strip():
        raise WealthEngineError("campaign_record needs an offer.")
    now = utc_iso()
    with db.connect() as conn:
        existing = conn.execute(
            "SELECT id FROM engine_campaigns WHERE offer=? AND platform=?",
            (offer, platform)).fetchone()
        if existing:
            conn.execute(
                "UPDATE engine_campaigns SET audience=?,hook=?,asset=?,call_to_action=?,timing=?,"
                "viewers=?,leads=?,customers=?,repeat_customers=?,updated_at=? WHERE id=?",
                (audience, hook, asset, call_to_action, timing, int(viewers or 0),
                 int(leads or 0), int(customers or 0), int(repeat_customers or 0), now, existing[0]))
            campaign_id = existing[0]
        else:
            campaign_id = _uid()
            conn.execute(
                "INSERT INTO engine_campaigns(id,offer,platform,audience,hook,asset,call_to_action,"
                "timing,viewers,leads,customers,repeat_customers,created_at,updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (campaign_id, offer, platform, audience, hook, asset, call_to_action, timing,
                 int(viewers or 0), int(leads or 0), int(customers or 0),
                 int(repeat_customers or 0), now, now))
        row = conn.execute("SELECT * FROM engine_campaigns WHERE id=?", (campaign_id,)).fetchone()
    funnel = _row_to_dict(row)
    steps = [("viewer→lead", funnel["viewers"], funnel["leads"]),
             ("lead→customer", funnel["leads"], funnel["customers"]),
             ("customer→repeat", funnel["customers"], funnel["repeat_customers"])]
    weakest = min(steps, key=lambda s: (s[2] / s[1]) if s[1] else 1.0)
    funnel["weakest_step"] = f"{weakest[0]} ({weakest[1]} → {weakest[2]}) — improve this first"
    return funnel


def _recorded_cash(since: datetime) -> dict[str, Any]:
    """Recorded business_transactions per currency since a date. Never summed across currencies."""
    txns = db.list_business_transactions(limit=2000)
    by_currency: dict[str, dict[str, float]] = {}
    for txn in txns:
        when = _parse_dt(txn.get("txn_date") or txn.get("created_at"))
        if when is None or when < since:
            continue
        bucket = by_currency.setdefault(txn.get("currency") or "", {"income": 0.0, "expense": 0.0})
        bucket["income" if txn.get("kind") == "income" else "expense"] += float(txn.get("amount") or 0)
    for bucket in by_currency.values():
        bucket["profit"] = round(bucket["income"] - bucket["expense"], 2)
    return by_currency


# ---- Reports ----

def wealth_report(period: str = "daily", now: datetime | None = None) -> dict[str, Any]:
    now = now or _now()
    period = (period or "daily").lower()
    if period not in ("daily", "weekly", "monthly"):
        raise WealthEngineError("period must be daily, weekly or monthly.")
    window = {"daily": timedelta(days=1), "weekly": timedelta(days=7),
              "monthly": timedelta(days=30)}[period]
    since = now - window
    with db.connect() as conn:
        opps = [_row_to_dict(r) for r in conn.execute(
            "SELECT * FROM engine_opportunities ORDER BY engine_score DESC").fetchall()]
        attempts = conn.execute("SELECT COUNT(*) FROM engine_attempts WHERE created_at>=?",
                                (since.isoformat(),)).fetchone()[0]
    by_stage: dict[str, int] = {}
    for opp in opps:
        by_stage[opp["stage"]] = by_stage.get(opp["stage"], 0) + 1
    active = [o for o in opps if o["status"] == "active"]
    deadlines = []
    for opp in opps:
        due = _parse_dt(opp.get("due_at"))
        if due is not None and now <= due <= now + timedelta(days=7) and opp["status"] != "closed":
            deadlines.append(pipeline_row(opp))
    stalled = []
    for opp in opps:
        if opp["status"] in ("active", "queued"):
            diag = diagnose(opp["id"])
            if diag["stall_reasons"]:
                stalled.append({"title": opp["title"], "reasons": diag["stall_reasons"]})
    new_count = sum(1 for o in opps if (_parse_dt(o.get("created_at")) or since) >= since)
    cash = _recorded_cash(since)
    profile = profile_get()
    report: dict[str, Any] = {
        "period": period,
        "generated_at": now.isoformat(),
        "new_opportunities": new_count,
        "pipeline_by_stage": by_stage,
        "active_execution": [pipeline_row(o) for o in active],
        "active_count": len(active),
        "attempts_in_window": attempts,
        "deadlines_7d": deadlines,
        "cash_recorded": cash,
        "cash_rule": "Recorded transactions only, per currency, never summed across currencies; estimates are not cash.",
        "stalled": stalled,
        "pipeline": [pipeline_row(o) for o in opps],
    }
    if period == "monthly":
        target = profile.get("income_target")
        report["monthly_target"] = target
        report["target_currency"] = profile.get("budget_currency", "")
        if target:
            recorded = cash.get(profile.get("budget_currency", ""), {}).get("profit", 0.0)
            report["target_gap_same_currency"] = round(float(target) - float(recorded), 2)
            report["target_note"] = "Gap computed only when recorded cash uses the target currency."
    if period == "daily":
        report["today_actions"] = [f"{o['title']}: {o['next_action'] or '(no next action set)'}"
                                   for o in active] or ["No active execution — promote from the ranked queue (max 3)."]
    if period == "weekly":
        report["stop_recommendations"] = [
            s for s in stalled if any("attempts with no progress" in r for r in s["reasons"])]
    return report
