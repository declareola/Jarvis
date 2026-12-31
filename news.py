"""Breaking-news monitor: polls public RSS/Atom feeds on a schedule, stores
new headlines, flags breaking stories heuristically, and raises a
notification JARVIS surfaces in the briefing and the UI. Sources are data,
never instructions; a failed or unreachable feed is reported plainly."""

from __future__ import annotations

import re
import time
from datetime import datetime, timezone
from typing import Any, Callable

import webread
from config import CONFIG

BREAKING_TERMS = (
    "breaking", "urgent", "emergency", "just in", "developing",
    "earthquake", "explosion", "attack", "coup", "resign", "assassinat",
    "declared dead", "dies", "killed", "crash", "collapse", "outbreak",
    "state of emergency", "martial law", "recall", "sanctions imposed",
    "plane crash", "ship sinks", "hostage", "ceasefire", "invasion",
)

_last_poll_at: float = 0.0


class NewsError(Exception):
    pass


def is_breaking(title: str, summary: str = "") -> bool:
    """Conservative heuristic: breaking language or disaster/leadership terms."""
    text = f"{title} {summary}".lower()
    if "breaking" in text or "urgent" in text or "emergency" in text:
        return True
    hits = sum(1 for term in BREAKING_TERMS if term in text)
    return hits >= 2 or (hits == 1 and any(
        term in title.lower() for term in ("earthquake", "explosion", "coup", "resign", "assassinat", "hostage")
    ))


def _parse_published(raw: str) -> str | None:
    text = (raw or "").strip()
    if not text:
        return None
    try:
        from email.utils import parsedate_to_datetime

        parsed = parsedate_to_datetime(text)
        if parsed is not None:
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return parsed.astimezone(timezone.utc).isoformat()
    except (TypeError, ValueError):
        pass
    try:
        cleaned = text.replace("Z", "+00:00")
        parsed = datetime.fromisoformat(cleaned)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc).isoformat()
    except ValueError:
        return None


def poll_feeds(feeds: list[str] | None = None, fetch: Callable[[str], dict[str, Any]] | None = None,
               per_feed: int = 15) -> dict[str, Any]:
    """Fetch every configured feed once; store new items; notify on breaking."""
    import db

    if not CONFIG.news_enabled:
        raise NewsError("Breaking-news polling is disabled (JARVIS_NEWS_ENABLED=0).")
    feed_urls = feeds if feeds is not None else list(CONFIG.news_feeds)
    if not feed_urls:
        raise NewsError("No news feeds configured. Set JARVIS_NEWS_FEEDS in .env.")

    fetch_entries = fetch or (lambda url: webread.fetch_feed_entries(url, limit=per_feed))
    results: list[dict[str, Any]] = []
    new_total = 0
    breaking_new: list[dict[str, Any]] = []
    warnings: list[str] = []

    for url in feed_urls:
        try:
            payload = fetch_entries(url)
        except Exception as exc:  # noqa: BLE001 - one dead feed must not stop the rest
            warnings.append(f"Feed {url} could not be read ({exc.__class__.__name__}).")
            results.append({"feed": url, "ok": False, "error": str(exc)[:200]})
            continue
        source = str(payload.get("feed_title") or url)[:200]
        entries = payload.get("entries") or []
        added = 0
        for entry in entries:
            link = str(entry.get("link") or "").strip()
            title = str(entry.get("title") or "").strip()
            if not link or not title:
                continue
            summary = str(entry.get("summary") or "")
            breaking = is_breaking(title, summary)
            stored = db.add_news_item(
                url=link, title=title, source=source, summary=summary,
                published_at=_parse_published(str(entry.get("published") or "")),
                is_breaking=breaking,
            )
            if stored:
                added += 1
                if breaking:
                    breaking_new.append(stored)
        for warning in payload.get("warnings") or []:
            warnings.append(str(warning))
        new_total += added
        results.append({"feed": url, "source": source, "ok": True, "entries": len(entries), "new": added})

    for item in breaking_new[:5]:
        try:
            db.add_notification("breaking_news", f"Breaking: {item['title']} ({item['source']})")
        except Exception:  # noqa: BLE001 - notifications are best-effort
            pass

    try:
        pruned = db.prune_old_news(30)
    except Exception:  # noqa: BLE001
        pruned = 0

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "feeds": results, "new_items": new_total, "breaking_new": len(breaking_new),
        "breaking": breaking_new, "pruned": pruned, "warnings": warnings,
    }


def poll_due(now: float | None = None) -> dict[str, Any] | None:
    """Scheduler hook: poll when the configured interval has elapsed."""
    global _last_poll_at
    if not CONFIG.news_configured:
        return None
    moment = time.monotonic() if now is None else now
    interval = max(int(CONFIG.news_poll_minutes), 1) * 60
    if _last_poll_at and (moment - _last_poll_at) < interval:
        return None
    _last_poll_at = moment
    try:
        return poll_feeds()
    except NewsError:
        return None
    except Exception:  # noqa: BLE001 - the loop must survive a bad poll
        return None


def reset_poll_clock() -> None:
    global _last_poll_at
    _last_poll_at = 0.0


def latest_news(limit: int = 25, source: str = "") -> dict[str, Any]:
    import db

    items = db.list_news(limit=max(1, min(limit, 100)), source=source)
    return {"items": items, "count": len(items), "unseen_breaking": db.unseen_breaking_count(),
            "configured": CONFIG.news_configured, "feeds": list(CONFIG.news_feeds)}


def breaking_news(limit: int = 10) -> dict[str, Any]:
    import db

    items = db.list_news(limit=max(1, min(limit, 50)), breaking_only=True)
    unseen = [i for i in items if not i["seen"]]
    return {"items": items, "count": len(items), "unseen_count": len(unseen),
            "configured": CONFIG.news_configured}


def news_brief() -> dict[str, Any]:
    """Digest for the briefing/chat: unseen breaking first, then latest."""
    import db

    breaking = db.list_news(limit=5, breaking_only=True, unseen_only=True)
    latest = db.list_news(limit=8)
    return {
        "breaking": breaking,
        "latest": latest,
        "breaking_count": len(breaking),
        "has_breaking": bool(breaking),
        "configured": CONFIG.news_configured,
        "last_fetch_at": db.latest_news_fetch_at(),
        "poll_every_minutes": CONFIG.news_poll_minutes,
    }
