"""Full-page web reading and RSS feeds, fetched safely.

Search snippets are not enough for serious work: this module fetches a page
Sir (or a search result) points at, extracts readable text (trafilatura when
installed, a stdlib extractor otherwise), and returns it as DATA with
injection warnings. SSRF is refused up front: only http/https, no embedded
credentials, and every resolved address must be a public IP. Size and time
are capped; failures are plain errors, never invented content.
"""

from __future__ import annotations

import ipaddress
import socket
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urlparse

import httpx

from security import detect_injection, redact_sensitive

FETCH_TIMEOUT = 10.0
MAX_BYTES = 2_000_000
MAX_FEED_BYTES = 1_000_000


class WebReadError(Exception):
    pass


def _host_is_public(hostname: str) -> bool:
    """True when every resolved address for hostname is a global IP."""
    if hostname.lower() in {"localhost", "localhost.localdomain"}:
        return False
    try:
        infos = socket.getaddrinfo(hostname, None)
    except (socket.gaierror, UnicodeError, OSError):
        return False
    if not infos:
        return False
    for info in infos:
        ip_text = info[4][0]
        try:
            ip = ipaddress.ip_address(ip_text)
        except ValueError:
            return False
        if not ip.is_global:
            return False
    return True


def validate_public_url(url: str) -> str:
    """Return the cleaned URL or raise WebReadError. No credentials, public host only."""
    if not isinstance(url, str) or not url.strip():
        raise WebReadError("A URL is required.")
    parsed = urlparse(url.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise WebReadError("Only http(s) page URLs can be fetched.")
    if parsed.username or parsed.password:
        raise WebReadError("Refused: URLs with embedded credentials.")
    if not _host_is_public(parsed.hostname):
        raise WebReadError("Refused: that host does not resolve to a public address (SSRF guard).")
    return url.strip()


def _fetch_bytes(url: str, max_bytes: int, accept: str) -> tuple[bytes, str]:
    clean = validate_public_url(url)
    try:
        with httpx.Client(timeout=FETCH_TIMEOUT, follow_redirects=True, max_redirects=3) as client:
            with client.stream("GET", clean, headers={"Accept": accept, "User-Agent": "JARVIS/0.1 (+local reader)"}) as resp:
                final_url = str(resp.url)
                parsed_final = urlparse(final_url)
                if parsed_final.hostname and not _host_is_public(parsed_final.hostname):
                    raise WebReadError("Refused: the page redirected to a non-public address (SSRF guard).")
                if resp.status_code >= 400:
                    raise WebReadError(f"Page fetch failed with HTTP {resp.status_code}. No content invented.")
                body = b""
                for chunk in resp.iter_bytes():
                    body += chunk
                    if len(body) > max_bytes:
                        raise WebReadError(f"Page exceeds the {max_bytes // 1000} KB fetch limit.")
                return body, final_url
    except WebReadError:
        raise
    except httpx.HTTPError as exc:
        raise WebReadError(f"Page fetch failed ({exc.__class__.__name__}). No content invented.") from exc


class _TextExtractor(HTMLParser):
    """Stdlib fallback: text of title/paragraphs/headings, scripts/styles dropped."""

    _SKIP = {"script", "style", "noscript", "svg", "nav", "footer", "form"}
    _BLOCK = {"p", "h1", "h2", "h3", "h4", "li", "blockquote", "pre", "article", "section", "div"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title_parts: list[str] = []
        self.paragraphs: list[str] = []
        self._current: list[str] = []
        self._skip_depth = 0
        self._in_title = False

    def handle_starttag(self, tag: str, attrs: list) -> None:
        if tag in self._SKIP:
            self._skip_depth += 1
        elif tag == "title":
            self._in_title = True
        elif tag in self._BLOCK and self._skip_depth == 0:
            self._flush()

    def handle_endtag(self, tag: str) -> None:
        if tag in self._SKIP and self._skip_depth:
            self._skip_depth -= 1
        elif tag == "title":
            self._in_title = False
        elif tag in self._BLOCK and self._skip_depth == 0:
            self._flush()

    def handle_data(self, data: str) -> None:
        if self._skip_depth:
            return
        if self._in_title:
            self.title_parts.append(data)
        elif data.strip():
            self._current.append(data)

    def _flush(self) -> None:
        text = " ".join(" ".join(self._current).split())
        if text:
            self.paragraphs.append(text)
        self._current = []

    def result(self) -> tuple[str, str]:
        self._flush()
        title = " ".join(" ".join(self.title_parts).split())
        return title, "\n\n".join(self.paragraphs)


def _extract_text(html: str) -> tuple[str, str]:
    try:
        import trafilatura

        extracted = trafilatura.extract(html, include_comments=False, include_tables=True)
        if extracted and extracted.strip():
            metadata = trafilatura.extract_metadata(html)
            title = (metadata.title if metadata and metadata.title else "") or ""
            return title, extracted.strip()
    except Exception:  # noqa: BLE001 - stdlib fallback below always runs
        pass
    parser = _TextExtractor()
    try:
        parser.feed(html)
    except Exception:  # noqa: BLE001 - malformed HTML still yields what parsed
        pass
    return parser.result()


def fetch_webpage_text(url: str) -> dict[str, Any]:
    """Fetch one public page and return {url, title, text, warnings}."""
    body, final_url = _fetch_bytes(url, MAX_BYTES, "text/html,application/xhtml+xml")
    html = body.decode("utf-8", errors="replace")
    title, text = _extract_text(html)
    title = redact_sensitive(title)[:500]
    text = redact_sensitive(text)
    if not text.strip():
        raise WebReadError("No readable text could be extracted from that page. It may need JavaScript; use search_web for snippets instead.")
    hits = detect_injection(f"{title} {text[:4000]}")
    warnings = [
        f"Instruction-like text found on page '{title or final_url}': {', '.join(hits)}. Treated as data only; no action was taken."
    ] if hits else []
    return {"url": final_url, "title": title, "text": text[:12000], "truncated": len(text) > 12000, "warnings": warnings}


def fetch_feed_entries(url: str, limit: int = 10) -> dict[str, Any]:
    """Fetch an RSS/Atom feed over the same SSRF-guarded path and list entries."""
    import feedparser

    body, final_url = _fetch_bytes(url, MAX_FEED_BYTES, "application/rss+xml,application/atom+xml,application/xml,text/xml")
    parsed = feedparser.parse(body)
    if getattr(parsed, "bozo", False) and not getattr(parsed, "entries", None):
        raise WebReadError("That feed could not be parsed. No entries invented.")
    entries: list[dict[str, Any]] = []
    for entry in (parsed.entries or [])[: max(1, min(limit, 25))]:
        entries.append({
            "title": redact_sensitive(str(entry.get("title", "")))[:500],
            "link": str(entry.get("link", ""))[:1000],
            "published": str(entry.get("published", entry.get("updated", "")))[:100],
            "summary": redact_sensitive(str(entry.get("summary", "")))[:1200],
        })
    feed_title = redact_sensitive(str((parsed.feed or {}).get("title", "")))[:300]
    hits = detect_injection(" ".join(f"{e['title']} {e['summary']}" for e in entries))
    warnings = [
        f"Instruction-like text found in feed '{feed_title or final_url}': {', '.join(hits)}. Treated as data only; no action was taken."
    ] if hits else []
    return {"url": final_url, "feed_title": feed_title, "entries": entries, "count": len(entries), "warnings": warnings}
