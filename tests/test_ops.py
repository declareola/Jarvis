"""Operations Command (docs/OPERATIONS.md): register fields, deadline
history, classification, dashboard honesty, 07:00/19:00 WAT reports,
offline queue + sync reconciliation. Hermetic: jarvis_env tmp DB and a
stubbed connectivity probe (no real network)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest

import db
import ops

UTC = timezone.utc
MORNING = datetime(2027, 1, 6, 6, 30, tzinfo=UTC)   # 07:30 WAT
EVENING = datetime(2027, 1, 6, 18, 30, tzinfo=UTC)  # 19:30 WAT
YESTERDAY = datetime(2027, 1, 5, 10, 0, tzinfo=UTC)  # 11:00 WAT Jan 5
DUE_TODAY = "2027-01-06T15:00:00Z"                   # 16:00 WAT Jan 6
FUTURE = "2027-01-09T15:00:00Z"
PAST = "2027-01-05T15:00:00Z"


def iso(moment: datetime) -> str:
    return moment.isoformat().replace("+00:00", "Z")


@pytest.fixture(autouse=True)
def _probe_online(monkeypatch):
    # Stub at the socket layer so the real probe logic runs hermetically:
    # every connection succeeds instantly unless a test re-stubs it.
    monkeypatch.setattr(ops.socket, "create_connection", lambda a, timeout=None: MagicMock())
    ops._reset_probe_cache()
    yield
    ops._reset_probe_cache()


def test_register_task_fields_roundtrip(jarvis_env):
    project = ops.register_project(
        name="Ops Rollout", objective="Ship the register", plan="Week 1: schema",
        next_action="Seed first tasks", now=MORNING)
    task = ops.register_task(
        title="Write migration", project_ref="Ops Rollout", due_at=FUTURE,
        started_at="2027-01-06T08:00:00Z", priority="high", percent_complete=40,
        dependencies=["schema merged"], work_completed="Draft schema",
        outstanding_work="Apply to live DB", challenges="None yet",
        next_action="Review draft", now=MORNING)
    assert task["project_id"] == project["id"]
    assert task["percent_complete"] == 40
    assert task["dependencies"] == ["schema merged"]
    assert task["work_completed"] == "Draft schema"
    assert task["next_action"] == "Review draft"
    assert task["classification"] == "PLANNED"
    assert task["started_at"] == "2027-01-06T08:00:00Z"


def test_deadline_change_records_history(jarvis_env):
    task = ops.register_task(title="Movable", due_at="2027-01-10T15:00:00Z", now=MORNING)
    moved = ops.register_task(task_id=task["id"], due_at="2027-01-12T15:00:00Z",
                              deadline_reason="client moved review", now=MORNING)
    assert moved["original_due_at"] == "2027-01-10T15:00:00Z"
    assert moved["deadline_history"][0]["from"] == "2027-01-10T15:00:00Z"
    assert moved["deadline_history"][0]["to"] == "2027-01-12T15:00:00Z"
    assert moved["deadline_history"][0]["reason"] == "client moved review"
    moved2 = ops.register_task(task_id=task["id"], due_at="2027-01-15T15:00:00Z",
                               deadline_reason="dependency slipped", now=MORNING)
    assert moved2["original_due_at"] == "2027-01-10T15:00:00Z"
    assert len(moved2["deadline_history"]) == 2


def test_classification_derived_statuses(jarvis_env):
    overdue = ops.register_task(title="Late", due_at=PAST, now=MORNING)
    assert overdue["classification"] == "OVERDUE"
    blocked = ops.register_task(title="Stuck", due_at=FUTURE,
                                register_status="BLOCKED", now=MORNING)
    assert blocked["classification"] == "BLOCKED"
    doing = ops.register_task(title="Doing", status="in_progress", now=MORNING)
    assert doing["classification"] == "IN PROGRESS"
    fresh = ops.register_task(title="Fresh", now=MORNING)
    assert fresh["classification"] == "NOT STARTED"
    done = ops.register_task(title="Finished", status="done", now=MORNING)
    assert done["classification"] == "COMPLETED"
    assert done["percent_complete"] == 100
    assert done["completed_at"]


def test_project_percent_computed_then_recorded(jarvis_env):
    project = ops.register_project(name="Counted", now=MORNING)
    for index in range(4):
        status = "done" if index == 0 else "open"
        ops.register_task(title=f"T{index}", project_ref="Counted",
                          status=status, now=MORNING)
    computed = ops.register_project(project_ref="Counted", now=MORNING)
    assert computed["percent_complete"] == 25
    assert computed["percent_source"].startswith("computed")
    recorded = ops.register_project(project_ref="Counted", percent_complete=70, now=MORNING)
    assert recorded["percent_complete"] == 70
    assert recorded["percent_source"] == "recorded"
    assert project["id"] == recorded["id"]


def test_dashboard_counts_from_records(jarvis_env):
    # jarvis_env may seed demo registers — assert deltas, not absolutes.
    before = ops.dashboard(MORNING, online=True)["overall"]
    ops.register_project(name="DashProj", now=MORNING)
    ops.register_task(title="Done today", project_ref="DashProj", status="done", now=MORNING)
    ops.register_task(title="Late one", project_ref="DashProj", due_at=PAST, now=MORNING)
    ops.register_task(title="Blocked one", project_ref="DashProj", due_at=FUTURE,
                      register_status="BLOCKED", now=MORNING)
    dash = ops.dashboard(MORNING, online=True)
    assert dash["mode"] == "ONLINE"
    assert dash["overall"]["active_projects"] == before["active_projects"] + 1
    assert dash["overall"]["completed_tasks"] == before["completed_tasks"] + 1
    assert dash["overall"]["overdue_tasks"] == before["overdue_tasks"] + 1
    assert dash["overall"]["blocked_tasks"] == before["blocked_tasks"] + 1
    assert dash["overall"]["awaiting_approval"] == before["awaiting_approval"]
    assert "Done today" in dash["execution"]["completed_today"]
    assert dash["connectivity"]["pending_sync"] == 0
    assert any("overdue" in risk for risk in dash["risks"])


def test_morning_report_sections_and_honesty(jarvis_env):
    ops.register_task(title="Yesterday finished", status="done", now=YESTERDAY)
    ops.register_task(title="Overdue thing", due_at=PAST, now=MORNING)
    due_today = ops.register_task(title="Due today deliverable", due_at=DUE_TODAY, now=MORNING)
    report = ops.build_morning_report(MORNING, online=True)
    titles = [title for title, _ in report["sections"]]
    assert titles == [
        "Executive Summary", "Previous Day's Activities", "Current Projects",
        "Today's Priorities", "Execution Schedule", "Pending Activities",
        "Opportunities Identified", "Potential Risks", "Expected Deliverables"]
    text = ops.render_report(report)
    prev_day = text.split("2. Previous Day's Activities")[1].split("3. Current Projects")[0]
    assert "Yesterday finished" in prev_day
    expected = text.split("9. Expected Deliverables")[1]
    assert "Due today deliverable" in expected
    assert "not yet completed" in expected
    assert "Completed (verified by completion timestamp): Due today deliverable" not in text
    priorities = dict(report["sections"])["Today's Priorities"]
    assert "Overdue thing" in priorities[0]
    assert due_today["id"] in report["summary"]["expected_task_ids"]


def test_evening_report_progress_against_morning_plan(jarvis_env):
    t_done = ops.register_task(title="Planned win", due_at=DUE_TODAY, now=MORNING)
    t_late = ops.register_task(title="Planned slip", due_at=DUE_TODAY, now=MORNING)
    sent = ops.run_due_ops(MORNING)
    assert sent.get("morning") == "sent"
    ops.register_task(task_id=t_done["id"], status="done",
                      now=datetime(2027, 1, 6, 12, 0, tzinfo=UTC))
    ops.register_task(task_id=t_late["id"], due_at="2027-01-08T15:00:00Z",
                      deadline_reason="client moved review",
                      now=datetime(2027, 1, 6, 12, 0, tzinfo=UTC))
    report = ops.build_evening_report(EVENING, online=True)
    sections = dict(report["sections"])
    assert [t for t, _ in report["sections"]] == [
        "Executive Summary", "Completed Activities", "Progress Report",
        "Outstanding Activities", "New Developments", "Challenges",
        "Tomorrow's Priorities", "Updated Timelines", "Next Actions"]
    assert any("Planned win" in line for line in sections["Completed Activities"])
    assert any("Delivered as planned: Planned win" in line
               for line in sections["Progress Report"])
    assert any("Not completed: Planned slip" in line
               for line in sections["Progress Report"])
    assert any("Planned slip" in line and "client moved review" in line
               for line in sections["Updated Timelines"])


def test_run_due_ops_once_per_day_and_missed_recording(jarvis_env):
    early = ops.run_due_ops(datetime(2027, 1, 6, 4, 0, tzinfo=UTC))  # 05:00 WAT
    assert "morning" not in early
    assert ops.reports_sent() == []
    ops.run_due_ops(MORNING)
    ops.run_due_ops(MORNING + timedelta(minutes=20))
    by_key = {(r["kind"], r["wat_date"]): r["status"] for r in ops.reports_sent(limit=50)}
    assert by_key[("morning", "2027-01-06")] == "sent"
    # Yesterday (Jan 5) had no reports in this fresh register: recorded missed.
    assert by_key[("morning", "2027-01-05")] == "missed"
    assert by_key[("evening", "2027-01-05")] == "missed"
    assert sum(1 for (k, d), s in by_key.items() if k == "morning" and s == "sent") == 1
    kinds = [n["kind"] for n in db.list_notifications(limit=50)]
    assert kinds.count("ops_morning_report") == 1
    # Next day at 20:00 WAT: Jan 6 evening missed, Jan 7 morning missed, evening sent.
    later = ops.run_due_ops(datetime(2027, 1, 7, 19, 0, tzinfo=UTC))
    assert later.get("morning") == "missed"
    assert later.get("evening") == "sent"
    by_key = {(r["kind"], r["wat_date"]): r["status"] for r in ops.reports_sent(limit=50)}
    assert by_key[("evening", "2027-01-06")] == "missed"
    assert by_key[("morning", "2027-01-07")] == "missed"
    assert by_key[("evening", "2027-01-07")] == "sent"


def test_offline_queue_then_sync_applies(jarvis_env, monkeypatch):
    monkeypatch.setattr(ops.socket, "create_connection",
                        lambda a, timeout=None: (_ for _ in ()).throw(OSError("offline")))
    ops._reset_probe_cache()
    task = ops.register_task(title="Sync me", now=MORNING)
    ops.record_activity("Offline percent edit", task_id=task["id"],
                        payload={"table": "tasks", "id": task["id"],
                                 "fields": {"percent_complete": 55}})
    assert len(ops.pending_sync_entries()) >= 2
    still = ops.sync_now(MORNING, online=False)
    assert still["online"] is False and still["synced"] == 0
    assert db.get_task(task["id"])["percent_complete"] == 0
    monkeypatch.setattr(ops.socket, "create_connection", lambda a, timeout=None: MagicMock())
    ops._reset_probe_cache()
    done = ops.sync_now(MORNING, online=True)
    assert done["online"] is True and done["conflicts"] == 0
    assert db.get_task(task["id"])["percent_complete"] == 55
    assert ops.pending_sync_entries() == []


def test_sync_conflict_newer_record_wins(jarvis_env):
    t0 = MORNING - timedelta(hours=3)
    t1 = MORNING - timedelta(hours=2)
    task = ops.register_task(title="Conflict me", now=t0)
    ops.record_activity("Stale offline edit", task_id=task["id"], mode="offline",
                        ts_iso=iso(t1),
                        payload={"table": "tasks", "id": task["id"],
                                 "fields": {"percent_complete": 10,
                                            "challenges": "stale offline edit"}})
    ops.register_task(task_id=task["id"], percent_complete=80, now=MORNING)
    result = ops.sync_now(MORNING, online=True)
    assert result["conflicts"] == 1
    current = db.get_task(task["id"])
    assert current["percent_complete"] == 80
    assert current["challenges"] != "stale offline edit"
    with db.connect() as conn:
        status = conn.execute("SELECT status FROM ops_activity_log WHERE task_id=? "
                              "AND action='Stale offline edit'", (task["id"],)).fetchone()[0]
    assert status == "conflict"


def test_probe_fallbacks_and_cache(jarvis_env, monkeypatch):
    calls: list[str] = []

    def fake(address, timeout=None):
        calls.append(address[0])
        if address[0] == "1.1.1.1":
            return MagicMock()
        raise OSError("unreachable")

    monkeypatch.setattr(ops.socket, "create_connection", fake)
    assert ops._probe_raw() is True
    assert calls == ["github.com", "1.1.1.1"]
    monkeypatch.setattr(ops.socket, "create_connection",
                        lambda a, timeout=None: (_ for _ in ()).throw(OSError("x")))
    assert ops._probe_raw() is False

    state = {"v": True}
    monkeypatch.setattr(ops, "_probe_raw", lambda timeout=1.5: state["v"])
    ops._reset_probe_cache()
    assert ops.probe_online() is True
    state["v"] = False
    assert ops.probe_online() is True  # cached within TTL
    assert ops.probe_online(force=True) is False


def test_register_validation(jarvis_env):
    with pytest.raises(ops.OpsError):
        ops.register_task(title="X", register_status="COMPLETED", now=MORNING)
    with pytest.raises(ops.OpsError):
        ops.register_task(task_id="missing-task", title="X", now=MORNING)
    with pytest.raises(ops.OpsError):
        ops.register_project(project_ref="missing-project", now=MORNING)
    clamped = ops.register_task(title="Clamp", percent_complete=250, now=MORNING)
    assert clamped["percent_complete"] == 100


def test_ops_tools_surface_and_gating(jarvis_env):
    import cognition
    import governance
    import tools

    dash = tools.execute_tool("ops_dashboard", {})
    assert dash["ok"] is True and "overall" in dash["data"]
    created = tools.execute_tool("ops_task_register",
                                 {"title": "Via tool", "due_at": FUTURE,
                                  "register_status": "PLANNED"})
    assert created["ok"] is True and created["data"]["classification"] == "PLANNED"
    report = tools.execute_tool("ops_morning_report", {})
    assert report["ok"] is True and "text" in report["data"]
    assert governance.classify_tool("ops_dashboard", approval=False) == 1
    assert "ops_command" in cognition.DEFAULT_POLICIES
    assert tools.TOOLS["ops_task_register"]["approval"] is False
    assert "ops_engine" in {s["surface"] for s in
                            __import__("connectivity").connectivity_report()["surfaces"]}
