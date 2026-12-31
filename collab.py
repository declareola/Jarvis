"""Agent-to-agent collaboration, honestly framed: JARVIS's specialists are
prompt lenses under one orchestrator, not independent agents. This module
runs a structured review panel — each lens examines the same evidence and
must state what would change its mind; disagreements are surfaced, never
averaged away. SIR (the orchestrator's human) adjudicates."""

from __future__ import annotations

from typing import Any

from security import utc_iso

LENSES = ("research", "security", "business", "finance", "operations", "intelligence")

LENS_PROMPTS = {
    "research": "Evidence check: which claims are sourced, which are assumptions, what is missing?",
    "security": "Risk check: what could go wrong, what is exposed, what must be gated?",
    "business": "Value check: who benefits, what is the revenue/cost path, what could kill it?",
    "finance": "Money check: cash committed vs projected, worst-case exposure, reversibility?",
    "operations": "Execution check: steps, owners, deadlines, dependencies, what stalls first?",
    "intelligence": "Pattern check: how does this connect to existing projects, risks and history?",
}


def review_panel(topic: str, evidence: str = "", lenses: list[str] | None = None) -> dict[str, Any]:
    chosen = [l for l in (lenses or LENSES) if l in LENSES] or list(LENSES)
    panel = []
    for lens in chosen:
        panel.append({
            "lens": lens,
            "role_prompt": LENS_PROMPTS[lens],
            "questions_to_answer": [
                LENS_PROMPTS[lens],
                "State your position in one sentence, with the evidence you relied on.",
                "Name the strongest counter-argument and what evidence would change your mind.",
            ],
        })
    return {
        "topic": topic,
        "evidence_supplied": (evidence or "")[:2000],
        "panel": panel,
        "protocol": [
            "Each lens answers independently against the same evidence pack.",
            "Disagreements are listed verbatim — JARVIS does not vote them away.",
            "Sir adjudicates; the adjudicated position can be saved with record_learning.",
        ],
        "generated_at": utc_iso(),
        "note": ("Lens briefs for the single orchestrator (specialists are prompt profiles). "
                 "Real multi-agent debate needs separate model calls per lens — available when Sir routes specialists to distinct models."),
    }


def register_evidence(topic: str) -> dict[str, Any]:
    """Assemble the evidence pack from JARVIS's own registers for a topic."""
    import db

    lowered = topic.lower()
    keywords = [w for w in lowered.split() if len(w) > 3]
    anchor = keywords[0] if keywords else lowered

    def matches(text: str) -> bool:
        return bool(anchor) and anchor in text.lower()

    pack: list[str] = []
    for project in db.list_projects():
        if matches(f"{project['name']} {project.get('objective', '')}"):
            pack.append(f"Project {project['name']} ({project['status']}): {project.get('objective', '')} Next: {project.get('next_action', '')}")
    for report in db.list_research_reports(limit=50):
        if matches(f"{report['title']} {report['question']}"):
            pack.append(f"Research report: {report['title']}")
    for mission in db.list_missions(limit=50):
        if matches(mission["title"]):
            pack.append(f"Mission ({mission['status']}): {mission['title']} — {mission.get('objective', '')}")
    return {"topic": topic, "evidence": "\n".join(pack[:20]),
            "sources": len(pack),
            "note": "Keyword-matched register entries; absence means 'nothing recorded', not 'no evidence exists'."}
