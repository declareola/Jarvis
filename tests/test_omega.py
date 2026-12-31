"""JARVIS OMEGA core build (Master Architecture): command classification
Levels 1-4 (§36), capability register with honest states (§40), execution
transparency (§37), agent-conflict register (§38), controlled
self-improvement (§§21-22), the independent safety control plane (§27)
gating live execution, and autonomous systems — robot register, telemetry,
mission state machine with safe-stop (§16)."""

from __future__ import annotations

from datetime import timedelta

import db
import governance
import proactive
import robotics
import safety
from fastapi.testclient import TestClient
from main import app
from security import utc_iso
from tools import execute_approved, execute_tool

HEADERS = {"X-Jarvis-Token": "test-token"}


def _approve(prepared):
    assert prepared.get("approval_required") is True, prepared
    approval_id = prepared["data"]["approval_id"]
    db.resolve_approval(approval_id, True)
    return execute_approved(approval_id)


def _iso(days=0):
    from datetime import datetime, timezone

    return utc_iso(datetime.now(timezone.utc) + timedelta(days=days))


# ---- Command classification (§36) ----

def test_classification_levels(jarvis_env):
    assert governance.classify_tool("list_tasks", approval=False) == 1
    assert governance.classify_tool("create_task", approval=False) == 2
    assert governance.classify_tool("delete_task", approval=True) == 3
    assert governance.classify_tool("safety_release", approval=True) == 3
    assert governance.classify_tool("safety_engage", approval=False) == 2
    assert governance.classify_tool("unlock_front_door") == 4
    assert governance.classify_tool("mcp__srv__delete_everything") == 3  # unknown defaults consequential

    policy = governance.policy_for("delete_task", True)
    assert policy["level"] == 3 and policy["approval_required"] is True
    assert policy["allowed_in_safe_mode"] is False
    assert policy["allowed_in_emergency_stop"] is False

    read_policy = governance.policy_for("list_tasks", False)
    assert read_policy["level"] == 1 and read_policy["allowed_in_emergency_stop"] is True

    report = governance.classification_report()
    assert report["tool_count"] >= 250
    assert sum(v["count"] for v in report["levels"].values()) == report["tool_count"]
    by_name = {e["tool"]: e for e in report["entries"]}
    assert by_name["safety_release"]["level"] == 3
    assert by_name["list_tasks"]["level"] == 1


# ---- Capability register (§40) ----

def test_capability_register_honest_states(jarvis_env):
    register = governance.capability_register()
    states = {c["capability"]: c["state"] for c in register["capabilities"]}
    assert set(states.values()) <= set(governance.CAPABILITY_STATES)
    # No search provider in tests: the capability must say so, not claim coverage.
    assert states["Web research and evidence collection"] == "temporarily_unavailable"
    assert states["Robotics hardware control"] == "proposed"
    assert states["Spatial and AR/VR interface"] == "proposed"
    assert states["Safety control plane"] == "integrated"
    assert states["Central intelligence orchestration"] == "verified_operational"
    assert sum(register["counts_by_state"].values()) == len(register["capabilities"])


# ---- Transparency, conflicts, improvements (§§37, 38, 21-22) ----

def test_transparency_report_from_log(jarvis_env):
    execute_tool("list_tasks", {})
    execute_tool("create_task", {"title": "Transparency probe"})
    report = governance.transparency_report(limit=20)
    assert report["sampled"] >= 2
    tools_seen = {r["tool"] for r in report["recent"]}
    assert "list_tasks" in tools_seen and "create_task" in tools_seen
    assert all("ok" in r for r in report["recent"])


def test_conflict_register_lifecycle(jarvis_env):
    conflict = governance.record_conflict("Business Intelligence", "Legal Intelligence",
                                          "Launch before contract review completes",
                                          [{"division": "Business", "position": "launch now"}])
    assert conflict["status"] == "open" and conflict["escalated"] == 0
    escalated = governance.escalate_conflict(conflict["id"])
    assert escalated["escalated"] == 1
    assert governance.escalated_open_count() == 1
    resolved = governance.resolve_conflict(conflict["id"], "Legal review first: contract exposure outranks launch speed (§38 criteria).")
    assert resolved["status"] == "resolved" and resolved["escalated"] == 0
    assert governance.escalated_open_count() == 0


def test_improvement_proposals_require_approval_ref(jarvis_env):
    proposal = governance.propose_improvement("No stale-data warning on robot telemetry",
                                              "Alert when telemetry is older than 24h", "Autonomous Systems")
    assert proposal["status"] == "proposed"
    try:
        governance.set_improvement_status(proposal["id"], "deployed")
        raise AssertionError("deployment without approval reference should have been refused")
    except governance.GovernanceError:
        pass
    deployed = governance.set_improvement_status(proposal["id"], "deployed", "approval-2026-12-31-omega")
    assert deployed["status"] == "deployed" and deployed["approval_ref"] == "approval-2026-12-31-omega"


# ---- Safety control plane (§27) ----

def test_safety_modes_gate_execution(jarvis_env):
    assert safety.get_state()["mode"] == "normal"
    assert safety.check_tool("create_task", {})[0] is True

    safety.set_mode("safe_mode", "drill")
    assert safety.check_tool("list_tasks", {})[0] is True        # L1 still allowed
    assert safety.check_tool("create_task", {})[0] is True        # L2 still allowed
    blocked, reason = safety.check_tool("delete_task", {})
    assert blocked is False and "safe mode" in reason              # L3 refused

    safety.set_mode("emergency_stop", "test stop")
    assert safety.check_tool("safety_status", {})[0] is True       # allowlisted
    assert safety.check_tool("safety_release", {})[0] is True      # release path stays open
    assert safety.check_tool("list_tasks", {})[0] is True          # reads continue
    blocked, reason = safety.check_tool("create_task", {})
    assert blocked is False and "emergency stop" in reason
    # Protective abort stays open even under the stop.
    assert safety.check_tool("mission_action", {"action": "abort"})[0] is True
    assert safety.check_tool("mission_action", {"action": "start"})[0] is False

    released = safety.set_mode("normal", "test release")
    assert released["mode"] == "normal"


def test_safety_gate_enforced_in_execute_tool(jarvis_env):
    engaged = execute_tool("safety_engage", {"mode": "emergency_stop", "reason": "live gate test"})
    assert engaged["ok"] is True, engaged
    refused = execute_tool("create_task", {"title": "Must be refused"})
    assert refused["ok"] is False and "Safety plane" in refused["error"]
    status = execute_tool("safety_status", {})
    assert status["ok"] is True and status["data"]["state"]["mode"] == "emergency_stop"
    # Release is approval-gated even mid-stop; approving it restores normal mode.
    released = _approve(execute_tool("safety_release", {"reason": "false alarm"}))
    assert released["ok"] is True, released
    assert safety.get_state()["mode"] == "normal"
    assert execute_tool("create_task", {"title": "Allowed again"})["ok"] is True


def test_interlocks_register_and_test(jarvis_env):
    interlock = safety.add_interlock("Bumper stop switch", "Robot chassis", notes="Manufacturer fitted")
    assert interlock["status"] == "untested" and interlock["tested_at"] is None
    tested = safety.test_interlock(interlock["id"])
    assert tested["status"] == "tested" and tested["tested_at"]
    report = safety.report()
    assert report["interlocks"] == {"total": 1, "tested": 1, "untested": 0}
    assert report["state"]["mode"] == "normal"


def test_emergency_stop_halts_active_missions(jarvis_env):
    robot = robotics.register_robot("Scout-1", "mobile", "simulated", "Workshop bay")
    mission = robotics.plan_mission(robot["id"], "Inspect bay", ["Traverse", "Scan"])
    robotics.mission_action(mission["id"], "start")
    engaged = safety.set_mode("emergency_stop", "halt test")
    assert engaged["missions_halted"] == 1
    assert db.get_robot_mission(mission["id"])["status"] == "aborted"
    assert db.get_robot(robot["id"])["status"] == "safe_stopped"


# ---- Autonomous systems (§16) ----

def test_robot_mission_lifecycle_and_honest_connection(jarvis_env):
    offline = robotics.register_robot("Ghost-1", "mobile", "none", "Yard")
    plan = robotics.plan_mission(offline["id"], "Patrol yard", ["Gate loop"], return_to_base=True)
    try:
        robotics.mission_action(plan["id"], "start")
        raise AssertionError("an unconnected robot's mission must never start")
    except robotics.RoboticsError as exc:
        assert "no device connection" in str(exc)

    robot = robotics.register_robot("Scout-2", "mobile", "simulated", "Workshop bay")
    mission = robotics.plan_mission(robot["id"], "Deliver parcel", ["Pick up", "Deliver", "Dock"],
                                    safe_stop_criteria="Person within 1m", return_to_base=True)
    assert mission["status"] == "planned" and mission["return_to_base"] == 1
    assert robotics.mission_action(mission["id"], "start")["status"] == "active"
    assert db.get_robot(robot["id"])["status"] == "active"
    assert robotics.mission_action(mission["id"], "pause")["status"] == "paused"
    assert robotics.mission_action(mission["id"], "resume")["status"] == "active"
    assert robotics.mission_action(mission["id"], "complete")["status"] == "completed"
    assert db.get_robot(robot["id"])["status"] == "ready"


def test_telemetry_faults_and_stale_detection(jarvis_env):
    robot = robotics.register_robot("Mule-1", "mobile", "simulated", "Warehouse")
    robotics.record_telemetry(robot["id"], 10, "low battery at dock")
    assert db.get_robot(robot["id"])["status"] == "battery_critical"
    kinds = {f["kind"] for f in robotics.faults()}
    assert "robot_battery_critical" in kinds

    robotics.record_telemetry(robot["id"], 80, "charged")
    assert db.get_robot(robot["id"])["status"] == "ready"
    db.update_robot(robot["id"], {"last_telemetry_at": _iso(-3)})
    kinds = {f["kind"] for f in robotics.faults()}
    assert "robot_telemetry_stale" in kinds

    try:
        robotics.record_telemetry(robot["id"], 140)
        raise AssertionError("battery over 100 must be refused")
    except robotics.RoboticsError:
        pass


def test_fleet_report_zone_conflicts(jarvis_env):
    a = robotics.register_robot("Alpha", "mobile", "simulated", "Shared yard")
    b = robotics.register_robot("Beta", "mobile", "simulated", "Shared yard")
    ma = robotics.plan_mission(a["id"], "Sweep north", ["Sweep"])
    mb = robotics.plan_mission(b["id"], "Sweep south", ["Sweep"])
    robotics.mission_action(ma["id"], "start")
    robotics.mission_action(mb["id"], "start")
    report = robotics.fleet_report()
    assert report["robots_by_status"]["active"] == 2
    assert report["zone_conflicts"] and report["zone_conflicts"][0]["safety_boundary"] == "Shared yard"
    assert set(report["zone_conflicts"][0]["robots"]) == {"Alpha", "Beta"}


# ---- Integration: proactive, briefing, evolution, API ----

def test_proactive_and_briefing_surface_safety_state(jarvis_env):
    safety.set_mode("emergency_stop", "integration probe")
    alerts = proactive.collect_alerts()
    assert any(a["kind"] == "safety_emergency_stop" and a["priority"] == "critical" for a in alerts)
    import briefing

    data = briefing.build_briefing()
    assert data["partner"]["omega"]["safety_mode"] == "emergency_stop"
    assert any("Emergency stop is ENGAGED" in n for n in data["notes"])


def test_evolution_map_includes_omega_divisions(jarvis_env):
    import evolution

    cmap = evolution.capability_map()
    names = {d["division"] for d in cmap["divisions"]}
    assert {"Governance Intelligence", "Safety Intelligence", "Autonomous Systems Intelligence"} <= names
    assert cmap["present_count"] == cmap["total"] == 29


def test_safety_gate_covers_direct_http_endpoints(jarvis_env):
    """Regression (found in live smoke): the direct-DB HTTP endpoints for
    tasks/missions/assets bypass execute_tool, so the safety gate must
    also cover them — otherwise an emergency stop would not stop them."""
    safety.set_mode("emergency_stop", "bypass probe")
    try:
        with TestClient(app) as client:
            created = client.post("/api/tasks", headers=HEADERS, json={"title": "Must be refused"})
            assert created.status_code == 400 and "Safety plane" in created.text
            patched = client.patch("/api/tasks/anything", headers=HEADERS, json={"status": "done"})
            assert patched.status_code == 400 and "Safety plane" in patched.text
            removed = client.delete("/api/tasks/anything", headers=HEADERS)
            assert removed.status_code == 400 and "Safety plane" in removed.text
            mission = client.post("/api/missions", headers=HEADERS, json={"title": "Refused mission"})
            assert mission.status_code == 400 and "Safety plane" in mission.text
            asset = client.post("/api/assets", headers=HEADERS, json={"name": "Refused asset"})
            assert asset.status_code == 400 and "Safety plane" in asset.text
            listed = client.get("/api/tasks", headers=HEADERS)
            assert listed.status_code == 200  # read-only monitoring continues
    finally:
        safety.set_mode("normal", "probe done")


def test_omega_api_surface(jarvis_env):
    with TestClient(app) as client:
        status = client.get("/api/omega/safety", headers=HEADERS)
        assert status.status_code == 200 and status.json()["state"]["mode"] == "normal"

        register = client.get("/api/omega/capabilities", headers=HEADERS)
        assert register.status_code == 200
        assert register.json()["capabilities"]

        engaged = client.post("/api/omega/safety/engage", headers=HEADERS,
                              json={"mode": "emergency_stop", "reason": "api probe"})
        assert engaged.status_code == 200, engaged.text

        blocked = client.post("/api/omega/robots", headers=HEADERS, json={"name": "Nope"})
        assert blocked.status_code == 400 and "Safety plane" in blocked.text

        release = client.post("/api/omega/safety/release", headers=HEADERS, json={"reason": "probe done"})
        assert release.status_code == 409  # approval gate, not an immediate release
        detail = release.json()["detail"]
        if isinstance(detail, str):
            import json as _json

            detail = _json.loads(detail)
        payload = detail if isinstance(detail, dict) else {}
        approval_id = payload.get("approval_id") or payload.get("data", {}).get("approval_id")
        assert approval_id, release.text
        db.resolve_approval(approval_id, True)
        assert execute_approved(approval_id)["ok"] is True
        assert safety.get_state()["mode"] == "normal"

        robot = client.post("/api/omega/robots", headers=HEADERS,
                            json={"name": "API Bot", "connection": "simulated", "safety_boundary": "Lab"})
        assert robot.status_code == 200, robot.text
        robot_body = robot.json()
        robot_id = robot_body.get("id") or robot_body["robot"]["id"]
        telemetry = client.post(f"/api/omega/robots/{robot_id}/telemetry", headers=HEADERS,
                                json={"battery_pct": 55, "summary": "ok"})
        assert telemetry.status_code == 200, telemetry.text
        telemetry_body = telemetry.json()
        assert (telemetry_body.get("status") or telemetry_body["robot"]["status"]) == "ready"
