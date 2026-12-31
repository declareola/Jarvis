"""Scientific & innovation intelligence: hypothesis scaffolding, experiment
plans, evidence/feasibility checklists and reproducibility reviews. JARVIS
structures the enquiry and connects it to the research register; it does not
run wet-lab work or claim findings it has not measured."""

from __future__ import annotations

from typing import Any

from security import utc_iso


def hypothesis_template(question: str, variables: list[str] | None = None,
                        null_hypothesis: str = "") -> dict[str, Any]:
    text = (question or "").strip()
    if not text:
        raise ValueError("A research question is required.")
    vars_list = [str(v)[:80] for v in (variables or [])][:10]
    return {
        "research_question": text,
        "variables": vars_list,
        "null_hypothesis": null_hypothesis or f"There is no measurable relationship involving: {', '.join(vars_list) or '(variables to be defined)'}.",
        "alternative_hypothesis": f"Operationalised: {text} — with the variables above measured as defined in the experiment plan.",
        "experiment_plan": [
            "Define each variable: name, unit, instrument/source, allowed values.",
            "Pre-register the hypothesis, sample and analysis before collecting data.",
            "Controls: what stays constant, what is randomised, who/what is the comparison group.",
            "Ethics & permissions: consent, permits, data protection (NDPC where personal data is involved).",
            "Analysis plan: tests, significance level, handling of missing data — fixed in advance.",
            "Reproducibility pack: raw data, cleaning steps, code/version, parameter list.",
        ],
        "generated_at": utc_iso(),
        "note": "Template only — methods need domain review before any real experiment.",
    }


FEASIBILITY_CHECKS = [
    ("Data availability", "Can the needed data be obtained legally and practically?"),
    ("Instrumentation", "Are reliable instruments/tools available and calibrated?"),
    ("Cost", "Is the full cost (equipment, time, consumables) budgeted?"),
    ("Time", "Does the timeline fit the available window?"),
    ("Skills", "Is competent execution available or trainable?"),
    ("Ethics/permissions", "Are consents, permits and approvals in place?"),
    ("Safety", "Are hazards identified with mitigations?"),
]


def feasibility_assessment(idea: str, answers: dict[str, bool] | None = None) -> dict[str, Any]:
    provided = answers or {}
    checks = []
    score = 0
    for name, prompt in FEASIBILITY_CHECKS:
        key = name.lower().replace(" ", "_").replace("/", "_")
        answer = provided.get(key, provided.get(name))
        checks.append({"check": name, "prompt": prompt, "answer": answer})
        if answer:
            score += 1
    unanswered = [c["check"] for c in checks if c["answer"] is None]
    verdict = ("ready to plan in detail" if score == len(FEASIBILITY_CHECKS)
               else "gaps to close first" if unanswered or score < 4 else "feasible with mitigations")
    return {"idea": idea, "checks": checks, "passed": score, "total": len(FEASIBILITY_CHECKS),
            "unanswered": unanswered, "verdict": verdict, "generated_at": utc_iso()}


def reproducibility_review(artefacts: list[str]) -> dict[str, Any]:
    expected = ["raw data", "data dictionary", "cleaning/analysis code or steps",
                "software versions", "parameters/settings", "random seeds (if any)",
                "README with run instructions"]
    lowered = " ".join(a.lower() for a in artefacts)
    present = [e for e in expected if any(token in lowered for token in e.split()[0:1]) or e.split()[0] in lowered]
    missing = [e for e in expected if e not in present]
    return {"artefacts_reviewed": artefacts, "expected_pack": expected,
            "likely_present": present, "likely_missing": missing,
            "note": "Heuristic match on artefact names; a human still verifies the pack runs end-to-end."}


def evidence_map(topic: str) -> dict[str, Any]:
    """Connect a topic to saved research reports and indexed documents."""
    import db

    reports = [r for r in db.list_research_reports(limit=100)
               if topic.lower() in f"{r['title']} {r['question']}".lower()]
    try:
        from tools import execute_tool

        indexed = execute_tool("search_documents", {"query": topic, "limit": 5})
        documents = (indexed.get("data") or {}).get("results") or [] if indexed.get("ok") else []
    except Exception:  # noqa: BLE001 - document index is optional evidence
        documents = []
    return {"topic": topic, "research_reports": reports, "indexed_documents": documents,
            "generated_at": utc_iso(),
            "note": "Evidence map from JARVIS's own registers; gaps here mean 'not yet researched', not 'no evidence exists'."}
