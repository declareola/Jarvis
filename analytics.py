"""Predictive intelligence over tabular data (departments 05 and 11).

Stdlib-only statistics that are honest about their limits: linear trend,
exponential smoothing and moving-average forecasts with residual-based
error, z-score/IQR anomaly detection, Pearson correlations, and compound
what-if scenarios. Every result is labelled with its method and sample size;
nothing is presented as certainty.
"""

from __future__ import annotations

import csv
import io
import math
import statistics
from pathlib import Path
from typing import Any

from security import sensitive_content


class AnalyticsError(Exception):
    pass


def load_csv(path: Path, max_bytes: int = 2 * 1024 * 1024) -> dict[str, Any]:
    """Load a CSV from an approved path (caller resolves it). Sensitive data refused."""
    try:
        if path.stat().st_size > max_bytes:
            raise AnalyticsError(f"CSV exceeds the {max_bytes // 1024} KB analysis limit.")
        text = path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError as exc:
        raise AnalyticsError(f"Could not read CSV ({exc.__class__.__name__}).") from exc
    if sensitive_content(text[:5000]):
        raise AnalyticsError("Refused: this CSV appears to contain sensitive data.")
    try:
        reader = csv.DictReader(io.StringIO(text))
        if not reader.fieldnames:
            raise AnalyticsError("CSV has no header row.")
        rows = list(reader)[:100_000]
        fieldnames = list(reader.fieldnames)
    except csv.Error as exc:
        raise AnalyticsError(f"CSV could not be parsed ({exc.__class__.__name__}).") from exc

    numeric: list[str] = []
    parsed: dict[str, list[float | None]] = {}
    for name in fieldnames:
        values: list[float | None] = []
        numbers: list[float] = []
        present = 0
        ok = 0
        for row in rows:
            raw = (row.get(name) or "").strip()
            if raw:
                present += 1
                try:
                    number = float(raw.replace(",", "").replace("%", ""))
                    numbers.append(number); ok += 1; values.append(number); continue
                except ValueError:
                    pass
            values.append(None)
        parsed[name] = values
        if present and numbers and ok >= 0.8 * present:
            numeric.append(name)
    return {"fieldnames": fieldnames, "rows": rows, "numeric_columns": numeric, "parsed": parsed}


def _clean_series(values: list[float]) -> list[float]:
    return [float(v) for v in values if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v))]


def _errors(actual: list[float], predicted: list[float]) -> dict[str, float]:
    pairs = list(zip(actual, predicted))
    if not pairs:
        return {"mae": 1e18, "rmse": 1e18, "mape_percent": 1e18}
    abs_errors = [abs(a - p) for a, p in pairs]
    squared = [(a - p) ** 2 for a, p in pairs]
    mape_terms = [abs(a - p) / abs(a) for a, p in pairs if a != 0]
    return {
        "mae": round(statistics.fmean(abs_errors), 6),
        "rmse": round(math.sqrt(statistics.fmean(squared)), 6),
        "mape_percent": round(100 * statistics.fmean(mape_terms), 3) if mape_terms else 0.0,
    }


def _linear_fit(values: list[float]) -> tuple[float, float]:
    n = len(values)
    x_mean = (n - 1) / 2
    y_mean = statistics.fmean(values)
    denominator = sum((x - x_mean) ** 2 for x in range(n))
    slope = sum((x - x_mean) * (y - y_mean) for x, y in enumerate(values)) / denominator if denominator else 0.0
    intercept = y_mean - slope * x_mean
    return slope, intercept


def forecast_series(values: list[float], periods: int = 3, method: str = "auto") -> dict[str, Any]:
    """Forecast the next `periods` points. Methods: auto, linear, smoothing, moving_average, naive."""
    series = _clean_series(values)
    if len(series) < 3:
        raise AnalyticsError("Forecasting needs at least 3 numeric observations. No forecast invented.")
    if not (1 <= periods <= 24):
        raise AnalyticsError("Forecast periods must be between 1 and 24.")
    method = (method or "auto").lower()
    if method not in {"auto", "linear", "smoothing", "moving_average", "naive"}:
        raise AnalyticsError("Forecast method must be auto, linear, smoothing, moving_average or naive.")

    # In-sample fits for honest model selection/reporting.
    slope, intercept = _linear_fit(series)
    linear_fitted = [intercept + slope * x for x in range(len(series))]

    best_alpha, best_smoothed, best_fitted = 0.3, [series[0]], [series[0]]
    for alpha in (0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9):
        smoothed = [series[0]]
        fitted = [series[0]]
        for value in series[1:]:
            fitted.append(smoothed[-1])
            smoothed.append(alpha * value + (1 - alpha) * smoothed[-1])
        if _errors(series[1:], fitted[1:])["mae"] < _errors(series[1:], best_fitted[1:])["mae"]:
            best_alpha, best_smoothed, best_fitted = alpha, smoothed, fitted

    window = max(2, min(5, len(series) // 2))
    ma_fitted: list[float] = []
    for i in range(len(series)):
        history = series[max(0, i - window + 1): i + 1]
        ma_fitted.append(statistics.fmean(history))

    candidates = {
        "linear": {"fitted": linear_fitted, "errors": _errors(series, linear_fitted),
                   "forecast": [intercept + slope * x for x in range(len(series), len(series) + periods)]},
        "smoothing": {"fitted": best_fitted, "errors": _errors(series[1:], best_fitted[1:]),
                      "forecast": [best_smoothed[-1]] * periods},
        "moving_average": {"fitted": ma_fitted, "errors": _errors(series, ma_fitted),
                           "forecast": [statistics.fmean(series[-window:])] * periods},
        "naive": {"fitted": [series[0]] + series[:-1], "errors": _errors(series[1:], series[:-1]),
                  "forecast": [series[-1]] * periods},
    }
    chosen_name = min(candidates, key=lambda name: candidates[name]["errors"]["mae"]) if method == "auto" else method
    chosen = candidates[chosen_name]

    residuals = [a - f for a, f in zip(series, chosen["fitted"])]
    residual_sd = statistics.pstdev(residuals) if len(residuals) > 1 else 0.0
    last = len(series)
    forecast = []
    for step in range(1, periods + 1):
        value = round(float(chosen["forecast"][step - 1]), 6)
        margin = round(1.96 * residual_sd * math.sqrt(step), 6) if residual_sd else 0.0
        forecast.append({
            "step": step, "index": last + step - 1, "value": value,
            "lower_95": round(value - margin, 6), "upper_95": round(value + margin, 6),
        })
    return {
        "method_chosen": chosen_name,
        "method_requested": method,
        "observations": len(series),
        "last_value": round(series[-1], 6),
        "trend_slope_per_step": round(slope, 6),
        "smoothing_alpha": best_alpha if chosen_name == "smoothing" else None,
        "in_sample_errors": chosen["errors"],
        "all_methods_mae": {name: data["errors"]["mae"] for name, data in candidates.items()},
        "forecast": forecast,
        "caveat": "Forecast from JARVIS's own history only. Intervals are rough (residual-based) and no external shocks are modelled.",
    }


def detect_anomalies(values: list[float], labels: list[Any] | None = None, method: str = "zscore", threshold: float = 3.0) -> dict[str, Any]:
    series = _clean_series(values)
    if len(series) < 4:
        raise AnalyticsError("Anomaly detection needs at least 4 numeric observations.")
    method = (method or "zscore").lower()
    threshold = float(threshold)
    anomalies: list[dict[str, Any]] = []
    if method == "zscore":
        mean = statistics.fmean(series)
        sd = statistics.pstdev(series)
        if sd == 0:
            return {"method": method, "threshold": threshold, "observations": len(series), "anomalies": [],
                    "note": "All values are identical, so there is nothing anomalous to flag."}
        for i, value in enumerate(values):
            if not isinstance(value, (int, float)) or isinstance(value, bool):
                continue
            z = (float(value) - mean) / sd
            if abs(z) >= threshold:
                anomalies.append({"index": i, "label": labels[i] if labels and i < len(labels) else None,
                                  "value": float(value), "score": round(z, 3), "reason": f"|z| = {abs(z):.2f} >= {threshold}"})
    elif method == "iqr":
        ordered = sorted(series)
        def percentile(p: float) -> float:
            pos = p * (len(ordered) - 1)
            lo = math.floor(pos); hi = math.ceil(pos)
            return ordered[lo] if lo == hi else ordered[lo] + (ordered[hi] - ordered[lo]) * (pos - lo)
        q1, q3 = percentile(0.25), percentile(0.75)
        iqr = q3 - q1
        if iqr == 0:
            return {"method": method, "threshold": threshold, "observations": len(series), "anomalies": [],
                    "note": "Interquartile range is zero, so no IQR anomalies can be flagged."}
        low, high = q1 - 1.5 * iqr, q3 + 1.5 * iqr
        for i, value in enumerate(values):
            if not isinstance(value, (int, float)) or isinstance(value, bool):
                continue
            v = float(value)
            if v < low or v > high:
                anomalies.append({"index": i, "label": labels[i] if labels and i < len(labels) else None,
                                  "value": v, "score": round((v - q3) / iqr, 3),
                                  "reason": f"Outside IQR fences [{round(low, 4)}, {round(high, 4)}]"})
    else:
        raise AnalyticsError("Anomaly method must be zscore or iqr.")
    return {"method": method, "threshold": threshold, "observations": len(series), "anomalies": anomalies,
            "count": len(anomalies)}


def pearson(xs: list[float], ys: list[float]) -> float:
    pairs = [(x, y) for x, y in zip(xs, ys) if x is not None and y is not None]
    if len(pairs) < 3:
        return 0.0
    x_mean = statistics.fmean(p[0] for p in pairs); y_mean = statistics.fmean(p[1] for p in pairs)
    num = sum((x - x_mean) * (y - y_mean) for x, y in pairs)
    den = math.sqrt(sum((x - x_mean) ** 2 for x, _ in pairs) * sum((y - y_mean) ** 2 for _, y in pairs))
    return round(num / den, 4) if den else 0.0


def correlations(parsed: dict[str, list[float | None]], columns: list[str]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for i, a in enumerate(columns):
        for b in columns[i + 1:]:
            out.append({"a": a, "b": b, "pearson": pearson(parsed[a], parsed[b])})
    return sorted(out, key=lambda item: -abs(item["pearson"]))


def simulate_scenario(current: float, growth_rates: dict[str, float], periods: int = 12,
                      contribution_per_period: float = 0.0) -> dict[str, Any]:
    """Compound-growth what-if scenarios. Assumptions in, arithmetic out."""
    if not (1 <= periods <= 120):
        raise AnalyticsError("Scenario periods must be between 1 and 120.")
    if not growth_rates:
        raise AnalyticsError("At least one growth-rate scenario is required.")
    scenarios: dict[str, Any] = {}
    for name, rate in growth_rates.items():
        r = float(rate)
        if r <= -1 or r > 10:
            raise AnalyticsError(f"Scenario '{name}' growth rate is out of range.")
        values: list[float] = []
        value = float(current)
        for _ in range(periods):
            value = value * (1 + r) + float(contribution_per_period)
            values.append(round(value, 6))
        scenarios[str(name)] = {
            "growth_per_period": r, "final": values[-1] if values else round(float(current), 6),
            "change": round((values[-1] - float(current)) if values else 0.0, 6),
            "series": values,
        }
    return {"current": float(current), "periods": periods,
            "contribution_per_period": float(contribution_per_period), "scenarios": scenarios,
            "caveat": "Deterministic arithmetic on Sir's stated assumptions, not a prediction."}


def analyse_csv(path: Path, value_column: str, date_column: str = "", periods: int = 3,
                method: str = "auto", anomaly_method: str = "zscore") -> dict[str, Any]:
    loaded = load_csv(path)
    fieldnames = loaded["fieldnames"]; parsed = loaded["parsed"]; rows = loaded["rows"]
    if value_column not in fieldnames:
        raise AnalyticsError(f"No column named '{value_column}'. Columns: {', '.join(fieldnames)}.")
    if value_column not in loaded["numeric_columns"]:
        raise AnalyticsError(f"Column '{value_column}' is not mostly numeric, so it cannot be forecast.")
    if date_column and date_column not in fieldnames:
        raise AnalyticsError(f"No date column named '{date_column}'. Columns: {', '.join(fieldnames)}.")
    raw_values = parsed[value_column]
    clean_pairs = [(i, v) for i, v in enumerate(raw_values) if v is not None]
    values = [v for _, v in clean_pairs]
    labels = []
    for i, _ in clean_pairs:
        if date_column:
            labels.append((rows[i].get(date_column) or "").strip())
        else:
            labels.append(i)
    result: dict[str, Any] = {
        "path": path.name, "value_column": value_column, "date_column": date_column or None,
        "rows": len(rows), "observations": len(values), "numeric_columns": loaded["numeric_columns"],
    }
    result["forecast"] = forecast_series(values, periods=periods, method=method)
    result["anomalies"] = detect_anomalies(raw_values, labels=None, method=anomaly_method)
    # Re-run anomalies on the cleaned sequence so labels line up with the forecast view.
    cleaned_anomalies = detect_anomalies(values, labels=labels, method=anomaly_method)
    result["anomalies"] = cleaned_anomalies
    result["group_trends"] = []
    result["correlations"] = correlations(parsed, loaded["numeric_columns"])[:10]
    return result
