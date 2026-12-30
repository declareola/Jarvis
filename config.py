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

    def __post_init__(self) -> None:
        if self.mode not in {"local", "cloud"}:
            raise ValueError("JARVIS_MODE must be 'local' or 'cloud'.")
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
        env_token = _env("JARVIS_SESSION_TOKEN")
        if self.mode == "cloud" and not env_token:
            raise ValueError("JARVIS_SESSION_TOKEN is required in cloud mode.")
        if env_token:
            self.session_token = env_token
        elif self.mode == "cloud":
            # The check above makes this unreachable; keep cloud fail-closed.
            raise ValueError("Cloud mode requires an explicit session token.")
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
                if token_file.exists():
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
        return self.mode == "local" and not _env("JARVIS_SESSION_TOKEN")

    @property
    def active_model(self) -> str:
        return self.llm_model or self.model

    @property
    def llm_provider(self) -> str:
        return "openai-compatible" if self.llm_base_url else "ollama"


CONFIG = Config()
