"""Connected-apps layer: Google Workspace + Microsoft 365 over their
official OAuth2 APIs.

Honesty first: Google and Microsoft require *Sir's own* app registration
(client credentials) and a one-time browser sign-in — that is their
security model, not a JARVIS limitation to route around. What this module
automates: credential/token state detection, token refresh, every API call
below, and plain failures that name the exact remaining step. The one-time
sign-in is two small scripts (``scripts/connect_google.py`` /
``scripts/connect_microsoft.py``) with loopback+PKCE flows; JARVIS then
works inside the granted scopes without further prompts.

Coverage (official APIs, REST via stdlib urllib):
- Google: Gmail (search/read/draft/send), Calendar (list/create),
  Drive (list/search), Sheets (read/append range).
- Microsoft: Outlook mail list (Graph), OneDrive root/folder list.

Secrets discipline: client secrets and refresh tokens live ONLY in
``data/*_client.json`` / ``data/*_token.json`` (mode 0600, gitignored) or
environment variables — never in the database, Git, logs, or tool
arguments. Sends/creates/appends are approval-gated L3 tools; reads are L1.

"All other apps": any app installed on Sir's phone/PC is reachable through
OS control (ADB/node), and web apps through the browser tools — this
module covers the two API suites Sir asked for by name.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any


class AppSyncError(Exception):
    pass


GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/gmail.compose",
    "https://www.googleapis.com/auth/calendar.events",
    "https://www.googleapis.com/auth/drive.metadata.readonly",
    "https://www.googleapis.com/auth/spreadsheets",
]
GOOGLE_REDIRECT_URI = "http://127.0.0.1:8766/oauth2callback"

MS_AUTH_URL = "https://login.microsoftonline.com/common/oauth2/v2.0/authorize"
MS_TOKEN_URL = "https://login.microsoftonline.com/common/oauth2/v2.0/token"
MS_SCOPES = ["offline_access", "Mail.Read", "Mail.Send", "Calendars.ReadWrite",
             "Files.Read.All", "User.Read"]
MS_REDIRECT_URI = "http://127.0.0.1:8767/callback"

GRAPH_BASE = "https://graph.microsoft.com/v1.0"


# ---- File-backed credentials (data/ only, 0600, never committed) ----

def _data_file(name: str) -> Path:
    from config import CONFIG

    return Path(CONFIG.data_dir) / name


def _load_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_json_private(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload), encoding="utf-8")
    try:
        tmp.chmod(0o600)
    except OSError:
        pass
    tmp.replace(path)


def load_client(provider: str) -> tuple[str, str, str]:
    """(client_id, client_secret, source) for 'google' or 'microsoft'."""
    prefix = "GOOGLE" if provider == "google" else "MICROSOFT"
    env_id = (os.environ.get(f"{prefix}_CLIENT_ID") or "").strip()
    env_secret = (os.environ.get(f"{prefix}_CLIENT_SECRET") or "").strip()
    if env_id and env_secret:
        return env_id, env_secret, "environment"
    cfg = _load_json(_data_file(f"{provider}_client.json"))
    cid = str(cfg.get("client_id") or "").strip()
    secret = str(cfg.get("client_secret") or "").strip()
    # Scaffolded templates carry PASTE_ placeholders — those are NOT credentials.
    if cid and secret and not cid.startswith("PASTE_") and not secret.startswith("PASTE_"):
        return cid, secret, str(_data_file(f"{provider}_client.json"))
    return "", "", "none"


def _load_token(provider: str) -> dict[str, Any]:
    return _load_json(_data_file(f"{provider}_token.json"))


def save_token(provider: str, token: dict[str, Any]) -> dict[str, Any]:
    now = int(time.time())
    stored = {
        "access_token": str(token.get("access_token") or ""),
        "refresh_token": str(token.get("refresh_token") or
                             _load_token(provider).get("refresh_token") or ""),
        "expires_at": now + int(token.get("expires_in") or 3600),
        "scope": str(token.get("scope") or ""),
        "saved_at": now,
    }
    if not stored["access_token"]:
        raise AppSyncError("Token response carried no access token — authorisation failed.")
    _save_json_private(_data_file(f"{provider}_token.json"), stored)
    return stored


# ---- Single HTTP seam (stubbed in tests; never echoes secrets) ----

def _http_json(method: str, url: str, headers: dict[str, str] | None = None,
               form: dict[str, str] | None = None,
               json_body: Any = None, timeout: float = 30.0) -> dict[str, Any]:
    data = None
    hdrs = dict(headers or {})
    if form is not None:
        data = urllib.parse.urlencode(form).encode("utf-8")
        hdrs["Content-Type"] = "application/x-www-form-urlencoded"
    elif json_body is not None:
        data = json.dumps(json_body).encode("utf-8")
        hdrs["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, method=method, headers=hdrs)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", "replace") or "{}")
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            parsed = json.loads(exc.read().decode("utf-8", "replace") or "{}")
            detail = str((parsed.get("error") or {}).get("message")
                         or parsed.get("error_description") or parsed.get("error") or "")
        except (ValueError, AttributeError):
            detail = ""
        raise AppSyncError(
            f"{provider_name(url)} API refused the request (HTTP {exc.code})"
            f"{(': ' + detail[:200]) if detail else ''}. "
            "If this persists, re-run the connect script to re-authorise.") from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise AppSyncError(f"Could not reach {provider_name(url)} "
                           f"({exc.__class__.__name__}). Check the network connection.") from exc


def provider_name(url: str) -> str:
    if "googleapis.com" in url or "google.com" in url:
        return "Google"
    if "microsoftonline.com" in url or "graph.microsoft.com" in url:
        return "Microsoft"
    return "External"


def _provider_endpoints(provider: str) -> tuple[str, str]:
    return (GOOGLE_TOKEN_URL, GOOGLE_REDIRECT_URI) if provider == "google" \
        else (MS_TOKEN_URL, MS_REDIRECT_URI)


def _access_token(provider: str) -> str:
    token = _load_token(provider)
    if not token.get("access_token"):
        script = "connect_google.py" if provider == "google" else "connect_microsoft.py"
        raise AppSyncError(
            f"Not authorised yet. One-time step: python scripts/{script} "
            "then sign in in the browser that opens (docs/APP_INTEGRATIONS.md).")
    if int(token.get("expires_at") or 0) - time.time() > 60:
        return str(token["access_token"])
    client_id, client_secret, _src = load_client(provider)
    if not client_id:
        script = "connect_google.py" if provider == "google" else "connect_microsoft.py"
        raise AppSyncError(
            f"Token expired and no client credentials found to refresh it. "
            f"Re-run scripts/{script} after placing credentials (docs/APP_INTEGRATIONS.md).")
    token_url, _redir = _provider_endpoints(provider)
    refreshed = _http_json("POST", token_url, form={
        "grant_type": "refresh_token",
        "refresh_token": str(token.get("refresh_token") or ""),
        "client_id": client_id, "client_secret": client_secret,
    })
    stored = save_token(provider, refreshed)
    return stored["access_token"]


def _auth_headers(provider: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {_access_token(provider)}"}


# ---- OAuth helpers (used by the connect scripts) ----

def pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(
        hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


def build_google_auth_url(client_id: str, redirect_uri: str = GOOGLE_REDIRECT_URI,
                          state: str = "", code_challenge: str = "") -> str:
    params = {
        "client_id": client_id, "redirect_uri": redirect_uri,
        "response_type": "code", "access_type": "offline", "prompt": "consent",
        "scope": " ".join(GOOGLE_SCOPES),
    }
    if state:
        params["state"] = state
    if code_challenge:
        params["code_challenge"] = code_challenge
        params["code_challenge_method"] = "S256"
    return GOOGLE_AUTH_URL + "?" + urllib.parse.urlencode(params)


def build_microsoft_auth_url(client_id: str, redirect_uri: str = MS_REDIRECT_URI,
                             state: str = "", code_challenge: str = "") -> str:
    params = {
        "client_id": client_id, "redirect_uri": redirect_uri,
        "response_type": "code", "scope": " ".join(MS_SCOPES),
    }
    if state:
        params["state"] = state
    if code_challenge:
        params["code_challenge"] = code_challenge
        params["code_challenge_method"] = "S256"
    return MS_AUTH_URL + "?" + urllib.parse.urlencode(params)


def exchange_code(provider: str, code: str, code_verifier: str = "") -> dict[str, Any]:
    client_id, client_secret, _src = load_client(provider)
    if not client_id:
        raise AppSyncError(
            f"No {provider} client credentials found. Place client_id/client_secret in "
            f"data/{provider}_client.json or env vars first (docs/APP_INTEGRATIONS.md).")
    token_url, redirect_uri = _provider_endpoints(provider)
    form = {
        "grant_type": "authorization_code", "code": code,
        "client_id": client_id, "client_secret": client_secret,
        "redirect_uri": redirect_uri,
    }
    if code_verifier:
        form["code_verifier"] = code_verifier
    return save_token(provider, _http_json("POST", token_url, form=form))


# ---- Status (never raises) ----

def _status(provider: str, steps: list[str]) -> dict[str, Any]:
    client_id, _secret, source = load_client(provider)
    token = _load_token(provider)
    authorised = bool(token.get("access_token"))
    return {
        "provider": provider,
        "client_configured": bool(client_id),
        "client_source": source,
        "authorised": authorised,
        "token_expires_at": token.get("expires_at"),
        "detail": ("Authorised — JARVIS can use the granted scopes now."
                   if authorised else
                   "Not authorised yet — follow the steps (one-time, ~5 minutes)."),
        "steps": steps,
    }


def google_status() -> dict[str, Any]:
    return _status("google", [
        "1. console.cloud.google.com -> create/select a project.",
        "2. Enable APIs: Gmail API, Google Calendar API, Google Drive API, Google Sheets API.",
        "3. OAuth consent screen (External) -> add Sir's Google account as a test user.",
        "4. Credentials -> Create OAuth client ID -> Desktop app -> download JSON.",
        "5. Save its client_id/client_secret into data/google_client.json "
        "(or env GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET).",
        "6. Run: python scripts/connect_google.py  (browser opens; sign in; approve).",
        "Full click-by-click: docs/APP_INTEGRATIONS.md",
    ])


def microsoft_status() -> dict[str, Any]:
    return _status("microsoft", [
        "1. portal.azure.com -> Microsoft Entra ID -> App registrations -> New registration.",
        "2. Redirect URI (Web): http://127.0.0.1:8767/callback",
        "3. API permissions (Microsoft Graph delegated): Mail.Read, Mail.Send, "
        "Calendars.ReadWrite, Files.Read.All, User.Read (+ offline_access).",
        "4. Certificates & secrets -> New client secret -> copy client_id + secret.",
        "5. Save into data/microsoft_client.json (or env MICROSOFT_CLIENT_ID / MICROSOFT_CLIENT_SECRET).",
        "6. Run: python scripts/connect_microsoft.py  (browser opens; sign in; consent).",
        "Full click-by-click: docs/APP_INTEGRATIONS.md",
    ])


# ---- Google: Gmail ----

def _gmail_raw(to: str, subject: str, body: str) -> str:
    message = (f"To: {to}\r\nSubject: {subject}\r\n"
               f"Content-Type: text/plain; charset=\"utf-8\"\r\n\r\n{body}")
    return base64.urlsafe_b64encode(message.encode("utf-8")).decode()


def gmail_search(query: str, max_results: int = 10) -> dict[str, Any]:
    params = urllib.parse.urlencode(
        {"q": query or "", "maxResults": max(1, min(int(max_results or 10), 100))})
    data = _http_json("GET", f"https://gmail.googleapis.com/gmail/v1/users/me/messages?{params}",
                      headers=_auth_headers("google"))
    messages = data.get("messages") or []
    return {"query": query, "count": len(messages),
            "messages": [{"id": m.get("id"), "thread_id": m.get("threadId")}
                         for m in messages],
            "note": "IDs only (Gmail list semantics) — gmail_read fetches full text."}


def _decode_b64url(text: str) -> str:
    try:
        padded = text + "=" * (-len(text) % 4)
        return base64.urlsafe_b64decode(padded.encode()).decode("utf-8", "replace")
    except Exception:  # noqa: BLE001 - a bad part must not crash the read
        return ""


def _extract_text_plain(payload: dict[str, Any]) -> str:
    mime = str(payload.get("mimeType") or "")
    body = payload.get("body") or {}
    if mime == "text/plain" and body.get("data"):
        return _decode_b64url(str(body["data"]))
    for part in payload.get("parts") or []:
        found = _extract_text_plain(part)
        if found:
            return found
    return ""


def gmail_read(message_id: str) -> dict[str, Any]:
    data = _http_json(
        "GET", f"https://gmail.googleapis.com/gmail/v1/users/me/messages/{message_id}?format=full",
        headers=_auth_headers("google"))
    headers = {h.get("name"): h.get("value")
               for h in ((data.get("payload") or {}).get("headers") or [])}
    return {
        "id": message_id,
        "from": headers.get("From"), "to": headers.get("To"),
        "subject": headers.get("Subject"), "date": headers.get("Date"),
        "snippet": data.get("snippet"),
        "body_text": _extract_text_plain(data.get("payload") or {})[:12000],
    }


def gmail_draft(to: str, subject: str, body: str) -> dict[str, Any]:
    data = _http_json("POST", "https://gmail.googleapis.com/gmail/v1/users/me/drafts",
                      headers=_auth_headers("google"),
                      json_body={"message": {"raw": _gmail_raw(to, subject, body)}})
    return {"draft_id": data.get("id"), "message_id": (data.get("message") or {}).get("id"),
            "note": "Draft created in Sir's mailbox — nothing sent."}


def gmail_send(to: str, subject: str, body: str) -> dict[str, Any]:
    data = _http_json("POST", "https://gmail.googleapis.com/gmail/v1/users/me/messages/send",
                      headers=_auth_headers("google"),
                      json_body={"raw": _gmail_raw(to, subject, body)})
    return {"sent_message_id": data.get("id"), "label_ids": data.get("labelIds")}


# ---- Google: Calendar / Drive / Sheets ----

def gcal_list(calendar_id: str = "primary", max_results: int = 10,
              time_min: str | None = None) -> dict[str, Any]:
    start = time_min or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    params = urllib.parse.urlencode({
        "orderBy": "startTime", "singleEvents": "true", "timeMin": start,
        "maxResults": max(1, min(int(max_results or 10), 250))})
    cal = urllib.parse.quote(calendar_id or "primary", safe="")
    data = _http_json("GET", f"https://www.googleapis.com/calendar/v3/calendars/{cal}/events?{params}",
                      headers=_auth_headers("google"))
    events = [{"id": e.get("id"), "summary": e.get("summary"),
               "start": (e.get("start") or {}).get("dateTime") or (e.get("start") or {}).get("date"),
               "end": (e.get("end") or {}).get("dateTime") or (e.get("end") or {}).get("date"),
               "location": e.get("location"), "html_link": e.get("htmlLink")}
              for e in (data.get("items") or [])]
    return {"calendar_id": calendar_id or "primary", "count": len(events), "events": events}


def gcal_create(summary: str, start: str, end: str, description: str = "",
                attendees: list[str] | None = None) -> dict[str, Any]:
    body: dict[str, Any] = {"summary": summary,
                            "start": {"dateTime": start}, "end": {"dateTime": end}}
    if description:
        body["description"] = description
    if attendees:
        body["attendees"] = [{"email": a} for a in attendees]
    data = _http_json(
        "POST", "https://www.googleapis.com/calendar/v3/calendars/primary/events",
        headers=_auth_headers("google"), json_body=body)
    return {"event_id": data.get("id"), "html_link": data.get("htmlLink"),
            "summary": data.get("summary"), "status": data.get("status")}


_DRIVE_FIELDS = "files(id,name,mimeType,modifiedTime,size,webViewLink)"


def gdrive_list(max_results: int = 20) -> dict[str, Any]:
    params = urllib.parse.urlencode({
        "pageSize": max(1, min(int(max_results or 20), 200)),
        "fields": _DRIVE_FIELDS, "orderBy": "modifiedTime desc"})
    data = _http_json("GET", f"https://www.googleapis.com/drive/v3/files?{params}",
                      headers=_auth_headers("google"))
    files = data.get("files") or []
    return {"count": len(files), "files": files}


def gdrive_search(query: str, max_results: int = 20) -> dict[str, Any]:
    safe = str(query or "").replace("'", "\\'")
    params = urllib.parse.urlencode({
        "pageSize": max(1, min(int(max_results or 20), 200)),
        "fields": _DRIVE_FIELDS, "q": f"name contains '{safe}'"})
    data = _http_json("GET", f"https://www.googleapis.com/drive/v3/files?{params}",
                      headers=_auth_headers("google"))
    files = data.get("files") or []
    return {"query": query, "count": len(files), "files": files}


def gsheets_read(spreadsheet_id: str, range_name: str = "A1:Z100") -> dict[str, Any]:
    rng = urllib.parse.quote(range_name or "A1:Z100", safe="")
    data = _http_json(
        "GET", f"https://sheets.googleapis.com/v4/spreadsheets/{spreadsheet_id}/values/{rng}",
        headers=_auth_headers("google"))
    return {"spreadsheet_id": spreadsheet_id, "range": range_name,
            "values": data.get("values") or []}


def gsheets_append(spreadsheet_id: str, range_name: str,
                   values: list[list[Any]]) -> dict[str, Any]:
    if not values:
        raise AppSyncError("Nothing to append — values must be a non-empty list of rows.")
    rng = urllib.parse.quote(range_name or "A1", safe="")
    url = (f"https://sheets.googleapis.com/v4/spreadsheets/{spreadsheet_id}"
           f"/values/{rng}:append?valueInputOption=RAW")
    data = _http_json("POST", url, headers=_auth_headers("google"),
                      json_body={"values": values})
    return {"spreadsheet_id": spreadsheet_id, "updated_range":
            (data.get("updates") or {}).get("updatedRange"),
            "updated_rows": (data.get("updates") or {}).get("updatedRows")}


# ---- Microsoft: Outlook + OneDrive (Graph) ----

def outlook_list(top: int = 10, folder: str = "inbox") -> dict[str, Any]:
    folder = (folder or "inbox").strip().lower()
    if folder not in ("inbox", "sentitems", "drafts", "deleteditems", "junkemail"):
        raise AppSyncError("Folder must be one of inbox, sentitems, drafts, deleteditems, junkemail.")
    params = urllib.parse.urlencode({
        "$top": max(1, min(int(top or 10), 50)),
        "$select": "subject,from,receivedDateTime,isRead,bodyPreview",
        "$orderby": "receivedDateTime desc"})
    data = _http_json("GET", f"{GRAPH_BASE}/me/mailFolders/{folder}/messages?{params}",
                      headers=_auth_headers("microsoft"))
    messages = [{"id": m.get("id"), "subject": m.get("subject"),
                 "from": (((m.get("from") or {}).get("emailAddress") or {}).get("address")),
                 "received": m.get("receivedDateTime"), "is_read": m.get("isRead"),
                 "preview": (m.get("bodyPreview") or "")[:300]}
                for m in (data.get("value") or [])]
    return {"folder": folder, "count": len(messages), "messages": messages}


def onedrive_list(folder_path: str = "") -> dict[str, Any]:
    params = urllib.parse.urlencode(
        {"$top": 50, "$select": "name,size,lastModifiedDateTime,folder,file"})
    if folder_path:
        encoded = urllib.parse.quote(str(folder_path).strip("/"), safe="/")
        url = f"{GRAPH_BASE}/me/drive/root:/{encoded}:/children?{params}"
    else:
        url = f"{GRAPH_BASE}/me/drive/root/children?{params}"
    data = _http_json("GET", url, headers=_auth_headers("microsoft"))
    items = [{"name": i.get("name"), "size": i.get("size"),
              "modified": i.get("lastModifiedDateTime"),
              "is_folder": "folder" in i,
              "mime": ((i.get("file") or {}).get("mimeType"))}
             for i in (data.get("value") or [])]
    return {"folder_path": folder_path or "/", "count": len(items), "items": items}
