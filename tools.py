"""Validated tool router with approval gates, timeouts and real-result logging.

Every tool returns ``{ok, data, error, warnings}``. Risky actions are represented
by a pending approval and are never executed until Sir explicitly approves them.
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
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
    add_reminder,
    claim_approval,
    finish_approval,
    list_log,
    list_memories,
    list_projects,
    list_reminders,
    search_memories,
    update_project,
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
    return None


def _safe_url(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    parsed = urlparse(value)
    return value if parsed.scheme in {"http", "https"} and parsed.netloc else ""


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
            {"path": {"type": "string"}, "content": {"type": "string", "description": "Full content to write"}},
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
                        "objective": {"type": "string"},
                        "status": {"type": "string"},
                        "next_action": {"type": "string"},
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
        "parameters": _schema({"query": {"type": "string", "description": "Optional keyword filter"}}, []),
        "handler": _get_projects,
        "approval": False,
        "timeout": 8.0,
    },
    "get_memories": {
        "description": "Search or list saved memories about Sir.",
        "parameters": _schema({"query": {"type": "string"}, "category": {"type": "string"}}, []),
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
    ]


def validate_inputs(name: str, args: Any) -> dict[str, Any]:
    if not isinstance(name, str) or name not in TOOLS:
        raise ToolError("Unknown tool.")
    if not isinstance(args, dict):
        raise ToolError("Tool arguments must be an object.")
    if any(not isinstance(key, str) for key in args):
        raise ToolError("Tool input keys must be strings.")
    spec = TOOLS[name]
    schema = spec["parameters"]
    unknown = set(args) - set(schema["properties"])
    if unknown:
        raise ToolError(f"Unknown input(s) for {name}: {', '.join(sorted(unknown))}.")
    missing = [key for key in schema["required"] if key not in args or args[key] is None]
    if missing:
        raise ToolError(f"Missing input(s) for {name}: {', '.join(missing)}.")
    for key, value in args.items():
        prop = schema["properties"][key]
        expected = prop.get("type")
        if expected == "string" and not isinstance(value, str):
            raise ToolError(f"{name}: '{key}' must be a string.")
        if (
            expected == "string"
            and key in schema["required"]
            and key != "content"
            and not value.strip()
        ):
            raise ToolError(f"{name}: '{key}' must not be empty.")
        if expected == "integer" and (not isinstance(value, int) or isinstance(value, bool)):
            raise ToolError(f"{name}: '{key}' must be an integer.")
        if expected == "object" and not isinstance(value, dict):
            raise ToolError(f"{name}: '{key}' must be an object.")
        if "enum" in prop and value not in prop["enum"]:
            raise ToolError(f"{name}: '{key}' must be one of {', '.join(prop['enum'])}.")
        if "minimum" in prop and isinstance(value, int) and value < prop["minimum"]:
            raise ToolError(f"{name}: '{key}' is below the allowed minimum.")
        if "maximum" in prop and isinstance(value, int) and value > prop["maximum"]:
            raise ToolError(f"{name}: '{key}' is above the allowed maximum.")
        if isinstance(value, str) and len(value) > 100_000:
            raise ToolError(f"{name}: '{key}' is too long.")
        if key == "fields" and isinstance(value, dict):
            if any(not isinstance(field, str) for field in value):
                raise ToolError("Project field names must be strings.")
            extra = set(value) - set(prop.get("properties", {}))
            if extra:
                raise ToolError(f"Unknown project field(s): {', '.join(sorted(extra))}.")
            for field, field_value in value.items():
                if not isinstance(field_value, str):
                    raise ToolError(f"Project field '{field}' must be a string.")
                if field in {"name", "status"} and not field_value.strip():
                    raise ToolError(f"Project field '{field}' must not be empty.")
            if not args["project"].strip():
                raise ToolError(f"{name}: 'project' must not be empty.")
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
    elif name == "search_web":
        secret = sensitive_content(args["query"]) or _private_search_query(args["query"])
        if secret:
            raise ToolError(secret)


def build_preview(name: str, args: dict[str, Any]) -> dict[str, Any]:
    """Supply the action, target, full content and Lagos time for approval."""
    if name == "write_file":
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
        return {
            "action": "Update project",
            "target": args["project"],
            "content": json.dumps(args["fields"], ensure_ascii=False, indent=2),
            "note": "Review every field before approving. Cancel is the safe default.",
            "lagos_time": format_lagos(),
        }
    return {
        "action": name,
        "target": "",
        "content": json.dumps(args, ensure_ascii=False, indent=2),
        "lagos_time": format_lagos(),
    }


def execute_tool(name: str, arguments: dict[str, Any], approved: bool = False) -> dict[str, Any]:
    """Validate, gate, execute with timeout, and log the real result."""
    try:
        args = validate_inputs(name, arguments)
        _check_content_before_gate(name, args)
    except (ToolError, ValueError) as exc:
        res = _failure(str(exc))
        add_log(name, arguments, res, approved=False)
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
