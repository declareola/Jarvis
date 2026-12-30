"""Automation and execution (department 09): approved tool workflows.

A workflow is an ordered list of existing tools with fixed arguments. Sir
approves the definition once at creation and again at each manual run; the
built-in scheduler may only auto-run workflows whose every step is a
non-approval tool, and any workflow containing an approval-gated step gets
exactly one pending approval per scheduled slot instead. Steps can never
create/run workflows recursively.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from typing import Any

import db
from security import parse_utc, sensitive_content, utc_iso

MAX_STEPS = 20
WEEKDAYS = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}


class WorkflowError(Exception):
    pass


def _registry() -> dict[str, Any]:
    from tools import TOOLS

    return TOOLS


def _step_tool(step: Any) -> tuple[str, dict[str, Any], str]:
    if not isinstance(step, dict):
        raise WorkflowError("Each workflow step must be an object with tool and arguments.")
    tool = str(step.get("tool") or "").strip()
    arguments = step.get("arguments") or {}
    label = str(step.get("label") or tool).strip()
    if not tool:
        raise WorkflowError("Each workflow step needs a tool name.")
    if not isinstance(arguments, dict):
        raise WorkflowError(f"Step '{label}' arguments must be an object.")
    return tool, arguments, label


def validate_definition(definition: Any) -> dict[str, Any]:
    if not isinstance(definition, dict):
        raise WorkflowError("Workflow definition must be an object.")
    steps = definition.get("steps")
    if not isinstance(steps, list) or not steps:
        raise WorkflowError("Workflow definition needs a non-empty steps list.")
    if len(steps) > MAX_STEPS:
        raise WorkflowError(f"Workflows are limited to {MAX_STEPS} steps.")
    registry = _registry()
    normalised: list[dict[str, Any]] = []
    for step in steps:
        tool, arguments, label = _step_tool(step)
        if tool in {"run_workflow", "create_workflow", "update_workflow"}:
            raise WorkflowError("Refused: workflows cannot create, update or run other workflows.")
        if tool not in registry and not tool.startswith("mcp__"):
            raise WorkflowError(f"Unknown workflow tool '{tool}'.")
        encoded = json.dumps(arguments, ensure_ascii=False, default=str)
        if len(encoded) > 100_000:
            raise WorkflowError(f"Step '{label}' arguments are too large.")
        if sensitive_content(encoded):
            raise WorkflowError(sensitive_content(encoded) or "Refused: workflow step contains sensitive content.")
        normalised.append({"tool": tool, "arguments": arguments, "label": label})
    schedule = str(definition.get("schedule") or "").strip().lower()
    if schedule:
        next_run(schedule, datetime.now(timezone.utc))  # validates the format
    return {"steps": normalised, "schedule": schedule}


def requires_approval(definition: dict[str, Any]) -> bool | None:
    """True/False if decidable locally; None when MCP discovery would be needed."""
    registry = _registry()
    for step in definition.get("steps") or []:
        tool = step.get("tool") if isinstance(step, dict) else None
        if isinstance(tool, str) and tool.startswith("mcp__"):
            return None  # outcome depends on the server's read-only declaration
        spec = registry.get(str(tool))
        if spec and spec.get("approval"):
            return True
    return False


def describe_definition(definition: dict[str, Any]) -> str:
    lines = []
    schedule = definition.get("schedule")
    if schedule:
        lines.append(f"Schedule: {schedule}")
    for index, step in enumerate(definition.get("steps") or [], 1):
        label = step.get("label") or step.get("tool")
        args = json.dumps(step.get("arguments") or {}, ensure_ascii=False, default=str)
        lines.append(f"{index}. {label} [{step.get('tool')}] {args}")
    return "\n".join(lines)


def next_run(schedule: str, after: datetime) -> datetime:
    """Next UTC instant for daily/weekly/every-N schedules (times read in UTC)."""
    text = re.sub(r"\s+", " ", (schedule or "").strip().lower())
    if not text:
        raise WorkflowError("Schedule is empty.")
    if text.startswith("every "):
        match = re.fullmatch(r"every (\d+) (minute|minutes|hour|hours|day|days)", text)
        if not match:
            raise WorkflowError("Interval schedules look like 'every 2 hours'.")
        amount = int(match.group(1))
        if amount < 1 or amount > 1440:
            raise WorkflowError("Interval amount is out of range.")
        unit = match.group(2)
        delta = timedelta(minutes=amount) if unit.startswith("minute") else timedelta(hours=amount) if unit.startswith("hour") else timedelta(days=amount)
        return after + delta
    if text.startswith("daily "):
        time_text = text[len("daily "):].strip()
        return _next_daily(time_text, after)
    if text.startswith("weekly "):
        rest = text[len("weekly "):].strip()
        parts = rest.split(None, 1)
        if len(parts) != 2 or parts[0] not in WEEKDAYS:
            raise WorkflowError("Weekly schedules look like 'weekly mon 09:00'.")
        hour, minute = _parse_time(parts[1])
        day = after.replace(hour=hour, minute=minute, second=0, microsecond=0)
        delta_days = (WEEKDAYS[parts[0]] - after.weekday()) % 7
        candidate = day + timedelta(days=delta_days)
        if candidate <= after:
            candidate += timedelta(days=7)
        return candidate
    raise WorkflowError("Schedule must be 'daily HH:MM', 'weekly mon HH:MM' or 'every N hours'.")


def _parse_time(value: str) -> tuple[int, int]:
    match = re.fullmatch(r"(\d{1,2}):(\d{2})", (value or "").strip())
    if not match:
        raise WorkflowError("Times must look like 09:30.")
    hour, minute = int(match.group(1)), int(match.group(2))
    if hour > 23 or minute > 59:
        raise WorkflowError("Times must be within 00:00-23:59 (UTC).")
    return hour, minute


def _next_daily(time_text: str, after: datetime) -> datetime:
    hour, minute = _parse_time(time_text)
    candidate = after.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if candidate <= after:
        candidate += timedelta(days=1)
    return candidate


def _scheduled_slot(schedule: str, now: datetime) -> datetime | None:
    text = re.sub(r"\s+", " ", (schedule or "").strip().lower())
    if not text:
        return None
    if text.startswith("every "):
        return None  # interval due logic uses last-run age instead
    nxt = next_run(text, now - timedelta(days=8))
    slot = nxt
    while slot <= now:
        previous = slot
        slot = next_run(text, previous)
        if slot > now:
            return previous
    return nxt if nxt <= now else None


def run_workflow_by_ref(workflow_ref: str, trigger: str = "manual") -> dict[str, Any]:
    """Execute a stored workflow now (caller has handled approval)."""
    workflow = db.get_workflow(workflow_ref)
    if not workflow:
        raise WorkflowError("Workflow not found.")
    definition = validate_definition(workflow.get("definition") or {})
    if not workflow.get("enabled"):
        raise WorkflowError("That workflow is disabled.")
    from tools import execute_tool

    run = db.create_workflow_run(workflow["id"])
    step_results: list[dict[str, Any]] = []
    ok = True
    try:
        for index, step in enumerate(definition["steps"], 1):
            result = execute_tool(step["tool"], step["arguments"], approved=True)
            step_results.append({
                "step": index, "label": step["label"], "tool": step["tool"],
                "ok": bool(result.get("ok")), "error": result.get("error"),
            })
            if not result.get("ok"):
                ok = False
                break
        status = "completed" if ok else "failed"
        db.finish_workflow_run(run["id"], status, {"trigger": trigger, "steps": step_results})
        return {"workflow": {"id": workflow["id"], "name": workflow["name"]}, "run_id": run["id"],
                "status": status, "steps": step_results}
    except Exception as exc:  # noqa: BLE001 - record the failure, then surface it plainly
        db.finish_workflow_run(run["id"], "failed", {"trigger": trigger, "steps": step_results, "error": f"{exc.__class__.__name__}: {exc}"})
        raise WorkflowError(f"Workflow '{workflow['name']}' failed ({exc.__class__.__name__}). See the run record and action log.") from exc


def run_due_workflows(now: datetime | None = None) -> list[dict[str, Any]]:
    """Scheduler invoked from the reminder loop. Safe workflows run; gated ones queue one approval."""
    moment = now or datetime.now(timezone.utc)
    outcomes: list[dict[str, Any]] = []
    for workflow in db.list_workflows(enabled_only=True, limit=100):
        definition = workflow.get("definition") or {}
        schedule = str(definition.get("schedule") or "").strip()
        if not schedule:
            continue
        runs = db.list_workflow_runs(workflow["id"], limit=10)
        last_started = None
        if runs:
            try:
                last_started = parse_utc(runs[0]["started_at"])
            except (TypeError, ValueError):
                last_started = None
        due = False
        if schedule.lower().startswith("every "):
            interval = next_run(schedule, moment.replace(tzinfo=None)) if False else None
            # Compute interval length from the schedule text directly.
            match = re.fullmatch(r"every (\d+) (minute|minutes|hour|hours|day|days)", schedule.lower())
            if not match:
                continue
            amount = int(match.group(1)); unit = match.group(2)
            delta = timedelta(minutes=amount) if unit.startswith("minute") else timedelta(hours=amount) if unit.startswith("hour") else timedelta(days=amount)
            due = last_started is None or (moment - last_started) >= delta
        else:
            slot = _scheduled_slot(schedule, moment)
            due = bool(slot and (last_started is None or last_started < slot))
        if not due:
            continue
        try:
            validated = validate_definition(definition)
        except WorkflowError:
            continue
        needs = requires_approval(validated)
        if needs is True or needs is None:
            # Record the attempt so the slot is not re-queued every 15 seconds,
            # then create exactly one approval for Sir to decide.
            from tools import execute_tool

            queued = execute_tool("run_workflow", {"workflow": workflow["name"], "trigger": "schedule"}, approved=False)
            approval_id = ((queued.get("data") or {}).get("approval_id"))
            run = db.create_workflow_run(workflow["id"])
            db.finish_workflow_run(run["id"], "approval_required",
                                   {"trigger": "schedule", "approval_id": approval_id})
            outcomes.append({"workflow": workflow["name"], "outcome": "approval_required", "approval_id": approval_id})
        else:
            try:
                outcome = run_workflow_by_ref(workflow["id"], trigger="schedule")
                outcomes.append({"workflow": workflow["name"], "outcome": outcome["status"]})
            except WorkflowError as exc:
                outcomes.append({"workflow": workflow["name"], "outcome": "failed", "error": str(exc)})
    return outcomes
