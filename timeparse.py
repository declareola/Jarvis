"""Parse reminder times in Africa/Lagos (WAT). Store as UTC ISO8601."""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

from config import LAGOS_TZ
from security import utc_iso

LAGOS = __import__("zoneinfo").ZoneInfo(LAGOS_TZ)


class TimeParseError(ValueError):
    pass


def parse_lagos_time(raw: str, now: datetime | None = None) -> datetime:
    """Return a timezone-aware UTC datetime. Naive input means Africa/Lagos."""
    if not isinstance(raw, str) or not raw.strip():
        raise TimeParseError("A time is required.")
    text = raw.strip().lower()
    now_lagos = (now or datetime.now(timezone.utc)).astimezone(LAGOS)

    m = re.search(r"in\s+(\d+)\s+(minute|minutes|min|mins|hour|hours|hr|hrs|day|days)\b", text)
    if m:
        n = int(m.group(1))
        unit = m.group(2)
        delta = timedelta(minutes=n) if unit.startswith("min") else (timedelta(hours=n) if unit.startswith("h") else timedelta(days=n))
        return (now_lagos + delta).astimezone(timezone.utc)

    # ISO 8601
    try:
        dt = datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=LAGOS)
        return dt.astimezone(timezone.utc)
    except ValueError:
        pass

    day_offset = 0
    if "tomorrow" in text:
        day_offset = 1
    elif "today" in text:
        day_offset = 0

    # "7 pm", "7:30pm", "19:00", "7pm tomorrow"
    m = re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\b", text)
    if m and (m.group(3) or ":" in text or "at" in text or "tomorrow" in text or "today" in text):
        hour = int(m.group(1))
        minute = int(m.group(2) or 0)
        meridiem = m.group(3)
        if meridiem == "pm" and hour < 12:
            hour += 12
        elif meridiem == "am" and hour == 12:
            hour = 0
        if hour > 23 or minute > 59:
            raise TimeParseError("That time is not valid.")
        candidate = now_lagos.replace(hour=hour, minute=minute, second=0, microsecond=0) + timedelta(days=day_offset)
        if candidate <= now_lagos and day_offset == 0:
            candidate += timedelta(days=1)
        return candidate.astimezone(timezone.utc)

    raise TimeParseError(
        "Could not read the time. Give a Lagos time such as '7 pm', 'tomorrow 09:30', 'in 30 minutes', or an ISO date."
    )


def parse_lagos_time_iso(raw: str, now: datetime | None = None) -> str:
    return utc_iso(parse_lagos_time(raw, now))
