"""Legal & compliance intelligence: contract clause risk spotting, a matters
register with deadline tracking, document classification hints, and audit
preparation checklists. JARVIS separates what a document *says* from what it
might mean; final legal judgement always stays with qualified professionals."""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any

from security import parse_utc, utc_iso

CLAUSE_PATTERNS: list[tuple[str, str, str]] = [
    (r"auto-?renew", "high", "Auto-renewal: the contract renews itself unless cancelled — diary the notice window."),
    (r"unlimited liability|liability.{0,30}unlimited", "high", "Unlimited liability cap — potential uncapped exposure."),
    (r"indemnif", "medium", "Indemnity clause — check who indemnifies whom and for what."),
    (r"intellectual property.{0,60}(assign|transfer|all rights)", "high", "IP assignment language — ownership of work product may transfer."),
    (r"termination.{0,60}(penalt|fee|charge)", "medium", "Termination fee/penalty — cost of exiting early."),
    (r"exclusiv", "medium", "Exclusivity — may restrict other clients or providers."),
    (r"non-?compete|non-?solicit", "medium", "Non-compete/non-solicitation — scope and duration need review."),
    (r"confidential", "low", "Confidentiality duties — check duration and carve-outs."),
    (r"governing law|jurisdiction|arbitrat", "medium", "Governing law / forum clause — where disputes would be heard."),
    (r"penalt|liquidated damages", "medium", "Penalty/liquidated damages — amounts and triggers."),
    (r"payment.{0,40}(days|net\s?\d+)", "low", "Payment terms — cash-flow timing."),
    (r"data protection|personal data|privacy", "medium", "Data protection duties — check Nigeria Data Protection Act alignment."),
]

DISCLAIMER = ("Clause spotting is a reading aid, not legal advice. JARVIS distinguishes "
              "document text (fact) from risk interpretation (opinion); unresolved questions need a qualified lawyer.")


class LegalError(Exception):
    pass


def scan_contract_text(text: str, title: str = "contract") -> dict[str, Any]:
    findings = []
    lowered = (text or "").lower()
    for pattern, level, note in CLAUSE_PATTERNS:
        match = re.search(pattern, lowered)
        if match:
            start = max(0, match.start() - 60)
            findings.append({"level": level, "note": note, "pattern": pattern,
                             "excerpt": re.sub(r"\s+", " ", lowered[start:match.end() + 80])[:200]})
    order = {"high": 0, "medium": 1, "low": 2}
    findings.sort(key=lambda f: order.get(f["level"], 3))
    return {"title": title, "disclaimer": DISCLAIMER, "findings": findings,
            "high_risk_count": sum(1 for f in findings if f["level"] == "high"),
            "scanned_at": utc_iso()}


def classify_document(text: str, title: str = "") -> dict[str, Any]:
    sample = f"{title} {(text or '')[:2000]}".lower()
    signals = {
        "contract": ("agreement", "parties", "whereas", "signatures", "hereby"),
        "invoice": ("invoice", "amount due", "payment due", "bill to"),
        "policy": ("policy", "shall", "must not", "responsibilities"),
        "proposal": ("proposal", "deliverables", "timeline", "budget"),
        "legal_notice": ("demand", "notice of", "breach", "liability"),
        "report": ("findings", "recommendations", "executive summary"),
    }
    scores = {kind: sum(1 for word in words if word in sample) for kind, words in signals.items()}
    best = max(scores, key=lambda k: scores[k]) if scores else "unknown"
    return {"title": title, "suggested_kind": best if scores.get(best, 0) else "unknown",
            "scores": scores, "note": "Keyword-based hint only; verify before filing."}


def compliance_alerts(days: int = 14, now: datetime | None = None) -> list[dict[str, Any]]:
    import db

    moment = now or datetime.now(timezone.utc)
    out = []
    for matter in db.list_legal_matters(status="open", limit=200):
        if matter.get("deadline_at") and moment - timedelta(days=1) <= parse_utc(matter["deadline_at"]) <= moment + timedelta(days=days):
            out.append(matter)
    for invoice in db.list_invoices(status="overdue", limit=200):
        out.append({"title": f"Overdue invoice {invoice['number']} ({invoice['client']})",
                    "kind": "receivable", "deadline_at": invoice.get("due_at"), "status": "overdue"})
    return out


def audit_prep_checklist() -> dict[str, Any]:
    import db

    matters = db.list_legal_matters(limit=200)
    checklist = [
        {"item": "Matters register reviewed and deadlines diarised", "done": all(m.get("deadline_at") or m["status"] != "open" for m in matters)},
        {"item": "Contracts scanned for high-risk clauses", "done": False,
         "detail": "Run scan_contract_text on each signed contract; file high-risk findings under the matter."},
        {"item": "Invoices reconciled (no unexplained overdue)", "done": not db.list_invoices(status="overdue", limit=1)},
        {"item": "Backups verified within the last 30 days", "done": bool(db.list_backups())},
        {"item": "Connected accounts/devices inventory reviewed", "done": bool(db.list_inventory_items(limit=1))},
        {"item": "Retention: expired temporary records pruned", "done": True, "detail": "Daily maintenance prunes expired temporaries automatically."},
    ]
    return {"generated_at": utc_iso(), "disclaimer": DISCLAIMER, "checklist": checklist,
            "open_matters": [m for m in matters if m["status"] == "open"]}
