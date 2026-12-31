"""Advanced cybersecurity & digital defence: connected-systems inventory,
phishing/lure detection, password-strength checks (never storing passwords),
backup verification, and security-event correlation. Detection is heuristic
and local; JARVIS reports, Sir (or his tools) responds."""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlparse

from security import parse_utc, utc_iso

PHISHING_SIGNALS = [
    (r"verify\s+(your\s+)?(account|identity|password)", "credential-verification lure"),
    (r"account\s+(suspended|locked|closed)", "account-threat pressure"),
    (r"(urgent|immediately|within\s+24\s+hours)", "artificial urgency"),
    (r"click\s+here\s+to\s+(confirm|unlock|claim)", "generic call-to-action"),
    (r"(gift|prize|lottery|airdrop|reward).{0,40}(claim|won|free)", "prize lure"),
    (r"password.{0,30}(expire|reset\s+required)", "password-expiry lure"),
    (r"bank|wallet".replace("bank|wallet", r"(bank|wallet)"), "financial context — extra care"),
]

LOOKALIKE_HINTS = ("paypa1", "goog1e", "micros0ft", "faceb00k", "instagrams", "whatsapp-verified", "secure-login", "account-verify")


def check_phishing(text: str, url: str = "") -> dict[str, Any]:
    content = f"{text} {url or ''}"
    findings: list[dict[str, Any]] = []
    for pattern, label in PHISHING_SIGNALS:
        if re.search(pattern, content, re.I):
            findings.append({"signal": label})
    host = urlparse(url).hostname or "" if url else ""
    for hint in LOOKALIKE_HINTS:
        if hint in host.lower():
            findings.append({"signal": f"lookalike domain hint: {hint}"})
            break
    score = min(100, len(findings) * 25 + (30 if host and findings else 0))
    verdict = "likely phishing" if score >= 50 else "suspicious" if score >= 25 else "no strong signals"
    return {"verdict": verdict, "risk_score": score, "findings": findings,
            "url_host": host or None,
            "note": "Heuristic screen only — when in doubt, open the official site yourself and never follow the message's links."}


def password_strength(password: str) -> dict[str, Any]:
    """Strength feedback without ever storing or echoing the password."""
    if not password:
        return {"ok": False, "detail": "Empty password."}
    classes = sum([
        any(c.islower() for c in password), any(c.isupper() for c in password),
        any(c.isdigit() for c in password), any(not c.isalnum() for c in password),
    ])
    length = len(password)
    common = password.lower() in {"password", "123456", "12345678", "qwerty", "letmein", "admin", "jarvis2026"}
    if common or length < 8 or classes < 2:
        band = "weak"
    elif length >= 14 and classes >= 3:
        band = "strong"
    elif length >= 20 and classes >= 2:
        band = "good"  # long passphrase: length carries the entropy
    elif length >= 10 and classes >= 3:
        band = "good"
    else:
        band = "fair"
    return {"band": band, "length": length, "character_classes": classes,
            "advice": "Use a long unique passphrase and a password manager; never reuse passwords across accounts." if band in {"weak", "fair"} else "Keep it unique per account and store it in a password manager.",
            "note": "Checked in memory only; nothing was stored or logged."}


def inventory_report(now: datetime | None = None) -> dict[str, Any]:
    import db

    moment = now or datetime.now(timezone.utc)
    items = db.list_inventory_items(limit=500)
    reviews_due = [i for i in items if i.get("review_due_at") and parse_utc(i["review_due_at"]) <= moment]
    by_kind: dict[str, int] = {}
    for item in items:
        by_kind[item["kind"]] = by_kind.get(item["kind"], 0) + 1
    return {"generated_at": utc_iso(moment), "items_total": len(items), "by_kind": by_kind,
            "reviews_overdue": reviews_due,
            "note": "Inventory Sir maintains himself; JARVIS flags review dates, it cannot see inside third-party accounts."}


def backup_verification() -> dict[str, Any]:
    import sqlite3

    import db

    backups = db.list_backups()
    if not backups:
        return {"ok": False, "detail": "No backups exist yet. Create one in Settings.", "backups_checked": 0}
    latest = backups[0]
    from config import CONFIG

    path = str(CONFIG.data_dir / "backups" / latest.get("name", "")) if latest.get("name") else latest.get("path")
    result: dict[str, Any] = {"latest": latest, "backups_checked": 0, "ok": False}
    if path:
        try:
            conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
            try:
                check = conn.execute("PRAGMA integrity_check").fetchone()[0]
                tables = conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table'").fetchone()[0]
            finally:
                conn.close()
            result.update({"integrity_check": check, "tables": tables,
                           "ok": check == "ok", "backups_checked": 1})
        except Exception as exc:  # noqa: BLE001
            result["error"] = f"{exc.__class__.__name__}: {exc}"
    return result


def incident_correlation(hours: int = 24, now: datetime | None = None) -> dict[str, Any]:
    import db

    moment = now or datetime.now(timezone.utc)
    since = moment - timedelta(hours=max(1, min(hours, 24 * 30)))
    events = [e for e in db.list_security_events(limit=200) if parse_utc(e["created_at"]) >= since]
    by_kind: dict[str, int] = {}
    for event in events:
        by_kind[event["kind"]] = by_kind.get(event["kind"], 0) + 1
    signals = []
    if by_kind.get("auth_lockout"):
        signals.append(f"{by_kind['auth_lockout']} auth lockout(s) — possible password guessing against the token endpoint.")
    if by_kind.get("origin_rejected", 0) >= 5:
        signals.append(f"{by_kind['origin_rejected']} rejected origins — something is probing JARVIS from a browser context.")
    return {"generated_at": utc_iso(moment), "window_hours": hours, "events": events,
            "by_kind": by_kind, "signals": signals}
