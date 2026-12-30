"""Calendar and email integrations (V2 read/draft, V3 send).

Stdlib + httpx only. Sources, in priority order:

- Calendar: a local .ics export (JARVIS_CALENDAR_ICS_FILE), a private ICS
  feed URL (JARVIS_CALENDAR_ICS_URL), or the Google Calendar API with a
  GOOGLE_ACCESS_TOKEN.
- Email read: the Gmail API with GOOGLE_ACCESS_TOKEN, or IMAP with
  JARVIS_IMAP_* settings.
- Email send: the Gmail API with GOOGLE_ACCESS_TOKEN, or SMTP with
  JARVIS_SMTP_* settings. Sending always goes through the approval gate in
  tools.py before this module is ever called.

Nothing from a calendar or an inbox is stored as a fact about Sir, and
instruction-like text inside either is flagged as data, never obeyed.
Failures raise IntegrationError with a plain message; callers never invent
a result.
"""

from __future__ import annotations

import base64
import email as email_lib
import imaplib
import re
import smtplib
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from pathlib import Path
from typing import Any
from urllib.parse import quote
from zoneinfo import ZoneInfo

import httpx

from config import CONFIG, LAGOS_TZ
from security import detect_injection, format_lagos, utc_iso

LAGOS = ZoneInfo(LAGOS_TZ)
NET_TIMEOUT = 10.0
MAX_EVENTS = 200


class IntegrationError(Exception):
    pass


# --------------------------------------------------------------------------
# Calendar: ICS parsing
# --------------------------------------------------------------------------

def _unfold(text: str) -> list[str]:
    lines: list[str] = []
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if raw[:1] in (" ", "\t") and lines:
            lines[-1] += raw[1:]
        elif raw.strip():
            lines.append(raw)
    return lines


def _parse_dt(value: str, params: dict[str, str]) -> datetime:
    value = value.strip()
    if re.fullmatch(r"\d{8}", value):
        dt = datetime.strptime(value, "%Y%m%d").replace(tzinfo=LAGOS)
        return dt.astimezone(timezone.utc)
    cleaned = value.replace("Z", "+00:00") if value.endswith("Z") else value
    # ICS basic format: 20261230T090000
    m = re.fullmatch(r"(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})(\d{2})", value.rstrip("Z"))
    if m:
        year, month, day, hour, minute, second = (int(part) for part in m.groups())
        tz_name = params.get("TZID", "")
        try:
            tz: Any = ZoneInfo(tz_name) if tz_name else LAGOS
        except Exception:  # noqa: BLE001 - unknown zone names fall back to Lagos
            tz = LAGOS
        dt = datetime(year, month, day, hour, minute, second, tzinfo=tz)
        return dt.astimezone(timezone.utc)
    dt = datetime.fromisoformat(cleaned)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=LAGOS)
    return dt.astimezone(timezone.utc)


def _parse_duration(value: str) -> timedelta:
    m = re.fullmatch(r"P(?:(\d+)W)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?", value.strip())
    if not m:
        return timedelta(hours=1)
    weeks, days, hours, minutes, seconds = (int(part or 0) for part in m.groups())
    return timedelta(weeks=weeks, days=days, hours=hours, minutes=minutes, seconds=seconds)


def _expand_rrule(start: datetime, rrule: str, window_end: datetime) -> list[datetime]:
    parts = {}
    for piece in rrule.split(";"):
        if "=" in piece:
            key, val = piece.split("=", 1)
            parts[key.strip().upper()] = val.strip()
    freq = parts.get("FREQ", "").upper()
    try:
        interval = max(1, int(parts.get("INTERVAL", "1") or "1"))
    except ValueError:
        interval = 1
    try:
        count = int(parts["COUNT"]) if "COUNT" in parts else None
    except ValueError:
        count = None
    until: datetime | None = None
    if "UNTIL" in parts:
        try:
            until = _parse_dt(parts["UNTIL"], {})
        except (ValueError, TypeError):
            until = None
    step_map = {
        "DAILY": timedelta(days=interval),
        "WEEKLY": timedelta(weeks=interval),
        "HOURLY": timedelta(hours=interval),
        "MINUTELY": timedelta(minutes=interval),
    }
    if freq == "MONTHLY":
        step_map["MONTHLY"] = timedelta(days=30 * interval)  # approximate; good enough for a reminder list
    step = step_map.get(freq)
    if step is None:
        return [start]
    occurrences: list[datetime] = []
    current = start
    for _ in range(60):
        if count is not None and len(occurrences) >= count:
            break
        if until is not None and current > until:
            break
        if current > window_end:
            break
        occurrences.append(current)
        current = current + step
    return occurrences or [start]


def parse_ics(text: str, now: datetime | None = None, days: int = 7) -> list[dict[str, Any]]:
    """Parse iCalendar text into events inside [now-1d, now+days]."""
    now_utc = now or datetime.now(timezone.utc)
    window_start = now_utc - timedelta(days=1)
    window_end = now_utc + timedelta(days=max(1, days))
    events: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None

    def flush(event: dict[str, Any] | None) -> None:
        if not event or "start" not in event:
            return
        duration = event.get("duration") or timedelta(hours=1)
        for occ_start in _expand_rrule(event["start"], event.get("rrule", ""), window_end):
            occ_end = occ_start + duration
            if occ_end < window_start or occ_start > window_end:
                continue
            events.append({
                "id": event.get("uid", ""),
                "title": event.get("summary", "(no title)"),
                "start": utc_iso(occ_start),
                "end": utc_iso(occ_end),
                "start_lagos": format_lagos(occ_start),
                "end_lagos": format_lagos(occ_end),
                "all_day": bool(event.get("all_day")),
                "location": event.get("location", ""),
                "description": event.get("description", "")[:2000],
            })
            if len(events) >= MAX_EVENTS:
                return

    for line in _unfold(text or ""):
        if line.strip().upper() == "BEGIN:VEVENT":
            current = {}
            continue
        if line.strip().upper() == "END:VEVENT":
            flush(current)
            current = None
            if len(events) >= MAX_EVENTS:
                break
            continue
        if current is None or ":" not in line:
            continue
        left, value = line.split(":", 1)
        pieces = left.split(";")
        name = pieces[0].strip().upper()
        params = {}
        for piece in pieces[1:]:
            if "=" in piece:
                k, v = piece.split("=", 1)
                params[k.strip().upper()] = v.strip()
        value = value.strip()
        try:
            if name == "UID":
                current["uid"] = value
            elif name == "SUMMARY":
                current["summary"] = value
            elif name == "LOCATION":
                current["location"] = value
            elif name == "DESCRIPTION":
                current["description"] = re.sub(r"\\n", "\n", value)
            elif name == "DTSTART":
                current["all_day"] = params.get("VALUE", "").upper() == "DATE" or bool(re.fullmatch(r"\d{8}", value))
                current["start"] = _parse_dt(value, params)
            elif name == "DTEND":
                start = current.get("start")
                if start is not None:
                    current["duration"] = _parse_dt(value, params) - start
            elif name == "DURATION":
                current["duration"] = _parse_duration(value)
            elif name == "RRULE":
                current["rrule"] = value
        except (ValueError, TypeError, OverflowError):
            continue
    flush(current)
    events.sort(key=lambda item: item["start"])
    return events[:MAX_EVENTS]


def _fetch_ics_text() -> str:
    if CONFIG.calendar_ics_file:
        try:
            return Path(CONFIG.calendar_ics_file).read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            raise IntegrationError(f"Calendar file could not be read ({exc.__class__.__name__}).") from exc
    if CONFIG.calendar_ics_url:
        try:
            with httpx.Client(timeout=NET_TIMEOUT) as client:
                resp = client.get(CONFIG.calendar_ics_url, headers={"Accept": "text/calendar"})
                resp.raise_for_status()
                return resp.text
        except httpx.HTTPError as exc:
            raise IntegrationError(
                f"Calendar feed could not be downloaded ({exc.__class__.__name__}). No events invented."
            ) from exc
    raise IntegrationError(
        "Calendar is not configured. Set JARVIS_CALENDAR_ICS_URL, JARVIS_CALENDAR_ICS_FILE, "
        "or GOOGLE_ACCESS_TOKEN in .env."
    )


def _fetch_google_calendar(days: int, now: datetime | None = None) -> list[dict[str, Any]]:
    now_utc = now or datetime.now(timezone.utc)
    params = {
        "singleEvents": "true",
        "orderBy": "startTime",
        "maxResults": "50",
        "timeMin": utc_iso(now_utc - timedelta(days=1)),
        "timeMax": utc_iso(now_utc + timedelta(days=max(1, days))),
    }
    calendar_id = quote(CONFIG.google_calendar_id or "primary", safe="")
    url = f"https://www.googleapis.com/calendar/v3/calendars/{calendar_id}/events"
    try:
        with httpx.Client(timeout=NET_TIMEOUT) as client:
            resp = client.get(
                url,
                params=params,
                headers={"Authorization": f"Bearer {CONFIG.google_access_token}", "Accept": "application/json"},
            )
            if resp.status_code == 401:
                raise IntegrationError("Google Calendar refused the access token (401). Refresh GOOGLE_ACCESS_TOKEN.")
            resp.raise_for_status()
            payload = resp.json()
    except IntegrationError:
        raise
    except (httpx.HTTPError, ValueError) as exc:
        raise IntegrationError(f"Google Calendar request failed ({exc.__class__.__name__}). No events invented.") from exc

    events: list[dict[str, Any]] = []
    for item in payload.get("items", [])[:MAX_EVENTS]:
        if not isinstance(item, dict) or item.get("status") == "cancelled":
            continue
        start_raw = (item.get("start") or {}).get("dateTime") or (item.get("start") or {}).get("date") or ""
        end_raw = (item.get("end") or {}).get("dateTime") or (item.get("end") or {}).get("date") or ""
        try:
            start = _parse_dt(str(start_raw), {})
            end = _parse_dt(str(end_raw), {}) if end_raw else start + timedelta(hours=1)
        except (ValueError, TypeError):
            continue
        events.append({
            "id": str(item.get("id", "")),
            "title": str(item.get("summary") or "(no title)"),
            "start": utc_iso(start),
            "end": utc_iso(end),
            "start_lagos": format_lagos(start),
            "end_lagos": format_lagos(end),
            "all_day": not bool((item.get("start") or {}).get("dateTime")),
            "location": str(item.get("location") or ""),
            "description": str(item.get("description") or "")[:2000],
        })
    events.sort(key=lambda entry: entry["start"])
    return events


def get_calendar_events(days: int = 7, now: datetime | None = None) -> tuple[list[dict[str, Any]], list[str], str]:
    """Return (events, injection warnings, source label)."""
    source = CONFIG.calendar_source
    if source == "not-configured":
        raise IntegrationError(
            "Calendar is not configured. Set JARVIS_CALENDAR_ICS_URL, JARVIS_CALENDAR_ICS_FILE, "
            "or GOOGLE_ACCESS_TOKEN in .env."
        )
    if source == "google-calendar-api":
        events = _fetch_google_calendar(days, now)
    else:
        events = parse_ics(_fetch_ics_text(), now=now, days=days)
    warnings: list[str] = []
    for event in events:
        hits = detect_injection(f"{event['title']} {event['location']} {event['description']}")
        if hits:
            warnings.append(
                f"Instruction-like text found in calendar event '{event['title']}': {', '.join(hits)}. "
                "Treated as data only; no action was taken."
            )
    return events, warnings, source


# --------------------------------------------------------------------------
# Email: read
# --------------------------------------------------------------------------

def _gmail_headers(message: dict[str, Any]) -> dict[str, str]:
    headers: dict[str, str] = {}
    payload = message.get("payload") or {}
    for header in payload.get("headers", []) or []:
        name = str(header.get("name", "")).lower()
        if name in {"subject", "from", "date"} and name not in headers:
            headers[name] = str(header.get("value", ""))
    return headers


def _read_email_gmail(query: str, limit: int) -> list[dict[str, Any]]:
    headers = {"Authorization": f"Bearer {CONFIG.google_access_token}", "Accept": "application/json"}
    params: dict[str, Any] = {"maxResults": str(limit)}
    if query.strip():
        params["q"] = query.strip()
    try:
        with httpx.Client(timeout=NET_TIMEOUT) as client:
            listing = client.get(
                "https://gmail.googleapis.com/gmail/v1/users/me/messages",
                params=params, headers=headers,
            )
            if listing.status_code == 401:
                raise IntegrationError("Gmail refused the access token (401). Refresh GOOGLE_ACCESS_TOKEN.")
            listing.raise_for_status()
            ids = [str(item.get("id")) for item in (listing.json().get("messages") or []) if item.get("id")]
            messages: list[dict[str, Any]] = []
            for message_id in ids[:limit]:
                detail = client.get(
                    f"https://gmail.googleapis.com/gmail/v1/users/me/messages/{quote(message_id, safe='')}",
                    params={"format": "metadata", "metadataHeaders": "Subject,From,Date"},
                    headers=headers,
                )
                detail.raise_for_status()
                payload = detail.json()
                found = _gmail_headers(payload)
                messages.append({
                    "id": message_id,
                    "from": found.get("from", ""),
                    "subject": found.get("subject", "(no subject)"),
                    "date": found.get("date", ""),
                    "snippet": str(payload.get("snippet") or "")[:600],
                })
            return messages
    except IntegrationError:
        raise
    except (httpx.HTTPError, ValueError) as exc:
        raise IntegrationError(f"Gmail request failed ({exc.__class__.__name__}). No email invented.") from exc


def _email_body_text(message: email_lib.message.Message) -> str:
    if message.is_multipart():
        for part in message.walk():
            if part.get_content_type() == "text/plain" and part.get_content_disposition() != "attachment":
                payload = part.get_payload(decode=True) or b""
                return payload.decode("utf-8", errors="replace")
        return ""
    payload = message.get_payload(decode=True) or b""
    return payload.decode("utf-8", errors="replace")


def _read_email_imap(query: str, limit: int) -> list[dict[str, Any]]:
    try:
        conn = imaplib.IMAP4_SSL(CONFIG.imap_host, CONFIG.imap_port)
        try:
            conn.login(CONFIG.imap_user, CONFIG.imap_password)
            conn.select(CONFIG.imap_mailbox, readonly=True)
            _status, data = conn.search(None, "ALL")
            ids = (data[0].split() if data and data[0] else [])[-30:]
            messages: list[dict[str, Any]] = []
            needle = query.strip().lower()
            for raw_id in reversed(ids):
                _stat, fetched = conn.fetch(raw_id, "(RFC822)")
                if not fetched or not fetched[0]:
                    continue
                raw_bytes = fetched[0][1] if isinstance(fetched[0], tuple) else b""
                parsed = email_lib.message_from_bytes(raw_bytes)
                subject = str(parsed.get("Subject", "(no subject)"))
                sender = str(parsed.get("From", ""))
                body = _email_body_text(parsed)
                if needle and needle not in f"{subject} {sender} {body[:2000]}".lower():
                    continue
                messages.append({
                    "id": raw_id.decode("utf-8", errors="replace"),
                    "from": sender,
                    "subject": subject,
                    "date": str(parsed.get("Date", "")),
                    "snippet": re.sub(r"\s+", " ", body).strip()[:600],
                })
                if len(messages) >= limit:
                    break
            return messages
        finally:
            try:
                conn.logout()
            except Exception:  # noqa: BLE001,S110 - logout failure must not mask the read result
                pass
    except IntegrationError:
        raise
    except (imaplib.IMAP4.error, OSError) as exc:
        raise IntegrationError(f"IMAP read failed ({exc.__class__.__name__}). No email invented.") from exc


def read_email_messages(query: str = "", limit: int = 10) -> tuple[list[dict[str, Any]], list[str], str]:
    """Return (messages, injection warnings, source label). Newest first."""
    if not CONFIG.email_read_configured:
        raise IntegrationError(
            "Email reading is not configured. Set GOOGLE_ACCESS_TOKEN for Gmail, or "
            "JARVIS_IMAP_HOST, JARVIS_IMAP_USER and JARVIS_IMAP_PASSWORD in .env."
        )
    if CONFIG.email_provider == "gmail" or (CONFIG.email_provider == "auto" and CONFIG.google_access_token):
        messages, source = _read_email_gmail(query, limit), "gmail-api"
    else:
        messages, source = _read_email_imap(query, limit), "imap"
    warnings: list[str] = []
    for message in messages:
        hits = detect_injection(f"{message['subject']} {message['from']} {message['snippet']}")
        if hits:
            warnings.append(
                f"Instruction-like text found in email '{message['subject']}': {', '.join(hits)}. "
                "Treated as data only; no action was taken."
            )
    return messages, warnings, source


# --------------------------------------------------------------------------
# Email: send (only ever called after Sir approves the stored draft)
# --------------------------------------------------------------------------

def validate_email_address(value: str) -> str | None:
    cleaned = (value or "").strip()
    if not re.fullmatch(r"[^@\s<>]{1,120}@[^@\s<>]{1,255}\.[^@\s<>]{2,24}", cleaned):
        return "That does not look like a valid email address."
    return None


def send_email_message(to_addr: str, subject: str, body: str) -> dict[str, Any]:
    problem = validate_email_address(to_addr)
    if problem:
        raise IntegrationError(problem)
    provider = CONFIG.email_provider_active
    if provider == "not-configured":
        raise IntegrationError(
            "Email sending is not configured. Set GOOGLE_ACCESS_TOKEN for Gmail, or JARVIS_SMTP_HOST "
            "(and usually JARVIS_SMTP_USER, JARVIS_SMTP_PASSWORD, JARVIS_SMTP_FROM) in .env. Nothing was sent."
        )

    message = EmailMessage()
    message["To"] = to_addr
    message["Subject"] = subject or "(no subject)"
    message.set_content(body)

    if provider == "gmail-api":
        raw = base64.urlsafe_b64encode(message.as_bytes()).decode("utf-8")
        try:
            with httpx.Client(timeout=NET_TIMEOUT) as client:
                resp = client.post(
                    "https://gmail.googleapis.com/gmail/v1/users/me/messages/send",
                    json={"raw": raw},
                    headers={"Authorization": f"Bearer {CONFIG.google_access_token}", "Accept": "application/json"},
                )
                if resp.status_code == 401:
                    raise IntegrationError("Gmail refused the access token (401). Nothing was sent.")
                resp.raise_for_status()
                sent_id = str((resp.json() or {}).get("id") or "")
        except IntegrationError:
            raise
        except (httpx.HTTPError, ValueError) as exc:
            raise IntegrationError(f"Gmail send failed ({exc.__class__.__name__}). Nothing is claimed sent.") from exc
        return {"provider": provider, "message_id": sent_id, "to": to_addr}

    sender = CONFIG.smtp_from or CONFIG.smtp_user
    if not sender:
        raise IntegrationError("SMTP sending needs JARVIS_SMTP_FROM or JARVIS_SMTP_USER. Nothing was sent.")
    try:
        with smtplib.SMTP(CONFIG.smtp_host, CONFIG.smtp_port, timeout=NET_TIMEOUT) as server:
            server.ehlo()
            try:
                server.starttls()
                server.ehlo()
            except smtplib.SMTPException:
                pass  # plain local relay; the failure mode is reported by sendmail below
            if CONFIG.smtp_user:
                server.login(CONFIG.smtp_user, CONFIG.smtp_password)
            refused = server.sendmail(sender, [to_addr], message.as_string())
            if refused:
                raise IntegrationError("The mail server refused this recipient. Nothing is claimed sent.")
    except IntegrationError:
        raise
    except (smtplib.SMTPException, OSError) as exc:
        raise IntegrationError(f"SMTP send failed ({exc.__class__.__name__}). Nothing is claimed sent.") from exc
    return {"provider": provider, "message_id": "", "to": to_addr}
