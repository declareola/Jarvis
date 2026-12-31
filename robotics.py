"""OMEGA autonomous systems (Master Architecture §16, roadmap Stage 6):
robot register, telemetry recording, mission planning with an explicit
state machine, safe-stop and return-to-base criteria, fleet coordination
and fault detection. Honest boundary: no robot SDK or device is connected
in this environment — planning, telemetry records and safety logic are
real; physical control is not claimed. Missions can only start on a
robot whose connection is simulated or connected, autonomous systems
never expand their own permissions, and the safety plane can halt every
active mission at once."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any

import db
from security import utc_iso


class RoboticsError(ValueError):
    pass


CONNECTIONS = ("none", "simulated", "connected")
MISSION_STATUSES = ("planned", "active", "paused", "completed", "aborted")
_TRANSITIONS = {
    "start": ({"planned"}, "active"),
    "pause": ({"active"}, "paused"),
    "resume": ({"paused"}, "active"),
    "complete": ({"active", "paused"}, "completed"),
    "abort": ({"planned", "active", "paused"}, "aborted"),
}


def _require_robot(robot_id: str) -> dict[str, Any]:
    robot = db.get_robot(robot_id)
    if robot is None:
        raise RoboticsError(f"Robot {robot_id} not found.")
    return robot


def _require_mission(mission_id: str) -> dict[str, Any]:
    mission = db.get_robot_mission(mission_id)
    if mission is None:
        raise RoboticsError(f"Robot mission {mission_id} not found.")
    return mission


def register_robot(name: str = "", kind: str = "mobile", connection: str = "none",
                   safety_boundary: str = "", notes: str = "") -> dict[str, Any]:
    if not (name or "").strip():
        raise RoboticsError("A robot name is required.")
    connection = (connection or "none").strip().lower()
    if connection not in CONNECTIONS:
        raise RoboticsError(f"Connection must be one of: {', '.join(CONNECTIONS)}.")
    return db.add_robot(name.strip(), (kind or "mobile").strip(), connection,
                        safety_boundary.strip(), notes.strip())


def list_robots() -> list[dict[str, Any]]:
    return db.list_robots()


def record_telemetry(robot_id: str, battery_pct: float | None = None, summary: str = "") -> dict[str, Any]:
    """Record a telemetry observation (from the device, its app, or Sir).
    Battery below 15% marks the robot battery_critical; a safe-stopped
    robot stays safe-stopped until a deliberate mission action."""
    robot = _require_robot(robot_id)
    fields: dict[str, Any] = {"last_telemetry_at": utc_iso()}
    if battery_pct is not None:
        try:
            value = float(battery_pct)
        except (TypeError, ValueError) as exc:
            raise RoboticsError("battery_pct must be a number between 0 and 100.") from exc
        if not 0 <= value <= 100:
            raise RoboticsError("battery_pct must be between 0 and 100.")
        fields["battery_pct"] = value
    if summary:
        fields["telemetry_summary"] = summary.strip()
    if robot["status"] != "safe_stopped":
        battery = fields.get("battery_pct", robot.get("battery_pct"))
        fields["status"] = "battery_critical" if (battery is not None and battery < 15) else "ready"
    return db.update_robot(robot_id, fields)


def plan_mission(robot_id: str, objective: str = "", steps: list | None = None,
                 safe_stop_criteria: str = "", return_to_base: bool = False) -> dict[str, Any]:
    """Record a mission plan. Planning commands nothing: a plan on an
    unconnected robot stays a plan until a device exists to run it."""
    _require_robot(robot_id)
    if not (objective or "").strip():
        raise RoboticsError("A mission objective is required.")
    clean_steps = [str(s).strip() for s in (steps or []) if str(s).strip()]
    if not clean_steps:
        raise RoboticsError("A mission plan needs at least one step.")
    return db.add_robot_mission(robot_id, objective.strip(), json.dumps(clean_steps),
                                safe_stop_criteria.strip(), bool(return_to_base))


def mission_action(mission_id: str, action: str = "") -> dict[str, Any]:
    mission = _require_mission(mission_id)
    action = (action or "").strip().lower()
    if action not in _TRANSITIONS:
        raise RoboticsError(f"Action must be one of: {', '.join(sorted(_TRANSITIONS))}.")
    allowed_from, target = _TRANSITIONS[action]
    if mission["status"] not in allowed_from:
        raise RoboticsError(
            f"Cannot {action} a mission in status '{mission['status']}' (allowed from: {', '.join(sorted(allowed_from))}).")
    robot = _require_robot(mission["robot_id"])
    if action in {"start", "resume"}:
        import safety

        if safety.get_state()["mode"] == "emergency_stop":
            raise RoboticsError("Emergency stop is engaged — missions cannot start. Release the stop first (Sir approval).")
        if robot["connection"] == "none":
            raise RoboticsError(
                f"Robot '{robot['name']}' has no device connection (connection='none'): the mission "
                "remains a recorded plan. Connect/simulate the robot before it can move.")
        if robot["status"] == "battery_critical":
            raise RoboticsError(f"Robot '{robot['name']}' is battery_critical — charge it before starting a mission.")
    updated = db.update_robot_mission(mission_id, {"status": target})
    if action in {"start", "resume"}:
        db.update_robot(robot["id"], {"status": "active"})
    elif action == "abort":
        db.update_robot(robot["id"], {"status": "safe_stopped"})
    elif action == "complete":
        if robot["status"] != "safe_stopped":
            db.update_robot(robot["id"], {"status": "ready"})
    return updated


def halt_active_missions(reason: str = "") -> int:
    """Safety-plane hook: abort every active mission and safe-stop its robot."""
    count = 0
    for mission in db.list_robot_missions(status="active", limit=500):
        db.update_robot_mission(mission["id"], {"status": "aborted"})
        db.update_robot(mission["robot_id"], {"status": "safe_stopped"})
        count += 1
    return count


def faults(moment: datetime | None = None) -> list[dict[str, Any]]:
    """Fleet faults for proactive alerting: critical battery, stale
    telemetry, and the invariant break of an active mission during an
    emergency stop."""
    now = moment or datetime.now(timezone.utc)
    out: list[dict[str, Any]] = []
    for robot in db.list_robots(limit=500):
        battery = robot.get("battery_pct")
        if robot["connection"] != "none" and battery is not None and battery < 15:
            out.append({"priority": "high", "kind": "robot_battery_critical",
                        "title": f"Robot battery critical: {robot['name']} ({battery:g}%)",
                        "detail": "Recharge before the next mission; planning continues, motion does not.",
                        "ref": robot["id"]})
        last = robot.get("last_telemetry_at")
        if robot["connection"] != "none" and last and db.parse_utc(last) < now - timedelta(hours=24):
            out.append({"priority": "medium", "kind": "robot_telemetry_stale",
                        "title": f"Robot telemetry stale: {robot['name']}",
                        "detail": f"Last telemetry {last}; state is unknown, not last-reported.",
                        "ref": robot["id"]})
    import safety

    if safety.get_state()["mode"] == "emergency_stop":
        for mission in db.list_robot_missions(status="active", limit=500):
            robot = db.get_robot(mission["robot_id"]) or {}
            out.append({"priority": "critical", "kind": "robot_mission_active_during_estop",
                        "title": f"Mission still active during emergency stop: {mission['objective'][:60]}",
                        "detail": f"Robot: {robot.get('name', mission['robot_id'])}. Halt it with mission_action abort.",
                        "ref": mission["id"]})
    return out


def fleet_report() -> dict[str, Any]:
    robots = db.list_robots(limit=500)
    active = db.list_robot_missions(status="active", limit=500)
    by_status: dict[str, int] = {}
    for robot in robots:
        by_status[robot["status"]] = by_status.get(robot["status"], 0) + 1
    # Zone conflicts: two active missions whose robots declare the same
    # non-empty safety boundary (shared workspace) need coordination.
    boundary_robots: dict[str, list[str]] = {}
    robot_by_id = {r["id"]: r for r in robots}
    for mission in active:
        robot = robot_by_id.get(mission["robot_id"])
        boundary = (robot or {}).get("safety_boundary") or ""
        if boundary:
            boundary_robots.setdefault(boundary, []).append(robot["name"])
    zone_conflicts = [{"safety_boundary": boundary, "robots": names}
                      for boundary, names in boundary_robots.items() if len(names) > 1]
    return {
        "robots": robots,
        "robots_by_status": by_status,
        "active_missions": [{"id": m["id"], "robot": (robot_by_id.get(m["robot_id"]) or {}).get("name"),
                             "objective": m["objective"]} for m in active],
        "zone_conflicts": zone_conflicts,
        "faults": faults(),
        "note": ("No robot SDK or device is integrated in this environment: connection states are "
                 "recorded honestly (none/simulated/connected) and missions on unconnected robots "
                 "can never start. Simulated missions model behaviour; they are not device tests."),
    }
