"""OMEGA safety control plane (Master Architecture §27): an independent
fail-safe layer, separate from ordinary task execution. Modes:
normal → safe_mode (consequential/critical commands refused) →
emergency_stop (everything refused except safety actions, protective
mission aborts and read-only monitoring). Engaging is immediate — no
approval may delay a stop. Releasing to normal is approval-gated at the
tool layer. Engaging the emergency stop halts every active robot mission.
Manufacturer interlocks stay effective independently of JARVIS (§27);
this plane records and tests them, it never replaces them."""

from __future__ import annotations

from typing import Any

import db
from security import utc_iso


class SafetyError(ValueError):
    pass


MODES = ("normal", "safe_mode", "emergency_stop")


def get_state() -> dict[str, Any]:
    return db.get_safety_state()


def set_mode(mode: str, reason: str = "") -> dict[str, Any]:
    """Transition the safety plane. Engaging emergency_stop halts all
    active robot missions and safe-stops their robots."""
    mode = (mode or "").strip().lower()
    if mode not in MODES:
        raise SafetyError(f"Safety mode must be one of: {', '.join(MODES)}.")
    state = db.set_safety_state(mode, reason.strip())
    missions_halted = 0
    if mode == "emergency_stop":
        import robotics

        missions_halted = robotics.halt_active_missions(reason or "Emergency stop engaged")
    return {**state, "missions_halted": missions_halted}


def check_tool(name: str, arguments: dict[str, Any] | None = None, approval: bool | None = None) -> tuple[bool, str]:
    """Execution gate consulted by tools.execute_tool for every command,
    and by direct-DB HTTP endpoints via main's gate helper (which passes
    the mapped tool's approval flag). Returns (allowed, reason)."""
    state = get_state()
    mode = state["mode"]
    if mode == "normal":
        return True, ""
    import governance

    if approval is None:
        try:
            import tools as tools_module

            spec = tools_module.TOOLS.get(name)
            if spec is not None:
                approval = bool(spec.get("approval"))
        except Exception:  # noqa: BLE001 - unknown/MCP names classify conservatively below
            approval = None
    policy = governance.policy_for(name, approval, arguments or {})
    if mode == "safe_mode":
        if policy["allowed_in_safe_mode"]:
            return True, ""
        return False, (
            f"Safety plane: '{name}' is a Level {policy['level']} ({policy['level_name']}) command "
            "and is refused while safe mode is on. Routine and reversible operations continue; "
            "release safe mode (Sir approval) to run consequential commands.")
    # emergency_stop
    if policy["allowed_in_emergency_stop"]:
        return True, ""
    return False, (
        f"Safety plane: '{name}' is a Level {policy['level']} ({policy['level_name']}) command "
        "and is refused while the emergency stop is engaged. Safety actions, protective mission "
        "aborts and read-only monitoring remain available; release requires Sir's approval.")


# ---- Manufacturer interlocks (§27: effective independently of the AI) ----

def add_interlock(name: str = "", device: str = "", status: str = "untested", notes: str = "") -> dict[str, Any]:
    if not (name or "").strip():
        raise SafetyError("An interlock name is required.")
    return db.add_interlock(name.strip(), device.strip(), (status or "untested").strip(), notes.strip())


def list_interlocks() -> list[dict[str, Any]]:
    return db.list_interlocks()


def test_interlock(iid: str) -> dict[str, Any]:
    """Record a physical test of the interlock. Tests happen on the real
    device by a person; JARVIS records the outcome, it cannot test hardware."""
    interlock = db.get_interlock(iid)
    if interlock is None:
        raise SafetyError(f"Interlock {iid} not found.")
    return db.update_interlock(iid, {"status": "tested", "tested_at": utc_iso()})


PROCEDURES = [
    {"name": "Emergency stop",
     "when": "Any person detects an unsafe condition near automated equipment.",
     "steps": ["Engage the safety plane emergency stop (safety_engage) — immediate, no approval required.",
               "All active robot missions are aborted and their robots safe-stopped.",
               "Consequential and routine commands are refused until Sir releases the stop on screen.",
               "Manufacturer interlocks and physical stops remain effective throughout, independent of JARVIS."]},
    {"name": "Safe shutdown",
     "when": "Planned power-down or end of autonomous operations.",
     "steps": ["Run safe_shutdown_checklist and clear every open item.",
               "Complete or abort active missions; confirm robots report safe_stopped or docked.",
               "Resolve or explicitly carry pending approvals.",
               "Record the shutdown reason in the safety state."]},
    {"name": "Loss of connection",
     "when": "A device or robot stops reporting (stale telemetry fault).",
     "steps": ["Treat the device state as unknown — never as the last reported state.",
               "Pause dependent missions; do not issue compensating commands blind.",
               "Check power/network at the device; manufacturer fail-safes govern physical behaviour.",
               "Resume only after fresh telemetry confirms state."]},
    {"name": "Power failure",
     "when": "Mains or device power is lost.",
     "steps": ["Autonomous systems must fail to their manufacturer safe state on power loss.",
               "On restoration, telemetry is re-verified before any mission resumes.",
               "JARVIS reports what was interrupted; nothing auto-restarts into motion."]},
    {"name": "Backup recovery",
     "when": "Restoring JARVIS registers after loss or corruption.",
     "steps": ["Restore only from encrypted backups (storage continuity) using the passphrase on Sir's machine.",
               "Verify row counts and safety state after restore before resuming operations.",
               "Replay nothing automatically: re-issue interrupted commands only after review."]},
]


def procedures() -> list[dict[str, Any]]:
    return PROCEDURES


def safe_shutdown_checklist() -> dict[str, Any]:
    """Derived, factual checklist state — each item reports its evidence."""
    import governance

    active_missions = db.list_robot_missions(status="active", limit=500)
    interlocks = db.list_interlocks(limit=500)
    pending_approvals = len(db.pending_approvals())
    checklist = [
        {"item": "No active robot missions", "done": len(active_missions) == 0,
         "evidence": f"{len(active_missions)} active mission(s)"},
        {"item": "All registered interlocks physically tested", "done": bool(interlocks) and all(i["status"] == "tested" for i in interlocks),
         "evidence": f"{sum(1 for i in interlocks if i['status'] == 'tested')}/{len(interlocks)} tested"}
        if interlocks else
        {"item": "All registered interlocks physically tested", "done": False,
         "evidence": "No interlocks registered yet — register manufacturer interlocks before shutdown"},
        {"item": "No pending approvals carried silently", "done": pending_approvals == 0,
         "evidence": f"{pending_approvals} pending approval(s)"},
        {"item": "No escalated agent conflicts open", "done": governance.escalated_open_count() == 0,
         "evidence": f"{governance.escalated_open_count()} escalated conflict(s)"},
    ]
    return {"safety_mode": get_state()["mode"], "checklist": checklist,
            "ready": all(item["done"] for item in checklist),
            "note": "Items are computed from live registers. Physical tests are recorded by people on real devices; JARVIS cannot test hardware."}


def report() -> dict[str, Any]:
    interlocks = db.list_interlocks(limit=500)
    state = get_state()
    return {
        "state": state,
        "interlocks": {"total": len(interlocks),
                       "tested": sum(1 for i in interlocks if i["status"] == "tested"),
                       "untested": sum(1 for i in interlocks if i["status"] != "tested")},
        "procedures": len(PROCEDURES),
        "gate": ("normal — all commands permitted subject to approval gates"
                 if state["mode"] == "normal" else
                 "safe mode — Level 3/4 commands refused" if state["mode"] == "safe_mode" else
                 "emergency stop — only safety actions, protective aborts and read-only monitoring permitted"),
        "note": ("The safety plane is independent of task execution and of specialist agents; no "
                 "agent may override it (§38). Manufacturer interlocks remain effective without JARVIS."),
    }
