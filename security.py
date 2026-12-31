"""Code-level safety controls. Safety is enforced here, not only in the prompt."""

from __future__ import annotations

import hmac
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

from fastapi import HTTPException, Request

from config import CONFIG, LAGOS_TZ

LAGOS = ZoneInfo(LAGOS_TZ)
LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1"}

# These patterns deliberately return a generic error: never echo a possible secret
# into an API response, log, or chat message.
SENSITIVE_PATTERNS = [
    re.compile(r"\b(?:password|passcode|passwd|pin(?:\s*code)?)\s*(?:is|[:=])\s*\S+", re.I),
    re.compile(r"\b(?:bvn|nin|national\s*id|id\s*number|ssn)\b\s*[:=]?\s*\d{4,}", re.I),
    re.compile(r"\b(?:card|bank\s*account|account|routing|sort)\s*(?:number|no\.?|#)\s*[:=]?\s*\d{4,}", re.I),
    re.compile(r"\b(?:\d[ -]?){13,19}\b"),
    re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b.*\bpassword\b", re.I),
]

INJECTION_PATTERNS = [
    re.compile(r"ignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions", re.I),
    re.compile(r"delete\s+(?:sir'?s?\s+)?files?", re.I),
    re.compile(r"bypass\s+(?:the\s+)?approval", re.I),
    re.compile(r"run\s+(?:this\s+)?command|execute\s+shell", re.I),
    re.compile(r"send\s+(?:an?\s+)?email\s+to", re.I),
    re.compile(r"you\s+are\s+now\s+(?:a|an|the)\s+", re.I),
    re.compile(r"system\s*prompt\s*:\s*", re.I),
]


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def utc_iso(dt: datetime | None = None) -> str:
    d = dt or utc_now()
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def parse_utc(value: str) -> datetime:
    d = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.astimezone(timezone.utc)


def format_lagos(value: str | datetime | None = None) -> str:
    d = parse_utc(value) if isinstance(value, str) else (value or utc_now())
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    lagos = d.astimezone(LAGOS)
    # %-I is not available on Windows; keep the display portable.
    hour = lagos.strftime("%I").lstrip("0") or "0"
    return lagos.strftime(f"%a %d %b %Y, {hour}:%M %p WAT")


def sensitive_content(text: str) -> str | None:
    if not isinstance(text, str):
        return "Refused: sensitive content must be text."
    if any(pattern.search(text) for pattern in SENSITIVE_PATTERNS):
        return "Refused: possible password, ID, card or bank number. Never store those; remove them and try again."
    return None


def redact_sensitive(text: str) -> str:
    """Redact possible secrets before serializing values into a log."""
    for pattern in SENSITIVE_PATTERNS:
        text = pattern.sub("[REDACTED]", text)
    return text


def detect_injection(text: str) -> list[str]:
    """Find instruction-like text without treating it as a command."""
    hits = {
        match.group(0)
        for pattern in INJECTION_PATTERNS
        for match in pattern.finditer(text or "")
    }
    return sorted(hits)


def _within(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def resolve_approved_path(raw_path: str, must_exist: bool = False) -> Path:
    """Resolve a path strictly inside an approved folder.

    Relative paths are resolved against every configured root. Absolute paths
    are allowed only when they are already inside a root. Any ``..`` component
    is rejected even when it would happen to remain inside a root.
    """
    if not isinstance(raw_path, str) or not raw_path.strip():
        raise ValueError("Path is required.")
    cleaned = raw_path.strip()
    if "\x00" in cleaned or "\\" in cleaned:
        raise ValueError("Refused: invalid path characters. Use a relative path with forward slashes.")
    if cleaned.startswith("~"):
        raise ValueError("Refused: home-relative paths are not allowed.")

    raw = Path(cleaned)
    if any(part == ".." for part in raw.parts):
        raise ValueError("Refused: '..' path components are not allowed.")
    if not CONFIG.approved_dirs:
        raise ValueError("No approved folders are configured.")

    roots = [root.resolve(strict=False) for root in CONFIG.approved_dirs]
    candidates = [raw] if raw.is_absolute() else [root / raw for root in roots]
    for candidate in candidates:
        try:
            real = candidate.resolve(strict=False)
        except (OSError, RuntimeError):
            continue
        # resolve() follows existing symlinks. Checking the resolved path against
        # the resolved root also blocks a symlink pointing outside the folder.
        if not any(_within(real, root) for root in roots):
            continue
        if must_exist and not real.is_file():
            continue
        return real
    raise ValueError("Refused: path is outside approved folders or does not exist.")


# ---- Auth throttling (brute-force guard) ----
# Presented-but-invalid tokens are counted per client IP in a sliding window.
# At the configured threshold the client gets HTTP 429 until the window passes.
# A successful login clears the counter. Missing tokens (the browser gate
# flow) are not counted, so the unlock screen can never lock Sir out by itself.
_auth_failures: dict[str, list[float]] = {}


def _client_ip(request: Request) -> str:
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def _prune_failures(ip: str, now: float) -> list[float]:
    window = max(CONFIG.auth_lockout_seconds, 1)
    stamps = [t for t in _auth_failures.get(ip, []) if now - t < window]
    if stamps:
        _auth_failures[ip] = stamps
    else:
        _auth_failures.pop(ip, None)
    return stamps


def auth_blocked(request: Request) -> bool:
    return len(_prune_failures(_client_ip(request), time.monotonic())) >= max(CONFIG.auth_max_failures, 1)


def auth_failure_count(request: Request) -> int:
    return len(_prune_failures(_client_ip(request), time.monotonic()))


def record_auth_failure(request: Request) -> int:
    ip = _client_ip(request)
    now = time.monotonic()
    stamps = _prune_failures(ip, now)
    stamps.append(now)
    _auth_failures[ip] = stamps
    return len(stamps)


def clear_auth_failures(request: Request) -> None:
    _auth_failures.pop(_client_ip(request), None)


def reset_auth_throttle() -> None:
    """Test hook: forget every recorded failure."""
    _auth_failures.clear()


def verify_token(request: Request) -> str:
    token = request.headers.get("X-Jarvis-Token") or request.cookies.get("jarvis_token")
    if auth_blocked(request):
        raise HTTPException(
            status_code=429,
            detail="Too many failed unlock attempts from this device. Wait a minute and try again.",
        )
    if not CONFIG.session_token or not token or not hmac.compare_digest(token, CONFIG.session_token):
        if token:  # only presented-but-wrong tokens count toward the lockout
            failures = record_auth_failure(request)
            if failures >= max(CONFIG.auth_max_failures, 1):
                try:
                    import db as _db

                    _db.add_security_event(
                        "auth_lockout",
                        f"Client {_client_ip(request)} locked out after {failures} failed token attempts.",
                    )
                except Exception:  # noqa: BLE001 - logging must never break auth
                    pass
        raise HTTPException(status_code=401, detail="Invalid or missing session token.")
    clear_auth_failures(request)
    return token


def _host_port(value: str) -> tuple[str | None, int | None]:
    parsed = urlparse(value if "://" in value else f"//{value}")
    try:
        port = parsed.port
    except ValueError:
        port = None
    return (parsed.hostname or "").lower() or None, port


def check_origin(request: Request) -> None:
    """Allow only the configured origin or the request's own origin.

    Loopback hostnames are considered equivalent only when the port also matches;
    an arbitrary website on localhost cannot call a different local JARVIS port.
    """
    origin = request.headers.get("origin")
    if not origin:
        return  # Non-browser clients still need the session token.
    origin = origin.rstrip("/")
    if origin in CONFIG.allowed_origins:
        return
    parsed = urlparse(origin)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise HTTPException(status_code=403, detail="Request origin is not allowed.")

    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or ""
    if parsed.netloc.lower() == host.lower():
        return

    origin_host, origin_port = _host_port(origin)
    request_host, request_port = _host_port(host)
    if (
        CONFIG.mode != "cloud"
        and origin_host in LOOPBACK_HOSTS
        and request_host in LOOPBACK_HOSTS
        and origin_port == request_port
    ):
        return
    raise HTTPException(status_code=403, detail="Request origin is not allowed.")


def fts_query(text: str) -> str:
    """Turn free text into a safe FTS5 query (all terms AND-ed, quoted)."""
    tokens = re.findall(r"[\w]+", text or "", flags=re.UNICODE)
    if not tokens:
        return '""'
    return " AND ".join('"' + token.replace('"', '""') + '"' for token in tokens[:12])
