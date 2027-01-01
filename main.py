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
from pydantic import BaseModel, ConfigDict, Field

from config import CONFIG
from core_prompt import full_charter
from db import (
    MEMORY_CATEGORIES,
    add_asset,
    add_contact,
    add_decision,
    add_log,
    add_memory,
    add_mission_step,
    add_notification,
    add_project,
    add_task,
    clear_session,
    delete_asset,
    delete_contact,
    delete_memory,
    delete_mission,
    delete_reminder,
    delete_task,
    delete_workflow,
    due_reminders,
    executive_overview,
    export_all,
    fire_due_reminder,
    get_approval,
    get_mission,
    get_project,
    get_research_report,
    get_messages,
    get_task,
    get_workflow,
    init_db,
    knowledge_link_count,
    list_assets,
    list_contacts,
    list_decisions,
    list_log,
    list_memories,
    list_missions,
    list_notifications,
    list_projects,
    list_reminders,
    list_research_reports,
    list_tasks,
    list_workflow_runs,
    list_workflows,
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
    record_asset_event,
    resolve_approval,
    restore_backup,
    set_draft_status,
    set_priority,
    update_asset,
    update_contact,
    update_draft,
    update_memory,
    update_mission,
    update_mission_step,
    update_project,
    update_reminder,
    update_task,
    update_workflow,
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
            await asyncio.to_thread(_run_due_chores)
        except Exception:  # noqa: BLE001 - keep the polling loop alive
            # The next pass will retry pending reminders; no result is invented.
            pass
        await asyncio.sleep(15)


def _run_due_chores() -> dict[str, Any]:
    """All scheduled background work, idempotent and safe to call repeatedly:
    due workflows (safe ones run, gated ones queue one approval), due
    breaking-news polls, and the weekly learning review. Used by the local
    polling loop and by the secret-guarded web cron tick."""
    results: dict[str, Any] = {}
    try:
        import workflows as workflows_module

        results["workflows"] = workflows_module.run_due_workflows()
    except Exception as exc:  # noqa: BLE001 - one failing chore must not stop the rest
        results["workflows_error"] = f"{exc.__class__.__name__}: {exc}"
    try:
        import news as news_module

        polled = news_module.poll_due()
        if polled is not None:
            results["news"] = {"new_items": polled.get("new_items", 0), "breaking_new": polled.get("breaking_new", 0)}
    except Exception as exc:  # noqa: BLE001
        results["news_error"] = f"{exc.__class__.__name__}: {exc}"
    try:
        import learning as learning_module

        review = learning_module.maybe_weekly_review()
        if review is not None:
            results["learning_review"] = {"proposals": len(review.get("proposals", []))}
    except Exception as exc:  # noqa: BLE001
        results["learning_error"] = f"{exc.__class__.__name__}: {exc}"
    try:
        import intel as intel_module

        weekly = intel_module.maybe_weekly_intel_report()
        if weekly is not None:
            results["intel_weekly"] = {"product_id": weekly.get("product_id")}
    except Exception as exc:  # noqa: BLE001
        results["intel_weekly_error"] = f"{exc.__class__.__name__}: {exc}"
    try:
        import proactive as proactive_module

        scan = proactive_module.scan_due()
        if scan is not None:
            results["proactive"] = {"alerts": scan.get("alert_count", 0),
                                    "notifications_sent": scan.get("notifications_sent", 0)}
    except Exception as exc:  # noqa: BLE001
        results["proactive_error"] = f"{exc.__class__.__name__}: {exc}"
    try:
        import sentinel as sentinel_module

        check = sentinel_module.integrity_check()
        results["sentinel_integrity"] = {"state": check["state"], "level": check["level"]}
    except Exception as exc:  # noqa: BLE001 - one failing chore must not stop the rest
        results["sentinel_error"] = f"{exc.__class__.__name__}: {exc}"
    try:
        import persistence as persistence_module

        backup = persistence_module.maybe_daily_backup()
        results["daily_backup"] = {"created": backup.get("created"),
                                   "name": backup.get("name") or backup.get("latest")}
    except Exception as exc:  # noqa: BLE001
        results["daily_backup_error"] = f"{exc.__class__.__name__}: {exc}"
    try:
        import ideabrowser as idea_hunter_module

        hunted = idea_hunter_module.daily_hunt()
        results["idea_hunt"] = {"skipped": hunted.get("skipped"),
                                "new": hunted.get("new"), "error": hunted.get("error")}
    except Exception as exc:  # noqa: BLE001
        results["idea_hunt_error"] = f"{exc.__class__.__name__}: {exc}"
    try:
        import ops as ops_module

        due_ops = ops_module.run_due_ops()
        results["ops"] = {key: due_ops.get(key) for key in
                          ("morning", "evening", "sync", "pending_sync", "alerts")}
    except Exception as exc:  # noqa: BLE001
        results["ops_error"] = f"{exc.__class__.__name__}: {exc}"
    return results


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    # Resume sweep: whatever came due while JARVIS was offline/restarting is
    # fired and counted now, so work continues instead of being dropped
    # (docs/PERSISTENCE.md). Failures here never block startup.
    try:
        import persistence

        persistence.resume_sweep("startup")
    except Exception:  # noqa: BLE001
        pass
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


class TaskIn(BaseModel):
    # extra="forbid": unknown fields fail plainly (422) instead of being
    # silently dropped — a dropped `due` once stored a dateless task.
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=500)
    details: str = Field(default="", max_length=4000)
    project_id: str = Field(default="", max_length=160)
    due_at: str | None = None
    # `due` mirrors the create_task tool field (Lagos time or ISO); parsed
    # to UTC below. Give one of due_at / due, not both.
    due: str = Field(default="", max_length=80)
    priority: str = Field(default="normal", max_length=16)


class MissionIn(BaseModel):
    title: str = Field(min_length=1, max_length=500)
    objective: str = Field(default="", max_length=4000)
    specialist: str = Field(default="general", max_length=32)
    project_id: str = Field(default="", max_length=160)


class MissionStepIn(BaseModel):
    title: str = Field(min_length=1, max_length=500)
    specialist: str = Field(default="general", max_length=32)
    detail: str = Field(default="", max_length=4000)
    order_index: int | None = None


class ContactIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    email: str = Field(default="", max_length=320)
    phone: str = Field(default="", max_length=64)
    organization: str = Field(default="", max_length=200)
    notes: str = Field(default="", max_length=4000)


class AssetIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    kind: str = Field(default="other", max_length=32)
    location: str = Field(default="", max_length=500)
    status: str = Field(default="unknown", max_length=32)
    telemetry: dict[str, Any] = Field(default_factory=dict)
    maintenance_due_at: str | None = None
    notes: str = Field(default="", max_length=4000)


class AssetEventIn(BaseModel):
    event_type: str = Field(default="update", max_length=64)
    message: str = Field(default="", max_length=2000)
    data: dict[str, Any] = Field(default_factory=dict)
    telemetry: dict[str, Any] | None = None
    status: str | None = None


class WorkflowIn(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    description: str = Field(default="", max_length=2000)
    definition: dict[str, Any]


class ResearchIn(BaseModel):
    question: str = Field(min_length=1, max_length=300)
    max_sources: int = Field(default=5, ge=1, le=10)
    fetch_pages: int = Field(default=3, ge=0, le=5)


class KnowledgeLinkIn(BaseModel):
    source_kind: str = Field(min_length=1, max_length=32)
    source_ref: str = Field(min_length=1, max_length=500)
    relation: str = Field(min_length=1, max_length=200)
    target_kind: str = Field(min_length=1, max_length=32)
    target_ref: str = Field(min_length=1, max_length=500)


class HomeServiceIn(BaseModel):
    domain: str = Field(min_length=1, max_length=64)
    service: str = Field(min_length=1, max_length=64)
    entity_id: str = Field(default="", max_length=200)
    data: dict[str, Any] = Field(default_factory=dict)


class UrlIn(BaseModel):
    url: str = Field(min_length=1, max_length=2000)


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
                try:
                    from db import add_security_event

                    origin = (request.headers.get("origin") or "")[:120]
                    add_security_event("origin_rejected", f"Origin '{origin}' refused for {request.url.path}.")
                except Exception:  # noqa: BLE001 - logging must never break the guard
                    pass
                return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
        response = await call_next(request)
        # Hardening headers on every response; API data is never cached.
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; font-src 'self'; connect-src 'self'; "
            "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
        )
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        forwarded_proto = (request.headers.get("x-forwarded-proto") or "").lower()
        if request.url.scheme == "https" or forwarded_proto == "https":
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        return response

    def auth(request: Request) -> str:
        return verify_token(request)

    def tool_data(result: dict[str, Any]) -> dict[str, Any]:
        """Unwrap a tool result for API responses, preserving approval previews."""
        if result.get("approval_required"):
            raise HTTPException(409, json.dumps({"approval_required": True, "data": result.get("data")}))
        if not result.get("ok"):
            raise HTTPException(400, result.get("error") or "Tool failed.")
        return result.get("data") or {}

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

    # PWA assets: installable on phones, openable offline (shell is cached by
    # the service worker; API calls are never cached and fail plainly offline).
    @app.get("/manifest.webmanifest", include_in_schema=False)
    def manifest():
        return FileResponse(FRONTEND / "manifest.webmanifest", media_type="application/manifest+json")

    @app.get("/service-worker.js", include_in_schema=False)
    def service_worker():
        return FileResponse(FRONTEND / "service-worker.js", media_type="application/javascript",
                            headers={"Service-Worker-Allowed": "/"})

    @app.get("/offline.html", include_in_schema=False)
    def offline_page():
        return FileResponse(FRONTEND / "offline.html")

    @app.get("/icons/{name}", include_in_schema=False)
    def pwa_icon(name: str):
        allowed = {"icon-192.png", "icon-512.png", "apple-touch-icon.png"}
        if name not in allowed:
            raise HTTPException(404, "Icon not found.")
        return FileResponse(FRONTEND / "icons" / name, media_type="image/png")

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
            "home_assistant_configured": CONFIG.homeassistant_configured,
            "browser": __import__("browserops").browser_status(),
            "mission_control": executive_overview(),
            "news": {
                "configured": CONFIG.news_configured,
                "feeds": len(CONFIG.news_feeds),
                "poll_every_minutes": CONFIG.news_poll_minutes,
            },
            "access": {
                "pwa": True,
                "offline_shell": True,
                "offline_chat_queue": True,
                "auth_throttling": True,
                "cron_tick": bool(CONFIG.cron_secret),
            },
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
        checks["system_monitoring"] = {"ok": _ilu.find_spec("psutil") is not None,
                                       "detail": "psutil installed" if _ilu.find_spec("psutil") else "Stdlib fallback metrics only (install requirements-local.txt)"}
        checks["home_assistant"] = {"ok": CONFIG.homeassistant_configured,
                                    "detail": "Configured" if CONFIG.homeassistant_configured else "Set JARVIS_HOMEASSISTANT_URL and JARVIS_HOMEASSISTANT_TOKEN"}
        browser = __import__("browserops").browser_status()
        checks["browser_automation"] = {"ok": bool(browser["available"]), "detail": browser["detail"]}
        try:
            overview = executive_overview()
            checks["mission_control"] = {
                "ok": True,
                "detail": (f"{overview['tasks']['open']} open task(s), {overview['missions']['active']} active mission(s), "
                           f"{overview['assets']['total']} equipment asset(s), {overview['workflows']['enabled']} workflow(s) enabled"),
            }
        except Exception as exc:  # noqa: BLE001
            checks["mission_control"] = {"ok": False, "detail": f"Mission Control registers unreadable ({exc.__class__.__name__})"}
        try:
            from db import latest_news_fetch_at, unseen_breaking_count

            checks["breaking_news"] = {
                "ok": CONFIG.news_configured,
                "detail": (f"{len(CONFIG.news_feeds)} feed(s), poll every {CONFIG.news_poll_minutes} min; "
                           f"{unseen_breaking_count()} unseen breaking; last fetch {latest_news_fetch_at() or 'never'}"
                           if CONFIG.news_configured else "Set JARVIS_NEWS_ENABLED=1 and JARVIS_NEWS_FEEDS in .env"),
            }
        except Exception as exc:  # noqa: BLE001
            checks["breaking_news"] = {"ok": False, "detail": f"News store unreadable ({exc.__class__.__name__})"}
        try:
            partner = executive_overview().get("partner", {})
            checks["operating_partner"] = {
                "ok": True,
                "detail": (f"{partner.get('opportunities_open', 0)} open opportunit(ies), "
                           f"{partner.get('commitments_overdue', 0)} overdue commitment(s), "
                           f"{partner.get('overdue_invoices', 0)} overdue invoice(s), "
                           f"{partner.get('leads_followup_due', 0)} lead follow-up(s) due"),
            }
        except Exception as exc:  # noqa: BLE001
            checks["operating_partner"] = {"ok": False, "detail": f"Partner registers unreadable ({exc.__class__.__name__})"}
        checks["access_modes"] = {
            "ok": True,
            "detail": f"mode={CONFIG.mode}; PWA shell + offline queue on; cron tick {'enabled' if CONFIG.cron_secret else 'disabled (set JARVIS_CRON_SECRET for web schedules)'}",
        }
        return {"ok": True, "time_lagos": format_lagos(), "checks": checks}

    @app.get("/api/bootstrap")
    def bootstrap(request: Request):
        if not CONFIG.local_bootstrap_allowed:
            raise HTTPException(403, "Bootstrap disabled. Set JARVIS_SESSION_TOKEN in your environment.")
        # Loading a bootstrap token is only for a directly accessed local server.
        client_host = request.client.host if request.client else ""
        if client_host not in {"127.0.0.1", "::1", "localhost", "testclient"}:
            # Explicit operator opt-in for trusted setups where a preview/tunnel
            # proxy is the peer (its address is not loopback, so the check above
            # would lock the owner out of their own UI). Off by default; never
            # enable on an exposed deployment — anyone who can reach the port
            # could load the session token. Use JARVIS_SESSION_TOKEN there instead.
            if os.environ.get("JARVIS_BOOTSTRAP_REMOTE", "").strip().lower() not in {"1", "true", "yes"}:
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
        # SENTINEL: assess chat text (recorded, never obeyed as instructions)
        # and answer with the lockdown line only while RED-locked. Release
        # is device-endpoint-only — chat text can never unlock JARVIS.
        try:
            import sentinel

            sentinel.scan_and_record(message, "chat")
            if sentinel.lockdown_active():
                locked_events = [{"type": "delta", "text": sentinel.LOCKDOWN_REPLY}]
                if "text/event-stream" in request.headers.get("accept", ""):
                    return StreamingResponse(
                        iter([f"data: {json.dumps(e, ensure_ascii=False)}\n\n" for e in locked_events]),
                        media_type="text/event-stream",
                        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
                return {"ok": True, "events": locked_events}
        except Exception:  # noqa: BLE001 - Sentinel trouble must not brick chat; lockdown_active itself fails closed on corrupt state
            pass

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

    # ---- Mission Control (departments 01-15) ----

    @app.get("/api/mission-control", dependencies=[Depends(auth)])
    def mission_control():
        import knowledge as knowledge_module
        import planning as planning_module
        import workflows as workflows_module
        from datetime import datetime, timezone

        workflows = []
        for workflow in list_workflows(limit=100):
            item = dict(workflow)
            schedule = str((workflow.get("definition") or {}).get("schedule") or "")
            item["next_run_at"] = None
            if schedule:
                try:
                    item["next_run_at"] = utc_iso(workflows_module.next_run(schedule, datetime.now(timezone.utc)))
                except workflows_module.WorkflowError:
                    item["next_run_at"] = None
            workflows.append(item)
        return {
            "overview": executive_overview(),
            "executive_plan": planning_module.executive_plan(),
            "risks": planning_module.risk_register(),
            "knowledge": knowledge_module.graph_overview(),
            "tasks": list_tasks(limit=100),
            "missions": list_missions(limit=100),
            "workflows": workflows,
            "recent_runs": list_workflow_runs(limit=20),
            "assets": list_assets(limit=100),
            "research_reports": list_research_reports(limit=20),
        }

    def _http_safety_gate(tool_name: str, arguments: dict[str, Any] | None = None, approval: bool = False):
        """Safety-plane gate for direct-DB HTTP endpoints (tasks/missions/
        assets) that bypass execute_tool. Tool-path endpoints are gated in
        execute_tool itself; this closes the HTTP bypass (§27)."""
        import safety as safety_module

        allowed, reason = safety_module.check_tool(tool_name, arguments or {}, approval=approval)
        if not allowed:
            raise HTTPException(400, reason)

    @app.get("/api/tasks", dependencies=[Depends(auth)])
    def tasks_list(status_filter: str = "", q: str = ""):
        try:
            return {"tasks": list_tasks(status_filter, "", q), "stats": __import__("db").task_stats()}
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/api/tasks", dependencies=[Depends(auth)])
    def task_create(body: TaskIn):
        _http_safety_gate("create_task", body.model_dump(exclude_none=True))
        _check_sensitive_fields(body.model_dump(exclude_none=True))
        due_at = body.due_at
        if body.due:
            if due_at:
                raise HTTPException(400, "Give a due time as either due_at or due, not both.")
            try:
                due_at = utc_iso(parse_lagos_time(body.due))
            except (TimeParseError, TypeError, ValueError) as exc:
                raise HTTPException(400, str(exc)) from exc
        try:
            return {"task": add_task(body.title.strip(), body.details.strip(), body.project_id.strip(), due_at, body.priority)}
        except (ValueError, sqlite3.IntegrityError) as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.patch("/api/tasks/{task_id}", dependencies=[Depends(auth)])
    def task_patch(task_id: str, body: dict[str, Any]):
        _http_safety_gate("update_task", body)
        allowed = {"title", "details", "project_id", "due_at", "due", "status", "priority"}
        unknown = set(body) - allowed
        if unknown:
            raise HTTPException(400, f"Unknown task field(s): {', '.join(sorted(unknown))}")
        if "due" in body:
            if body.get("due_at"):
                raise HTTPException(400, "Give a due time as either due_at or due, not both.")
            try:
                body["due_at"] = utc_iso(parse_lagos_time(body.pop("due")))
            except (TimeParseError, TypeError, ValueError) as exc:
                raise HTTPException(400, str(exc)) from exc
        _check_sensitive_fields(body)
        try:
            row = update_task(task_id, body)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        if not row:
            raise HTTPException(404, "Task not found.")
        return {"task": row}

    @app.delete("/api/tasks/{task_id}", dependencies=[Depends(auth)])
    def task_remove(task_id: str):
        _http_safety_gate("delete_task", {}, approval=True)
        if not delete_task(task_id):
            raise HTTPException(404, "Task not found.")
        return {"ok": True}

    @app.get("/api/missions", dependencies=[Depends(auth)])
    def missions_list(status_filter: str = "", q: str = ""):
        try:
            return {"missions": list_missions(status_filter, q)}
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/api/missions", dependencies=[Depends(auth)])
    def mission_create(body: MissionIn):
        _http_safety_gate("create_mission", body.model_dump())
        import planning as planning_module

        _check_sensitive_fields(body.model_dump())
        try:
            return {"mission": planning_module.create_mission(body.title.strip(), body.objective.strip(), body.specialist.strip(), body.project_id.strip())}
        except (ValueError, planning_module.PlanningError) as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.get("/api/missions/{mission_id}", dependencies=[Depends(auth)])
    def mission_detail(mission_id: str):
        mission = get_mission(mission_id)
        if not mission:
            raise HTTPException(404, "Mission not found.")
        return {"mission": mission}

    @app.patch("/api/missions/{mission_id}", dependencies=[Depends(auth)])
    def mission_patch(mission_id: str, body: dict[str, Any]):
        _http_safety_gate("update_mission", body)
        allowed = {"title", "objective", "status", "specialist", "project_id"}
        unknown = set(body) - allowed
        if unknown:
            raise HTTPException(400, f"Unknown mission field(s): {', '.join(sorted(unknown))}")
        _check_sensitive_fields(body)
        try:
            row = update_mission(mission_id, body)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        if not row:
            raise HTTPException(404, "Mission not found.")
        return {"mission": row}

    @app.delete("/api/missions/{mission_id}", dependencies=[Depends(auth)])
    def mission_remove(mission_id: str):
        _http_safety_gate("delete_mission", {}, approval=True)
        if not delete_mission(mission_id):
            raise HTTPException(404, "Mission not found.")
        return {"ok": True}

    @app.post("/api/missions/{mission_id}/steps", dependencies=[Depends(auth)])
    def mission_step_create(mission_id: str, body: MissionStepIn):
        _http_safety_gate("create_mission_step", body.model_dump())
        _check_sensitive_fields(body.model_dump())
        try:
            mission = add_mission_step(mission_id, body.title.strip(), body.specialist.strip(), body.detail.strip(), body.order_index)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return {"mission": mission}

    @app.patch("/api/missions/{mission_id}/steps/{step_id}", dependencies=[Depends(auth)])
    def mission_step_patch(mission_id: str, step_id: str, body: dict[str, Any]):
        _http_safety_gate("update_mission_step", body)
        allowed = {"title", "specialist", "status", "detail", "order_index"}
        unknown = set(body) - allowed
        if unknown:
            raise HTTPException(400, f"Unknown mission step field(s): {', '.join(sorted(unknown))}")
        _check_sensitive_fields(body)
        try:
            mission = update_mission_step(step_id, body)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        if not mission or mission["id"] != mission_id:
            raise HTTPException(404, "Mission step not found.")
        return {"mission": mission}

    @app.get("/api/workflows", dependencies=[Depends(auth)])
    def workflows_list():
        return {"workflows": list_workflows(limit=200), "recent_runs": list_workflow_runs(limit=30)}

    @app.post("/api/workflows", dependencies=[Depends(auth)])
    def workflow_create(body: WorkflowIn):
        _check_sensitive_fields({"name": body.name, "description": body.description})
        result = execute_tool("create_workflow", {"name": body.name.strip(), "description": body.description.strip(), "definition": body.definition})
        if result.get("approval_required"):
            return {"approval_required": True, "approval_id": result["data"]["approval_id"], "preview": result["data"]["preview"]}
        if not result.get("ok"):
            raise HTTPException(400, result.get("error") or "Workflow could not be created.")
        return result["data"]

    @app.patch("/api/workflows/{workflow_ref}", dependencies=[Depends(auth)])
    def workflow_patch(workflow_ref: str, body: dict[str, Any]):
        allowed = {"name", "description", "enabled", "definition"}
        unknown = set(body) - allowed
        if unknown:
            raise HTTPException(400, f"Unknown workflow field(s): {', '.join(sorted(unknown))}")
        args = {"workflow": workflow_ref, **body}
        result = execute_tool("update_workflow", args)
        if result.get("approval_required"):
            return {"approval_required": True, "approval_id": result["data"]["approval_id"], "preview": result["data"]["preview"]}
        if not result.get("ok"):
            raise HTTPException(400, result.get("error") or "Workflow could not be updated.")
        return result["data"]

    @app.delete("/api/workflows/{workflow_ref}", dependencies=[Depends(auth)])
    def workflow_remove(workflow_ref: str):
        result = execute_tool("delete_workflow", {"workflow": workflow_ref})
        if result.get("approval_required"):
            return {"approval_required": True, "approval_id": result["data"]["approval_id"], "preview": result["data"]["preview"]}
        if not result.get("ok"):
            raise HTTPException(400, result.get("error") or "Workflow could not be deleted.")
        return {"ok": True}

    @app.post("/api/workflows/{workflow_ref}/run", dependencies=[Depends(auth)])
    def workflow_run(workflow_ref: str):
        result = execute_tool("run_workflow", {"workflow": workflow_ref, "trigger": "manual"})
        if result.get("approval_required"):
            return {"approval_required": True, "approval_id": result["data"]["approval_id"], "preview": result["data"]["preview"]}
        if not result.get("ok"):
            raise HTTPException(400, result.get("error") or "Workflow failed.")
        return result["data"]

    @app.get("/api/contacts", dependencies=[Depends(auth)])
    def contacts_list(q: str = ""):
        return {"contacts": list_contacts(q, limit=200)}

    @app.post("/api/contacts", dependencies=[Depends(auth)])
    def contact_create(body: ContactIn):
        _check_sensitive_fields(body.model_dump(exclude={"phone"}))
        try:
            return {"contact": add_contact(body.name.strip(), body.email.strip(), body.phone.strip(), body.organization.strip(), body.notes.strip())}
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.patch("/api/contacts/{contact_id}", dependencies=[Depends(auth)])
    def contact_patch(contact_id: str, body: dict[str, Any]):
        allowed = {"name", "email", "phone", "organization", "notes"}
        unknown = set(body) - allowed
        if unknown:
            raise HTTPException(400, f"Unknown contact field(s): {', '.join(sorted(unknown))}")
        _check_sensitive_fields({k: v for k, v in body.items() if k != "phone"})
        try:
            row = update_contact(contact_id, body)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        if not row:
            raise HTTPException(404, "Contact not found.")
        return {"contact": row}

    @app.delete("/api/contacts/{contact_id}", dependencies=[Depends(auth)])
    def contact_remove(contact_id: str):
        if not delete_contact(contact_id):
            raise HTTPException(404, "Contact not found.")
        return {"ok": True}

    @app.get("/api/assets", dependencies=[Depends(auth)])
    def assets_list(kind: str = "", status_filter: str = "", q: str = ""):
        try:
            return {"assets": list_assets(kind, status_filter, q)}
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/api/assets", dependencies=[Depends(auth)])
    def asset_create(body: AssetIn):
        _http_safety_gate("register_equipment", body.model_dump())
        _check_sensitive_fields({"name": body.name, "location": body.location, "notes": body.notes})
        try:
            return {"asset": add_asset(body.name.strip(), body.kind.strip(), body.location.strip(), body.status.strip(),
                                       body.telemetry, body.maintenance_due_at, body.notes.strip())}
        except (ValueError, sqlite3.IntegrityError) as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.patch("/api/assets/{asset_id}", dependencies=[Depends(auth)])
    def asset_patch(asset_id: str, body: dict[str, Any]):
        _http_safety_gate("update_equipment", body)
        allowed = {"name", "kind", "location", "status", "maintenance_due_at", "notes"}
        unknown = set(body) - allowed
        if unknown:
            raise HTTPException(400, f"Unknown asset field(s): {', '.join(sorted(unknown))}")
        _check_sensitive_fields(body)
        try:
            row = update_asset(asset_id, body)
        except (ValueError, sqlite3.IntegrityError) as exc:
            raise HTTPException(400, str(exc)) from exc
        if not row:
            raise HTTPException(404, "Asset not found.")
        return {"asset": row}

    @app.delete("/api/assets/{asset_id}", dependencies=[Depends(auth)])
    def asset_remove(asset_id: str):
        _http_safety_gate("delete_equipment", {}, approval=True)
        if not delete_asset(asset_id):
            raise HTTPException(404, "Asset not found.")
        return {"ok": True}

    @app.get("/api/assets/{asset_id}/events", dependencies=[Depends(auth)])
    def asset_events(asset_id: str, limit: int = 50):
        import db as dbmod

        return {"events": dbmod.list_asset_events(asset_id, limit)}

    @app.post("/api/assets/{asset_id}/events", dependencies=[Depends(auth)])
    def asset_event_create(asset_id: str, body: AssetEventIn):
        _http_safety_gate("record_asset_event", body.model_dump())
        _check_sensitive_fields({"event_type": body.event_type, "message": body.message})
        try:
            row = record_asset_event(asset_id, body.event_type.strip(), body.message.strip(), body.data, body.status, body.telemetry)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        if not row:
            raise HTTPException(404, "Asset not found.")
        return {"asset": row}

    @app.post("/api/research", dependencies=[Depends(auth)])
    def research_create(body: ResearchIn):
        result = execute_tool("research_report", {
            "question": body.question.strip(), "max_sources": body.max_sources,
            "fetch_pages": body.fetch_pages, "include_local": True, "save": True,
        })
        if not result.get("ok"):
            raise HTTPException(400, result.get("error") or "Research failed.")
        return {"report_content": result.get("data") or {}, "warnings": result.get("warnings") or []}

    @app.get("/api/research", dependencies=[Depends(auth)])
    def research_list(limit: int = 50):
        return {"reports": list_research_reports(limit)}

    @app.get("/api/research/{report_id}", dependencies=[Depends(auth)])
    def research_detail(report_id: str):
        report = get_research_report(report_id)
        if not report:
            raise HTTPException(404, "Research report not found.")
        return {"report": report}

    @app.get("/api/knowledge/links", dependencies=[Depends(auth)])
    def knowledge_links(kind: str = "", record_id: str = ""):
        import db as dbmod

        return {"links": dbmod.list_knowledge_links(kind, record_id)}

    @app.post("/api/knowledge/links", dependencies=[Depends(auth)])
    def knowledge_link_create(body: KnowledgeLinkIn):
        result = execute_tool("link_records", body.model_dump())
        if result.get("approval_required"):
            return {"approval_required": True, "approval_id": result["data"]["approval_id"], "preview": result["data"]["preview"]}
        if not result.get("ok"):
            raise HTTPException(400, result.get("error") or "Link could not be created.")
        return result["data"]

    @app.delete("/api/knowledge/links/{link_id}", dependencies=[Depends(auth)])
    def knowledge_link_remove(link_id: str):
        import db as dbmod

        if not dbmod.delete_knowledge_link(link_id):
            raise HTTPException(404, "Knowledge link not found.")
        return {"ok": True}

    @app.get("/api/system/status", dependencies=[Depends(auth)])
    def system_status_endpoint(top: int = 10):
        import sysmon

        return {"system": sysmon.system_status(top)}

    @app.get("/api/system/network", dependencies=[Depends(auth)])
    def system_network_endpoint(limit: int = 50):
        import sysmon

        try:
            return {"network": sysmon.network_status(limit)}
        except sysmon.SysmonError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.get("/api/security/audit", dependencies=[Depends(auth)])
    def security_audit_endpoint():
        import sysmon

        return {"audit": sysmon.security_audit()}

    @app.get("/api/system/diagnostics", dependencies=[Depends(auth)])
    def system_diagnostics_endpoint():
        import sysmon

        return {"diagnostics": sysmon.self_diagnostics()}

    @app.post("/api/system/integrity/scan", dependencies=[Depends(auth)])
    def integrity_scan_endpoint(body: FilePathIn | None = None):
        result = execute_tool("file_integrity_scan", {"path": (body.path if body else "")})
        if not result.get("ok"):
            raise HTTPException(400, result.get("error") or "Integrity scan failed.")
        return result["data"]

    @app.post("/api/system/integrity/baseline", dependencies=[Depends(auth)])
    def integrity_baseline_endpoint(body: FilePathIn | None = None):
        result = execute_tool("capture_file_baseline", {"path": (body.path if body else "")})
        if result.get("approval_required"):
            return {"approval_required": True, "approval_id": result["data"]["approval_id"], "preview": result["data"]["preview"]}
        if not result.get("ok"):
            raise HTTPException(400, result.get("error") or "Baseline could not be captured.")
        return result["data"]

    @app.post("/api/system/scan-codebase", dependencies=[Depends(auth)])
    def codebase_scan_endpoint(body: FilePathIn | None = None):
        result = execute_tool("scan_codebase", {"path": (body.path if body else "")})
        if not result.get("ok"):
            raise HTTPException(400, result.get("error") or "Codebase scan failed.")
        return result["data"]

    @app.get("/api/home/status", dependencies=[Depends(auth)])
    def home_status_endpoint():
        return tool_data(execute_tool("home_status", {}))

    @app.get("/api/home/entities", dependencies=[Depends(auth)])
    def home_entities_endpoint(domain: str = "", q: str = "", limit: int = 100):
        return tool_data(execute_tool("list_home_entities", {"domain": domain, "query": q, "limit": limit}))

    @app.get("/api/home/services", dependencies=[Depends(auth)])
    def home_services_endpoint(domain: str = ""):
        return tool_data(execute_tool("home_services", {"domain": domain}))

    @app.post("/api/home/service", dependencies=[Depends(auth)])
    def home_service_endpoint(body: HomeServiceIn):
        result = execute_tool("call_home_service", body.model_dump())
        if result.get("approval_required"):
            return {"approval_required": True, "approval_id": result["data"]["approval_id"], "preview": result["data"]["preview"]}
        if not result.get("ok"):
            raise HTTPException(400, result.get("error") or "Home Assistant service call failed.")
        return result["data"]

    @app.get("/api/browser/status", dependencies=[Depends(auth)])
    def browser_status_endpoint():
        return tool_data(execute_tool("browser_status", {}))

    @app.post("/api/browser/snapshot", dependencies=[Depends(auth)])
    def browser_snapshot_endpoint(body: UrlIn):
        return tool_data(execute_tool("browser_snapshot", {"url": body.url.strip()}))

    @app.post("/api/browser/interact", dependencies=[Depends(auth)])
    def browser_interact_endpoint(body: dict[str, Any]):
        result = execute_tool("browser_interact", body)
        if result.get("approval_required"):
            return {"approval_required": True, "approval_id": result["data"]["approval_id"], "preview": result["data"]["preview"]}
        if not result.get("ok"):
            raise HTTPException(400, result.get("error") or "Browser interaction failed.")
        return result["data"]

    @app.post("/api/browser/screenshot", dependencies=[Depends(auth)])
    def browser_screenshot_endpoint(body: dict[str, Any]):
        result = execute_tool("browser_screenshot", body)
        if result.get("approval_required"):
            return {"approval_required": True, "approval_id": result["data"]["approval_id"], "preview": result["data"]["preview"]}
        if not result.get("ok"):
            raise HTTPException(400, result.get("error") or "Browser screenshot failed.")
        return result["data"]

    @app.post("/api/analytics/forecast", dependencies=[Depends(auth)])
    def analytics_forecast_endpoint(body: dict[str, Any]):
        return tool_data(execute_tool("forecast_csv", body))

    # ---- Breaking news / learning / cron ----

    @app.get("/api/news", dependencies=[Depends(auth)])
    def get_news(limit: int = 25, source: str = ""):
        import news as news_module

        return news_module.latest_news(limit=limit, source=source)

    @app.get("/api/news/breaking", dependencies=[Depends(auth)])
    def get_breaking_news(limit: int = 10):
        import news as news_module

        return news_module.breaking_news(limit=limit)

    @app.post("/api/news/poll", dependencies=[Depends(auth)])
    def poll_news_now():
        import news as news_module

        try:
            return news_module.poll_feeds()
        except news_module.NewsError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/api/news/seen", dependencies=[Depends(auth)])
    def mark_news_seen(body: dict[str, Any]):
        from db import mark_news_seen as _mark

        ids = body.get("ids") if isinstance(body.get("ids"), list) else None
        return {"marked": _mark(ids)}

    @app.post("/api/feedback", dependencies=[Depends(auth)])
    def post_feedback(body: dict[str, Any]):
        import learning as learning_module

        rating = body.get("rating")
        if rating not in (1, -1):
            raise HTTPException(400, "rating must be 1 (helpful) or -1 (not helpful).")
        try:
            return learning_module.record_feedback(str(body.get("message_id") or ""), int(rating), str(body.get("note") or ""))
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.get("/api/learning/review", dependencies=[Depends(auth)])
    def get_learning_review():
        from db import list_learning_reviews

        reviews = list_learning_reviews(limit=1)
        if reviews:
            return reviews[0]
        import learning as learning_module

        return learning_module.learning_review(save=True)

    @app.post("/api/learning/review", dependencies=[Depends(auth)])
    def generate_learning_review():
        import learning as learning_module

        return learning_module.learning_review(save=True)

    @app.get("/api/security/events", dependencies=[Depends(auth)])
    def get_security_events(limit: int = 50, kind: str = ""):
        from db import list_security_events

        return {"events": list_security_events(limit=max(1, min(limit, 200)), kind=kind)}

    # ---- Operating-partner divisions (25-division build) ----
    # Most endpoints delegate to the tool layer so validation, approval
    # gating, previews and logging apply identically to chat and UI calls.

    def _tool_get(name: str, args: dict[str, Any]):
        return tool_data(execute_tool(name, args))

    def _tool_post(name: str, body: dict[str, Any]):
        return tool_data(execute_tool(name, body))

    @app.get("/api/life/dashboard", dependencies=[Depends(auth)])
    def life_dashboard_endpoint():
        return _tool_get("life_dashboard", {})

    @app.get("/api/life/performance", dependencies=[Depends(auth)])
    def life_performance_endpoint():
        return _tool_get("personal_performance", {})

    @app.post("/api/life/goals", dependencies=[Depends(auth)])
    def create_goal_endpoint(body: dict[str, Any]):
        return _tool_post("create_life_goal", body)

    @app.get("/api/life/goals", dependencies=[Depends(auth)])
    def list_goals_endpoint(status: str = ""):
        return _tool_get("list_life_goals", {"status": status})

    @app.patch("/api/life/goals/{goal_id}", dependencies=[Depends(auth)])
    def update_goal_endpoint(goal_id: str, body: dict[str, Any]):
        return _tool_post("update_life_goal", {**body, "id": goal_id})

    @app.delete("/api/life/goals/{goal_id}", dependencies=[Depends(auth)])
    def delete_goal_endpoint(goal_id: str):
        return _tool_post("delete_life_goal", {"id": goal_id})

    @app.post("/api/life/habits", dependencies=[Depends(auth)])
    def create_habit_endpoint(body: dict[str, Any]):
        return _tool_post("create_habit", body)

    @app.get("/api/life/habits", dependencies=[Depends(auth)])
    def list_habits_endpoint():
        return _tool_get("list_habits", {})

    @app.post("/api/life/habits/{habit_id}/log", dependencies=[Depends(auth)])
    def log_habit_endpoint(habit_id: str, body: dict[str, Any]):
        return _tool_post("log_habit", {**body, "habit_id": habit_id})

    @app.delete("/api/life/habits/{habit_id}", dependencies=[Depends(auth)])
    def delete_habit_endpoint(habit_id: str):
        return _tool_post("delete_habit", {"id": habit_id})

    @app.post("/api/life/commitments", dependencies=[Depends(auth)])
    def create_commitment_endpoint(body: dict[str, Any]):
        return _tool_post("create_commitment", body)

    @app.get("/api/life/commitments", dependencies=[Depends(auth)])
    def list_commitments_endpoint(status: str = ""):
        return _tool_get("list_commitments", {"status": status})

    @app.patch("/api/life/commitments/{cid}", dependencies=[Depends(auth)])
    def update_commitment_endpoint(cid: str, body: dict[str, Any]):
        return _tool_post("update_commitment", {**body, "id": cid})

    @app.delete("/api/life/commitments/{cid}", dependencies=[Depends(auth)])
    def delete_commitment_endpoint(cid: str):
        return _tool_post("delete_commitment", {"id": cid})

    @app.post("/api/life/dates", dependencies=[Depends(auth)])
    def create_date_endpoint(body: dict[str, Any]):
        return _tool_post("create_important_date", body)

    @app.get("/api/life/dates", dependencies=[Depends(auth)])
    def list_dates_endpoint(within_days: int = 365):
        return _tool_get("list_important_dates", {"within_days": within_days})

    @app.delete("/api/life/dates/{did}", dependencies=[Depends(auth)])
    def delete_date_endpoint(did: str):
        return _tool_post("delete_important_date", {"id": did})

    @app.post("/api/life/trips", dependencies=[Depends(auth)])
    def create_trip_endpoint(body: dict[str, Any]):
        return _tool_post("create_trip", body)

    @app.get("/api/life/trips", dependencies=[Depends(auth)])
    def list_trips_endpoint(status: str = ""):
        return _tool_get("list_trips", {"status": status})

    @app.patch("/api/life/trips/{tid}", dependencies=[Depends(auth)])
    def update_trip_endpoint(tid: str, body: dict[str, Any]):
        return _tool_post("update_trip", {**body, "id": tid})

    @app.delete("/api/life/trips/{tid}", dependencies=[Depends(auth)])
    def delete_trip_endpoint(tid: str):
        return _tool_post("delete_trip", {"id": tid})

    @app.get("/api/finance/overview", dependencies=[Depends(auth)])
    def finance_overview_endpoint():
        return _tool_get("finance_overview", {})

    @app.post("/api/finance/forecast", dependencies=[Depends(auth)])
    def finance_forecast_endpoint(body: dict[str, Any]):
        return _tool_post("cashflow_forecast", body)

    @app.post("/api/finance/expenses", dependencies=[Depends(auth)])
    def record_expense_endpoint(body: dict[str, Any]):
        return _tool_post("record_expense", body)

    @app.get("/api/finance/expenses", dependencies=[Depends(auth)])
    def list_expenses_endpoint(kind: str = "", category: str = "", limit: int = 100):
        return _tool_get("list_expenses", {"kind": kind, "category": category, "limit": limit})

    @app.delete("/api/finance/expenses/{eid}", dependencies=[Depends(auth)])
    def delete_expense_endpoint(eid: str):
        return _tool_post("delete_expense", {"id": eid})

    @app.post("/api/finance/budgets", dependencies=[Depends(auth)])
    def set_budget_endpoint(body: dict[str, Any]):
        return _tool_post("set_budget", body)

    @app.post("/api/finance/invoices", dependencies=[Depends(auth)])
    def create_invoice_endpoint(body: dict[str, Any]):
        return _tool_post("create_invoice", body)

    @app.get("/api/finance/invoices", dependencies=[Depends(auth)])
    def list_invoices_endpoint(status: str = ""):
        return _tool_get("list_invoices", {"status": status})

    @app.patch("/api/finance/invoices/{iid}", dependencies=[Depends(auth)])
    def update_invoice_endpoint(iid: str, body: dict[str, Any]):
        return _tool_post("update_invoice", {**body, "id": iid})

    @app.delete("/api/finance/invoices/{iid}", dependencies=[Depends(auth)])
    def delete_invoice_endpoint(iid: str):
        return _tool_post("delete_invoice", {"id": iid})

    @app.post("/api/finance/debts", dependencies=[Depends(auth)])
    def create_debt_endpoint(body: dict[str, Any]):
        return _tool_post("create_debt", body)

    @app.get("/api/finance/debts", dependencies=[Depends(auth)])
    def list_debts_endpoint():
        return _tool_get("list_debts", {})

    @app.patch("/api/finance/debts/{did}", dependencies=[Depends(auth)])
    def update_debt_endpoint(did: str, body: dict[str, Any]):
        return _tool_post("update_debt", {**body, "id": did})

    @app.delete("/api/finance/debts/{did}", dependencies=[Depends(auth)])
    def delete_debt_endpoint(did: str):
        return _tool_post("delete_debt", {"id": did})

    @app.post("/api/opportunities/scan", dependencies=[Depends(auth)])
    def scan_opportunities_endpoint(body: dict[str, Any]):
        return _tool_post("scan_opportunities", body)

    @app.get("/api/opportunities", dependencies=[Depends(auth)])
    def list_opportunities_endpoint(status: str = "", kind: str = ""):
        return _tool_get("list_opportunities", {"status": status, "kind": kind})

    @app.post("/api/opportunities", dependencies=[Depends(auth)])
    def create_opportunity_endpoint(body: dict[str, Any]):
        return _tool_post("create_opportunity", body)

    @app.patch("/api/opportunities/{oid}", dependencies=[Depends(auth)])
    def update_opportunity_endpoint(oid: str, body: dict[str, Any]):
        return _tool_post("update_opportunity", {**body, "id": oid})

    @app.delete("/api/opportunities/{oid}", dependencies=[Depends(auth)])
    def delete_opportunity_endpoint(oid: str):
        return _tool_post("delete_opportunity", {"id": oid})

    @app.get("/api/opportunities/{oid}/brief", dependencies=[Depends(auth)])
    def opportunity_brief_endpoint(oid: str):
        return _tool_get("opportunity_brief", {"id": oid})

    @app.post("/api/brands", dependencies=[Depends(auth)])
    def create_brand_endpoint(body: dict[str, Any]):
        return _tool_post("create_brand", body)

    @app.get("/api/brands", dependencies=[Depends(auth)])
    def list_brands_endpoint():
        return _tool_get("list_brands", {})

    @app.delete("/api/brands/{bid}", dependencies=[Depends(auth)])
    def delete_brand_endpoint(bid: str):
        return _tool_post("delete_brand", {"id": bid})

    @app.post("/api/brands/{bid}/scan-mentions", dependencies=[Depends(auth)])
    def scan_mentions_endpoint(bid: str):
        return _tool_post("scan_brand_mentions", {"brand_id": bid})

    @app.get("/api/reputation/report", dependencies=[Depends(auth)])
    def reputation_report_endpoint(brand_id: str = ""):
        return _tool_get("reputation_report", {"brand_id": brand_id})

    @app.post("/api/negotiations", dependencies=[Depends(auth)])
    def create_negotiation_endpoint(body: dict[str, Any]):
        return _tool_post("create_negotiation", body)

    @app.get("/api/negotiations", dependencies=[Depends(auth)])
    def list_negotiations_endpoint():
        return _tool_get("list_negotiations", {})

    @app.post("/api/negotiations/{nid}/analyse", dependencies=[Depends(auth)])
    def analyse_negotiation_endpoint(nid: str, body: dict[str, Any]):
        return _tool_post("analyse_negotiation", {**body, "id": nid})

    @app.patch("/api/negotiations/{nid}", dependencies=[Depends(auth)])
    def update_negotiation_endpoint(nid: str, body: dict[str, Any]):
        return _tool_post("update_negotiation", {**body, "id": nid})

    @app.delete("/api/negotiations/{nid}", dependencies=[Depends(auth)])
    def delete_negotiation_endpoint(nid: str):
        return _tool_post("delete_negotiation", {"id": nid})

    @app.post("/api/negotiations/thresholds", dependencies=[Depends(auth)])
    def negotiation_thresholds_endpoint(body: dict[str, Any]):
        return _tool_post("negotiation_thresholds", body)

    @app.post("/api/negotiations/compare-offers", dependencies=[Depends(auth)])
    def compare_offers_endpoint(body: dict[str, Any]):
        return _tool_post("compare_offers", body)

    @app.post("/api/negotiations/simulate", dependencies=[Depends(auth)])
    def simulate_negotiation_endpoint(body: dict[str, Any]):
        return _tool_post("simulate_negotiation", body)

    @app.post("/api/legal/scan-contract", dependencies=[Depends(auth)])
    def scan_contract_endpoint(body: dict[str, Any]):
        return _tool_post("scan_contract", body)

    @app.post("/api/legal/matters", dependencies=[Depends(auth)])
    def register_legal_endpoint(body: dict[str, Any]):
        return _tool_post("register_legal_matter", body)

    @app.get("/api/legal/matters", dependencies=[Depends(auth)])
    def list_legal_endpoint(status: str = ""):
        return _tool_get("list_legal_matters", {"status": status})

    @app.patch("/api/legal/matters/{mid}", dependencies=[Depends(auth)])
    def update_legal_endpoint(mid: str, body: dict[str, Any]):
        return _tool_post("update_legal_matter", {**body, "id": mid})

    @app.delete("/api/legal/matters/{mid}", dependencies=[Depends(auth)])
    def delete_legal_endpoint(mid: str):
        return _tool_post("delete_legal_matter", {"id": mid})

    @app.get("/api/legal/audit-prep", dependencies=[Depends(auth)])
    def legal_audit_prep_endpoint():
        return _tool_get("legal_audit_prep", {})

    @app.post("/api/twin/simulate", dependencies=[Depends(auth)])
    def twin_simulate_endpoint(body: dict[str, Any]):
        return _tool_post("twin_simulate", body)

    @app.post("/api/twin/compare", dependencies=[Depends(auth)])
    def twin_compare_endpoint(body: dict[str, Any]):
        return _tool_post("twin_compare", body)

    @app.get("/api/business/pipeline", dependencies=[Depends(auth)])
    def business_pipeline_endpoint():
        return _tool_get("business_pipeline", {})

    @app.get("/api/business/report", dependencies=[Depends(auth)])
    def operations_report_endpoint():
        return _tool_get("operations_report", {})

    @app.post("/api/business/leads", dependencies=[Depends(auth)])
    def add_lead_endpoint(body: dict[str, Any]):
        return _tool_post("add_lead", body)

    @app.get("/api/business/leads", dependencies=[Depends(auth)])
    def list_leads_endpoint(stage: str = ""):
        return _tool_get("list_leads", {"stage": stage})

    @app.patch("/api/business/leads/{lid}", dependencies=[Depends(auth)])
    def update_lead_endpoint(lid: str, body: dict[str, Any]):
        return _tool_post("update_lead", {**body, "id": lid})

    @app.delete("/api/business/leads/{lid}", dependencies=[Depends(auth)])
    def delete_lead_endpoint(lid: str):
        return _tool_post("delete_lead", {"id": lid})

    @app.post("/api/business/suppliers", dependencies=[Depends(auth)])
    def add_supplier_endpoint(body: dict[str, Any]):
        return _tool_post("add_supplier", body)

    @app.get("/api/business/suppliers", dependencies=[Depends(auth)])
    def list_suppliers_endpoint():
        return _tool_get("list_suppliers", {})

    @app.post("/api/content", dependencies=[Depends(auth)])
    def create_content_endpoint(body: dict[str, Any]):
        return _tool_post("create_content_item", body)

    @app.get("/api/content", dependencies=[Depends(auth)])
    def list_content_endpoint(stage: str = ""):
        return _tool_get("list_content_items", {"stage": stage})

    @app.patch("/api/content/{cid}", dependencies=[Depends(auth)])
    def update_content_endpoint(cid: str, body: dict[str, Any]):
        return _tool_post("update_content_item", {**body, "id": cid})

    @app.delete("/api/content/{cid}", dependencies=[Depends(auth)])
    def delete_content_endpoint(cid: str):
        return _tool_post("delete_content_item", {"id": cid})

    @app.get("/api/education/gaps", dependencies=[Depends(auth)])
    def skill_gaps_endpoint():
        return _tool_get("skill_gaps", {})

    @app.post("/api/education/skills", dependencies=[Depends(auth)])
    def upsert_skill_endpoint(body: dict[str, Any]):
        return _tool_post("upsert_skill", body)

    @app.post("/api/education/path", dependencies=[Depends(auth)])
    def learning_path_endpoint(body: dict[str, Any]):
        return _tool_post("learning_path_plan", body)

    @app.post("/api/education/study", dependencies=[Depends(auth)])
    def log_study_endpoint(body: dict[str, Any]):
        return _tool_post("log_study", body)

    @app.get("/api/education/study-report", dependencies=[Depends(auth)])
    def study_report_endpoint():
        return _tool_get("study_report", {})

    @app.post("/api/education/reading", dependencies=[Depends(auth)])
    def add_reading_endpoint(body: dict[str, Any]):
        return _tool_post("add_reading", body)

    @app.get("/api/education/reading", dependencies=[Depends(auth)])
    def list_reading_endpoint(status: str = ""):
        return _tool_get("list_reading", {"status": status})

    @app.patch("/api/education/reading/{rid}", dependencies=[Depends(auth)])
    def update_reading_endpoint(rid: str, body: dict[str, Any]):
        return _tool_post("update_reading", {**body, "id": rid})

    @app.delete("/api/education/reading/{rid}", dependencies=[Depends(auth)])
    def delete_reading_endpoint(rid: str):
        return _tool_post("delete_reading", {"id": rid})

    @app.post("/api/science/hypothesis", dependencies=[Depends(auth)])
    def hypothesis_endpoint(body: dict[str, Any]):
        return _tool_post("hypothesis_plan", body)

    @app.post("/api/science/feasibility", dependencies=[Depends(auth)])
    def feasibility_endpoint(body: dict[str, Any]):
        return _tool_post("feasibility_check", body)

    @app.post("/api/science/reproducibility", dependencies=[Depends(auth)])
    def reproducibility_endpoint(body: dict[str, Any]):
        return _tool_post("reproducibility_review", body)

    @app.post("/api/science/evidence-map", dependencies=[Depends(auth)])
    def evidence_map_endpoint(body: dict[str, Any]):
        return _tool_post("evidence_map", body)

    @app.post("/api/health-log", dependencies=[Depends(auth)])
    def log_health_endpoint(body: dict[str, Any]):
        return _tool_post("log_health", body)

    @app.get("/api/health-log/summary", dependencies=[Depends(auth)])
    def health_summary_endpoint():
        return _tool_get("health_summary", {})

    @app.post("/api/cyber/inventory", dependencies=[Depends(auth)])
    def add_inventory_endpoint(body: dict[str, Any]):
        return _tool_post("add_inventory_item", body)

    @app.get("/api/cyber/inventory", dependencies=[Depends(auth)])
    def list_inventory_endpoint():
        return _tool_get("list_inventory", {})

    @app.delete("/api/cyber/inventory/{iid}", dependencies=[Depends(auth)])
    def delete_inventory_endpoint(iid: str):
        return _tool_post("delete_inventory_item", {"id": iid})

    @app.post("/api/cyber/phishing", dependencies=[Depends(auth)])
    def phishing_endpoint(body: dict[str, Any]):
        return _tool_post("check_phishing", body)

    @app.post("/api/cyber/password-strength", dependencies=[Depends(auth)])
    def password_strength_endpoint(body: dict[str, Any]):
        # Endpoint-only by design: passwords must never enter chat tool logs.
        import cyber as cyber_module

        return cyber_module.password_strength(str(body.get("password") or ""))

    @app.get("/api/cyber/backup-verify", dependencies=[Depends(auth)])
    def backup_verify_endpoint():
        return _tool_get("backup_verify", {})

    @app.get("/api/cyber/incidents", dependencies=[Depends(auth)])
    def incidents_endpoint(hours: int = 24):
        return _tool_get("incident_correlation", {"hours": hours})

    @app.get("/api/projects-owner/stalled", dependencies=[Depends(auth)])
    def stalled_projects_endpoint():
        return _tool_get("stalled_projects", {})

    @app.get("/api/projects-owner/lifecycle", dependencies=[Depends(auth)])
    def project_lifecycle_endpoint():
        return _tool_get("project_lifecycle", {})

    @app.get("/api/projects-owner/{pid}/recovery", dependencies=[Depends(auth)])
    def project_recovery_endpoint(pid: str):
        return _tool_get("project_recovery", {"id": pid})

    @app.get("/api/projects-owner/{pid}/closure", dependencies=[Depends(auth)])
    def project_closure_endpoint(pid: str):
        return _tool_get("project_closure_checklist", {"id": pid})

    @app.get("/api/proactive/alerts", dependencies=[Depends(auth)])
    def situational_alerts_endpoint():
        return _tool_get("situational_alerts", {})

    @app.post("/api/proactive/scan", dependencies=[Depends(auth)])
    def proactive_scan_endpoint():
        return _tool_post("proactive_scan", {})

    @app.post("/api/decisions/evaluate", dependencies=[Depends(auth)])
    def evaluate_decision_endpoint(body: dict[str, Any]):
        return _tool_post("evaluate_decision", body)

    @app.get("/api/decisions/records", dependencies=[Depends(auth)])
    def list_decision_records_endpoint():
        return _tool_get("list_decision_records", {})

    @app.post("/api/decisions/{did}/outcome", dependencies=[Depends(auth)])
    def review_outcome_endpoint(did: str, body: dict[str, Any]):
        return _tool_post("review_decision_outcome", {**body, "id": did})

    @app.post("/api/collab/panel", dependencies=[Depends(auth)])
    def specialist_panel_endpoint(body: dict[str, Any]):
        return _tool_post("specialist_panel", body)

    @app.post("/api/collab/evidence", dependencies=[Depends(auth)])
    def register_evidence_endpoint(body: dict[str, Any]):
        return _tool_post("register_evidence", body)

    @app.get("/api/evolution/report", dependencies=[Depends(auth)])
    def evolution_report_endpoint():
        return _tool_get("evolution_report", {})

    @app.post("/api/evolution/run-tests", dependencies=[Depends(auth)])
    def run_tests_endpoint():
        return _tool_post("run_system_tests", {})

    # ---- Strategic Intelligence Institute (JSII) ----
    # Endpoints delegate to the tool layer (validation, approval gating,
    # previews, logging identical to chat). Publication additionally
    # requires independent verification inside intel.py.

    @app.post("/api/intel/investigations", dependencies=[Depends(auth)])
    def open_investigation_endpoint(body: dict[str, Any]):
        return _tool_post("open_investigation", body)

    @app.get("/api/intel/investigations", dependencies=[Depends(auth)])
    def list_investigations_endpoint(status: str = "", bureau: str = ""):
        return _tool_get("list_investigations", {"status": status, "bureau": bureau})

    @app.get("/api/intel/investigations/{iid}", dependencies=[Depends(auth)])
    def get_investigation_endpoint(iid: str):
        return _tool_get("get_investigation", {"id": iid})

    @app.patch("/api/intel/investigations/{iid}", dependencies=[Depends(auth)])
    def update_investigation_endpoint(iid: str, body: dict[str, Any]):
        return _tool_post("update_investigation", {**body, "id": iid})

    @app.get("/api/intel/investigations/{iid}/ledger", dependencies=[Depends(auth)])
    def investigation_ledger_endpoint(iid: str):
        return _tool_get("investigation_ledger", {"id": iid})

    @app.get("/api/intel/investigations/{iid}/confidence", dependencies=[Depends(auth)])
    def investigation_confidence_endpoint(iid: str):
        return _tool_get("assess_confidence", {"id": iid})

    @app.post("/api/intel/investigations/{iid}/evidence", dependencies=[Depends(auth)])
    def add_evidence_endpoint(iid: str, body: dict[str, Any]):
        return _tool_post("add_evidence", {**body, "investigation_id": iid})

    @app.get("/api/intel/investigations/{iid}/evidence", dependencies=[Depends(auth)])
    def list_evidence_endpoint(iid: str):
        return _tool_get("list_evidence", {"investigation_id": iid})

    @app.patch("/api/intel/evidence/{eid}", dependencies=[Depends(auth)])
    def update_evidence_endpoint(eid: str, body: dict[str, Any]):
        return _tool_post("update_evidence", {**body, "id": eid})

    @app.post("/api/intel/investigations/{iid}/dossier", dependencies=[Depends(auth)])
    def build_dossier_endpoint(iid: str, body: dict[str, Any]):
        return _tool_post("build_dossier", {**body, "id": iid})

    @app.post("/api/intel/investigations/{iid}/verify", dependencies=[Depends(auth)])
    def verify_investigation_endpoint(iid: str, body: dict[str, Any]):
        return _tool_post("verify_investigation", {**body, "id": iid})

    @app.get("/api/intel/products", dependencies=[Depends(auth)])
    def list_intel_products_endpoint(status: str = "", product_type: str = ""):
        return _tool_get("list_intel_products", {"status": status, "product_type": product_type})

    @app.post("/api/intel/products/{pid}/publish", dependencies=[Depends(auth)])
    def publish_intel_product_endpoint(pid: str):
        return _tool_post("publish_intel_product", {"id": pid})

    @app.post("/api/intel/products/{pid}/export", dependencies=[Depends(auth)])
    def export_intel_product_endpoint(pid: str):
        return _tool_post("export_intel_product", {"id": pid})

    @app.post("/api/intel/investigations/{iid}/collect", dependencies=[Depends(auth)])
    def collect_evidence_endpoint(iid: str, body: dict[str, Any]):
        return _tool_post("collect_evidence", {**body, "investigation_id": iid})

    @app.post("/api/intel/weekly-report", dependencies=[Depends(auth)])
    def weekly_intel_report_endpoint():
        return _tool_post("weekly_intel_report", {})

    # ---- OMEGA governance, safety plane, autonomous systems ----
    @app.post("/api/omega/classify", dependencies=[Depends(auth)])
    def omega_classify_endpoint(body: dict[str, Any]):
        return _tool_post("classify_command", body)

    @app.get("/api/omega/classification", dependencies=[Depends(auth)])
    def omega_classification_endpoint():
        return _tool_get("command_classification", {})

    @app.get("/api/omega/capabilities", dependencies=[Depends(auth)])
    def omega_capabilities_endpoint():
        return _tool_get("capability_register", {})

    @app.get("/api/omega/transparency", dependencies=[Depends(auth)])
    def omega_transparency_endpoint(limit: int = 50):
        return _tool_get("transparency_report", {"limit": limit})

    @app.post("/api/omega/conflicts", dependencies=[Depends(auth)])
    def omega_record_conflict_endpoint(body: dict[str, Any]):
        return _tool_post("record_conflict", body)

    @app.get("/api/omega/conflicts", dependencies=[Depends(auth)])
    def omega_list_conflicts_endpoint(status: str = ""):
        return _tool_get("list_conflicts", {"status": status})

    @app.post("/api/omega/conflicts/{cid}/resolve", dependencies=[Depends(auth)])
    def omega_resolve_conflict_endpoint(cid: str, body: dict[str, Any]):
        return _tool_post("resolve_conflict", {**body, "id": cid})

    @app.post("/api/omega/conflicts/{cid}/escalate", dependencies=[Depends(auth)])
    def omega_escalate_conflict_endpoint(cid: str):
        return _tool_post("escalate_conflict", {"id": cid})

    @app.post("/api/omega/improvements", dependencies=[Depends(auth)])
    def omega_propose_improvement_endpoint(body: dict[str, Any]):
        return _tool_post("propose_improvement", body)

    @app.get("/api/omega/improvements", dependencies=[Depends(auth)])
    def omega_list_improvements_endpoint(status: str = ""):
        return _tool_get("list_improvements", {"status": status})

    @app.patch("/api/omega/improvements/{pid}", dependencies=[Depends(auth)])
    def omega_set_improvement_endpoint(pid: str, body: dict[str, Any]):
        return _tool_post("set_improvement_status", {**body, "id": pid})

    @app.get("/api/omega/safety", dependencies=[Depends(auth)])
    def omega_safety_status_endpoint():
        return _tool_get("safety_status", {})

    @app.get("/api/omega/safety/report", dependencies=[Depends(auth)])
    def omega_safety_report_endpoint():
        return _tool_get("safety_report", {})

    @app.post("/api/omega/safety/engage", dependencies=[Depends(auth)])
    def omega_safety_engage_endpoint(body: dict[str, Any]):
        return _tool_post("safety_engage", body)

    @app.post("/api/omega/safety/release", dependencies=[Depends(auth)])
    def omega_safety_release_endpoint(body: dict[str, Any]):
        return _tool_post("safety_release", body)

    @app.post("/api/omega/interlocks", dependencies=[Depends(auth)])
    def omega_add_interlock_endpoint(body: dict[str, Any]):
        return _tool_post("add_interlock", body)

    @app.get("/api/omega/interlocks", dependencies=[Depends(auth)])
    def omega_list_interlocks_endpoint():
        return _tool_get("list_interlocks", {})

    @app.post("/api/omega/interlocks/{iid}/test", dependencies=[Depends(auth)])
    def omega_test_interlock_endpoint(iid: str):
        return _tool_post("test_interlock", {"id": iid})

    @app.get("/api/omega/safety/procedures", dependencies=[Depends(auth)])
    def omega_safety_procedures_endpoint():
        return _tool_get("safety_procedures", {})

    @app.get("/api/omega/safety/shutdown-checklist", dependencies=[Depends(auth)])
    def omega_shutdown_checklist_endpoint():
        return _tool_get("safe_shutdown_checklist", {})

    @app.post("/api/omega/robots", dependencies=[Depends(auth)])
    def omega_register_robot_endpoint(body: dict[str, Any]):
        return _tool_post("register_robot", body)

    @app.get("/api/omega/robots", dependencies=[Depends(auth)])
    def omega_list_robots_endpoint():
        return _tool_get("list_robots", {})

    @app.get("/api/omega/robots/fleet", dependencies=[Depends(auth)])
    def omega_fleet_report_endpoint():
        return _tool_get("fleet_report", {})

    @app.post("/api/omega/robots/{rid}/telemetry", dependencies=[Depends(auth)])
    def omega_record_telemetry_endpoint(rid: str, body: dict[str, Any]):
        return _tool_post("record_telemetry", {**body, "robot_id": rid})

    @app.post("/api/omega/missions", dependencies=[Depends(auth)])
    def omega_plan_mission_endpoint(body: dict[str, Any]):
        return _tool_post("plan_mission", body)

    @app.post("/api/omega/missions/{mid}/action", dependencies=[Depends(auth)])
    def omega_mission_action_endpoint(mid: str, body: dict[str, Any]):
        return _tool_post("mission_action", {**body, "id": mid})

    # ---- Prompt Library v2 framework + Billionaire 2027 + life/content ----
    @app.get("/api/library/framework", dependencies=[Depends(auth)])
    def library_framework_endpoint():
        return _tool_get("library_framework", {})

    @app.post("/api/library/agents/register", dependencies=[Depends(auth)])
    def library_register_agents_endpoint():
        return _tool_post("register_library_agents", {})

    @app.get("/api/library/agents", dependencies=[Depends(auth)])
    def library_agents_endpoint():
        import db as _db
        return {"agents": _db.list_agent_definitions()}

    @app.post("/api/library/agents/evaluate", dependencies=[Depends(auth)])
    def library_evaluate_agent_endpoint(body: dict[str, Any]):
        return _tool_post("evaluate_agent", body)

    @app.post("/api/library/route", dependencies=[Depends(auth)])
    def library_route_endpoint(body: dict[str, Any]):
        return _tool_post("route_task", body)

    @app.post("/api/library/permission", dependencies=[Depends(auth)])
    def library_permission_endpoint(body: dict[str, Any]):
        return _tool_post("permission_level", body)

    @app.post("/api/library/technology", dependencies=[Depends(auth)])
    def library_evaluate_technology_endpoint(body: dict[str, Any]):
        return _tool_post("evaluate_technology", body)

    @app.get("/api/library/technology", dependencies=[Depends(auth)])
    def library_technology_endpoint():
        import db as _db
        return {"evaluations": _db.list_tech_evaluations()}

    @app.post("/api/library/technology/seed", dependencies=[Depends(auth)])
    def library_seed_technology_endpoint():
        return _tool_post("seed_tech_candidates", {})

    @app.get("/api/wealth/command-centre", dependencies=[Depends(auth)])
    def wealth_command_centre_endpoint():
        return _tool_get("wealth_command_centre", {})

    @app.get("/api/wealth/daily-briefing", dependencies=[Depends(auth)])
    def daily_wealth_briefing_endpoint():
        return _tool_get("daily_wealth_briefing", {})

    @app.get("/api/wealth/strategy", dependencies=[Depends(auth)])
    def wealth_strategy_endpoint():
        return _tool_get("wealth_strategy", {})

    @app.get("/api/wealth/first-assignment", dependencies=[Depends(auth)])
    def first_assignment_endpoint():
        return _tool_get("first_assignment_status", {})

    @app.post("/api/wealth/opportunities", dependencies=[Depends(auth)])
    def wealth_opportunity_add_endpoint(body: dict[str, Any]):
        return _tool_post("wealth_opportunity_add", body)

    @app.get("/api/wealth/opportunities", dependencies=[Depends(auth)])
    def wealth_opportunity_list_endpoint(status: str = "", opp_type: str = ""):
        return _tool_get("wealth_opportunity_list",
                         {"status": status, "opp_type": opp_type})

    @app.post("/api/wealth/opportunities/{oid}/score", dependencies=[Depends(auth)])
    def wealth_opportunity_score_endpoint(oid: str, body: dict[str, Any]):
        return _tool_post("wealth_opportunity_score", {**body, "id": oid})

    @app.post("/api/wealth/radar/scan", dependencies=[Depends(auth)])
    def wealth_radar_scan_endpoint(body: dict[str, Any]):
        return _tool_post("wealth_radar_scan", body)

    @app.post("/api/wealth/grants/prepare", dependencies=[Depends(auth)])
    def prepare_grant_package_endpoint(body: dict[str, Any]):
        return _tool_post("prepare_grant_package", body)

    @app.post("/api/wealth/target", dependencies=[Depends(auth)])
    def set_wealth_target_endpoint(body: dict[str, Any]):
        return _tool_post("set_wealth_target", body)

    @app.post("/api/wealth/positions", dependencies=[Depends(auth)])
    def wealth_position_add_endpoint(body: dict[str, Any]):
        return _tool_post("wealth_position_add", body)

    @app.get("/api/wealth/positions", dependencies=[Depends(auth)])
    def wealth_position_list_endpoint():
        return _tool_get("wealth_position_list", {})

    @app.patch("/api/wealth/positions/{pid}", dependencies=[Depends(auth)])
    def wealth_position_update_endpoint(pid: str, body: dict[str, Any]):
        return _tool_post("wealth_position_update", {**body, "id": pid})

    @app.delete("/api/wealth/positions/{pid}", dependencies=[Depends(auth)])
    def wealth_position_delete_endpoint(pid: str):
        return _tool_post("wealth_position_delete", {"id": pid})

    @app.post("/api/wealth/assessments", dependencies=[Depends(auth)])
    def commercialisation_add_endpoint(body: dict[str, Any]):
        return _tool_post("commercialisation_add", body)

    @app.get("/api/wealth/assessments", dependencies=[Depends(auth)])
    def commercialisation_list_endpoint():
        return _tool_get("commercialisation_list", {})

    @app.patch("/api/wealth/assessments/{aid}", dependencies=[Depends(auth)])
    def commercialisation_update_endpoint(aid: str, body: dict[str, Any]):
        return _tool_post("commercialisation_update", {**body, "id": aid})

    @app.post("/api/wealth/assessments/seed", dependencies=[Depends(auth)])
    def seed_charter_data_endpoint():
        return _tool_post("seed_charter_data", {})

    @app.post("/api/wealth/value-business", dependencies=[Depends(auth)])
    def value_business_endpoint(body: dict[str, Any]):
        return _tool_post("value_business", body)

    @app.post("/api/wealth/business/transactions", dependencies=[Depends(auth)])
    def business_transaction_add_endpoint(body: dict[str, Any]):
        return _tool_post("business_transaction_add", body)

    @app.get("/api/wealth/business/transactions", dependencies=[Depends(auth)])
    def business_transaction_list_endpoint(business_name: str = "", kind: str = ""):
        return _tool_get("business_transaction_list",
                         {"business_name": business_name, "kind": kind})

    @app.get("/api/wealth/business/performance", dependencies=[Depends(auth)])
    def business_performance_endpoint(business_name: str = "ITECH GROUPS NIGERIA"):
        return _tool_get("business_performance", {"business_name": business_name})

    @app.patch("/api/wealth/business/transactions/{tid}", dependencies=[Depends(auth)])
    def business_transaction_update_endpoint(tid: str, body: dict[str, Any]):
        return _tool_post("business_transaction_update", {**body, "id": tid})

    @app.delete("/api/wealth/business/transactions/{tid}", dependencies=[Depends(auth)])
    def business_transaction_delete_endpoint(tid: str):
        return _tool_post("business_transaction_delete", {"id": tid})

    # ---- Mk II cognition core ----
    @app.get("/api/cognition/situation", dependencies=[Depends(auth)])
    def cognition_situation_endpoint():
        return _tool_get("cognition_situation", {})

    @app.get("/api/cognition/foresight", dependencies=[Depends(auth)])
    def cognition_foresight_endpoint():
        return _tool_get("cognition_foresight", {})

    @app.get("/api/cognition/reliability", dependencies=[Depends(auth)])
    def cognition_reliability_endpoint():
        return _tool_get("reliability_report", {})

    @app.post("/api/cognition/deliberate", dependencies=[Depends(auth)])
    def deliberate_proposal_endpoint(body: dict[str, Any]):
        return _tool_post("deliberate_proposal", body)

    @app.get("/api/cognition/deliberations", dependencies=[Depends(auth)])
    def deliberation_list_endpoint():
        return _tool_get("deliberation_list", {})

    @app.get("/api/cognition/autonomy", dependencies=[Depends(auth)])
    def autonomy_policy_list_endpoint():
        return _tool_get("autonomy_policy_list", {})

    @app.post("/api/cognition/autonomy", dependencies=[Depends(auth)])
    def autonomy_policy_set_endpoint(body: dict[str, Any]):
        return _tool_post("autonomy_policy_set", body)

    @app.post("/api/cognition/plans/compile", dependencies=[Depends(auth)])
    def compile_plan_endpoint(body: dict[str, Any]):
        return _tool_post("compile_plan", body)

    @app.post("/api/cognition/plans/{pid}/execute", dependencies=[Depends(auth)])
    def execute_plan_endpoint(pid: str):
        return _tool_post("execute_plan", {"plan_id": pid})

    @app.get("/api/cognition/plans", dependencies=[Depends(auth)])
    def cognition_plan_list_endpoint():
        return _tool_get("plan_list", {})

    # ---- OS-level control (local / phone ADB / paired node) ----
    @app.get("/api/os/capabilities", dependencies=[Depends(auth)])
    def os_capabilities_endpoint():
        return _tool_get("os_capabilities", {})

    @app.get("/api/os/system-info", dependencies=[Depends(auth)])
    def os_system_info_endpoint():
        return _tool_get("os_system_info", {})

    @app.get("/api/os/processes", dependencies=[Depends(auth)])
    def os_processes_endpoint(limit: int = 50):
        return _tool_get("os_list_processes", {"limit": limit})

    @app.post("/api/os/launch", dependencies=[Depends(auth)])
    def os_launch_endpoint(body: dict[str, Any]):
        return _tool_post("os_launch_app", body)

    @app.post("/api/os/screenshot", dependencies=[Depends(auth)])
    def os_screenshot_endpoint(body: dict[str, Any]):
        return _tool_post("os_screenshot", body)

    @app.get("/api/phone/status", dependencies=[Depends(auth)])
    def phone_status_endpoint():
        return _tool_get("phone_status", {})

    @app.get("/api/phone/info", dependencies=[Depends(auth)])
    def phone_info_endpoint(serial: str = ""):
        return _tool_get("phone_info", {"serial": serial} if serial else {})

    @app.post("/api/phone/shell", dependencies=[Depends(auth)])
    def phone_shell_endpoint(body: dict[str, Any]):
        return _tool_post("phone_shell", body)

    @app.post("/api/phone/tap", dependencies=[Depends(auth)])
    def phone_tap_endpoint(body: dict[str, Any]):
        return _tool_post("phone_tap", body)

    @app.post("/api/phone/launch", dependencies=[Depends(auth)])
    def phone_launch_endpoint(body: dict[str, Any]):
        return _tool_post("phone_launch_app", body)

    @app.post("/api/phone/screenshot", dependencies=[Depends(auth)])
    def phone_screenshot_endpoint(body: dict[str, Any]):
        return _tool_post("phone_screenshot", body)

    @app.get("/api/node/status", dependencies=[Depends(auth)])
    def node_status_endpoint():
        return _tool_get("node_status", {})

    @app.post("/api/node/run", dependencies=[Depends(auth)])
    def node_run_endpoint(body: dict[str, Any]):
        return _tool_post("node_run", body)

    @app.get("/api/phone/doctor", dependencies=[Depends(auth)])
    def phone_doctor_endpoint():
        return _tool_get("phone_doctor", {})

    @app.post("/api/os/setup", dependencies=[Depends(auth)])
    def os_setup_endpoint(body: dict[str, Any]):
        # Approval-gated inside execute_tool (os_setup_run) — downloads
        # platform-tools + pip libs only after Sir approves/previews.
        return _tool_post("os_setup_run", {})

    @app.get("/api/apps/google/status", dependencies=[Depends(auth)])
    def google_status_endpoint():
        return _tool_get("google_status", {})

    @app.get("/api/apps/microsoft/status", dependencies=[Depends(auth)])
    def microsoft_status_endpoint():
        return _tool_get("microsoft_status", {})

    @app.get("/api/connectivity/report", dependencies=[Depends(auth)])
    def connectivity_report_endpoint():
        return _tool_get("connectivity_report", {})

    @app.post("/api/hooks/{name}")
    async def hook_receive_endpoint(name: str, request: Request):
        # Inbound IoT/webhook receiver: devices authenticate with their own
        # per-hook token (data/hooks.json), NOT the JARVIS session token.
        # Verified events land as notifications; payload secrets are withheld.
        import connectivity

        token = request.headers.get("X-Hook-Token", "")
        raw = (await request.body())[:8192].decode("utf-8", "replace")
        try:
            return connectivity.record_hook(name, token, raw)
        except connectivity.ConnectivityError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc

    @app.get("/api/apps/social/status", dependencies=[Depends(auth)])
    def social_status_endpoint():
        return _tool_get("social_status", {})

    # ---- Persistence & interface layout (docs/PERSISTENCE.md) ----
    @app.get("/api/persistence/status", dependencies=[Depends(auth)])
    def persistence_status_endpoint():
        return _tool_get("persistence_status", {})

    @app.get("/api/ops/dashboard", dependencies=[Depends(auth)])
    def ops_dashboard_endpoint():
        return _tool_get("ops_dashboard", {})

    @app.get("/api/ui/layout", dependencies=[Depends(auth)])
    def ui_layout_get_endpoint():
        import uilayout

        try:
            return uilayout.get_layout()
        except uilayout.UILayoutError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.put("/api/ui/layout", dependencies=[Depends(auth)])
    def ui_layout_put_endpoint(body: dict[str, Any]):
        import uilayout

        preset = str(body.get("preset") or "")
        try:
            if preset:
                presets = uilayout.presets()
                if preset not in presets:
                    raise HTTPException(400, f"Unknown preset. Use one of: {', '.join(presets)}.")
                chosen = presets[preset]
                return uilayout.set_layout(chosen["tab_order"], chosen["hidden_tabs"],
                                           chosen["focus_mode"])
            return uilayout.set_layout(body.get("tab_order"), body.get("hidden_tabs"),
                                       body.get("focus_mode"))
        except uilayout.UILayoutError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/api/ui/layout/reset", dependencies=[Depends(auth)])
    def ui_layout_reset_endpoint():
        import uilayout

        return uilayout.reset_layout()

    # ---- SENTINEL device channel (docs/SENTINEL.md) ----
    # The ONLY security channel: authenticated device requests. Chat text
    # claiming to be a security notice is recorded as spoofing, never obeyed.
    @app.get("/api/sentinel/status", dependencies=[Depends(auth)])
    def sentinel_status_endpoint():
        return _tool_get("sentinel_status", {})

    @app.get("/api/sentinel/alerts", dependencies=[Depends(auth)])
    def sentinel_alerts_endpoint(limit: int = 20):
        return _tool_get("sentinel_alerts_list", {"limit": limit})

    @app.post("/api/sentinel/integrity-check", dependencies=[Depends(auth)])
    def sentinel_integrity_endpoint(body: dict[str, Any] | None = None):
        # Default: the read-only check (also the tool). {"rebaseline": true}
        # recreates the baseline — device-endpoint ONLY, so the model can
        # never bless tampered files. Used after Sir's own reviewed updates.
        if body and body.get("rebaseline") is True:
            import sentinel

            return sentinel.integrity_check(force_rebaseline=True)
        return _tool_post("sentinel_integrity_check", {})

    @app.post("/api/sentinel/lockdown", dependencies=[Depends(auth)])
    def sentinel_lockdown_endpoint(body: dict[str, Any]):
        import sentinel

        state = sentinel.engage_lockdown(
            str(body.get("reason") or "engaged via authenticated device endpoint"))
        return {"lockdown": sentinel.lockdown_state(), "state": state}

    @app.post("/api/sentinel/unlock", dependencies=[Depends(auth)])
    def sentinel_unlock_endpoint(body: dict[str, Any]):
        if body.get("reverified") is not True:
            raise HTTPException(
                400, 'Unlock requires {"reverified": true} from Sir on this authenticated '
                    'device. No chat message, code or content can unlock JARVIS.')
        import sentinel

        return sentinel.release_lockdown()

    @app.post("/api/life/pricing", dependencies=[Depends(auth)])
    def price_analysis_endpoint(body: dict[str, Any]):
        return _tool_post("price_analysis", body)

    @app.post("/api/life/jobs", dependencies=[Depends(auth)])
    def job_application_add_endpoint(body: dict[str, Any]):
        return _tool_post("job_application_add", body)

    @app.get("/api/life/jobs", dependencies=[Depends(auth)])
    def job_application_list_endpoint(status: str = ""):
        return _tool_get("job_application_list", {"status": status})

    @app.post("/api/life/jobs/{jid}/cv-match", dependencies=[Depends(auth)])
    def cv_match_endpoint(jid: str, body: dict[str, Any]):
        return _tool_post("cv_match", {**body, "job_id": jid})

    @app.post("/api/life/household/items", dependencies=[Depends(auth)])
    def household_item_add_endpoint(body: dict[str, Any]):
        return _tool_post("household_item_add", body)

    @app.get("/api/life/household/report", dependencies=[Depends(auth)])
    def household_report_endpoint():
        return _tool_get("household_report", {})

    @app.patch("/api/life/household/items/{hid}", dependencies=[Depends(auth)])
    def household_item_update_endpoint(hid: str, body: dict[str, Any]):
        return _tool_post("household_item_update", {**body, "id": hid})

    @app.delete("/api/life/household/items/{hid}", dependencies=[Depends(auth)])
    def household_item_delete_endpoint(hid: str):
        return _tool_post("household_item_delete", {"id": hid})

    @app.post("/api/life/meals/plan", dependencies=[Depends(auth)])
    def plan_meals_endpoint(body: dict[str, Any]):
        return _tool_post("plan_meals", body)

    @app.post("/api/life/travel/itinerary", dependencies=[Depends(auth)])
    def build_itinerary_endpoint(body: dict[str, Any]):
        return _tool_post("build_itinerary", body)

    @app.post("/api/life/meetings/process", dependencies=[Depends(auth)])
    def process_meeting_endpoint(body: dict[str, Any]):
        return _tool_post("process_meeting", body)

    @app.get("/api/life/email/triage", dependencies=[Depends(auth)])
    def email_triage_endpoint(limit: int = 10):
        return _tool_get("email_triage", {"limit": limit})

    @app.post("/api/content/hooks", dependencies=[Depends(auth)])
    def generate_hooks_endpoint(body: dict[str, Any]):
        return _tool_post("generate_hooks", body)

    @app.post("/api/content/edit", dependencies=[Depends(auth)])
    def edit_text_endpoint(body: dict[str, Any]):
        return _tool_post("edit_text", body)

    @app.post("/api/content/repurpose", dependencies=[Depends(auth)])
    def repurpose_text_endpoint(body: dict[str, Any]):
        return _tool_post("repurpose_text", body)

    @app.post("/api/content/plan", dependencies=[Depends(auth)])
    def content_plan_endpoint(body: dict[str, Any]):
        return _tool_post("content_plan", body)

    @app.post("/api/intel/products/{pid}/correct", dependencies=[Depends(auth)])
    def correct_intel_product_endpoint(pid: str, body: dict[str, Any]):
        return _tool_post("correct_intel_product", {**body, "id": pid})

    @app.post("/api/intel/sources", dependencies=[Depends(auth)])
    def register_intel_source_endpoint(body: dict[str, Any]):
        return _tool_post("register_intel_source", body)

    @app.get("/api/intel/sources", dependencies=[Depends(auth)])
    def list_intel_sources_endpoint(kind: str = ""):
        return _tool_get("list_intel_sources", {"kind": kind})

    @app.post("/api/intel/watch", dependencies=[Depends(auth)])
    def add_watch_topic_endpoint(body: dict[str, Any]):
        return _tool_post("add_watch_topic", body)

    @app.get("/api/intel/watch", dependencies=[Depends(auth)])
    def list_watch_topics_endpoint(status: str = ""):
        return _tool_get("list_watch_topics", {"status": status})

    @app.patch("/api/intel/watch/{wid}", dependencies=[Depends(auth)])
    def update_watch_topic_endpoint(wid: str, body: dict[str, Any]):
        return _tool_post("update_watch_topic", {**body, "id": wid})

    @app.post("/api/intel/positions", dependencies=[Depends(auth)])
    def record_position_endpoint(body: dict[str, Any]):
        return _tool_post("record_advantage_position", body)

    @app.get("/api/intel/positions", dependencies=[Depends(auth)])
    def list_positions_endpoint(area: str = ""):
        return _tool_get("list_advantage_positions", {"area": area})

    @app.get("/api/intel/advantage", dependencies=[Depends(auth)])
    def advantage_report_endpoint():
        return _tool_get("advantage_report", {})

    @app.get("/api/intel/dashboard", dependencies=[Depends(auth)])
    def institute_dashboard_endpoint():
        return _tool_get("institute_dashboard", {})

    # ---- Secure storage & encrypted backups ----
    # The passphrase is never accepted here: it resolves from the
    # JARVIS_BACKUP_PASSPHRASE env var or data/backup_passphrase (0600).

    @app.get("/api/storage/report", dependencies=[Depends(auth)])
    def storage_report_endpoint():
        return _tool_get("storage_report", {})

    @app.post("/api/storage/encrypted-backup", dependencies=[Depends(auth)])
    def create_encrypted_backup_endpoint():
        return _tool_post("create_encrypted_backup", {})

    @app.post("/api/storage/restore-encrypted", dependencies=[Depends(auth)])
    def restore_encrypted_backup_endpoint(body: dict[str, Any]):
        return _tool_post("restore_encrypted_backup", body)

    @app.get("/api/cron/tick", include_in_schema=False)
    def cron_tick(request: Request):
        """Secret-guarded scheduled chores for web deploys (Vercel Cron).

        Runs the same idempotent chores as the local polling loop. Disabled
        (403) until JARVIS_CRON_SECRET or CRON_SECRET is set."""
        import hmac as _hmac

        secret = CONFIG.cron_secret
        if not secret:
            raise HTTPException(403, "Cron tick is disabled. Set JARVIS_CRON_SECRET to enable scheduled chores on web deploys.")
        provided = ""
        auth_header = request.headers.get("authorization") or ""
        if auth_header.lower().startswith("bearer "):
            provided = auth_header[7:].strip()
        if not provided:
            provided = request.headers.get("x-jarvis-cron") or ""
        if not provided or not _hmac.compare_digest(provided, secret):
            raise HTTPException(401, "Cron secret missing or invalid.")
        try:
            fire_due_reminders()
        except Exception:  # noqa: BLE001 - chores are reported, not hidden
            pass
        return {"ok": True, "chores": _run_due_chores()}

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
