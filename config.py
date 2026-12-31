"""Configuration loaded from environment / .env. No secrets are ever stored in the database."""

from __future__ import annotations

import os
import secrets
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")

LAGOS_TZ = "Africa/Lagos"


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _path(name: str, default: str) -> Path:
    """Resolve relative data paths from the project, not the caller's cwd."""
    value = Path(_env(name, default)).expanduser()
    if not value.is_absolute():
        value = ROOT / value
    return value.resolve()


def _bool(name: str, default: bool = False) -> bool:
    raw = _env(name).lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "on"}


def _optional_path(name: str) -> Path | None:
    raw = _env(name)
    if not raw:
        return None
    value = Path(raw).expanduser()
    if not value.is_absolute():
        value = ROOT / value
    return value.resolve()


DEFAULT_NEWS_FEEDS = [
    "http://feeds.bbci.co.uk/news/world/rss.xml",
    "https://www.aljazeera.com/xml/rss/all.xml",
    "https://www.premiumtimesng.com/feed",
    "https://www.theguardian.com/world/rss",
]


@dataclass
class Config:
    mode: str = field(default_factory=lambda: _env("JARVIS_MODE", "local").lower())
    data_dir: Path = field(default_factory=lambda: _path("JARVIS_DATA_DIR", "./data"))
    approved_dirs: list[Path] = field(default_factory=list)
    session_token: str = ""
    allowed_origins: list[str] = field(default_factory=list)
    ollama_url: str = field(default_factory=lambda: _env("JARVIS_OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/"))
    model: str = field(default_factory=lambda: _env("JARVIS_MODEL", "llama3.1:8b-instruct-q4_K_M"))
    llm_base_url: str = field(default_factory=lambda: _env("JARVIS_LLM_BASE_URL").rstrip("/"))
    llm_api_key: str = field(default_factory=lambda: _env("JARVIS_LLM_API_KEY"))
    llm_model: str = field(default_factory=lambda: _env("JARVIS_LLM_MODEL"))
    searxng_url: str = field(default_factory=lambda: _env("JARVIS_SEARXNG_URL").rstrip("/"))
    brave_api_key: str = field(default_factory=lambda: _env("BRAVE_SEARCH_API_KEY"))
    request_timeout: float = 25.0

    # Calendar (V2): a private Google Calendar ICS feed URL, a local .ics
    # export, or a Google OAuth access token for the Calendar API.
    calendar_ics_url: str = field(default_factory=lambda: _env("JARVIS_CALENDAR_ICS_URL").rstrip("/"))
    calendar_ics_file: Path | None = field(default_factory=lambda: _optional_path("JARVIS_CALENDAR_ICS_FILE"))
    google_access_token: str = field(default_factory=lambda: _env("GOOGLE_ACCESS_TOKEN"))
    google_calendar_id: str = field(default_factory=lambda: _env("JARVIS_GOOGLE_CALENDAR_ID", "primary"))

    # Email (V2 read/draft, V3 send): Gmail API with GOOGLE_ACCESS_TOKEN, or
    # any IMAP mailbox for reading plus SMTP for sending. Stdlib only.
    email_provider: str = field(default_factory=lambda: _env("JARVIS_EMAIL_PROVIDER", "auto").lower())
    imap_host: str = field(default_factory=lambda: _env("JARVIS_IMAP_HOST").rstrip("/"))
    imap_port: int = field(default_factory=lambda: int(_env("JARVIS_IMAP_PORT", "993") or "993"))
    imap_user: str = field(default_factory=lambda: _env("JARVIS_IMAP_USER"))
    imap_password: str = field(default_factory=lambda: _env("JARVIS_IMAP_PASSWORD"))
    imap_mailbox: str = field(default_factory=lambda: _env("JARVIS_IMAP_MAILBOX", "INBOX"))
    smtp_host: str = field(default_factory=lambda: _env("JARVIS_SMTP_HOST").rstrip("/"))
    smtp_port: int = field(default_factory=lambda: int(_env("JARVIS_SMTP_PORT", "587") or "587"))
    smtp_user: str = field(default_factory=lambda: _env("JARVIS_SMTP_USER"))
    smtp_password: str = field(default_factory=lambda: _env("JARVIS_SMTP_PASSWORD"))
    smtp_from: str = field(default_factory=lambda: _env("JARVIS_SMTP_FROM"))

    # Daily briefing (V3): Lagos wall-clock time for the once-a-day prompt.
    briefing_time: str = field(default_factory=lambda: _env("JARVIS_BRIEFING_TIME", "07:00"))

    # Embeddings for semantic memory recall. Ollama: /api/embed with this
    # model (pull it once: ollama pull nomic-embed-text). OpenAI-compatible:
    # /embeddings with this model on the configured gateway.
    embed_model: str = field(default_factory=lambda: _env("JARVIS_EMBED_MODEL", "nomic-embed-text"))

    # MCP client bridge: JSON file (default data/mcp_servers.json, gitignored)
    # or inline JARVIS_MCP_SERVERS JSON. Each entry: {name, command, args, env}.
    mcp_servers_file: Path = field(default_factory=lambda: _path("JARVIS_MCP_SERVERS_FILE", "./data/mcp_servers.json"))

    # Server wake word (openWakeWord model name, default "hey_jarvis_v0.1").
    wakeword_model: str = field(default_factory=lambda: _env("JARVIS_WAKEWORD_MODEL", "hey_jarvis_v0.1"))

    # Home Assistant (physical-environment department): local REST API with a
    # long-lived access token created in Home Assistant itself. Stdlib HTTP
    # only; service calls always pass through JARVIS approval first.
    homeassistant_url: str = field(default_factory=lambda: _env("JARVIS_HOMEASSISTANT_URL").rstrip("/"))
    homeassistant_token: str = field(default_factory=lambda: _env("JARVIS_HOMEASSISTANT_TOKEN"))

    # Breaking-news monitor: public RSS/Atom feeds polled on a schedule.
    # Sir can override with JARVIS_NEWS_FEEDS (comma-separated URLs) or turn
    # polling off with JARVIS_NEWS_ENABLED=0. Feeds are fetched through the
    # SSRF guard, so loopback/private hosts are refused.
    news_enabled: bool = field(default_factory=lambda: _env("JARVIS_NEWS_ENABLED", "1") not in {"0", "false", "no", "off"})
    news_poll_minutes: int = field(default_factory=lambda: int(_env("JARVIS_NEWS_POLL_MINUTES", "15") or "15"))
    news_feeds: list[str] = field(default_factory=list)

    # Auth throttling: after this many presented-but-invalid tokens from one
    # client in the lockout window, further attempts get HTTP 429 until the
    # window passes. Successful logins clear the counter.
    auth_max_failures: int = field(default_factory=lambda: int(_env("JARVIS_AUTH_MAX_FAILURES", "5") or "5"))
    auth_lockout_seconds: int = field(default_factory=lambda: int(_env("JARVIS_AUTH_LOCKOUT_SECONDS", "60") or "60"))

    # Shared secret for the scheduled cron tick (Vercel Cron on web deploys).
    # Falls back to Vercel's built-in CRON_SECRET. Empty = cron tick disabled.
    cron_secret: str = field(default_factory=lambda: _env("JARVIS_CRON_SECRET") or _env("CRON_SECRET"))

    # Optional Playwright browser automation. The Python package alone is not
    # enough: a Chromium build must also be installed (playwright install).
    browser_headless: bool = field(default_factory=lambda: _env("JARVIS_BROWSER_HEADLESS", "1") not in {"0", "false", "no", "off"})

    # Voice (V2/M4): server adapters are optional; the browser Speech APIs
    # work with zero configuration in Chromium browsers.
    voice_language: str = field(default_factory=lambda: _env("JARVIS_VOICE_LANGUAGE", "en"))
    whisper_model: str = field(default_factory=lambda: _env("JARVIS_WHISPER_MODEL", "base"))
    piper_binary: str = field(default_factory=lambda: _env("JARVIS_PIPER_BINARY"))
    piper_voice: Path | None = field(default_factory=lambda: _optional_path("JARVIS_PIPER_VOICE"))

    def __post_init__(self) -> None:
        raw_approved = _env("JARVIS_APPROVED_DIRS", "./approved")
        self.approved_dirs = []
        for value in raw_approved.split(","):
            if not value.strip():
                continue
            path = Path(value.strip()).expanduser()
            if not path.is_absolute():
                path = ROOT / path
            self.approved_dirs.append(path.resolve())
        for folder in [self.data_dir, *self.approved_dirs]:
            try:
                folder.mkdir(parents=True, exist_ok=True)
            except OSError:
                # On serverless deployments the filesystem may be read-only;
                # the caller should point JARVIS_DATA_DIR at /tmp.
                pass
        self.allowed_origins = [o.strip().rstrip("/") for o in _env("JARVIS_ALLOWED_ORIGINS").split(",") if o.strip()]
        raw_feeds = _env("JARVIS_NEWS_FEEDS")
        if raw_feeds:
            self.news_feeds = [f.strip() for f in raw_feeds.split(",") if f.strip()]
        else:
            self.news_feeds = list(DEFAULT_NEWS_FEEDS)
        env_token = _env("JARVIS_SESSION_TOKEN")
        if env_token:
            self.session_token = env_token
        elif self.mode == "cloud":
            # Cloud mode never auto-issues a token to the browser.
            self.session_token = secrets.token_urlsafe(32)
        else:
            token_file = self.data_dir / "session_token"
            try:
                if token_file.exists():
                    self.session_token = token_file.read_text(encoding="utf-8").strip()
                if not self.session_token:
                    self.session_token = secrets.token_urlsafe(24)
                    token_file.write_text(self.session_token, encoding="utf-8")
                    try:
                        os.chmod(token_file, 0o600)
                    except OSError:
                        pass
            except OSError:
                self.session_token = secrets.token_urlsafe(24)
        try:
            os.chmod(self.data_dir, 0o700)
        except OSError:
            pass

    @property
    def db_path(self) -> Path:
        return self.data_dir / "jarvis.db"

    @property
    def local_bootstrap_allowed(self) -> bool:
        return self.mode != "cloud" and not _env("JARVIS_SESSION_TOKEN")

    @property
    def active_model(self) -> str:
        if self.llm_base_url:
            # OpenAI-compatible gateways such as FreeLLMAPI route the virtual
            # "auto" model across providers; an unset model must not send the
            # local Ollama model name to a router that does not know it.
            return self.llm_model or "auto"
        return self.llm_model or self.model

    @property
    def llm_provider(self) -> str:
        return "openai-compatible" if self.llm_base_url else "ollama"

    @property
    def search_configured(self) -> bool:
        return bool(self.searxng_url or self.brave_api_key)

    @property
    def calendar_configured(self) -> bool:
        return bool(self.calendar_ics_url or self.calendar_ics_file or self.google_access_token)

    @property
    def calendar_source(self) -> str:
        if self.calendar_ics_file:
            return "ics-file"
        if self.calendar_ics_url:
            return "ics-url"
        if self.google_access_token:
            return "google-calendar-api"
        return "not-configured"

    @property
    def email_read_configured(self) -> bool:
        return bool(self.google_access_token or (self.imap_host and self.imap_user))

    @property
    def email_send_configured(self) -> bool:
        return bool(self.google_access_token or self.smtp_host)

    @property
    def email_provider_active(self) -> str:
        if self.email_provider == "gmail" and self.google_access_token:
            return "gmail-api"
        if self.email_provider == "imap-smtp" and self.smtp_host:
            return "smtp"
        if self.google_access_token and self.email_provider == "auto":
            return "gmail-api"
        if self.smtp_host:
            return "smtp"
        return "not-configured"

    @property
    def homeassistant_configured(self) -> bool:
        return bool(self.homeassistant_url and self.homeassistant_token)

    @property
    def news_configured(self) -> bool:
        return self.news_enabled and bool(self.news_feeds)

    @property
    def integrations_status(self) -> dict[str, bool]:
        return {
            "search": self.search_configured,
            "calendar": self.calendar_configured,
            "email_read": self.email_read_configured,
            "email_send": self.email_send_configured,
            "home_assistant": self.homeassistant_configured,
            "breaking_news": self.news_configured,
        }

    @property
    def mcp_servers(self) -> list[dict]:
        """Configured MCP servers: inline env JSON wins, then the JSON file."""
        import json as _json

        raw = _env("JARVIS_MCP_SERVERS")
        data: object = None
        if raw:
            try:
                data = _json.loads(raw)
            except ValueError:
                data = None
        if data is None and self.mcp_servers_file.is_file():
            try:
                data = _json.loads(self.mcp_servers_file.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                data = None
        servers = data.get("mcpServers") if isinstance(data, dict) else data
        if not isinstance(servers, list):
            return []
        out: list[dict] = []
        for entry in servers:
            if not isinstance(entry, dict):
                continue
            name = str(entry.get("name") or "").strip()
            command = str(entry.get("command") or "").strip()
            if not name or not command:
                continue
            args = entry.get("args") if isinstance(entry.get("args"), list) else []
            env = entry.get("env") if isinstance(entry.get("env"), dict) else {}
            out.append({
                "name": name,
                "command": command,
                "args": [str(arg) for arg in args],
                "env": {str(k): str(v) for k, v in env.items()},
            })
        return out

    @property
    def mcp_configured(self) -> bool:
        return bool(self.mcp_servers)


CONFIG = Config()
