"""Evolution Intelligence: JARVIS measuring itself — per-tool reliability,
task completion rates, research sourcing quality, dependency inventory with
pinned versions, and a capability map across the 25 divisions. It reports
and proposes; per the standing rule it never silently rewrites instructions,
permissions or code. Running the test suite is an approval-gated tool."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path
from typing import Any

from config import ROOT
from security import utc_iso

# Division -> presence signals (module exists / tool families registered).
DIVISION_MAP: dict[str, str] = {
    "Central Intelligence": "orchestrator.py",
    "Executive Intelligence": "planning.py",
    "Memory Intelligence": "db.py + semantic.py",
    "Research Intelligence": "research.py",
    "Business Intelligence": "business.py",
    "Financial Intelligence": "finance.py",
    "Opportunity Intelligence": "opportunities.py",
    "Project Intelligence": "projectowner.py",
    "Technical Intelligence": "codeintel.py + engineering.py",
    "Agent Intelligence": "specialists.py",
    "Automation Intelligence": "workflows.py",
    "Security Intelligence": "cyber.py + storage.py",
    "Predictive Intelligence": "analytics.py",
    "Creative Intelligence": "textintel.py",
    "Communication Intelligence": "integrations.py + voice.py",
    "Physical Intelligence": "home.py",
    "Legal Intelligence": "legal.py",
    "Learning Intelligence": "education.py",
    "Scientific Intelligence": "science.py",
    "Reputation Intelligence": "reputation.py",
    "Negotiation Intelligence": "negotiation.py",
    "Digital Twin Intelligence": "twin.py",
    "Situational Intelligence": "proactive.py",
    "Decision Intelligence": "decisions.py",
    "Evolution Intelligence": "evolution.py + learning.py",
    "Strategic Intelligence Institute": "intel.py",
    "Governance Intelligence": "governance.py",
    "Safety Intelligence": "safety.py",
    "Autonomous Systems Intelligence": "robotics.py",
}


def tool_reliability(limit: int = 1000) -> dict[str, Any]:
    import db

    rows = db.list_log(limit=max(1, min(limit, 5000)))
    stats: dict[str, dict[str, int]] = {}
    for row in rows:
        entry = stats.setdefault(row["tool"], {"calls": 0, "failures": 0})
        entry["calls"] += 1
        result = str(row.get("result") or "")
        if '"ok": false' in result.replace(" ", "").lower() or result.startswith("Refused"):
            entry["failures"] += 1
    ranked = []
    for tool, entry in stats.items():
        ranked.append({**entry, "tool": tool,
                       "success_percent": round(100 * (entry["calls"] - entry["failures"]) / entry["calls"], 1) if entry["calls"] else None})
    ranked.sort(key=lambda r: (r["success_percent"] if r["success_percent"] is not None else 100))
    unreliable = [r for r in ranked if r["calls"] >= 3 and (r["success_percent"] or 100) < 80]
    return {"sampled": len(rows), "tools_seen": len(stats),
            "least_reliable": ranked[:10], "unreliable_tools": unreliable}


def completion_rates() -> dict[str, Any]:
    import db

    tasks = db.list_tasks(limit=1000)
    done = sum(1 for t in tasks if t["status"] == "done")
    cancelled = sum(1 for t in tasks if t["status"] == "cancelled")
    missions = db.list_missions(limit=500)
    missions_done = sum(1 for m in missions if m["status"] == "completed")
    reports = db.list_research_reports(limit=200)
    def _report_has_sources(report: dict[str, Any]) -> bool:
        try:
            import json as _json

            parsed = _json.loads(report.get("report") or "{}")
            return bool(parsed.get("evidence") or parsed.get("findings"))
        except Exception:  # noqa: BLE001
            return False
    sourced = sum(1 for r in reports if _report_has_sources(r))
    return {
        "tasks": {"total": len(tasks), "done": done, "cancelled": cancelled,
                  "completion_percent": round(100 * done / max(len(tasks), 1), 1) if tasks else None},
        "missions": {"total": len(missions), "completed": missions_done},
        "research_reports": {"total": len(reports), "with_evidence": sourced,
                             "sourced_percent": round(100 * sourced / len(reports), 1) if reports else None},
    }


def dependency_inventory() -> dict[str, Any]:
    pins: dict[str, str] = {}
    for filename in ("requirements.txt", "requirements-local.txt", "requirements-voice.txt"):
        path = ROOT / filename
        if not path.is_file():
            continue
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or line.startswith("-"):
                match = re.match(r"([A-Za-z0-9_.-]+)==(.+)", line)
                if match:
                    pins[match.group(1).lower()] = f"{match.group(2)} ({filename})"
    try:
        import importlib.metadata as metadata

        installed = {d.metadata["Name"].lower(): d.version for d in metadata.distributions()}
    except Exception:  # noqa: BLE001
        installed = {}
    drift = [name for name, pinned in pins.items()
             if installed.get(name) and not pinned.startswith(installed[name])]
    return {"pinned": pins, "pinned_count": len(pins),
            "installed_missing": [n for n in pins if n not in installed],
            "possible_drift": drift,
            "note": "Pins come from requirements files; 'possible drift' compares the installed version string with the pin."}


def capability_map() -> dict[str, Any]:
    divisions = []
    for name, signal in DIVISION_MAP.items():
        modules = [m.strip() for m in signal.split("+")]
        present = all((ROOT / m.strip().split()[0]).is_file() for m in modules)
        divisions.append({"division": name, "signal": signal, "present": present})
    return {"divisions": divisions, "present_count": sum(1 for d in divisions if d["present"]),
            "total": len(divisions)}


def evolution_report() -> dict[str, Any]:
    import learning as learning_module
    import sysmon

    return {
        "generated_at": utc_iso(),
        "tool_reliability": tool_reliability(),
        "completion_rates": completion_rates(),
        "dependencies": dependency_inventory(),
        "capability_map": capability_map(),
        "improvement_backlog": sysmon.improvement_backlog(),
        "learning_summary": learning_module.learning_review(save=False).get("summary"),
        "governance": ("JARVIS measures and proposes only. Code, instructions and permissions change "
                       "through reviewed commits and Sir's approval — never silently."),
    }


def run_system_tests(timeout_seconds: int = 600) -> dict[str, Any]:
    """Approval-gated: runs the pytest suite in the repo root."""
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-q"],
        cwd=str(ROOT), capture_output=True, text=True,
        timeout=max(30, min(int(timeout_seconds or 600), 1200)),
    )
    tail = "\n".join((proc.stdout or "").splitlines()[-15:])
    return {"returncode": proc.returncode, "passed": proc.returncode == 0,
            "output_tail": tail,
            "stderr_tail": "\n".join((proc.stderr or "").splitlines()[-5:]),
            "note": "Full-suite run; failures are reported verbatim, never hidden."}
