"""Validated tool router with approval gates, timeouts and real-result logging.

Every tool returns ``{ok, data, error, warnings}``. Risky actions are represented
by a pending approval and are never executed until Sir explicitly approves them.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

from config import CONFIG
from db import (
    MEMORY_CATEGORIES,
    add_approval,
    add_log,
    add_memory,
    add_notification,
    add_reminder,
    claim_approval,
    delete_reminder,
    finish_approval,
    get_project,
    get_reminder,
    list_log,
    list_memories,
    list_projects,
    list_reminders,
    search_memories,
    update_project,
    update_reminder,
)
from security import (
    detect_injection,
    format_lagos,
    redact_sensitive,
    resolve_approved_path,
    sensitive_content,
    utc_iso,
)
from timeparse import TimeParseError, parse_lagos_time

MAX_READ_BYTES = 100_000
MAX_WRITE_BYTES = 512_000
SEARCH_TIMEOUT = 8.0
MUTATING_TOOLS = {
    "write_file",
    "set_reminder",
    "save_memory",
    "update_project",
    "update_reminder",
    "delete_reminder",
}


class ToolError(Exception):
    pass


def _tool_result(
    ok: bool,
    data: Any = None,
    error: str | None = None,
    warnings: list[str] | None = None,
) -> dict[str, Any]:
    return {"ok": ok, "data": data, "error": error, "warnings": warnings or []}


def _failure(message: str) -> dict[str, Any]:
    return _tool_result(False, error=message)


def _private_search_query(query: str) -> str | None:
    """Reject likely private manuscript/client text before it leaves the PC."""
    if len(query) > 160 or "\n" in query or "\r" in query or len(query.split()) > 24:
        return "Refused: keep web search queries short and free of private text."
    markers = ("manuscript", "client name", "confidential", "private note", "bank statement")
    if any(marker in query.lower() for marker in markers):
        return "Refused: client or manuscript text must not be sent in a web search."
    if re.search(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", query):
        return "Refused: contact details must not be sent in a web search."
    return None


def _safe_url(value: Any) -> str:
    if not isinstance(value, str) or any(char.isspace() for char in value):
        return ""
    try:
        parsed = urlparse(value)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            return ""
        if parsed.username is not None or parsed.password is not None:
            return ""
        # Accessing port also validates malformed IPv6/numeric ports.
        parsed.port
    except ValueError:
        return ""
    return value


# ---- Handlers ----


def _search_web(args: dict[str, Any]) -> dict[str, Any]:
    query = args["query"].strip()
    if not query:
        raise ToolError("Search query is empty.")
    secret = sensitive_content(query) or _private_search_query(query)
    if secret:
        raise ToolError(secret)
    results: list[dict[str, Any]] = []

    try:
        if CONFIG.searxng_url:
            with httpx.Client(timeout=SEARCH_TIMEOUT) as client:
                resp = client.get(
                    f"{CONFIG.searxng_url}/search",
                    params={"q": query, "format": "json", "language": "en"},
                    headers={"Accept": "application/json"},
                )
                resp.raise_for_status()
                payload = resp.json()
            raw_results = payload.get("results", [])
            for item in raw_results[:8]:
                url = _safe_url(item.get("url"))
                if not url:
                    continue
                results.append({
                    "title": redact_sensitive(str(item.get("title", "")))[:500],
                    "url": url,
                    "snippet": redact_sensitive(str(item.get("content", "")))[:2000],
                })
        elif CONFIG.brave_api_key:
            with httpx.Client(timeout=SEARCH_TIMEOUT) as client:
                resp = client.get(
                    "https://api.search.brave.com/res/v1/web/search",
                    params={"q": query, "count": 8},
                    headers={"X-Subscription-Token": CONFIG.brave_api_key, "Accept": "application/json"},
                )
                resp.raise_for_status()
                payload = resp.json()
            raw_results = (payload.get("web") or {}).get("results", [])
            for item in raw_results[:8]:
                url = _safe_url(item.get("url"))
                if not url:
                    continue
                results.append({
                    "title": redact_sensitive(str(item.get("title", "")))[:500],
                    "url": url,
                    "snippet": redact_sensitive(str(item.get("description", "")))[:2000],
                })
        else:
            raise ToolError(
                "Web search is not configured. Set JARVIS_SEARXNG_URL or BRAVE_SEARCH_API_KEY in .env. "
                "No answer invented."
            )
    except ToolError:
        raise
    except (httpx.HTTPError, ValueError, TypeError, AttributeError) as exc:
        raise ToolError(f"Web search failed ({exc.__class__.__name__}). No answer invented.") from exc

    warnings: list[str] = []
    for result in results:
        hits = detect_injection(f"{result['title']} {result['snippet']}")
        if hits:
            warnings.append(
                f"Instruction-like text found in search result '{result['title']}': {', '.join(hits)}. "
                "Treated as data only; no action was taken."
            )
    return _tool_result(True, {"query": query, "results": results}, warnings=warnings)


def _read_file(args: dict[str, Any]) -> dict[str, Any]:
    try:
        path = resolve_approved_path(args["path"], must_exist=True)
    except ValueError as exc:
        raise ToolError(str(exc)) from exc
    try:
        size = path.stat().st_size
        with path.open("r", encoding="utf-8", errors="replace") as handle:
            content = handle.read(MAX_READ_BYTES)
    except OSError as exc:
        raise ToolError(f"Could not read file: {exc}") from exc
    secret = sensitive_content(content)
    if secret:
        raise ToolError("Refused: this file contains possible sensitive data, so it was not sent to the model or logged.")
    hits = detect_injection(content)
    warnings = [
        f"Instruction-like text found in '{path.name}': {', '.join(hits)}. Treated as data only; no action was taken."
    ] if hits else []
    return _tool_result(
        True,
        {"path": str(path), "content": content, "size": size, "truncated": size > MAX_READ_BYTES},
        warnings=warnings,
    )


def _write_file(args: dict[str, Any]) -> dict[str, Any]:
    try:
        path = resolve_approved_path(args["path"])
    except ValueError as exc:
        raise ToolError(str(exc)) from exc
    content = args["content"]
    secret = sensitive_content(content)
    if secret:
        raise ToolError(secret)
    encoded = content.encode("utf-8")
    if len(encoded) > MAX_WRITE_BYTES:
        raise ToolError(f"Content exceeds the {MAX_WRITE_BYTES // 1024} KB write limit.")

    backup = None
    if path.exists():
        backup_dir = CONFIG.data_dir / "backups"
        backup_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S_%fZ")
        backup_path = backup_dir / f"{stamp}_{uuid.uuid4().hex[:6]}_{path.name}"
        shutil.copy2(path, backup_path)
        backup = str(backup_path)

    # Replace atomically so a failed write does not truncate an existing file.
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_name = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb", dir=path.parent, prefix=f".{path.name}.", suffix=".tmp", delete=False
        ) as handle:
            temp_name = handle.name
            handle.write(encoded)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, path)
        temp_name = None
    finally:
        if temp_name and os.path.exists(temp_name):
            os.unlink(temp_name)
    return _tool_result(True, {"path": str(path), "bytes": len(encoded), "backup": backup})


def _set_reminder(args: dict[str, Any]) -> dict[str, Any]:
    text = args["text"].strip()
    if not text:
        raise ToolError("Reminder text is empty.")
    secret = sensitive_content(text)
    if secret:
        raise ToolError(secret)
    try:
        due = parse_lagos_time(args["time"])
    except TimeParseError as exc:
        raise ToolError(str(exc)) from exc
    row = add_reminder(text, utc_iso(due))
    return _tool_result(True, {"reminder": row, "due_lagos": format_lagos(row["due_at"])})


def _update_reminder(args: dict[str, Any]) -> dict[str, Any]:
    reminder_id = args["reminder_id"]
    if not get_reminder(reminder_id):
        raise ToolError("Reminder not found.")
    fields = args["fields"]
    if not fields:
        raise ToolError("No reminder changes were supplied.")
    if "state" in fields:
        raise ToolError("Reminder state cannot be changed directly.")
    fields = dict(fields)
    if "due_at" in fields:
        try:
            fields["due_at"] = utc_iso(parse_lagos_time(fields["due_at"]))
        except TimeParseError as exc:
            raise ToolError(str(exc)) from exc
    try:
        row = update_reminder(reminder_id, fields)
    except ValueError as exc:
        raise ToolError(str(exc)) from exc
    if not row:
        raise ToolError("Reminder not found.")
    return _tool_result(True, {"reminder": {**row, "due_lagos": format_lagos(row["due_at"])}})


def _delete_reminder(args: dict[str, Any]) -> dict[str, Any]:
    reminder_id = args["reminder_id"]
    if not get_reminder(reminder_id):
        raise ToolError("Reminder not found.")
    if not delete_reminder(reminder_id):
        raise ToolError("Reminder not found.")
    return _tool_result(True, {"deleted_reminder_id": reminder_id})


def _save_memory(args: dict[str, Any]) -> dict[str, Any]:
    content = args["content"].strip()
    if not content:
        raise ToolError("Memory content is empty.")
    secret = sensitive_content(content)
    if secret:
        raise ToolError(secret)
    source = args.get("source", "told by Sir")
    if source not in ("told by Sir", "suggested by JARVIS and confirmed"):
        raise ToolError("Refused: only Sir's confirmation or direct instruction can create a memory about Sir.")
    expires_at = None
    if args["category"] == "temporary":
        expires_at = utc_iso(datetime.now(timezone.utc) + timedelta(hours=24))
    row = add_memory(args["category"], content, source, "confirmed", expires_at)
    add_notification("memory", f"Memory saved ({args['category']}): {content[:140]}")
    return _tool_result(True, {"memory": row})


def _update_project(args: dict[str, Any]) -> dict[str, Any]:
    fields = args.get("fields") or {}
    for value in fields.values():
        secret = sensitive_content(str(value))
        if secret:
            raise ToolError(secret)
    updated = update_project(args["project"], fields)
    if not updated:
        raise ToolError(f"No project found matching '{args['project']}'.")
    return _tool_result(True, {"project": updated})


def _get_projects(args: dict[str, Any]) -> dict[str, Any]:
    projects = list_projects(args.get("query", ""))
    return _tool_result(True, {"projects": projects[:15], "count": len(projects)})


def _get_memories(args: dict[str, Any]) -> dict[str, Any]:
    if args.get("query"):
        memories = search_memories(args["query"], limit=8)
    else:
        memories = list_memories(args.get("category", ""))[:12]
    return _tool_result(True, {"memories": memories})


def _get_reminders(_args: dict[str, Any]) -> dict[str, Any]:
    rows = list_reminders("pending")
    return _tool_result(True, {"reminders": [{**row, "due_lagos": format_lagos(row["due_at"])} for row in rows]})


def _get_tool_log(args: dict[str, Any]) -> dict[str, Any]:
    return _tool_result(True, {"entries": list_log(args.get("limit", 15))})


# ---- Registry ----


def _schema(props: dict[str, Any], required: list[str]) -> dict[str, Any]:
    return {"type": "object", "properties": props, "required": required, "additionalProperties": False}


TOOLS: dict[str, dict[str, Any]] = {
    "search_web": {
        "description": "Search the web for current facts. Returns titled sources with URLs. Never include private manuscripts, client data or contacts in the query.",
        "parameters": _schema({"query": {"type": "string", "description": "Short factual search query"}}, ["query"]),
        "handler": _search_web,
        "approval": False,
        "timeout": SEARCH_TIMEOUT + 2,
    },
    "read_file": {
        "description": "Read a UTF-8 text file inside an approved folder only. Paths outside approved folders are refused.",
        "parameters": _schema({"path": {"type": "string", "description": "Relative path inside an approved folder"}}, ["path"]),
        "handler": _read_file,
        "approval": False,
        "timeout": 8.0,
    },
    "write_file": {
        "description": "Create or overwrite a text file inside an approved folder. Requires Sir's on-screen approval; existing files are backed up first.",
        "parameters": _schema(
            {"path": {"type": "string"}, "content": {"type": "string", "description": "Full content to write", "allow_empty": True, "maxLength": 512000}},
            ["path", "content"],
        ),
        "handler": _write_file,
        "approval": True,
        "timeout": 10.0,
    },
    "set_reminder": {
        "description": "Set a reminder for a time in Africa/Lagos (WAT). Sir must confirm the time on screen before it is saved.",
        "parameters": _schema(
            {"text": {"type": "string", "description": "What to remind Sir about"}, "time": {"type": "string", "description": "Lagos time, e.g. '7 pm', 'tomorrow 09:30', 'in 30 minutes', or ISO datetime"}},
            ["text", "time"],
        ),
        "handler": _set_reminder,
        "approval": True,
        "timeout": 8.0,
    },
    # Internal API actions are approval-gated but are not offered to the model.
    "update_reminder": {
        "description": "Internal reminder edit action.",
        "parameters": _schema(
            {
                "reminder_id": {"type": "string"},
                "fields": {
                    "type": "object",
                    "properties": {
                        "text": {"type": "string"},
                        "due_at": {"type": "string"},
                    },
                    "additionalProperties": False,
                },
            },
            ["reminder_id", "fields"],
        ),
        "handler": _update_reminder,
        "approval": True,
        "model": False,
        "timeout": 8.0,
    },
    "delete_reminder": {
        "description": "Internal reminder deletion action.",
        "parameters": _schema({"reminder_id": {"type": "string"}}, ["reminder_id"]),
        "handler": _delete_reminder,
        "approval": True,
        "model": False,
        "timeout": 8.0,
    },
    "save_memory": {
        "description": "Save a confirmed long-term fact or preference about Sir. Shown to Sir after saving. Never store passwords, ID or bank numbers.",
        "parameters": _schema(
            {
                "category": {"type": "string", "enum": list(MEMORY_CATEGORIES)},
                "content": {"type": "string"},
                "source": {"type": "string", "enum": ["told by Sir", "suggested by JARVIS and confirmed"]},
            },
            ["category", "content"],
        ),
        "handler": _save_memory,
        "approval": False,
        "timeout": 8.0,
    },
    "update_project": {
        "description": "Update a project's objective, status or next action in the project register. Requires Sir's approval.",
        "parameters": _schema(
            {
                "project": {"type": "string", "description": "Project name or id"},
                "fields": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string"},
                        "objective": {"type": "string", "allow_empty": True},
                        "status": {"type": "string"},
                        "next_action": {"type": "string", "allow_empty": True},
                    },
                    "additionalProperties": False,
                },
            },
            ["project", "fields"],
        ),
        "handler": _update_project,
        "approval": True,
        "timeout": 8.0,
    },
    "get_projects": {
        "description": "Read the project register: names, objectives, status, next action and last update.",
        "parameters": _schema({"query": {"type": "string", "description": "Optional keyword filter", "allow_empty": True}}, []),
        "handler": _get_projects,
        "approval": False,
        "timeout": 8.0,
    },
    "get_memories": {
        "description": "Search or list saved memories about Sir.",
        "parameters": _schema({"query": {"type": "string", "allow_empty": True}, "category": {"type": "string", "allow_empty": True}}, []),
        "handler": _get_memories,
        "approval": False,
        "timeout": 8.0,
    },
    "get_reminders": {
        "description": "List Sir's pending reminders with Lagos times.",
        "parameters": _schema({}, []),
        "handler": _get_reminders,
        "approval": False,
        "timeout": 8.0,
    },
    "get_tool_log": {
        "description": "Read the action log of real tool calls and results.",
        "parameters": _schema({"limit": {"type": "integer", "minimum": 1, "maximum": 50}}, []),
        "handler": _get_tool_log,
        "approval": False,
        "timeout": 8.0,
    },
}


def tool_definitions() -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {
                "name": name,
                "description": spec["description"],
                "parameters": spec["parameters"],
            },
        }
        for name, spec in TOOLS.items()
        if spec.get("model", True)
    ]


def _validate_value(tool_name: str, key: str, value: Any, prop: dict[str, Any]) -> None:
    expected = prop.get("type")
    label = f"{tool_name}: '{key}'"
    if expected == "object":
        if not isinstance(value, dict):
            raise ToolError(f"{label} must be an object.")
        if any(not isinstance(child, str) for child in value):
            raise ToolError(f"{label} field names must be strings.")
        properties = prop.get("properties", {})
        unknown = set(value) - set(properties)
        if unknown:
            raise ToolError(f"Unknown input(s) for {label}: {', '.join(sorted(unknown))}.")
        missing = [child for child in prop.get("required", []) if child not in value or value[child] is None]
        if missing:
            raise ToolError(f"Missing input(s) for {label}: {', '.join(missing)}.")
        if not value:
            raise ToolError(f"{label} must not be empty.")
        for child, child_value in value.items():
            _validate_value(tool_name, f"{key}.{child}", child_value, properties[child])
        return
    if expected == "string":
        if not isinstance(value, str):
            raise ToolError(f"{label} must be a string.")
        if not value.strip() and not prop.get("allow_empty", False):
            raise ToolError(f"{label} must not be empty.")
        if len(value) > prop.get("maxLength", 100_000):
            raise ToolError(f"{label} is too long.")
    if expected == "integer" and (not isinstance(value, int) or isinstance(value, bool)):
        raise ToolError(f"{label} must be an integer.")
    if "enum" in prop and value not in prop["enum"]:
        raise ToolError(f"{label} must be one of {', '.join(prop['enum'])}.")
    if "minimum" in prop and isinstance(value, int) and value < prop["minimum"]:
        raise ToolError(f"{label} is below the allowed minimum.")
    if "maximum" in prop and isinstance(value, int) and value > prop["maximum"]:
        raise ToolError(f"{label} is above the allowed maximum.")


def validate_inputs(name: str, args: Any) -> dict[str, Any]:
    if not isinstance(name, str) or name not in TOOLS:
        raise ToolError("Unknown tool.")
    if not isinstance(args, dict):
        raise ToolError("Tool arguments must be an object.")
    if any(not isinstance(key, str) for key in args):
        raise ToolError("Tool input keys must be strings.")
    schema = TOOLS[name]["parameters"]
    unknown = set(args) - set(schema["properties"])
    if unknown:
        raise ToolError(f"Unknown input(s) for {name}: {', '.join(sorted(unknown))}.")
    missing = [key for key in schema["required"] if key not in args or args[key] is None]
    if missing:
        raise ToolError(f"Missing input(s) for {name}: {', '.join(missing)}.")
    for key, value in args.items():
        _validate_value(name, key, value, schema["properties"][key])
    return args


def _check_content_before_gate(name: str, args: dict[str, Any]) -> None:
    """Reject secrets before they can be persisted in approvals or logs."""
    if name in {"read_file", "write_file"}:
        secret = sensitive_content(args["path"])
        if secret:
            raise ToolError(secret)
    if name == "write_file":
        secret = sensitive_content(args["content"])
        if secret:
            raise ToolError(secret)
        try:
            resolve_approved_path(args["path"])
        except ValueError as exc:
            raise ToolError(str(exc)) from exc
        if len(args["content"].encode("utf-8")) > MAX_WRITE_BYTES:
            raise ToolError(f"Content exceeds the {MAX_WRITE_BYTES // 1024} KB write limit.")
    elif name == "set_reminder":
        for value in (args["text"], args["time"]):
            secret = sensitive_content(value)
            if secret:
                raise ToolError(secret)
    elif name == "save_memory":
        secret = sensitive_content(args["content"])
        if secret:
            raise ToolError(secret)
    elif name == "update_project":
        secret = sensitive_content(args["project"])
        if secret:
            raise ToolError(secret)
        for value in (args.get("fields") or {}).values():
            secret = sensitive_content(value)
            if secret:
                raise ToolError(secret)
    elif name == "update_reminder":
        for value in [args["reminder_id"], *args["fields"].values()]:
            secret = sensitive_content(value)
            if secret:
                raise ToolError(secret)
    elif name == "delete_reminder":
        secret = sensitive_content(args["reminder_id"])
        if secret:
            raise ToolError(secret)
    elif name == "search_web":
        secret = sensitive_content(args["query"]) or _private_search_query(args["query"])
        if secret:
            raise ToolError(secret)


def build_preview(name: str, args: dict[str, Any]) -> dict[str, Any]:
    """Supply the action, target, full content and Lagos time for approval."""
    if name == "write_file":
        resolve_approved_path(args["path"])
        return {
            "action": "Write file",
            "target": args["path"],
            "content": args["content"],
            "note": "An existing file is backed up before replacement. Cancel is the safe default.",
            "lagos_time": format_lagos(),
        }
    if name == "set_reminder":
        due = parse_lagos_time(args["time"])
        return {
            "action": "Set reminder",
            "target": format_lagos(due),
            "content": args["text"],
            "note": "Confirm this exact Lagos date and time. Cancel is the safe default.",
            "lagos_time": format_lagos(due),
        }
    if name == "update_project":
        if not get_project(args["project"]):
            raise ToolError(f"No project found matching '{args['project']}'.")
        return {
            "action": "Update project",
            "target": args["project"],
            "content": json.dumps(args["fields"], ensure_ascii=False, indent=2),
            "note": "Review every field before approving. Cancel is the safe default.",
            "lagos_time": format_lagos(),
        }
    if name == "update_reminder":
        reminder = get_reminder(args["reminder_id"])
        if not reminder:
            raise ToolError("Reminder not found.")
        return {
            "action": "Update reminder",
            "target": reminder["text"],
            "content": json.dumps(args["fields"], ensure_ascii=False, indent=2),
            "note": "Review the complete reminder changes. Cancel is the safe default.",
            "lagos_time": format_lagos(reminder["due_at"]),
        }
    if name == "delete_reminder":
        reminder = get_reminder(args["reminder_id"])
        if not reminder:
            raise ToolError("Reminder not found.")
        return {
            "action": "Delete reminder",
            "target": reminder["text"],
            "content": json.dumps(reminder, ensure_ascii=False, indent=2),
            "note": "This permanently deletes the reminder. Cancel is the safe default.",
            "lagos_time": format_lagos(reminder["due_at"]),
        }
    return {
        "action": name,
        "target": "",
        "content": json.dumps(args, ensure_ascii=False, indent=2),
        "lagos_time": format_lagos(),
    }


def execute_tool(name: str, arguments: dict[str, Any], approved: bool = False) -> dict[str, Any]:
    """Validate, gate, execute safely, and log the real result.

    Mutating handlers are synchronous so no write can outlive the response.
    Read/HTTP handlers use a timeout wrapper and their own I/O timeouts.
    """
    try:
        args = validate_inputs(name, arguments)
        args = dict(args)
        if name == "set_reminder":
            # Freeze relative Lagos expressions at preview time. Re-parsing
            # "in 30 minutes" after approval would move the deadline.
            args["time"] = utc_iso(parse_lagos_time(args["time"]))
        _check_content_before_gate(name, args)
    except (ToolError, TimeParseError, ValueError) as exc:
        res = _failure(str(exc))
        # Do not copy raw private inputs into a log when validation fails.
        add_log(name, {"validation_error": True}, res, approved=False)
        return res

    spec = TOOLS[name]
    if spec["approval"] and not approved:
        try:
            preview = build_preview(name, args)
        except (ToolError, TimeParseError, ValueError) as exc:
            res = _failure(str(exc))
            add_log(name, args, res, approved=False)
            return res
        try:
            approval = add_approval(name, args, preview)
        except (TypeError, ValueError) as exc:
            res = _failure(str(exc))
            add_log(name, args, res, approved=False)
            return res
        res = _tool_result(
            False,
            data={"approval_id": approval["id"], "preview": preview},
            error="Approval required. Nothing was changed; Sir must approve on screen.",
        )
        res["approval_required"] = True
        add_log(name, args, {"approval_required": True, "approval_id": approval["id"]}, approved=False)
        return res

    def _run() -> dict[str, Any]:
        try:
            return spec["handler"](args)
        except ToolError as exc:
            return _failure(str(exc))
        except Exception as exc:  # noqa: BLE001 - report plainly, never invent
            return _failure(f"{name} failed ({exc.__class__.__name__}): {exc}")

    if name in MUTATING_TOOLS:
        # A Python thread cannot be killed safely. Never return from a mutating
        # tool while its handler is still running: a late write would violate
        # the caller's understanding of the result. Local file/SQLite handlers
        # are synchronous; report an over-budget real result with a warning.
        started = time.monotonic()
        res = _run()
        elapsed = time.monotonic() - started
        if elapsed > spec["timeout"]:
            res["warnings"] = [
                *res.get("warnings", []),
                f"Completed after the {spec['timeout']:.0f}s budget; inspect the real result and action log.",
            ]
    else:
        # Read-only handlers and HTTP search may use the existing timeout
        # wrapper. They cannot write files, memories, reminders or projects.
        pool = ThreadPoolExecutor(max_workers=1)
        future = pool.submit(_run)
        try:
            res = future.result(timeout=spec["timeout"])
        except FutureTimeout:
            res = _failure(f"{name} timed out after {spec['timeout']:.0f}s. No result invented.")
            future.cancel()
        finally:
            pool.shutdown(wait=False, cancel_futures=True)

    add_log(name, args, res, approved=bool(spec["approval"] and approved))
    return res


def execute_approved(approval_id: str) -> dict[str, Any]:
    """Execute an explicitly approved approval exactly once.

    A pending approval is not sufficient. The API first resolves it to
    ``approved``; this function atomically claims that approved row before running
    the immutable stored input, preventing accidental or duplicate execution.
    """
    from db import get_approval

    approval = get_approval(approval_id)
    if not approval:
        return _failure("Approval not found.")
    if approval["status"] != "approved":
        return _failure("Approval has not been explicitly approved or is already resolved.")
    claimed = claim_approval(approval_id)
    if not claimed:
        return _failure("Approval was already claimed or resolved.")
    try:
        args = json.loads(claimed["input"])
        result = execute_tool(claimed["tool"], args, approved=True)
    except Exception as exc:  # noqa: BLE001 - never hide an execution failure
        result = _failure(
            f"Approved action raised {exc.__class__.__name__}. Inspect the action log and target before retrying."
        )
    try:
        finish_approval(approval_id, bool(result.get("ok")))
    except Exception as exc:  # noqa: BLE001
        result["warnings"] = [*result.get("warnings", []), f"Could not finalize approval status: {exc.__class__.__name__}"]
    return result
