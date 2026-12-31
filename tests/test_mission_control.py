"""Mission Control departments: tasks, missions, predictive analytics,
technical/security intelligence, integrity, research, workflows/scheduler,
Home Assistant, browser honesty, knowledge graph and briefing integration."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

import analytics
import briefing
import db
import home as home_module
import sysmon
import textintel
import tools as tools_module
import webread
import workflows as workflows_module
from config import CONFIG
from main import app
from security import utc_iso
from tools import execute_approved, execute_tool

HEADERS = {"X-Jarvis-Token": "test-token"}


def _approve(prepared):
    assert prepared.get("approval_required") is True, prepared
    approval_id = prepared["data"]["approval_id"]
    db.resolve_approval(approval_id, True)
    return execute_approved(approval_id)


def _future(days=2):
    return utc_iso(datetime.now(timezone.utc) + timedelta(days=days))


def _past(days=1):
    return utc_iso(datetime.now(timezone.utc) - timedelta(days=days))


# ---- Registers (DB) ----

def test_registers_crud_overview_export_wipe(jarvis_env):
    task = db.add_task("Prepare harbour report", "Draft figures", "PAIOS", _future(), "high")
    assert task["project_name"] == "PAIOS"
    updated = db.update_task(task["id"], {"status": "in_progress"})
    assert updated["status"] == "in_progress"
    assert db.task_stats()["open"] >= 1

    mission = db.add_mission("Launch review", "Review launch", "operations", "PAIOS")
    step = db.add_mission_step(mission["id"], "Gather evidence", "research")
    assert step["steps"][0]["title"] == "Gather evidence"
    detail = db.get_mission(mission["id"])
    assert detail["progress"]["total_steps"] == 1

    contact = db.add_contact("Ada Lovelace", "ada@example.com", "+234 800 000 0000", "Analytical Engines")
    assert db.get_contact(contact["id"])["name"] == "Ada Lovelace"

    asset = db.add_asset("Workshop arm", "robot", "Workshop", "online", {"battery": 82}, _future(30))
    assert db.get_asset(asset["id"])["telemetry"]["battery"] == 82
    db.record_asset_event(asset["id"], "inspection", "All joints nominal", {"torque": 12}, status="online")
    assert db.list_asset_events(asset["id"])[0]["message"] == "All joints nominal"

    workflow = db.add_workflow("Morning", {"steps": [{"tool": "daily_briefing", "arguments": {}}]})
    run = db.create_workflow_run(workflow["id"])
    db.finish_workflow_run(run["id"], "completed", {"steps": 1})
    assert db.list_workflow_runs(workflow["id"])[0]["status"] == "completed"

    report = db.save_research_report("Research: tides", "How do tides work?", {"findings": []})
    assert db.get_research_report(report["id"])["question"] == "How do tides work?"

    link = db.add_knowledge_link("mission", mission["id"], mission["title"], "depends on", "asset", asset["id"], asset["name"])
    assert db.list_knowledge_links(record_id=asset["id"])[0]["id"] == link["id"]

    overview = db.executive_overview()
    assert overview["tasks"]["total"] >= 1
    assert overview["missions"]["total"] >= 1
    assert overview["assets"]["total"] >= 1
    assert overview["knowledge_links"] >= 1

    exported = db.export_all()
    for table in ("tasks", "missions", "mission_steps", "workflows", "workflow_runs", "contacts", "assets", "asset_events", "research_reports", "knowledge_links", "file_snapshots"):
        assert table in exported

    db.wipe_all()
    assert db.list_tasks() == [] and db.list_missions() == [] and db.list_assets() == []


# ---- Task / mission tools ----

def test_task_tools_and_approval_gates(jarvis_env):
    created = execute_tool("create_task", {
        "title": "Submit grant paperwork", "project": "PAIOS", "due": "tomorrow 09:30", "priority": "high",
    })
    assert created["ok"] is True, created
    task_id = created["data"]["task"]["id"]
    listed = execute_tool("list_tasks", {"status": "open"})
    assert any(t["id"] == task_id for t in listed["data"]["tasks"])

    prepared = execute_tool("update_task", {"task_id": task_id, "status": "in_progress"})
    assert _approve(prepared)["ok"] is True
    assert db.get_task(task_id)["status"] == "in_progress"

    completed = execute_tool("complete_task", {"task_id": task_id})
    assert completed["ok"] is True and completed["data"]["task"]["status"] == "done"

    prepared_del = execute_tool("delete_task", {"task_id": task_id})
    preview = prepared_del["data"]["preview"]
    assert "delete task" in preview["action"].lower()
    assert _approve(prepared_del)["ok"] is True
    assert db.get_task(task_id) is None


def test_mission_tools_autoplan_and_brief(jarvis_env):
    created = execute_tool("create_mission", {
        "title": "Research harbour fees", "objective": "Research and verify current harbour fees",
        "specialist": "research", "project": "PAIOS",
    })
    assert created["ok"] is True, created
    mission = created["data"]["mission"]
    assert mission["status"] == "active"
    assert len(mission["steps"]) >= 3
    assert any(s["specialist"] == "research" for s in mission["steps"])

    brief = execute_tool("mission_brief", {"mission_id": mission["id"]})
    assert brief["ok"] is True and "steps done" in brief["data"]["summary"]

    first_step = mission["steps"][0]
    updated = execute_tool("update_mission_step", {"step_id": first_step["id"], "status": "done"})
    assert updated["ok"] is True
    assert updated["data"]["mission"]["progress"]["done_steps"] == 1

    listed = execute_tool("list_missions", {"status": "active"})
    assert any(m["id"] == mission["id"] for m in listed["data"]["missions"])


def test_executive_plan_weekly_review_and_risks(jarvis_env):
    db.add_task("Overdue paperwork", "", "", _past(1), "urgent")
    mission = db.add_mission("Blocked mission", "Needs a decision", "operations")
    db.add_mission_step(mission["id"], "Waiting on supplier", "operations")
    step_id = db.get_mission(mission["id"])["steps"][0]["id"]
    db.update_mission_step(step_id, {"status": "blocked"})
    db.update_mission(mission["id"], {"status": "active"})
    db.add_asset("Drone", "equipment", "Workshop", "online", {}, _past(2))

    plan = execute_tool("executive_plan", {})
    assert plan["ok"] is True
    titles = [item["title"] for item in plan["data"]["focus_now"]]
    assert "Overdue paperwork" in titles

    review = execute_tool("weekly_review", {})
    assert "summary_lines" in review["data"]

    risks = execute_tool("risk_register", {})
    categories = {risk["category"] for risk in risks["data"]["risks"]}
    assert {"schedule", "execution", "equipment", "data"} <= categories


# ---- Predictive analytics ----

def test_forecast_csv_linear_and_anomalies(jarvis_env):
    approved = jarvis_env["approved_dir"]
    (approved / "sales.csv").write_text(
        "month,amount\nJan,10\nFeb,20\nMar,30\nApr,40\nMay,50\nJun,60\n", encoding="utf-8")
    result = execute_tool("forecast_csv", {"path": "sales.csv", "value_column": "amount", "periods": 2, "method": "linear"})
    assert result["ok"] is True, result
    forecast = result["data"]["forecast"]
    assert forecast["method_chosen"] == "linear"
    assert [point["value"] for point in forecast["forecast"]] == [70.0, 80.0]
    assert result["data"]["anomalies"]["count"] == 0

    series = [10, 11, 12, 11, 10, 12, 11, 1000]
    detected = analytics.detect_anomalies(series, method="zscore", threshold=2.0)
    assert detected["count"] >= 1 and detected["anomalies"][0]["value"] == 1000

    scenario = execute_tool("simulate_scenario", {
        "current": 1000, "growth_rates": {"base": 0.1}, "periods": 2, "contribution_per_period": 0,
    })
    assert scenario["data"]["scenarios"]["base"]["final"] == 1210.0


# ---- Technical / security intelligence ----

def test_system_security_and_diagnostics(jarvis_env):
    status = execute_tool("system_status", {"top_processes": 3})
    assert status["ok"] is True, status
    assert "os" in status["data"] and "disks" in status["data"]

    audit = execute_tool("security_audit", {})
    assert audit["ok"] is True
    names = {check["name"] for check in audit["data"]["checks"]}
    assert {"session_token", "database_integrity", "backups", "approved_folders"} <= names
    assert audit["data"]["summary"]["ok"] >= 1

    diag = execute_tool("self_diagnostics", {})
    assert diag["ok"] is True
    assert "improvement_backlog" in diag["data"]
    assert diag["data"]["database"]["ok"] is True

    backlog = execute_tool("improvement_backlog", {})
    assert backlog["ok"] is True
    assert any(item["title"] == "Create the first database backup" for item in backlog["data"]["items"])


def test_codebase_scan(jarvis_env):
    approved = jarvis_env["approved_dir"]
    project = approved / "proj"
    project.mkdir()
    body = "\n".join("    value += 1" for _ in range(90))
    (project / "app.py").write_text(
        "# TODO: tighten this\n"
        "def big_job(items):\n"
        "    value = 0\n"
        + body + "\n"
        "    return value\n", encoding="utf-8")
    (project / "broken.py").write_text("def broken(:\n", encoding="utf-8")

    result = execute_tool("scan_codebase", {"path": "proj"})
    assert result["ok"] is True, result
    data = result["data"]
    assert data["python"]["files"] == 2
    assert data["marker_counts"].get("TODO", 0) >= 1
    assert any(h["name"] == "big_job" for h in data["hotspots"])
    assert any(e["path"] == "broken.py" for e in data["syntax_errors"])


def test_file_integrity_baseline_and_drift(jarvis_env):
    approved = jarvis_env["approved_dir"]
    watch = approved / "watch"
    watch.mkdir()
    (watch / "a.txt").write_text("alpha", encoding="utf-8")
    (watch / "b.txt").write_text("bravo", encoding="utf-8")

    prepared = execute_tool("capture_file_baseline", {"path": "watch"})
    assert _approve(prepared)["ok"] is True

    (watch / "a.txt").write_text("alpha changed", encoding="utf-8")
    (watch / "c.txt").write_text("charlie", encoding="utf-8")
    (watch / "b.txt").unlink()

    scan = execute_tool("file_integrity_scan", {"path": "watch"})
    assert scan["ok"] is True, scan
    data = scan["data"]
    assert data["baseline_exists"] is True and data["changed"] is True
    assert [item["path"] for item in data["added"]] == ["watch/c.txt"]
    assert [item["path"] for item in data["modified"]] == ["watch/a.txt"]
    assert [item["path"] for item in data["deleted"]] == ["watch/b.txt"]


# ---- Text intelligence & engineering ----

MEETING_TEXT = (
    "We reviewed the harbour festival budget. The committee decided to cap catering costs. "
    "Ada must send the revised budget by Friday. The boat supplier is blocked because the deposit has not cleared. "
    "Should we move the parade to Sunday? Action: Chidi to confirm the venue booking."
)


def test_text_intelligence_tools(jarvis_env):
    summary = execute_tool("analyse_text", {"text": MEETING_TEXT, "sentences": 2})
    assert summary["ok"] is True
    assert summary["data"]["sentences_total"] >= 4
    assert summary["data"]["keywords"]

    actions = execute_tool("extract_action_items", {"text": MEETING_TEXT})
    assert actions["ok"] is True and actions["data"]["count"] >= 1

    brief = execute_tool("meeting_brief", {"text": MEETING_TEXT, "title": "Harbour meeting"})
    assert brief["data"]["decisions"] and brief["data"]["blockers"] and brief["data"]["open_questions"]

    repurposed = execute_tool("repurpose_text", {"text": MEETING_TEXT, "channel": "short"})
    assert repurposed["ok"] is True and "budget" in repurposed["data"]["text"].lower()

    assert textintel.readability(MEETING_TEXT)["words"] > 20


def test_engineering_calculations_and_cad(jarvis_env):
    ohms = execute_tool("engineering_calculate", {
        "kind": "ohms_law", "parameters": {"voltage": 12, "resistance": 6},
    })
    assert ohms["data"]["result"] == {"voltage": 12.0, "current": 2.0, "resistance": 6.0, "power": 24.0}

    divider = execute_tool("engineering_calculate", {
        "kind": "voltage_divider", "parameters": {"input_voltage": 10, "r1": 1000, "r2": 1000},
    })
    assert divider["data"]["output_voltage"] == 5.0

    cad = execute_tool("generate_cad_script", {
        "kind": "enclosure", "parameters": {"width_mm": 100, "depth_mm": 60, "height_mm": 40, "wall_mm": 3},
    })
    assert cad["ok"] is True
    assert "rounded_box" in cad["data"]["script"] and cad["data"]["bill_of_materials"]


# ---- Research & knowledge ----

def test_research_report_combines_sources(jarvis_env, monkeypatch):
    approved = jarvis_env["approved_dir"]
    (approved / "harbour.md").write_text("The harbour ledger records berthing fees rising slowly each quarter.", encoding="utf-8")
    assert execute_tool("index_documents", {"path": "."})["ok"] is True

    def fake_search(args):
        return {"ok": True, "data": {"query": args["query"], "results": [{
            "title": "Port tariffs explained", "url": "https://example.com/tariffs",
            "snippet": "Harbour tariffs rose after the port authority published a new berthing fee schedule.",
        }]}, "error": None, "warnings": []}

    def fake_fetch(url):
        return {"url": url, "title": "Port tariffs explained", "warnings": [],
                "text": "The berthing fee schedule rose three percent this quarter. Smaller vessels received a discount."}

    monkeypatch.setattr(tools_module, "_search_web", fake_search)
    monkeypatch.setattr(webread, "fetch_webpage_text", fake_fetch)
    monkeypatch.setattr(CONFIG, "searxng_url", "https://search.example.com")

    result = execute_tool("research_report", {"question": "harbour berthing fees", "max_sources": 2, "fetch_pages": 1})
    assert result["ok"] is True, result
    content = result["data"]
    source_types = {entry["source_type"] for entry in content["evidence"]}
    assert {"web", "local_document"} <= source_types
    assert content["findings"]
    assert content["report_id"]
    assert db.get_research_report(content["report_id"]) is not None


def test_knowledge_links_and_related(jarvis_env):
    task = db.add_task("Harbour task", "", "PAIOS")
    related = execute_tool("related_records", {"kind": "project", "ref": "PAIOS"})
    assert related["ok"] is True
    assert any(n["id"] == task["id"] for n in related["data"]["neighbours"])

    asset = db.add_asset("Survey drone", "equipment", "Workshop")
    prepared = execute_tool("link_records", {
        "source_kind": "task", "source_ref": task["id"], "relation": "uses",
        "target_kind": "asset", "target_ref": asset["id"],
    })
    assert _approve(prepared)["ok"] is True

    graph = execute_tool("knowledge_graph", {})
    assert graph["data"]["link_count"] >= 1


# ---- Workflows & scheduler ----

def _create_workflow_via_tool(name, definition):
    prepared = execute_tool("create_workflow", {"name": name, "description": "", "definition": definition})
    assert _approve(prepared)["ok"] is True
    return db.get_workflow(name)


def test_workflow_create_run_and_persist(jarvis_env):
    workflow = _create_workflow_via_tool("Morning check", {
        "steps": [
            {"tool": "daily_briefing", "arguments": {}, "label": "Briefing"},
            {"tool": "list_tasks", "arguments": {"status": "open"}, "label": "Open tasks"},
        ],
    })
    assert workflow is not None

    prepared = execute_tool("run_workflow", {"workflow": "Morning check"})
    assert "daily_briefing" in prepared["data"]["preview"]["content"]
    result = _approve(prepared)
    assert result["ok"] is True, result
    assert result["data"]["status"] == "completed"
    runs = db.list_workflow_runs(workflow["id"])
    assert runs and runs[0]["status"] == "completed"

    refused = execute_tool("create_workflow", {"name": "Loop", "description": "", "definition": {
        "steps": [{"tool": "run_workflow", "arguments": {"workflow": "Morning check"}}],
    }})
    assert refused["ok"] is False  # rejected at the gate
    assert db.get_workflow("Loop") is None


def test_scheduler_runs_safe_andqueues_gated(jarvis_env):
    db.add_workflow("Safe schedule", {
        "schedule": "every 1 minutes",
        "steps": [{"tool": "list_tasks", "arguments": {"status": "open"}}],
    })
    outcomes = workflows_module.run_due_workflows()
    assert any(o["workflow"] == "Safe schedule" and o["outcome"] == "completed" for o in outcomes)

    db.add_workflow("Gated schedule", {
        "schedule": "every 1 minutes",
        "steps": [{"tool": "set_reminder", "arguments": {"text": "Call Ada", "time": "in 30 minutes"}}],
    })
    workflows_module.run_due_workflows()
    pending = [a for a in db.pending_approvals() if a["tool"] == "run_workflow"]
    assert len(pending) == 1
    # A second scheduler pass must not queue a duplicate for the same slot.
    workflows_module.run_due_workflows()
    pending = [a for a in db.pending_approvals() if a["tool"] == "run_workflow"]
    assert len(pending) == 1


def test_workflow_schedule_parsing():
    now = datetime(2026, 12, 30, 8, 0, tzinfo=timezone.utc)  # Wednesday
    assert workflows_module.next_run("daily 09:30", now).hour == 9
    weekly = workflows_module.next_run("weekly fri 07:00", now)
    assert weekly.weekday() == 4
    every = workflows_module.next_run("every 2 hours", now)
    assert (every - now).total_seconds() == 7200
    with pytest.raises(workflows_module.WorkflowError):
        workflows_module.next_run("whenever", now)


# ---- Contacts / equipment tools ----

def test_contacts_and_equipment_tools(jarvis_env):
    prepared = execute_tool("add_contact", {
        "name": "Ada Lovelace", "email": "ada@example.com", "phone": "0800 111 2222", "organization": "Engines",
    })
    assert prepared.get("approval_required") is True
    # The phone number is deliberately kept out of the approval preview.
    assert "800 111 2222" not in json.dumps(prepared["data"]["preview"])
    assert _approve(prepared)["ok"] is True
    contacts = execute_tool("list_contacts", {"query": "Ada"})
    assert contacts["data"]["contacts"][0]["name"] == "Ada Lovelace"

    registered = execute_tool("register_equipment", {
        "name": "Workshop arm", "kind": "robot", "location": "Workshop", "status": "online",
        "telemetry": {"battery": 90},
    })
    assert registered["ok"] is True, registered
    asset_id = registered["data"]["asset"]["id"]
    event = execute_tool("record_equipment_event", {
        "asset_id": asset_id, "event_type": "telemetry", "message": "Battery 88%",
        "telemetry": {"battery": 88}, "status": "online",
    })
    assert event["data"]["asset"]["telemetry"]["battery"] == 88
    listed = execute_tool("list_equipment", {"kind": "robot"})
    assert listed["data"]["count"] == 1


# ---- Home Assistant & browser ----

def test_home_assistant_unconfigured_then_fake(jarvis_env, monkeypatch):
    monkeypatch.setattr(CONFIG, "homeassistant_url", "")
    monkeypatch.setattr(CONFIG, "homeassistant_token", "")
    status = execute_tool("home_status", {})
    assert status["data"]["configured"] is False
    assert execute_tool("list_home_entities", {})["ok"] is False

    monkeypatch.setattr(CONFIG, "homeassistant_url", "http://homeassistant.local:8123")
    monkeypatch.setattr(CONFIG, "homeassistant_token", "test-ha-token")
    calls = []

    def fake_request(method, path, payload=None):
        calls.append((method, path, payload))
        if path == "/api/":
            return {"message": "API running."}
        if path == "/api/states":
            return [
                {"entity_id": "light.kitchen", "state": "on", "attributes": {"friendly_name": "Kitchen"}},
                {"entity_id": "sensor.hall_temperature", "state": "29", "attributes": {"unit_of_measurement": "°C"}},
            ]
        if path == "/api/services":
            return {"light": {"turn_on": {}, "turn_off": {}}}
        if path.startswith("/api/services/"):
            return {}
        raise AssertionError(path)

    monkeypatch.setattr(home_module, "_request", fake_request)
    assert execute_tool("home_status", {})["data"]["reachable"] is True
    entities = execute_tool("list_home_entities", {"domain": "light"})
    assert entities["data"]["count"] == 1
    services = execute_tool("home_services", {"domain": "light"})
    assert services["data"]["count"] == 2

    prepared = execute_tool("call_home_service", {
        "domain": "light", "service": "turn_on", "entity_id": "light.kitchen", "data": {"brightness": 200},
    })
    assert prepared["data"]["preview"]["target"] == "light.turn_on"
    result = _approve(prepared)
    assert result["ok"] is True
    assert calls[-1][1] == "/api/services/light/turn_on"
    assert calls[-1][2]["entity_id"] == "light.kitchen"


def test_browser_status_and_ssrf_honesty(jarvis_env):
    status = execute_tool("browser_status", {})
    assert status["ok"] is True
    assert "available" in status["data"]
    refused = execute_tool("browser_snapshot", {"url": "http://127.0.0.1:8000/api/status"})
    assert refused["ok"] is False


# ---- Briefing + API ----

def test_briefing_includes_mission_control(jarvis_env):
    db.add_task("Overdue briefing task", "", "", _past(1), "high")
    mission = db.add_mission("Briefing mission", "demo", "operations")
    db.add_mission_step(mission["id"], "Blocked step", "operations")
    step_id = db.get_mission(mission["id"])["steps"][0]["id"]
    db.update_mission_step(step_id, {"status": "blocked"})
    db.update_mission(mission["id"], {"status": "active"})
    db.add_asset("Old drone", "equipment", "", "online", {}, _past(3))

    data = briefing.build_briefing()
    assert data["tasks"]["overdue"]
    assert data["missions"]["blocked"]
    assert data["equipment"]["maintenance_due"]
    assert "tasks" in data and "automation" in data


def test_mission_control_api(jarvis_env, monkeypatch):
    with TestClient(app) as client:
        task = client.post("/api/tasks", headers=HEADERS, json={
            "title": "API task", "details": "", "project_id": "PAIOS", "due_at": _future(), "priority": "high",
        })
        assert task.status_code == 200, task.text
        task_id = task.json()["task"]["id"]
        patched = client.patch(f"/api/tasks/{task_id}", headers=HEADERS, json={"status": "in_progress"})
        assert patched.json()["task"]["status"] == "in_progress"

        mission = client.post("/api/missions", headers=HEADERS, json={
            "title": "API mission", "objective": "Ship the demo", "specialist": "operations", "project_id": "",
        })
        assert mission.status_code == 200, mission.text
        mission_id = mission.json()["mission"]["id"]
        assert mission.json()["mission"]["steps"]
        detail = client.get(f"/api/missions/{mission_id}", headers=HEADERS)
        assert detail.json()["mission"]["steps"]
        step_id = detail.json()["mission"]["steps"][0]["id"]
        stepped = client.patch(f"/api/missions/{mission_id}/steps/{step_id}", headers=HEADERS, json={"status": "done"})
        assert stepped.status_code == 200, stepped.text

        asset = client.post("/api/assets", headers=HEADERS, json={
            "name": "API drone", "kind": "equipment", "location": "Workshop", "status": "online", "telemetry": {"battery": 55},
        })
        assert asset.status_code == 200, asset.text
        asset_id = asset.json()["asset"]["id"]
        event = client.post(f"/api/assets/{asset_id}/events", headers=HEADERS, json={
            "event_type": "telemetry", "message": "Battery 54%", "telemetry": {"battery": 54},
        })
        assert event.json()["asset"]["telemetry"]["battery"] == 54

        contact = client.post("/api/contacts", headers=HEADERS, json={"name": "Grace Hopper", "email": "grace@example.com"})
        assert contact.status_code == 200, contact.text

        wf = client.post("/api/workflows", headers=HEADERS, json={
            "name": "API workflow", "description": "",
            "definition": {"steps": [{"tool": "list_tasks", "arguments": {"status": "open"}}]},
        })
        assert wf.json()["approval_required"] is True
        decision = client.post(f"/api/approvals/{wf.json()['approval_id']}/decision", headers=HEADERS, json={"approve": True})
        assert decision.json()["ok"] is True
        run = client.post("/api/workflows/API%20workflow/run", headers=HEADERS)
        assert run.json()["approval_required"] is True
        run_decision = client.post(f"/api/approvals/{run.json()['approval_id']}/decision", headers=HEADERS, json={"approve": True})
        assert run_decision.json()["result"]["ok"] is True

        overview = client.get("/api/mission-control", headers=HEADERS)
        assert overview.status_code == 200, overview.text
        body = overview.json()
        assert body["tasks"] and body["missions"] and body["workflows"] and body["assets"]
        assert "executive_plan" in body and "risks" in body

        system = client.get("/api/system/status", headers=HEADERS)
        assert system.status_code == 200 and "os" in system.json()["system"]
        audit = client.get("/api/security/audit", headers=HEADERS)
        assert audit.status_code == 200

        home_status = client.get("/api/home/status", headers=HEADERS)
        assert home_status.status_code == 200
        browser = client.get("/api/browser/status", headers=HEADERS)
        assert "available" in browser.json()


def test_task_due_field_honoured_and_unknown_fields_rejected(jarvis_env, monkeypatch):
    """Regression (five-case rerun, 31 Dec 2026): HTTP POST /api/tasks used
    to silently drop the tool-layer `due` field, storing a dateless task.
    Now `due` is parsed like the tool layer, unknown fields 422, ambiguous
    or unparseable due values 400 — never silent."""
    with TestClient(app) as client:
        made = client.post("/api/tasks", headers=HEADERS, json={
            "title": "Dated via due", "due": "2030-01-02T14:24:00Z"})
        assert made.status_code == 200, made.text
        assert made.json()["task"]["due_at"].startswith("2030-01-02T14:24")
        task_id = made.json()["task"]["id"]

        patched = client.patch(f"/api/tasks/{task_id}", headers=HEADERS, json={"due": "2030-01-03 09:30"})
        assert patched.status_code == 200, patched.text
        # Naive Lagos 09:30 = 08:30 UTC.
        assert patched.json()["task"]["due_at"].startswith("2030-01-03T08:30")

        unknown = client.post("/api/tasks", headers=HEADERS, json={
            "title": "Bad field", "due_date": "2030-01-02T14:24:00Z"})
        assert unknown.status_code == 422

        both = client.post("/api/tasks", headers=HEADERS, json={
            "title": "Ambiguous", "due": "2030-01-02T14:24:00Z", "due_at": "2030-01-02T15:00:00Z"})
        assert both.status_code == 400

        garbage = client.post("/api/tasks", headers=HEADERS, json={
            "title": "Unparseable", "due": "whenever"})
        assert garbage.status_code == 400
