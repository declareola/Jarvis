"""Learning & self-improvement loop.

JARVIS learns from evidence, never from guessing: Sir's up/down feedback on
replies, which memories actually get recalled, repeated tool failures, stale
registers and security findings are folded into a saved review with concrete
proposals. Proposals are advisory — turning them into tasks uses the normal
approval-gated task tools. Durable lessons Sir (or JARVIS, in chat) records
become `learning` memories that the normal recall path surfaces again.
"""

from __future__ import annotations

import time
from typing import Any

_last_review_at: float = 0.0


def record_feedback(message_id: str, rating: int, note: str = "") -> dict[str, Any]:
    import db

    row = db.add_feedback(message_id=message_id, rating=rating, note=note)
    return {"feedback": row}


def record_learning(content: str, source: str = "learning loop") -> dict[str, Any]:
    """Persist a durable lesson as a `learning` memory (secret-screened)."""
    import db
    from security import sensitive_content

    text = (content or "").strip()
    if not text:
        raise ValueError("Lesson content must not be empty.")
    secret = sensitive_content(text)
    if secret:
        raise ValueError(secret)
    memory = db.add_memory("preference", f"Learned: {text}", source, status="confirmed")
    return {"memory": memory}


def _failure_patterns(limit: int = 500) -> list[dict[str, Any]]:
    import db

    rows = db.list_log(limit=limit)
    by_tool: dict[str, int] = {}
    total = 0
    for row in rows:
        result = str(row.get("result") or "")
        if '"ok": false' in result.lower().replace(" ", "") or "failed" in result.lower():
            by_tool[row["tool"]] = by_tool.get(row["tool"], 0) + 1
            total += 1
    patterns = [{"tool": tool, "failures": count} for tool, count in sorted(by_tool.items(), key=lambda kv: -kv[1])]
    return patterns[:10] if total else []


def learning_review(save: bool = True) -> dict[str, Any]:
    """Evidence-based self-review: feedback, memory use, failures, backlog."""
    import db
    import sysmon

    feedback = db.feedback_stats()
    usage = db.memory_usage_report()
    patterns = _failure_patterns()
    backlog = sysmon.improvement_backlog()

    proposals: list[dict[str, Any]] = []

    def propose(priority: str, title: str, evidence: str, action: str) -> None:
        proposals.append({"priority": priority, "title": title, "evidence": evidence, "action": action})

    if feedback["down"] > feedback["up"] and feedback["down"] >= 3:
        propose("high", "User corrections are outweighing praise",
                f"Feedback so far: {feedback['up']} helpful, {feedback['down']} not helpful.",
                "Ask Sir which reply types miss the mark, record the pattern with record_learning, and prefer clarifying questions on those topics.")
    for note in feedback.get("down_notes") or []:
        propose("medium", "Apply a correction Sir already gave", note,
                "Fold this correction into how similar requests are handled; record it as a learning memory if it generalises.")
    for pattern in patterns[:3]:
        if pattern["failures"] >= 3:
            propose("medium", f"Fix repeated failures in {pattern['tool']}",
                    f"{pattern['failures']} failure-like results for {pattern['tool']} in recent log entries.",
                    "Open the action log for the exact errors, fix the configuration or input pattern, then re-test the tool.")
    if usage["never_used"] >= 10:
        propose("low", "Review unused memories",
                f"{usage['never_used']} of {usage['total']} memories have never been recalled.",
                "Ask Sir whether the never-used samples should be kept, merged, or expired; never delete confirmed memories silently.")
    if usage["stale_candidates"]:
        propose("low", "Refresh stale, rarely-used memories",
                f"{len(usage['stale_candidates'])} confirmed memor(ies) older than 90 days with at most one use.",
                "Confirm each with Sir and re-save the still-true ones so recall stays trustworthy.")
    for item in backlog:
        if item["priority"] == "high":
            propose("high", item["title"], item["evidence"], item["action"])

    report: dict[str, Any] = {
        "feedback": feedback,
        "memory_usage": {
            "total": usage["total"], "ever_used": usage["ever_used"],
            "never_used": usage["never_used"],
            "most_used": usage["most_used"][:5],
            "stale_candidates": len(usage["stale_candidates"]),
        },
        "failure_patterns": patterns,
        "improvement_backlog_size": len(backlog),
        "proposals": proposals,
        "summary": (
            f"{feedback['up']} helpful / {feedback['down']} unhelpful ratings; "
            f"{usage['ever_used']} of {usage['total']} memories in active use; "
            f"{len(proposals)} improvement proposal(s)."
        ),
    }
    if save:
        saved = db.save_learning_review(report)
        report = {**report, "review_id": saved["review_id"], "created_at": saved["created_at"]}
    return report


def maybe_weekly_review() -> dict[str, Any] | None:
    """Scheduler hook: run at most one saved review per week."""
    global _last_review_at
    import db

    now = time.monotonic()
    if _last_review_at and (now - _last_review_at) < 3600:
        return None
    latest = db.latest_learning_review_at()
    if latest:
        from security import parse_utc, utc_iso
        from datetime import timedelta

        age = parse_utc(utc_iso()) - parse_utc(latest)
        if age < timedelta(days=7):
            return None
    _last_review_at = now
    try:
        report = learning_review(save=True)
    except Exception:  # noqa: BLE001 - the loop must survive a failed review
        return None
    high = [p for p in report.get("proposals", []) if p.get("priority") == "high"]
    if high:
        try:
            db.add_notification(
                "learning_review",
                f"Weekly self-review: {len(high)} high-priority improvement(s) proposed. See Mission Control.",
            )
        except Exception:  # noqa: BLE001
            pass
    return report


def reset_review_clock() -> None:
    global _last_review_at
    _last_review_at = 0.0
