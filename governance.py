"""OMEGA governance (Master Architecture §§5, 21-22, 36-38, 40): command
classification into four authority levels, the capability register with
honest OMEGA states, execution-transparency reporting from the live tool
log, the agent-conflict register, and controlled self-improvement
proposals. Governance reports and classifies; the safety control plane
(safety.py) enforces, and no specialist may override either (§38).
Implemented capabilities only are reported here — proposed hardware and
unconfigured integrations keep their honest states (§40)."""

from __future__ import annotations

import json
from typing import Any

import db


class GovernanceError(ValueError):
    pass


LEVELS = {
    1: ("Routine", "Read-only queries, monitoring and reversible protective actions."),
    2: ("Reversible", "Approved configuration changes, routine automation and ordinary device operations."),
    3: ("Consequential", "Data deletion, security changes, consequential communications and machinery operations — approval-gated."),
    4: ("Critical", "Dangerous physical operations and potentially life-threatening situations — Sir only, explicit approval."),
}

CAPABILITY_STATES = (
    "proposed", "under_development", "integrated", "connected", "tested",
    "verified_operational", "operational_with_limitations", "temporarily_unavailable",
)

# Tools that remain available while the emergency stop is engaged: the
# safety plane itself, releases, read-only registers and monitoring.
EMERGENCY_ALLOWLIST = {
    "safety_status", "safety_report", "safety_release", "safety_procedures",
    "safe_shutdown_checklist", "capability_register", "command_classification",
    "classify_command", "transparency_report", "fleet_report", "list_robots",
    "list_interlocks", "list_conflicts", "list_improvements",
}

_READ_PREFIXES = (
    "list_", "get_", "search_", "check_", "assess_", "evaluate_", "simulate_",
    "forecast_", "capability_", "command_", "transparency_", "fleet_", "ledger",
    "security_", "system_", "evolution_", "dashboard", "safety_status",
    "safety_report", "safety_procedures", "safe_shutdown", "classify_",
)

_LEVEL4_PATTERNS = ("unlock", "override_safety", "disable_interlock", "disable_safety", "emergency_power")


def classify_tool(name: str, approval: bool | None = None) -> int:
    """OMEGA command level (1-4) for a tool name. `approval` is the tool
    registry's approval flag when known; ad-hoc names (future tools, MCP
    tools) are classified by pattern, defaulting to consequential."""
    lower = (name or "").lower()
    if any(pattern in lower for pattern in _LEVEL4_PATTERNS):
        return 4
    if name in ("safety_status", "safety_report", "safety_procedures", "safe_shutdown_checklist"):
        return 1
    # OS-control reads stay L1 (monitoring); every OS-control *action* tool is
    # approval-gated at the registry and lands at L3 below.
    if name in ("os_capabilities", "os_system_info", "os_list_processes",
                "os_window_list", "phone_status", "phone_info", "node_status",
                "phone_doctor", "google_status", "microsoft_status",
                "gmail_search", "gmail_read", "gcal_list", "gdrive_list",
                "gdrive_search", "gsheets_read", "outlook_list", "onedrive_list",
                "mqtt_status", "connectivity_report", "hook_list",
                "social_status", "linkedin_profile", "linkedin_my_posts",
                "x_profile", "x_my_tweets", "meta_pages", "youtube_me",
                "youtube_my_videos", "tiktok_profile",
                "reverse_engineering_status", "external_stack_status",
                "postiz_integrations",
                "sentinel_status", "sentinel_scan_text", "sentinel_integrity_check",
                "sentinel_alerts_list", "wealth_profile_get", "engine_opportunity_list",
                "engine_diagnose", "engine_fastest_cash", "engine_report", "engine_book_list",
                "persistence_status", "ui_layout_get",
                "ideabrowser_ideas_list", "ideabrowser_shortlist", "ops_dashboard"):
        return 1
    if lower.startswith(_READ_PREFIXES) or lower in {"status", "report", "overview", "summary"}:
        return 1
    if approval is True:
        return 3
    if approval is False:
        return 2
    return 3


def policy_for(name: str, approval: bool | None = None, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
    """Authority policy for one command under the safety plane's modes."""
    level = classify_tool(name, approval)
    args = arguments or {}
    # Aborting a robot mission is a protective action: always permitted,
    # even with the emergency stop engaged.
    protective_abort = name == "mission_action" and str(args.get("action") or "").lower() == "abort"
    return {
        "tool": name,
        "level": level,
        "level_name": LEVELS[level][0],
        "approval_required": bool(approval) or level >= 4,
        "sir_only": level == 4,
        "allowed_in_safe_mode": level <= 2 or protective_abort,
        "allowed_in_emergency_stop": bool(protective_abort or name in EMERGENCY_ALLOWLIST or level == 1),
    }


def classification_report() -> dict[str, Any]:
    """Every registered tool at its OMEGA command level, with counts."""
    import tools as tools_module

    entries = []
    counts = {level: 0 for level in LEVELS}
    for name, spec in sorted(tools_module.TOOLS.items()):
        if name.startswith("mcp__"):
            continue
        policy = policy_for(name, bool(spec.get("approval")))
        counts[policy["level"]] += 1
        entries.append({"tool": name, **{k: policy[k] for k in
                      ("level", "level_name", "approval_required", "sir_only",
                       "allowed_in_safe_mode", "allowed_in_emergency_stop")}})
    return {
        "levels": {str(level): {"name": meta[0], "description": meta[1], "count": counts[level]}
                   for level, meta in LEVELS.items()},
        "tool_count": len(entries),
        "entries": entries,
        "note": ("Classification is derived from the live tool registry: approval-gated tools are "
                 "consequential (L3) by default, name patterns for unlocking/safety override are "
                 "critical (L4), reads are routine (L1). The safety plane refuses L3/L4 in safe "
                 "mode and everything except the emergency allowlist under emergency stop."),
    }


def capability_register() -> dict[str, Any]:
    """§40 capability register: every capability at its honest OMEGA state.
    Installation is not completion; unconfigured integrations and absent
    hardware keep their limitation states rather than claiming coverage."""
    from config import CONFIG

    entries = [
        ("Central intelligence orchestration", "Central Intelligence", "verified_operational",
         "Tool loop with validation, approval gates, timeouts and real-result logging, exercised by the suite."),
        ("Specialist agent network", "Agent Intelligence", "verified_operational",
         "Specialist prompt profiles over one orchestrator; code-level gates apply to every profile."),
        ("Web research and evidence collection", "Research Intelligence",
         "connected" if CONFIG.search_configured else "temporarily_unavailable",
         "Search provider configured." if CONFIG.search_configured
         else "No search provider configured (SearXNG/Brave) — research tools fail plainly until Sir sets one."),
        ("Home Assistant physical environment", "Physical Intelligence",
         "connected" if CONFIG.homeassistant_configured else "integrated",
         "Home Assistant client built." if CONFIG.homeassistant_configured
         else "Client built and honestly failing; Sir's Home Assistant URL/token not yet set."),
        ("Email reading and approved sending", "Communication Intelligence",
         "connected" if CONFIG.email_read_configured else "integrated",
         "Provider configured." if CONFIG.email_read_configured
         else "Draft-to-approved-send flow built; no mail provider configured."),
        ("Calendar integration", "Communication Intelligence",
         "connected" if CONFIG.calendar_configured else "integrated",
         "Configured." if CONFIG.calendar_configured
         else "ICS/Google calendar readers built; no calendar configured."),
        ("Voice interface", "Communication Intelligence", "operational_with_limitations",
         "Speech adapters and wake-word honesty present; provider models install on Sir's PC."),
        ("Browser automation", "Digital Operations", "operational_with_limitations",
         "Playwright package present; Chromium binary is not downloaded in this sandbox."),
        ("Scientific discovery engine", "Scientific Intelligence", "integrated",
         "Hypothesis templates, feasibility, reproducibility review and evidence maps; literature search needs a provider."),
        ("Engineering and invention studio", "Technical Intelligence", "integrated",
         "Engineering calculators and CAD script generation; no FEA/CFD solver is embedded."),
        ("Digital twin simulation", "Digital Twin Intelligence", "integrated",
         "Process simulation with labelled assumptions; device twins tracked via home and robot registers."),
        ("Robotics hardware control", "Autonomous Systems Intelligence", "proposed",
         "No robot SDK or device connected. Mission planning, telemetry register and safe-stop logic exist; physical control does not."),
        ("Spatial and AR/VR interface", "Perception", "proposed",
         "Hardware-dependent. The web dashboard is the current universal interface; holographics are not a prerequisite."),
        ("Safety control plane", "Safety Intelligence", "integrated",
         "Emergency stop / safe mode gate live execution; interlocks register with test records. Manufacturer interlocks must still be tested on real hardware."),
        ("OMEGA governance", "Governance Intelligence", "integrated",
         "Command levels L1-L4, capability register, execution transparency, conflict and improvement registers."),
        ("Predictive intelligence", "Predictive Intelligence", "integrated",
         "Forecasts and proactive alerts with dedupe; predictions carry method and uncertainty."),
        ("Secure storage and encrypted backup", "Security Intelligence", "tested",
         "Encrypted backup/restore round-trip suite-covered; Sir's backup passphrase is set on his PC, never here."),
    ]
    counts: dict[str, int] = {}
    for _, _, state, _ in entries:
        counts[state] = counts.get(state, 0) + 1
    return {
        "states": list(CAPABILITY_STATES),
        "counts_by_state": counts,
        "capabilities": [{"capability": name, "division": division, "state": state, "limitation": note}
                         for name, division, state, note in entries],
        "note": ("States follow the OMEGA capability register (§40). 'Verified operational' is used "
                 "only where the automated suite exercises the capability end-to-end in this "
                 "environment; everything Sir-side pending (keys, tokens, hardware) stays labelled."),
    }


def transparency_report(limit: int = 50) -> dict[str, Any]:
    """§37 execution transparency: what was requested, permitted, run and
    verified — summarised from the live tool log without argument content."""
    rows = db.list_log(limit=max(1, min(int(limit or 50), 500)))
    failures = 0
    approval_requests = 0
    approved_executions = 0
    recent = []
    for row in rows:
        ok: bool | None = None
        try:
            parsed = json.loads(row.get("result") or "{}")
            if isinstance(parsed, dict):
                ok = bool(parsed.get("ok")) if "ok" in parsed else None
                if parsed.get("approval_required"):
                    approval_requests += 1
        except (TypeError, ValueError):
            ok = None
        if ok is False:
            failures += 1
        if row.get("approved"):
            approved_executions += 1
        recent.append({"tool": row.get("tool"), "ok": ok, "approved": bool(row.get("approved")),
                       "at": row.get("created_at")})
    return {
        "sampled": len(rows),
        "failures": failures,
        "approval_requests": approval_requests,
        "approved_executions": approved_executions,
        "recent": recent,
        "note": ("From the live tool log: a command submitted is never reported as succeeded — "
                 "results here are the recorded outcomes, including failures and refusals."),
    }


# ---- Agent conflict register (§38) ----

def record_conflict(division_a: str = "", division_b: str = "", topic: str = "",
                    positions: list | None = None, escalated: bool = False) -> dict[str, Any]:
    if not (topic or "").strip():
        raise GovernanceError("A conflict topic is required.")
    return db.add_agent_conflict(division_a.strip(), division_b.strip(), topic.strip(),
                                 json.dumps(positions or []), escalated)


def list_conflicts(status: str = "") -> list[dict[str, Any]]:
    return db.list_agent_conflicts(status=status)


def _require_conflict(cid: str) -> dict[str, Any]:
    conflict = db.get_agent_conflict(cid)
    if conflict is None:
        raise GovernanceError(f"Agent conflict {cid} not found.")
    return conflict


def escalate_conflict(cid: str) -> dict[str, Any]:
    conflict = _require_conflict(cid)
    if conflict["status"] == "resolved":
        raise GovernanceError("A resolved conflict cannot be escalated; record a new one if it recurs.")
    return db.update_agent_conflict(cid, {"escalated": 1})


def resolve_conflict(cid: str, resolution: str = "") -> dict[str, Any]:
    conflict = _require_conflict(cid)
    if not (resolution or "").strip():
        raise GovernanceError("A resolution is required — record the criteria and evidence used (§38).")
    if conflict["status"] == "resolved":
        raise GovernanceError("Conflict already resolved.")
    return db.update_agent_conflict(cid, {"status": "resolved", "resolution": resolution.strip(), "escalated": 0})


def escalated_open_count() -> int:
    return sum(1 for c in db.list_agent_conflicts(status="open", limit=500) if c.get("escalated"))


# ---- Controlled self-improvement (§§21-22) ----

IMPROVEMENT_STATUSES = ("proposed", "approved", "rejected", "deployed", "rolled_back")


def propose_improvement(limitation: str = "", proposal: str = "", division: str = "") -> dict[str, Any]:
    if not (limitation or "").strip() or not (proposal or "").strip():
        raise GovernanceError("Both the limitation and the proposed improvement are required.")
    return db.add_improvement_proposal(limitation.strip(), proposal.strip(), division.strip())


def list_improvements(status: str = "") -> list[dict[str, Any]]:
    return db.list_improvement_proposals(status=status)


def set_improvement_status(pid: str, status: str = "", approval_ref: str = "") -> dict[str, Any]:
    proposal = db.get_improvement_proposal(pid)
    if proposal is None:
        raise GovernanceError(f"Improvement proposal {pid} not found.")
    status = (status or "").strip().lower()
    if status not in IMPROVEMENT_STATUSES:
        raise GovernanceError(f"Status must be one of: {', '.join(IMPROVEMENT_STATUSES)}.")
    ref = (approval_ref or "").strip() or proposal.get("approval_ref") or ""
    if status in {"approved", "deployed"} and not ref:
        raise GovernanceError(
            f"Marking a proposal '{status}' requires an approval reference (Sir's approval or the "
            "approval record) — controlled self-improvement never deploys on its own say-so (§22).")
    fields: dict[str, Any] = {"status": status}
    if approval_ref:
        fields["approval_ref"] = approval_ref.strip()
    return db.update_improvement_proposal(pid, fields)
