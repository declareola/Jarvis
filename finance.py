"""Financial Intelligence: the expenses/invoices/debts/budgets registers read
as one cash picture — available vs committed vs projected vs actual. Every
figure is register arithmetic; forecasts are labelled estimates. No money
ever moves here: transactions in the real world stay Sir's explicit action."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any

from security import format_lagos, parse_utc, utc_iso

DISCLAIMER = "Register arithmetic from Sir's own entries; forecasts are estimates, not advice. No funds are moved by JARVIS."


def _month_key(dt: datetime) -> str:
    return dt.strftime("%Y-%m")


def _period_start(period: str, moment: datetime) -> datetime:
    if period == "weekly":
        return (moment - timedelta(days=moment.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    if period == "yearly":
        return moment.replace(month=1, day=1, hour=0, minute=0, second=0, microsecond=0)
    return moment.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def _sum_by_currency(rows: list[dict[str, Any]]) -> dict[str, float]:
    totals: dict[str, float] = defaultdict(float)
    for row in rows:
        totals[row.get("currency") or "NGN"] += float(row.get("amount") or 0)
    return {k: round(v, 2) for k, v in sorted(totals.items())}


def cash_picture(now: datetime | None = None) -> dict[str, Any]:
    import db

    moment = now or datetime.now(timezone.utc)
    expenses = db.list_expenses(limit=1000)
    income_rows = [e for e in expenses if e["kind"] == "income"]
    expense_rows = [e for e in expenses if e["kind"] != "income"]
    invoices = db.list_invoices(limit=500)
    unpaid_sent = [i for i in invoices if i["status"] in {"sent", "overdue"}]
    debts = [d for d in db.list_debts(limit=200) if d["status"] == "open"]

    window_start = moment - timedelta(days=30)
    income_30d = _sum_by_currency([e for e in income_rows if parse_utc(e["spent_at"]) >= window_start])
    expense_30d = _sum_by_currency([e for e in expense_rows if parse_utc(e["spent_at"]) >= window_start])

    overdue_invoices = [i for i in unpaid_sent if i.get("due_at") and parse_utc(i["due_at"]) < moment]
    return {
        "generated_at": utc_iso(moment), "generated_lagos": format_lagos(moment),
        "note": DISCLAIMER,
        "actual_income_total": _sum_by_currency(income_rows),
        "actual_expenses_total": _sum_by_currency(expense_rows),
        "income_last_30d": income_30d,
        "expenses_last_30d": expense_30d,
        "net_last_30d": {cur: round(income_30d.get(cur, 0) - expense_30d.get(cur, 0), 2)
                         for cur in set(income_30d) | set(expense_30d)},
        "projected_income_unpaid_invoices": _sum_by_currency(unpaid_sent),
        "committed_debts": _sum_by_currency(debts),
        "overdue_invoices": overdue_invoices,
        "counts": {"income_entries": len(income_rows), "expense_entries": len(expense_rows),
                   "unpaid_invoices": len(unpaid_sent), "open_debts": len(debts)},
    }


def budget_status(now: datetime | None = None) -> list[dict[str, Any]]:
    import db

    moment = now or datetime.now(timezone.utc)
    out = []
    for budget in db.list_budgets(limit=200):
        start = _period_start(budget.get("period") or "monthly", moment)
        spent = sum(
            float(e["amount"]) for e in db.list_expenses(limit=1000, category=budget["category"])
            if e["kind"] != "income" and parse_utc(e["spent_at"]) >= start
            and (e.get("currency") or "NGN") == (budget.get("currency") or "NGN")
        )
        amount = float(budget["amount"])
        out.append({
            **budget, "spent_this_period": round(spent, 2),
            "percent_used": round(100 * spent / amount, 1) if amount else None,
            "over_budget": spent > amount, "remaining": round(amount - spent, 2),
        })
    return out


def subscriptions_due(days: int = 14, now: datetime | None = None) -> list[dict[str, Any]]:
    import db

    moment = now or datetime.now(timezone.utc)
    out = []
    for expense in db.list_expenses(limit=1000):
        if not expense.get("subscription"):
            continue
        renewal = expense.get("renewal_at")
        if renewal and moment <= parse_utc(renewal) <= moment + timedelta(days=days):
            out.append({**expense, "days_until_renewal": (parse_utc(renewal).date() - moment.date()).days})
    return sorted(out, key=lambda x: x["renewal_at"])


def anomalies(now: datetime | None = None) -> list[dict[str, Any]]:
    """Category spend this month vs the average of the prior 3 months."""
    import db

    moment = now or datetime.now(timezone.utc)
    expenses = [e for e in db.list_expenses(limit=2000) if e["kind"] != "income"]
    this_month = _month_key(moment)
    by_cat_month: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for expense in expenses:
        by_cat_month[expense["category"]][_month_key(parse_utc(expense["spent_at"]))] += float(expense["amount"])

    out = []
    for category, months in by_cat_month.items():
        current = months.get(this_month, 0.0)
        prior = [v for k, v in months.items() if k < this_month][-3:]
        if current > 0 and prior:
            average = sum(prior) / len(prior)
            if average > 0 and current >= average * 1.5:
                out.append({"category": category, "this_month": round(current, 2),
                            "prior_3mo_average": round(average, 2),
                            "multiple": round(current / average, 2)})
    return sorted(out, key=lambda x: -x["multiple"])


def cashflow_forecast(periods: int = 3, now: datetime | None = None) -> dict[str, Any]:
    """Monthly income/expense series forecast with the analytics engine."""
    import analytics
    import db

    moment = now or datetime.now(timezone.utc)
    expenses = db.list_expenses(limit=2000)
    months: list[str] = []
    cursor = moment.replace(day=1)
    for _ in range(6):  # trailing six months ending with the current one
        months.append(_month_key(cursor))
        cursor = (cursor - timedelta(days=1)).replace(day=1)
    months = sorted(set(months))
    income_series, expense_series = [], []
    for month in months:
        income_series.append(sum(float(e["amount"]) for e in expenses
                                 if e["kind"] == "income" and _month_key(parse_utc(e["spent_at"])) == month))
        expense_series.append(sum(float(e["amount"]) for e in expenses
                                  if e["kind"] != "income" and _month_key(parse_utc(e["spent_at"])) == month))
    result: dict[str, Any] = {"months_observed": months, "note": DISCLAIMER}
    for label, series in (("income", income_series), ("expenses", expense_series)):
        if sum(1 for v in series if v) >= 2:
            result[label] = analytics.forecast_series(series, periods=max(1, min(periods, 12)), method="auto")
    return result


def profitability(now: datetime | None = None, months_back: int = 3) -> dict[str, Any]:
    import db

    moment = now or datetime.now(timezone.utc)
    start = moment - timedelta(days=30 * max(months_back, 1))
    rows = [e for e in db.list_expenses(limit=2000) if parse_utc(e["spent_at"]) >= start]
    income = _sum_by_currency([e for e in rows if e["kind"] == "income"])
    expense = _sum_by_currency([e for e in rows if e["kind"] != "income"])
    by_category: dict[str, float] = defaultdict(float)
    for expense_row in (e for e in rows if e["kind"] != "income"):
        by_category[expense_row["category"]] -= float(expense_row["amount"])
    for income_row in (e for e in rows if e["kind"] == "income"):
        by_category[income_row["category"]] += float(income_row["amount"])
    return {
        "generated_at": utc_iso(moment), "note": DISCLAIMER,
        "period_days": 30 * max(months_back, 1),
        "income": income, "expenses": expense,
        "net_by_category": {k: round(v, 2) for k, v in sorted(by_category.items())},
    }
