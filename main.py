"""JARVIS FastAPI backend: chat, memory, projects, reminders and safe tools."""

from __future__ import annotations

import asyncio
import json
import os
import sqlite3
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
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
    add_draft,
    backup_db,
    delete_draft,
    delete_priority,
    document_index_stats,
    get_draft,
    list_backups,
    list_drafts,
    list_priorities,
    notification_exists,
    pending_approvals,
    prune_expired_memories,
    resolve_approval,
    restore_backup,
    set_draft_status,
    set_priority,
    update_draft,
    update_memory,
    update_project,
    update_reminder,
    wipe_all,
)
from orchestrator import run_turn
import voice as voice_module
from security import check_origin, format_lagos, sensitive_content, utc_iso, verify_token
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


def maybe_emit_daily_briefing() -> bool:
    """Emit the once-a-day briefing notification at the configured Lagos time."""
    import briefing as briefing_module
    from datetime import datetime, timezone
    from zoneinfo import ZoneInfo

    now_lagos = datetime.now(timezone.utc).astimezone(ZoneInfo("Africa/Lagos"))
    if not briefing_module.briefing_is_due(now_lagos, CONFIG.briefing_time):
        return False
    day_prefix = now_lagos.strftime("%Y-%m-%d")
    # Notifications are stamped in UTC; check today (Lagos) and yesterday (UTC) prefixes.
    prefixes = {day_prefix, now_lagos.astimezone(timezone.utc).strftime("%Y-%m-%d")}
    if any(notification_exists("daily_briefing", prefix) for prefix in prefixes):
        return False
    add_notification(
        "daily_briefing",
        f"Daily briefing is ready, Sir ({now_lagos.strftime('%A %d %B')}). Open the Briefing view for priorities, reminders and stale projects.",
    )
    return True


def maybe_maintenance() -> bool:
    """Once a day: prune expired temporary memories and say so if any were removed."""
    from datetime import datetime, timezone

    today_prefix = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    if notification_exists("memory_maintenance", today_prefix):
        return False
    pruned = prune_expired_memories()
    add_notification(
        "memory_maintenance",
        f"Daily maintenance complete, Sir. Pruned {pruned} expired temporary memor{'y' if pruned == 1 else 'ies'}.",
    )
    add_log("memory_maintenance", {}, {"pruned_expired": pruned}, approved=False)
    return True


async def reminder_loop() -> None:
    """Fire due reminders while JARVIS is running (checked every 15 seconds)."""
    while True:
        try:
            fire_due_reminders()
            maybe_emit_daily_briefing()
            maybe_maintenance()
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


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=12000)
    session_id: str = Field(default="default", min_length=1, max_length=64)
    full_charter: bool = False
    specialist: str = Field(default="general", max_length=32)


class PriorityIn(BaseModel):
    position: int = Field(ge=1, le=3)
    title: str = Field(min_length=1, max_length=300)
    project_id: str = Field(default="", max_length=64)


class DraftIn(BaseModel):
    to: str = Field(min_length=3, max_length=320)
    subject: str = Field(default="", max_length=500)
    body: str = Field(min_length=1, max_length=20000)


class SpeakIn(BaseModel):
    text: str = Field(min_length=1, max_length=4000)


class RestoreIn(BaseModel):
    phrase: str = Field(max_length=64)


class FilePathIn(BaseModel):
    path: str = Field(min_length=1, max_length=1000)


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
    recurrence: str = Field(default="", max_length=16)


class DescribeIn(BaseModel):
    path: str = Field(min_length=1, max_length=1000)
    prompt: str = Field(default="", max_length=1000)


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
            "search_configured": CONFIG.search_configured,
            "approved_dirs": [str(path) for path in CONFIG.approved_dirs],
            "time_lagos": format_lagos(),
            "integrations": CONFIG.integrations_status,
            "calendar_source": CONFIG.calendar_source,
            "email_provider": CONFIG.email_provider_active,
            "briefing_time": CONFIG.briefing_time,
            "voice": {
                "server_transcription": voice_module.stt_available(),
                "server_speech": voice_module.tts_available(),
                "browser_speech": True,
                "wakeword": voice_module.wakeword_status(),
            },
            "mcp_servers": [server["name"] for server in CONFIG.mcp_servers],
            "embed_model": CONFIG.embed_model,
            "documents": document_index_stats(),
        }

    @app.get("/api/health", include_in_schema=False)
    def health():
        """Dependency report for M0/M3 checks. Always answers; failures are listed, not hidden."""
        checks: dict[str, Any] = {}
        try:
            list_priorities()
            checks["database"] = {"ok": True, "detail": "SQLite readable"}
        except Exception as exc:  # noqa: BLE001
            checks["database"] = {"ok": False, "detail": f"Database error ({exc.__class__.__name__})"}
        checks["model_provider"] = {"ok": True, "detail": f"{CONFIG.llm_provider}: {CONFIG.active_model}"}
        if CONFIG.llm_provider == "ollama":
            reachable = False
            detail = "Ollama not reachable"
            try:
                import httpx

                resp = httpx.get(f"{CONFIG.ollama_url}/api/tags", timeout=1.5)
                reachable = resp.status_code < 400
                detail = "Ollama reachable" if reachable else f"Ollama returned {resp.status_code}"
            except Exception:  # noqa: BLE001
                pass
            checks["model_endpoint"] = {"ok": reachable, "detail": detail}
        else:
            reachable = False
            detail = "Model gateway not reachable"
            try:
                import httpx

                headers = {"Accept": "application/json"}
                if CONFIG.llm_api_key:
                    headers["Authorization"] = f"Bearer {CONFIG.llm_api_key}"
                resp = httpx.get(f"{CONFIG.llm_base_url}/models", headers=headers, timeout=2.0)
                if resp.status_code < 400:
                    reachable = True
                    try:
                        count = len((resp.json() or {}).get("data") or [])
                        detail = f"Gateway reachable; {count} model(s) listed"
                    except ValueError:
                        detail = "Gateway reachable"
                elif resp.status_code == 401:
                    detail = "Gateway reachable but rejects the API key (401)"
                else:
                    detail = f"Gateway returned {resp.status_code}"
            except Exception:  # noqa: BLE001
                pass
            checks["model_endpoint"] = {"ok": reachable, "detail": detail}
        checks["search"] = {"ok": CONFIG.search_configured, "detail": "Configured" if CONFIG.search_configured else "Set JARVIS_SEARXNG_URL or BRAVE_SEARCH_API_KEY"}
        checks["calendar"] = {"ok": CONFIG.calendar_configured, "detail": CONFIG.calendar_source}
        checks["email_read"] = {"ok": CONFIG.email_read_configured, "detail": CONFIG.email_provider_active}
        checks["email_send"] = {"ok": CONFIG.email_send_configured, "detail": CONFIG.email_provider_active}
        checks["voice_transcription"] = {"ok": voice_module.stt_available(), "detail": "faster-whisper installed" if voice_module.stt_available() else "Browser speech works; server STT needs requirements-voice.txt"}
        checks["voice_speech"] = {"ok": voice_module.tts_available(), "detail": "Piper configured" if voice_module.tts_available() else "Browser read-aloud works; Piper needs JARVIS_PIPER_BINARY and JARVIS_PIPER_VOICE"}
        import importlib.util as _ilu

        wakeword = voice_module.wakeword_status()
        checks["wakeword"] = {
            "ok": bool(wakeword["available"]),
            "detail": f"openWakeWord {wakeword['model']} ready" if wakeword["available"] else (
                "Model files missing; run download_models() once" if wakeword["library"] else "Browser wake word works; server needs requirements-local.txt"
            ),
        }
        checks["web_extraction"] = {"ok": _ilu.find_spec("trafilatura") is not None, "detail": "trafilatura installed" if _ilu.find_spec("trafilatura") else "Stdlib fallback extractor active"}
        checks["pdf_reading"] = {"ok": _ilu.find_spec("pypdf") is not None, "detail": "pypdf installed" if _ilu.find_spec("pypdf") else "pypdf not installed"}
        doc_stats = document_index_stats()
        checks["documents"] = {"ok": True, "detail": f"{doc_stats['files']} file(s), {doc_stats['chunks']} chunk(s) indexed"}
        mcp_names = [server["name"] for server in CONFIG.mcp_servers]
        checks["mcp"] = {
            "ok": bool(mcp_names),
            "detail": f"{len(mcp_names)} server(s) configured: {', '.join(mcp_names)}" if mcp_names else "No MCP servers configured (see mcp_servers.example.json)",
        }
        checks["embeddings"] = {"ok": True, "detail": f"Model {CONFIG.embed_model}; semantic recall falls back to FTS5 when unreachable"}
        return {"ok": True, "time_lagos": format_lagos(), "checks": checks}

    @app.get("/api/bootstrap")
    def bootstrap(request: Request):
        if not CONFIG.local_bootstrap_allowed:
            raise HTTPException(403, "Bootstrap disabled. Set JARVIS_SESSION_TOKEN in your environment.")
        # Loading a bootstrap token is only for a directly accessed local server.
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
        return {"session_id": session_id, "messages": get_messages(session_id)}

    @app.delete("/api/chat", dependencies=[Depends(auth)])
    def delete_chat(session_id: str = "default"):
        clear_session(session_id)
        return {"ok": True}

    @app.post("/api/chat", dependencies=[Depends(auth)])
    def post_chat(body: ChatRequest, request: Request):
        message = body.message.strip()
        session_id = body.session_id.strip()
        if not message or not session_id:
            raise HTTPException(400, "Message and session id must not be empty.")
        secret = sensitive_content(message)
        if secret:
            raise HTTPException(400, secret)

        def sse() -> Any:
            for event in run_turn(message, session_id, body.full_charter, body.specialist):
                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"

        if "text/event-stream" in request.headers.get("accept", ""):
            return StreamingResponse(
                sse(),
                media_type="text/event-stream",
                headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
            )
        events = list(run_turn(message, session_id, body.full_charter, body.specialist))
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
        row = update_memory(memory_id, body)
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
        try:
            row = add_project(
                body.name.strip(), body.objective.strip(), body.status.strip(), body.next_action.strip()
            )
        except sqlite3.IntegrityError as exc:
            raise HTTPException(409, "A project with that name already exists.") from exc
        return {"project": row}

    @app.patch("/api/projects/{project_id}", dependencies=[Depends(auth)])
    def patch_project(project_id: str, body: dict[str, Any]):
        allowed = {"name", "objective", "status", "next_action"}
        unknown = set(body) - allowed
        if unknown:
            raise HTTPException(400, f"Unknown project field(s): {', '.join(sorted(unknown))}")
        if any(not isinstance(value, str) for value in body.values()):
            raise HTTPException(400, "Project fields must be strings.")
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
        allowed = {"text", "due_at", "state"}
        unknown = set(body) - allowed
        if unknown:
            raise HTTPException(400, f"Unknown reminder field(s): {', '.join(sorted(unknown))}")
        if "text" in body:
            if not isinstance(body["text"], str) or not body["text"].strip():
                raise HTTPException(400, "Reminder text must not be empty.")
            body["text"] = body["text"].strip()
        if "state" in body and body["state"] not in {"pending", "fired", "cancelled"}:
            raise HTTPException(400, "Invalid reminder state.")
        if "due_at" in body:
            try:
                body["due_at"] = utc_iso(parse_lagos_time(body["due_at"]))
            except (TimeParseError, TypeError, ValueError) as exc:
                raise HTTPException(400, "Invalid reminder UTC time.") from exc
        _check_sensitive_fields(body)
        row = update_reminder(reminder_id, body)
        if not row:
            raise HTTPException(404, "Reminder not found.")
        return {"reminder": row}

    @app.delete("/api/reminders/{reminder_id}", dependencies=[Depends(auth)])
    def remove_reminder(reminder_id: str):
        if not delete_reminder(reminder_id):
            raise HTTPException(404, "Reminder not found.")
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
    def get_notifications(since: str = ""):
        return {"notifications": list_notifications(since)}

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

    # ---- Briefing & priorities ----

    @app.get("/api/briefing", dependencies=[Depends(auth)])
    def get_briefing(days: int = 7):
        import briefing as briefing_module

        return {"briefing": briefing_module.build_briefing(calendar_days=max(1, min(days, 30)))}

    @app.get("/api/priorities", dependencies=[Depends(auth)])
    def priorities_list():
        return {"priorities": list_priorities()}

    @app.post("/api/priorities", dependencies=[Depends(auth)])
    def priority_set(body: PriorityIn):
        secret = sensitive_content(body.title)
        if secret:
            raise HTTPException(400, secret)
        try:
            row = set_priority(body.position, body.title.strip(), body.project_id.strip())
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return {"priority": row, "priorities": list_priorities()}

    @app.delete("/api/priorities/{priority_id}", dependencies=[Depends(auth)])
    def priority_remove(priority_id: str):
        if not delete_priority(priority_id):
            raise HTTPException(404, "Priority not found.")
        return {"ok": True, "priorities": list_priorities()}

    # ---- Calendar & email ----

    @app.get("/api/calendar", dependencies=[Depends(auth)])
    def calendar_events(days: int = 7):
        result = execute_tool("get_calendar", {"days": max(1, min(days, 30))})
        if not result.get("ok"):
            raise HTTPException(400, result.get("error") or "Calendar could not be read.")
        return {"events": result["data"]["events"], "source": result["data"]["source"], "warnings": result.get("warnings") or []}

    @app.get("/api/email", dependencies=[Depends(auth)])
    def email_list(q: str = "", limit: int = 10):
        result = execute_tool("read_email", {"query": q, "limit": max(1, min(limit, 25))})
        if not result.get("ok"):
            raise HTTPException(400, result.get("error") or "Email could not be read.")
        return {"messages": result["data"]["messages"], "source": result["data"]["source"], "warnings": result.get("warnings") or []}

    @app.get("/api/email/drafts", dependencies=[Depends(auth)])
    def drafts_list(status: str = ""):
        return {"drafts": list_drafts(status)}

    @app.post("/api/email/drafts", dependencies=[Depends(auth)])
    def draft_create(body: DraftIn):
        result = execute_tool("draft_email", {"to": body.to, "subject": body.subject, "body": body.body})
        if not result.get("ok"):
            raise HTTPException(400, result.get("error") or "Draft could not be saved.")
        return {"draft": result["data"]["draft"]}

    @app.patch("/api/email/drafts/{draft_id}", dependencies=[Depends(auth)])
    def draft_patch(draft_id: str, body: dict[str, Any]):
        allowed = {"to_addr", "subject", "body"}
        unknown = set(body) - allowed
        if unknown:
            raise HTTPException(400, f"Unknown draft field(s): {', '.join(sorted(unknown))}")
        if get_draft(draft_id) is None:
            raise HTTPException(404, "Draft not found.")
        _check_sensitive_fields(body)
        row = update_draft(draft_id, body)
        return {"draft": row}

    @app.delete("/api/email/drafts/{draft_id}", dependencies=[Depends(auth)])
    def draft_remove(draft_id: str):
        if not delete_draft(draft_id):
            raise HTTPException(404, "Draft not found.")
        return {"ok": True}

    @app.post("/api/email/drafts/{draft_id}/send", dependencies=[Depends(auth)])
    def draft_send(draft_id: str):
        """Sending always creates a pending approval; nothing is sent here."""
        if get_draft(draft_id) is None:
            raise HTTPException(404, "Draft not found.")
        result = execute_tool("send_email", {"draft_id": draft_id})
        if result.get("approval_required"):
            data = result["data"]
            return {"approval_required": True, "approval_id": data["approval_id"], "preview": data["preview"]}
        raise HTTPException(400, result.get("error") or "Email could not be prepared for sending.")

    # ---- Files in approved folders ----

    @app.get("/api/files", dependencies=[Depends(auth)])
    def files_list(path: str = ""):
        result = execute_tool("list_files", {"path": path})
        if not result.get("ok"):
            raise HTTPException(400, result.get("error") or "Folder could not be listed.")
        return result["data"]

    @app.get("/api/files/read", dependencies=[Depends(auth)])
    def files_read(path: str = ""):
        if not path.strip():
            raise HTTPException(400, "A file path is required.")
        result = execute_tool("read_file", {"path": path})
        if not result.get("ok"):
            raise HTTPException(400, result.get("error") or "File could not be read.")
        return {"path": result["data"]["path"], "content": result["data"]["content"], "truncated": result["data"]["truncated"], "warnings": result.get("warnings") or []}

    @app.post("/api/files/delete", dependencies=[Depends(auth)])
    def files_delete(body: FilePathIn):
        """Deleting goes through the approval gate; nothing moves until Sir approves."""
        result = execute_tool("delete_file", {"path": body.path.strip()})
        if result.get("approval_required"):
            data = result["data"]
            return {"approval_required": True, "approval_id": data["approval_id"], "preview": data["preview"]}
        raise HTTPException(400, result.get("error") or "File could not be prepared for deletion.")

    # ---- Voice (server adapters; browser speech needs none of this) ----

    @app.post("/api/voice/transcribe", dependencies=[Depends(auth)])
    async def voice_transcribe(audio: UploadFile = File(...)):
        import voice as voice_module

        data = await audio.read(voice_module.MAX_AUDIO_BYTES + 1)
        if len(data) > voice_module.MAX_AUDIO_BYTES:
            raise HTTPException(413, "Recording is too large (25 MB limit).")
        try:
            text = voice_module.transcribe_audio(data, audio.filename or "")
        except voice_module.VoiceError as exc:
            raise HTTPException(503, str(exc)) from exc
        return {"text": text}

    @app.post("/api/voice/speak", dependencies=[Depends(auth)])
    def voice_speak(body: SpeakIn):
        import voice as voice_module

        try:
            wav = voice_module.synthesize_speech(body.text)
        except voice_module.VoiceError as exc:
            raise HTTPException(503, str(exc)) from exc
        return Response(content=wav, media_type="audio/wav")

    # ---- Backup & restore ----

    @app.post("/api/backup", dependencies=[Depends(auth)])
    def create_backup():
        try:
            info = backup_db()
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(500, f"Backup failed ({exc.__class__.__name__}).") from exc
        return {"backup": info, "backups": list_backups()}

    @app.get("/api/backups", dependencies=[Depends(auth)])
    def backups_list():
        return {"backups": list_backups()}

    @app.post("/api/backups/{name}/restore", dependencies=[Depends(auth)])
    def backup_restore(name: str, body: RestoreIn):
        if body.phrase.strip() != "RESTORE BACKUP":
            raise HTTPException(400, "Type RESTORE BACKUP to confirm.")
        try:
            info = restore_backup(name)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        init_db(seed_if_empty=False)
        return {"ok": True, "restored": info, "backups": list_backups()}

    # ---- Documents, vision, MCP ----

    @app.post("/api/documents/index", dependencies=[Depends(auth)])
    def documents_index(body: FilePathIn | None = None):
        result = execute_tool("index_documents", {"path": (body.path if body else "")})
        if not result.get("ok"):
            raise HTTPException(400, result.get("error") or "Documents could not be indexed.")
        return {"index_result": result["data"], "warnings": result.get("warnings") or []}

    @app.get("/api/documents/search", dependencies=[Depends(auth)])
    def documents_search(q: str = "", limit: int = 6):
        if not q.strip():
            raise HTTPException(400, "A search query is required.")
        result = execute_tool("search_documents", {"query": q, "limit": max(1, min(limit, 20))})
        if not result.get("ok"):
            raise HTTPException(400, result.get("error") or "Documents could not be searched.")
        return {"results": result["data"]["results"], "index": result["data"]["index"], "note": result["data"].get("note"), "warnings": result.get("warnings") or []}

    @app.post("/api/describe", dependencies=[Depends(auth)])
    def describe_image(body: DescribeIn):
        result = execute_tool("describe_image", {"path": body.path.strip(), "prompt": body.prompt})
        if not result.get("ok"):
            raise HTTPException(400, result.get("error") or "Image could not be described.")
        return {"path": result["data"]["path"], "description": result["data"]["description"], "warnings": result.get("warnings") or []}

    @app.get("/api/mcp", dependencies=[Depends(auth)])
    def mcp_status(force: bool = False):
        """Configured MCP servers and their discovered tools (spawns them; on demand only)."""
        import mcp_bridge

        servers = [{"name": s["name"], "command": s["command"], "args": s["args"]} for s in CONFIG.mcp_servers]
        tools, errors = ([], []) if not servers else mcp_bridge.discover_tools(force=force)
        return {
            "configured": servers,
            "tools": [
                {"server": t["server"], "tool": t["name"], "description": t["description"], "read_only": t["read_only"], "exposed_name": mcp_bridge.exposed_name(t["server"], t["name"])}
                for t in tools
            ],
            "errors": errors,
            "mcp_installed": mcp_bridge.mcp_available(),
        }

    @app.post("/api/voice/wakeword", dependencies=[Depends(auth)])
    async def voice_wakeword(audio: UploadFile = File(...)):
        data = await audio.read(10 * 1024 * 1024 + 1)
        if len(data) > 10 * 1024 * 1024:
            raise HTTPException(413, "Clip is too large (10 MB limit).")
        try:
            return voice_module.detect_wake_word(data)
        except voice_module.VoiceError as exc:
            raise HTTPException(503, str(exc)) from exc

    return app


app = create_app()
