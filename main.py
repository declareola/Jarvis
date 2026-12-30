"""JARVIS FastAPI backend: chat, memory, projects, reminders and safe tools."""

from __future__ import annotations

import asyncio
import json
import os
import sqlite3
import re
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from config import CONFIG
from core_prompt import full_charter
from db import (
    MEMORY_CATEGORIES,
    add_decision,
    add_log,
    add_memory,
    add_notification,
    add_project,
    clear_session,
    delete_memory,
    delete_reminder,
    due_reminders,
    export_all,
    fire_due_reminder,
    get_approval,
    get_project,
    get_messages,
    init_db,
    list_decisions,
    list_log,
    list_memories,
    list_notifications,
    list_projects,
    list_reminders,
    pending_approvals,
    resolve_approval,
    update_memory,
    update_project,
    update_reminder,
    wipe_all,
)
from orchestrator import run_turn
from security import LOOPBACK_HOSTS, check_origin, format_lagos, sensitive_content, utc_iso, verify_token
from timeparse import TimeParseError, parse_lagos_time
from tools import execute_approved, execute_tool

ROOT = Path(__file__).resolve().parent
FRONTEND = ROOT / "frontend"


def fire_due_reminders() -> list[dict[str, Any]]:
    """Fire each due reminder once and return the notifications created."""
    fired: list[dict[str, Any]] = []
    for reminder in due_reminders():
        notification = fire_due_reminder(reminder["id"])
        if notification is not None:
            fired.append(notification)
    return fired


async def reminder_loop() -> None:
    """Fire due reminders while JARVIS is running (checked every 15 seconds)."""
    while True:
        try:
            fire_due_reminders()
        except Exception:  # noqa: BLE001 - keep the polling loop alive
            # The next pass will retry pending reminders; no result is invented.
            pass
        await asyncio.sleep(15)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    task = None
    if os.environ.get("JARVIS_DISABLE_REMINDER_LOOP") != "1":
        task = asyncio.create_task(reminder_loop())
    try:
        yield
    finally:
        if task:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass


def _json_object(value: str, fallback: Any) -> Any:
    try:
        return json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return fallback


def _check_sensitive_fields(fields: dict[str, Any]) -> None:
    for key, value in fields.items():
        if isinstance(value, str):
            secret = sensitive_content(value)
            if secret:
                raise HTTPException(400, f"{key}: {secret}")


def _validate_session_id(value: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", value):
        raise HTTPException(400, "Session id may contain only letters, numbers, underscores and hyphens.")
    return value


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=12000)
    session_id: str = Field(default="default", min_length=1, max_length=64)


class MemoryIn(BaseModel):
    category: str = "profile"
    content: str = Field(min_length=1, max_length=4000)
    source: str = "told by Sir"


class ProjectIn(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    objective: str = ""
    status: str = "unverified"
    next_action: str = ""


class ReminderIn(BaseModel):
    text: str = Field(min_length=1, max_length=1000)
    time: str = Field(min_length=1, max_length=120)
    confirmed: bool = False


class DecisionIn(BaseModel):
    approve: bool


class WipeIn(BaseModel):
    phrase: str


def create_app() -> FastAPI:
    app = FastAPI(title="JARVIS", version="0.1.0", lifespan=lifespan)

    @app.middleware("http")
    async def origin_guard(request: Request, call_next):  # type: ignore[no-untyped-def]
        if request.url.path.startswith("/api/"):
            try:
                check_origin(request)
            except HTTPException as exc:
                return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
        return await call_next(request)

    def auth(request: Request) -> str:
        return verify_token(request)

    # ---- UI ----

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(FRONTEND / "index.html")

    @app.get("/styles.css", include_in_schema=False)
    def styles():
        return FileResponse(FRONTEND / "styles.css")

    @app.get("/app.js", include_in_schema=False)
    def app_js():
        return FileResponse(FRONTEND / "app.js")

    # ---- Status / auth ----

    @app.get("/api/status")
    def status():
        return {
            "ok": True,
            "name": "JARVIS",
            "version": "0.1.0",
            "requires_token": True,
            "local_bootstrap": CONFIG.local_bootstrap_allowed,
            "mode": CONFIG.mode,
            "model": CONFIG.active_model,
            "provider": CONFIG.llm_provider,
            "search_configured": bool(CONFIG.searxng_url or CONFIG.brave_api_key),
            "approved_dirs": [str(path) for path in CONFIG.approved_dirs],
            "time_lagos": format_lagos(),
        }

    @app.post("/api/bootstrap")
    def bootstrap(request: Request):
        if not CONFIG.local_bootstrap_allowed:
            raise HTTPException(403, "Bootstrap disabled. Set JARVIS_SESSION_TOKEN in your environment.")
        # A POST made by a browser carries Origin. Require an explicitly
        # loopback same-origin request; non-browser local users can read the
        # token file instead of receiving a token through an unauthenticated GET.
        origin = request.headers.get("origin", "")
        host = request.headers.get("host", "")
        try:
            origin_host = urlparse(origin).hostname
            host_host = urlparse(f"//{host}").hostname
        except ValueError:
            raise HTTPException(403, "Invalid local bootstrap origin.") from None
        if not origin or origin_host not in LOOPBACK_HOSTS:
            raise HTTPException(403, "Local token bootstrap requires a same-origin localhost request.")
        if host_host not in LOOPBACK_HOSTS:
            raise HTTPException(403, "Local token bootstrap requires a localhost Host header.")
        check_origin(request)
        client_host = request.client.host if request.client else ""
        if client_host not in {"127.0.0.1", "::1", "localhost", "testclient"}:
            raise HTTPException(403, "Local token bootstrap is only available on localhost.")
        return {"token": CONFIG.session_token}

    @app.post("/api/auth")
    def auth_check(request: Request):
        verify_token(request)
        return {"ok": True}

    # ---- Chat ----

    @app.get("/api/chat", dependencies=[Depends(auth)])
    def get_chat(session_id: str = "default"):
        _validate_session_id(session_id)
        return {"session_id": session_id, "messages": get_messages(session_id)}

    @app.delete("/api/chat", dependencies=[Depends(auth)])
    def delete_chat(session_id: str = "default"):
        _validate_session_id(session_id)
        clear_session(session_id)
        return {"ok": True}

    @app.post("/api/chat", dependencies=[Depends(auth)])
    def post_chat(body: ChatRequest, request: Request):
        message = body.message.strip()
        session_id = _validate_session_id(body.session_id.strip())
        if not message:
            raise HTTPException(400, "Message must not be empty.")
        secret = sensitive_content(message)
        if secret:
            raise HTTPException(400, secret)

        def sse() -> Any:
            for event in run_turn(message, session_id):
                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"

        if "text/event-stream" in request.headers.get("accept", ""):
            return StreamingResponse(
                sse(),
                media_type="text/event-stream",
                headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
            )
        events = list(run_turn(message, session_id))
        return {"ok": True, "events": events}

    # ---- Memories ----

    @app.get("/api/memories", dependencies=[Depends(auth)])
    def get_memories(category: str = "", q: str = ""):
        return {"memories": list_memories(category, q)}

    @app.post("/api/memories", dependencies=[Depends(auth)])
    def post_memory(body: MemoryIn):
        if body.category not in MEMORY_CATEGORIES:
            raise HTTPException(400, f"Category must be one of: {', '.join(MEMORY_CATEGORIES)}")
        if body.source not in ("told by Sir", "suggested by JARVIS and confirmed"):
            raise HTTPException(400, "Invalid memory source.")
        content = body.content.strip()
        if not content:
            raise HTTPException(400, "Memory content must not be empty.")
        secret = sensitive_content(content)
        if secret:
            raise HTTPException(400, secret)
        expires_at = None
        if body.category == "temporary":
            from datetime import datetime, timedelta, timezone
            expires_at = utc_iso(datetime.now(timezone.utc) + timedelta(hours=24))
        row = add_memory(body.category, content, body.source, "confirmed", expires_at)
        add_notification("memory", f"Memory saved ({body.category}): {content[:140]}")
        return {"memory": row}

    @app.patch("/api/memories/{memory_id}", dependencies=[Depends(auth)])
    def patch_memory(memory_id: str, body: dict[str, Any]):
        allowed = {"category", "content", "source", "expires_at"}
        unknown = set(body) - allowed
        if unknown:
            raise HTTPException(400, f"Unknown memory field(s): {', '.join(sorted(unknown))}")
        if "category" in body and body["category"] not in MEMORY_CATEGORIES:
            raise HTTPException(400, "Invalid category.")
        if "source" in body and body["source"] not in ("told by Sir", "suggested by JARVIS and confirmed"):
            raise HTTPException(400, "Invalid source.")
        if "content" in body:
            if not isinstance(body["content"], str) or not body["content"].strip():
                raise HTTPException(400, "Memory content must not be empty.")
            body["content"] = body["content"].strip()
        _check_sensitive_fields(body)
        try:
            row = update_memory(memory_id, body)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        if not row:
            raise HTTPException(404, "Memory not found.")
        return {"memory": row}

    @app.delete("/api/memories/{memory_id}", dependencies=[Depends(auth)])
    def remove_memory(memory_id: str):
        if not delete_memory(memory_id):
            raise HTTPException(404, "Memory not found.")
        return {"ok": True}

    # ---- Projects ----

    @app.get("/api/projects", dependencies=[Depends(auth)])
    def get_projects(q: str = ""):
        return {"projects": list_projects(q)}

    @app.post("/api/projects", dependencies=[Depends(auth)])
    def post_project(body: ProjectIn):
        fields = body.model_dump()
        _check_sensitive_fields(fields)
        if not body.name.strip() or not body.status.strip():
            raise HTTPException(400, "Project name and status must not be empty.")
        try:
            row = add_project(
                body.name.strip(), body.objective.strip(), body.status.strip(), body.next_action.strip()
            )
        except sqlite3.IntegrityError as exc:
            raise HTTPException(409, "A project with that name already exists.") from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return {"project": row}

    @app.patch("/api/projects/{project_id}", dependencies=[Depends(auth)])
    def patch_project(project_id: str, body: dict[str, Any]):
        allowed = {"name", "objective", "status", "next_action"}
        unknown = set(body) - allowed
        if unknown:
            raise HTTPException(400, f"Unknown project field(s): {', '.join(sorted(unknown))}")
        if any(not isinstance(value, str) for value in body.values()):
            raise HTTPException(400, "Project fields must be strings.")
        body = {key: value.strip() for key, value in body.items()}
        if "name" in body and not body["name"]:
            raise HTTPException(400, "Project name must not be empty.")
        if "status" in body and not body["status"]:
            raise HTTPException(400, "Project status must not be empty.")
        _check_sensitive_fields(body)
        if not get_project(project_id):
            raise HTTPException(404, "Project not found.")
        # Project edits use the same approval gate as model-initiated edits.
        result = execute_tool("update_project", {"project": project_id, "fields": body})
        if result.get("approval_required"):
            data = result["data"]
            return {
                "approval_required": True,
                "approval_id": data["approval_id"],
                "preview": data["preview"],
            }
        if not result.get("ok"):
            raise HTTPException(400, result.get("error") or "Project could not be updated.")
        return {"project": result["data"]["project"]}

    @app.get("/api/decisions", dependencies=[Depends(auth)])
    def get_decisions(project_id: str = ""):
        return {"decisions": list_decisions(project_id)}

    @app.post("/api/decisions", dependencies=[Depends(auth)])
    def post_decision(body: dict[str, Any]):
        project_id = str(body.get("project_id", ""))
        decision = str(body.get("decision", "")).strip()
        reason = str(body.get("reason", "")).strip()
        if not decision:
            raise HTTPException(400, "Decision text is required.")
        if not get_project(project_id):
            raise HTTPException(404, "Project not found.")
        _check_sensitive_fields({"decision": decision, "reason": reason})
        return {"decision": add_decision(project_id, decision, reason)}

    # ---- Reminders: preview creates a real pending approval ----

    @app.get("/api/reminders", dependencies=[Depends(auth)])
    def get_reminders(state: str = ""):
        rows = list_reminders(state)
        return {"reminders": [{**row, "due_lagos": format_lagos(row["due_at"])} for row in rows]}

    @app.post("/api/reminders", dependencies=[Depends(auth)])
    def post_reminder(body: ReminderIn):
        if body.confirmed:
            raise HTTPException(400, "Confirm the reminder on the approval screen; confirmed=true is not accepted.")
        text = body.text.strip()
        if not text:
            raise HTTPException(400, "Reminder text must not be empty.")
        secret = sensitive_content(text)
        if secret:
            raise HTTPException(400, secret)
        try:
            parse_lagos_time(body.time)
        except TimeParseError as exc:
            raise HTTPException(400, str(exc)) from exc
        result = execute_tool("set_reminder", {"text": text, "time": body.time})
        if result.get("approval_required"):
            data = result["data"]
            return {
                "confirmation_required": True,
                "approval_id": data["approval_id"],
                "preview": data["preview"],
            }
        raise HTTPException(400, result.get("error") or "Reminder could not be previewed.")

    @app.patch("/api/reminders/{reminder_id}", dependencies=[Depends(auth)])
    def patch_reminder(reminder_id: str, body: dict[str, Any]):
        allowed = {"text", "due_at"}
        unknown = set(body) - allowed
        if unknown:
            raise HTTPException(400, f"Unknown reminder field(s): {', '.join(sorted(unknown))}")
        if "text" in body:
            if not isinstance(body["text"], str) or not body["text"].strip():
                raise HTTPException(400, "Reminder text must not be empty.")
            body["text"] = body["text"].strip()
        if "due_at" in body:
            try:
                body["due_at"] = utc_iso(parse_lagos_time(body["due_at"]))
            except (TimeParseError, TypeError, ValueError) as exc:
                raise HTTPException(400, "Invalid reminder UTC time.") from exc
        _check_sensitive_fields(body)
        result = execute_tool("update_reminder", {"reminder_id": reminder_id, "fields": body})
        if result.get("approval_required"):
            data = result["data"]
            return {
                "approval_required": True,
                "approval_id": data["approval_id"],
                "preview": data["preview"],
            }
        if not result.get("ok"):
            raise HTTPException(400, result.get("error") or "Reminder could not be updated.")
        return {"reminder": result["data"]["reminder"]}

    @app.delete("/api/reminders/{reminder_id}", dependencies=[Depends(auth)])
    def remove_reminder(reminder_id: str):
        result = execute_tool("delete_reminder", {"reminder_id": reminder_id})
        if result.get("approval_required"):
            data = result["data"]
            return {
                "approval_required": True,
                "approval_id": data["approval_id"],
                "preview": data["preview"],
            }
        if not result.get("ok"):
            raise HTTPException(404, result.get("error") or "Reminder not found.")
        return {"ok": True}

    # ---- Approvals / log / notifications / export ----

    @app.get("/api/approvals", dependencies=[Depends(auth)])
    def get_approvals():
        rows = pending_approvals()
        return {
            "approvals": [
                {**row, "preview": _json_object(row["preview"], {}), "input": _json_object(row["input"], {})}
                for row in rows
            ]
        }

    @app.post("/api/approvals/{approval_id}/decision", dependencies=[Depends(auth)])
    def approval_decision(approval_id: str, body: DecisionIn):
        approval = get_approval(approval_id)
        if not approval:
            raise HTTPException(404, "Approval not found.")
        if approval["status"] != "pending":
            raise HTTPException(409, "Approval already resolved.")
        if not body.approve:
            resolved = resolve_approval(approval_id, False)
            if not resolved:
                raise HTTPException(409, "Approval already resolved.")
            add_log(approval["tool"], _json_object(approval["input"], {}), "Cancelled by Sir", approved=False)
            add_notification("approval", f"Cancelled: {approval['tool']}")
            return {"ok": True, "cancelled": True}

        # The decision is explicit; only now may the immutable input execute.
        resolved = resolve_approval(approval_id, True)
        if not resolved:
            raise HTTPException(409, "Approval already resolved.")
        result = execute_approved(approval_id)
        add_notification(
            "approval",
            f"{'Completed' if result.get('ok') else 'Failed'}: {approval['tool']} — "
            f"{result.get('error') or 'done'}",
        )
        return {"ok": bool(result.get("ok")), "result": result}

    @app.get("/api/log", dependencies=[Depends(auth)])
    def get_log(limit: int = 100):
        return {"entries": list_log(max(1, min(limit, 200)))}

    @app.get("/api/notifications", dependencies=[Depends(auth)])
    def get_notifications(since: str = "", last_id: str = ""):
        return {"notifications": list_notifications(since, last_id)}

    @app.get("/api/charter", dependencies=[Depends(auth)])
    def get_charter():
        return {"charter": full_charter()}

    @app.get("/api/export", dependencies=[Depends(auth)])
    def export_data():
        return export_all()

    @app.delete("/api/data", dependencies=[Depends(auth)])
    def delete_data(body: WipeIn):
        if body.phrase.strip() != "DELETE ALL DATA":
            raise HTTPException(400, "Type DELETE ALL DATA to confirm.")
        wipe_all()
        init_db(seed_if_empty=False)
        return {"ok": True}

    return app


app = create_app()
