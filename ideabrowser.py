"""IDEA HUNTER — reverse-engineered IdeaBrowser harvester
(docs/IDEA_HUNTER.md). Built from Sir's instruction: search IdeaBrowser
every day, capture every new idea's details, save them to Google
Workspace, decide what's worth building, then build + market it
through the Wealth Engine pipeline.

**Reverse-engineered surface (observed from public pages, 2026):**
Next.js SSR site; the homepage renders *today's free idea in full*
plus numbered public idea cards; full reports live at
``/idea/{slug}`` showing the same public sections until the Pro
paywall (Ideabrowser Pro, $1,499/yr) gates the 2,000+ database.
Each idea publishes: IB Index score, category (B2B2C/B2B/B2C · SaaS…),
estimated downloads/mo, ARR ceiling, demands (Hosting/Local sales/
Operations/Content/Technical), first-revenue window, capital-in,
difficulty, pain receipts (x/10 with sourced quotes), wedge, pricing,
year-one estimate, biggest risk, competitors.

**Ethical boundary (non-negotiable):** anonymous public pages only.
No login, no paywall bypass, no credential use. Ideas are stored with
``access_level='public'`` — JARVIS harvests what IdeaBrowser freely
shows, once a day for the homepage and on-demand (max a few) for
detail pages Sir's pipeline actually promotes. If the site redesigns
and parsing fails, the hunt fails plainly and keeps last-good data.

**Verdict:** the idea's own published metrics are mapped onto the
Wealth Engine's 1–5 scores by transparent rules (see ``verdict_for``),
then the spec bar applies (≥18, no 1s) plus red-flag screening.
Promoting a winner creates a real engine opportunity with a concrete
build + marketing plan; money itself still needs Sir's accounts,
approvals and payment rails — JARVIS never fakes revenue.
"""

from __future__ import annotations

import csv
import html as html_lib
import io
import json
import re
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Callable

import db
from security import utc_iso

BASE = "https://www.ideabrowser.com"
HOME_URL = BASE + "/"
_USER_AGENT = "JARVIS-IdeaHunter/1.0 (local research; public pages only)"


class IdeaHuntError(Exception):
    pass


def _fetch_html(url: str, opener: Callable[..., Any] = urllib.request.urlopen) -> str:
    if not url.startswith(BASE):
        raise IdeaHuntError(f"Refusing non-IdeaBrowser URL: {url[:80]}")
    req = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT})
    try:
        with opener(req, timeout=25) as resp:
            raw = resp.read(2_000_001)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise IdeaHuntError(
            f"Could not fetch {url} ({exc.__class__.__name__}). This machine may "
            "have no route to ideabrowser.com — nothing was invented; retry when online.") from exc
    if len(raw) > 2_000_000:
        raise IdeaHuntError("IdeaBrowser page exceeded the 2MB safety cap; not parsed.")
    return raw.decode("utf-8", "replace")


def _html_to_text(markup: str) -> str:
    text = re.sub(r"(?is)<(script|style).*?</\1>", " ", markup)
    text = re.sub(r"(?i)</(h[1-6]|p|li|div|section|article)>", "\n", text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html_lib.unescape(text)
    lines = [re.sub(r"\s+", " ", line).strip() for line in text.splitlines()]
    return "\n".join(line for line in lines if line)


def _money_to_usd(value: str) -> float | None:
    match = re.search(r"\$?\s*([\d.]+)\s*([KMB])?", value or "", re.I)
    if not match:
        return None
    amount = float(match.group(1))
    suffix = (match.group(2) or "").upper()
    return amount * {"K": 1_000, "M": 1_000_000, "B": 1_000_000_000}.get(suffix, 1)


def _downloads_to_monthly(value: str) -> float | None:
    match = re.search(r"([\d.]+)\s*([KMB])?", value or "", re.I)
    if not match:
        return None
    amount = float(match.group(1))
    suffix = (match.group(2) or "").upper()
    return amount * {"K": 1_000, "M": 1_000_000, "B": 1_000_000_000}.get(suffix, 1)


def _clean_category(value: str) -> str:
    """'B2B · SaaS IB Index' -> 'B2B · SaaS' (metrics follow the category)."""
    parts = re.split(r"\s+(?:IB Index|IB\b|\d)", value or "", maxsplit=1)
    return parts[0].strip(" ·")


def _section(text: str, heading: str, length: int = 700) -> str:
    match = re.search(rf"(?im)^{re.escape(heading)}\s*$", text)
    if not match:
        return ""
    return re.sub(r"\s+", " ", text[match.end():match.end() + length]).strip()


def parse_homepage(markup: str) -> list[dict[str, Any]]:
    """Public cards from the homepage: today's idea + numbered cards."""
    text = _html_to_text(markup)
    ideas: dict[str, dict[str, Any]] = {}

    # Today's free idea: first H1.
    h1 = re.search(r"<h1[^>]*>(.*?)</h1>", markup, re.S | re.I)
    if h1:
        title = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", h1.group(1))).strip()
        if len(title) >= 15:
            slug = "today-" + re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:70]
            ideas[slug] = {"slug": slug, "url": HOME_URL, "title": title,
                           "access_level": "public_today"}

    # Numbered/linked idea cards: /idea/{slug} anchors.
    for slug_match in re.finditer(r'href="(/idea/([a-z0-9][a-z0-9\-]{2,140}))"', markup):
        slug = slug_match.group(2)
        if slug in ideas:
            continue
        anchor = re.search(rf'href="/idea/{re.escape(slug)}"[^>]*>(.*?)</a>', markup, re.S)
        title = ""
        if anchor:
            title = re.sub(r"\s+", " ", html_lib.unescape(
                re.sub(r"<[^>]+>", " ", anchor.group(1)))).strip()
        # Metrics window around the slug's first mention in stripped text;
        # each metric takes its NEAREST match to the slug (cards sit close
        # together, so a wide window must not borrow a neighbour's numbers).
        window = ""
        center = -1
        pos = text.lower().find(slug.replace("-", " ")[:24])
        if pos >= 0:
            start = max(0, pos - 900)
            window = text[start:pos + 900]
            center = pos - start

        def nearest(pattern: str):
            # Cards publish metrics AFTER their title: first match at/after
            # the slug wins; only fall back to the nearest before it.
            matches = list(re.finditer(pattern, window))
            after = [m for m in matches if m.start() >= center]
            if after:
                return after[0]
            return matches[-1] if matches else None

        index_match = nearest(r"IB Index\s*([\d.]+)")
        arr_match = nearest(r"\$([\d.]+[KMB])\s*-\s*\$([\d.]+[KMB])\s*ARR")
        dl_match = nearest(r"([\d.]+[KMB])\s*/mo")
        cat_match = nearest(r"\b(B2B2C|B2B|B2C|D2C)\b\s*·\s*([A-Za-z][A-Za-z ]{1,24})")
        if not title or len(title) < 15:
            # Fall back to the line just before the IB Index in the window.
            before = window.split("IB Index")[0].splitlines() if "IB Index" in window else []
            title = next((ln.strip() for ln in reversed(before)
                          if len(ln.strip()) >= 25), title)
        summary = ""
        if title and title in window:
            after = window.split(title, 1)[1]
            summary = re.sub(r"\s+", " ", after)[:300].strip()
        ideas[slug] = {
            "slug": slug, "url": BASE + slug_match.group(1), "title": title or slug,
            "access_level": "public_card",
            "ib_index": float(index_match.group(1)) if index_match else None,
            "arr_range": f"${arr_match.group(1)}-${arr_match.group(2)} ARR" if arr_match else "",
            "downloads_text": f"{dl_match.group(1)}/mo" if dl_match else "",
                "category": (f"{cat_match.group(1)} · {_clean_category(cat_match.group(2))}"
                             if cat_match else ""),
            "summary": summary,
        }
    return [idea for idea in ideas.values() if len(idea.get("title", "")) >= 8]


def parse_detail(markup: str) -> dict[str, Any]:
    """Full public sections from an /idea/{slug} page (or today's idea)."""
    text = _html_to_text(markup)

    def grab(pattern: str, default: str = "") -> str:
        match = re.search(pattern, text, re.I)
        return match.group(1).strip() if match else default

    arr = grab(r"\$([\d.]+[KMB])\s*-\s*\$([\d.]+[KMB])\s*ARR")
    arr_range = ""
    m = re.search(r"\$([\d.]+[KMB])\s*-\s*\$([\d.]+[KMB])\s*ARR", text)
    if m:
        arr_range = f"${m.group(1)}-${m.group(2)} ARR"
    demands_text = _section(text, "What it demands", 300)
    return {
        "ib_index": float(grab(r"IB Index\s*([\d.]+)", "0") or 0) or None,
        "arr_range": arr_range,
        "downloads_text": grab(r"([\d.]+[KMB])\s*/mo"),
        "category": grab(r"\b((?:B2B2C|B2B|B2C|D2C)\s*·\s*[A-Za-z ]{1,24})"),
        "first_revenue": grab(r"First revenue\s*\n?\s*([^\n]{1,30})"),
        "capital_in": grab(r"Capital in\s*\n?\s*([^\n]{1,30})"),
        "difficulty": grab(r"Difficulty\s*\n?\s*([A-Za-z]+)"),
        "pain_score": int(grab(r"Pain\s*\n?\s*(\d+)/10", "0") or 0) or None,
        "pricing": grab(r"Pricing\s*\n?\s*([^\n]{1,50})"),
        "year_one": grab(r"Year one\s*\n?\s*([^\n]{1,50})"),
        "what_you_sell": _section(text, "What you sell", 300),
        "biggest_risk": _section(text, "Biggest risk", 400),
        "pitch": _section(text, "The pitch", 900),
        "who_its_for": _section(text, "Who it's for", 400),
        "the_gap": _section(text, "The gap", 400),
        "why_now": _section(text, "Why now", 500),
        "demands": demands_text,
        "access_level": "public_detail",
    }


def verdict_for(idea: dict[str, Any], details: dict[str, Any] | None = None) -> dict[str, Any]:
    """Map published metrics → Wealth Engine 1–5 scores (rules in notes)."""
    import wealthengine

    details = details or {}
    notes: list[str] = []
    ceiling = _money_to_usd(
        (details.get("arr_range") or idea.get("arr_range") or "").split("-")[-1])
    if ceiling is None:
        profit = 2; notes.append("profit=2 (ARR ceiling not published in captured data)")
    elif ceiling >= 2_000_000:
        profit = 5; notes.append(f"profit=5 (ARR ceiling ${ceiling:,.0f})")
    elif ceiling >= 1_000_000:
        profit = 4; notes.append(f"profit=4 (ARR ceiling ${ceiling:,.0f})")
    elif ceiling >= 500_000:
        profit = 3; notes.append(f"profit=3 (ARR ceiling ${ceiling:,.0f})")
    else:
        profit = 2; notes.append(f"profit=2 (ARR ceiling ${ceiling:,.0f})")

    days_match = re.search(r"(\d+)\s*-\s*(\d+)", details.get("first_revenue") or "")
    if days_match:
        slowest = int(days_match.group(2))
        speed = 5 if slowest <= 45 else 4 if slowest <= 90 else 3 if slowest <= 180 else 2
        notes.append(f"speed={speed} (first revenue by day {slowest})")
    else:
        speed = 2; notes.append("speed=2 (first-revenue window not captured)")

    pain = details.get("pain_score")
    monthly = _downloads_to_monthly(
        details.get("downloads_text") or idea.get("downloads_text") or "")
    if pain and pain >= 8 and (monthly or 0) >= 100_000:
        demand = 5
    elif (pain or 0) >= 7 or (monthly or 0) >= 50_000:
        demand = 4
    elif (pain or 0) >= 5 or (monthly or 0) >= 10_000:
        demand = 3
    else:
        demand = 2
    notes.append(f"demand={demand} (pain={pain}, downloads/mo≈{monthly})")

    demands = (details.get("demands") or "").lower()
    category = (details.get("category") or idea.get("category") or "").lower()
    if "technical" in demands and ("saas" in category or "software" in category):
        ability = 4; notes.append("ability=4 (technical SaaS — Sir's IT/AI strength)")
    elif "local sales" in demands or "operations" in demands:
        ability = 2; notes.append("ability=2 (local-sales/operations heavy)")
    elif "content" in demands:
        ability = 3; notes.append("ability=3 (content element — Sir writes well)")
    else:
        ability = 3; notes.append("ability=3 (default; no strong signal either way)")
    if "local sales" in demands:
        access = 2; notes.append("access=2 (needs local presence/sales)")
    elif "content" in demands:
        access = 4; notes.append("access=4 (content-led reach fits Sir)")
    else:
        access = 3; notes.append("access=3 (remote buyers assumed; verify in plan)")

    scored = wealthengine.engine_score(demand, ability, access, profit, speed)
    flags = wealthengine.screen_flags(idea.get("title", ""), details.get("pitch", ""))
    return {"scores": scored["scores"], "total": scored["total"],
            "pursue": bool(scored["pursue"] and not flags["rejected"]),
            "reasons": scored["reasons"], "red_flags": flags["red_flags"],
            "mapping_notes": notes,
            "rule": "Heuristic mapping from IdeaBrowser's published metrics — verify demand in stage 1 (verify) before building."}


# ---- Storage ----

def _data_dir() -> Path:
    from config import CONFIG

    return Path(CONFIG.data_dir)


def _upsert(idea: dict[str, Any], details: dict[str, Any] | None) -> tuple[dict[str, Any], bool]:
    now = utc_iso()
    verdict = verdict_for(idea, details)
    with db.connect() as conn:
        existing = conn.execute("SELECT id FROM harvested_ideas WHERE slug=?",
                                (idea["slug"],)).fetchone()
        if existing:
            conn.execute(
                "UPDATE harvested_ideas SET title=?,category=?,ib_index=?,downloads_text=?,"
                "arr_range=?,summary=?,details_json=?,access_level=?,verdict_json=?,last_seen_at=? "
                "WHERE slug=?",
                (idea.get("title", ""), idea.get("category", ""), idea.get("ib_index"),
                 idea.get("downloads_text", ""), idea.get("arr_range", ""),
                 idea.get("summary", ""), json.dumps(details or {}), idea.get("access_level", "public"),
                 json.dumps(verdict), now, idea["slug"]))
            row_id = existing[0]
            created = False
        else:
            row_id = uuid.uuid4().hex[:16]
            conn.execute(
                "INSERT INTO harvested_ideas(id,slug,url,title,category,ib_index,downloads_text,"
                "arr_range,summary,details_json,access_level,verdict_json,first_seen_at,last_seen_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (row_id, idea["slug"], idea.get("url", ""), idea.get("title", ""),
                 idea.get("category", ""), idea.get("ib_index"), idea.get("downloads_text", ""),
                 idea.get("arr_range", ""), idea.get("summary", ""), json.dumps(details or {}),
                 idea.get("access_level", "public"), json.dumps(verdict), now, now))
            created = True
        row = conn.execute("SELECT * FROM harvested_ideas WHERE id=?", (row_id,)).fetchone()
    return dict(row), created


def list_ideas(limit: int = 100) -> dict[str, Any]:
    with db.connect() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM harvested_ideas ORDER BY last_seen_at DESC LIMIT ?",
            (max(1, min(int(limit or 100), 500)),)).fetchall()]
    for row in rows:
        try:
            row["verdict"] = json.loads(row.pop("verdict_json") or "{}")
        except json.JSONDecodeError:
            row["verdict"] = {}
        row.pop("details_json", None)
    pursuable = sum(1 for r in rows if r["verdict"].get("pursue"))
    return {"count": len(rows), "pursuable": pursuable, "ideas": rows}


def shortlist(limit: int = 5) -> dict[str, Any]:
    with db.connect() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM harvested_ideas ORDER BY last_seen_at DESC LIMIT 500").fetchall()]
    ranked = []
    for row in rows:
        try:
            verdict = json.loads(row.get("verdict_json") or "{}")
        except json.JSONDecodeError:
            verdict = {}
        if verdict.get("red_flags"):
            continue
        ranked.append({"id": row["id"], "slug": row["slug"], "title": row["title"],
                       "url": row["url"], "ib_index": row.get("ib_index"),
                       "verdict_total": verdict.get("total", 0),
                       "pursue": bool(verdict.get("pursue")),
                       "scores": verdict.get("scores", {}),
                       "arr_range": row.get("arr_range", "")})
    ranked.sort(key=lambda r: (r["pursue"], r["verdict_total"], r["ib_index"] or 0), reverse=True)
    return {"count": len(ranked[: int(limit or 5)]), "shortlist": ranked[: int(limit or 5)],
            "rule": ("Ranked by Wealth Engine pursuit bar (≥18, no 1s); promote() fetches "
                     "the full public report and opens the build pipeline.")}


# ---- Hunt / promote / export ----

def hunt(opener: Callable[..., Any] = urllib.request.urlopen) -> dict[str, Any]:
    """Fetch today's public IdeaBrowser homepage and store every new idea."""
    ideas = parse_homepage(_fetch_html(HOME_URL, opener))
    if not ideas:
        raise IdeaHuntError(
            "IdeaBrowser homepage fetched but no ideas could be parsed — the site "
            "may have changed layout. Nothing was stored; last-good data kept.")
    new_titles: list[str] = []
    for idea in ideas:
        _, created = _upsert(idea, None)
        if created:
            new_titles.append(idea["title"])
    return {"source": HOME_URL, "fetched": len(ideas), "new": len(new_titles),
            "new_titles": new_titles, "at": utc_iso(),
            "note": ("Public homepage only (anonymous). Detail pages are fetched "
                     "one-by-one on promote — no paywall content is ever taken.")}


def daily_hunt(opener: Callable[..., Any] = urllib.request.urlopen) -> dict[str, Any]:
    """Chore hook: at most one homepage hunt per UTC day."""
    today = utc_iso()[:10]
    with db.connect() as conn:
        seen_today = conn.execute(
            "SELECT COUNT(*) FROM harvested_ideas WHERE last_seen_at>=?", (today,)).fetchone()[0]
    if seen_today:
        return {"skipped": True, "reason": "already hunted today", "date": today}
    try:
        result = hunt(opener)
    except IdeaHuntError as exc:
        return {"skipped": False, "error": str(exc)}
    if result["new"]:
        try:
            db.add_notification(
                "idea_hunt",
                f"IdeaBrowser hunt complete: {result['new']} new idea(s) — "
                f"{'; '.join(result['new_titles'][:3])}. Ask JARVIS for the shortlist.")
        except Exception:  # noqa: BLE001
            pass
    return {"skipped": False, **result}


def _find(identifier: str) -> dict[str, Any]:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT * FROM harvested_ideas WHERE id=? OR slug=? ORDER BY last_seen_at DESC LIMIT 1",
            (identifier, identifier)).fetchone()
    if row is None:
        raise IdeaHuntError(f"No harvested idea '{identifier}'. Run ideabrowser_hunt first.")
    return dict(row)


def promote(identifier: str, opener: Callable[..., Any] = urllib.request.urlopen) -> dict[str, Any]:
    """Fetch the full public report, re-score, and open the build pipeline:
    a Wealth Engine opportunity (active if a slot is free, else queued) with
    a concrete build plan + marketing plan. Money still requires Sir's
    accounts/approvals/payment rails — this never fakes revenue."""
    import wealthengine

    row = _find(identifier)
    details: dict[str, Any] = {}
    if row["url"] and "/idea/" in row["url"]:
        details = parse_detail(_fetch_html(row["url"], opener))
    idea_view = {"title": row["title"], "category": row["category"],
                 "arr_range": row["arr_range"] or details.get("arr_range", ""),
                 "downloads_text": row["downloads_text"] or details.get("downloads_text", "")}
    verdict = verdict_for(idea_view, details)
    if verdict["red_flags"]:
        raise IdeaHuntError(
            f"Rejected at screening ({', '.join(verdict['red_flags'])}): {row['title']}. "
            "Not building this.")
    category = (row["category"] or "").lower()
    sector = "technology" if "saas" in category else "trade" if "market" in category else "services"
    year_one = _money_to_usd(details.get("year_one", ""))
    plan_steps = [
        f"Validate: interview 5 people from the receipts/communities in the report ({row['url']}). Pain score: {details.get('pain_score') or 'not captured'}/10.",
        f"Build MVP around: {details.get('what_you_sell') or 'the core offer in the pitch'}. Pricing signal: {details.get('pricing') or 'see report'}.",
        f"Reach: {details.get('demands') or 'channels per report'} — content/demo-first outreach; Sir approves every send/post.",
        f"Close+collect: first revenue target {details.get('first_revenue') or 'per report'}; invoice only through Sir-approved rails.",
        f"Watch the named risk: {details.get('biggest_risk') or 'see report'}.",
    ]
    marketing_hooks: list[str] = []
    try:
        import contentwork

        hooks = contentwork.generate_hooks(row["title"], "general", 5)
        marketing_hooks = [h.get("text", "") if isinstance(h, dict) else str(h)
                           for h in (hooks.get("hooks") or [])][:5]
    except Exception:  # noqa: BLE001 - marketing draft is best-effort
        marketing_hooks = []
    status = "active"
    try:
        created = wealthengine.opportunity_add(
            title=idea_view["title"], sector=sector,
            demand=verdict["scores"]["demand"], ability=verdict["scores"]["ability"],
            access=verdict["scores"]["access"], profit=verdict["scores"]["profit"],
            speed=verdict["scores"]["speed"],
            expected_value=year_one, currency="USD", cost_estimate=None,
            next_action=plan_steps[0], owner="JARVIS",
            buyer=(details.get("who_its_for") or "")[:300],
            offer=(details.get("what_you_sell") or "")[:300],
            price_notes=details.get("pricing", ""), stop_limit="3 validated attempts without progress",
            status=status)
    except wealthengine.WealthEngineError:
        created = wealthengine.opportunity_add(
            title=idea_view["title"], sector=sector,
            demand=verdict["scores"]["demand"], ability=verdict["scores"]["ability"],
            access=verdict["scores"]["access"], profit=verdict["scores"]["profit"],
            speed=verdict["scores"]["speed"],
            expected_value=year_one, currency="USD",
            next_action=plan_steps[0], owner="JARVIS",
            buyer=(details.get("who_its_for") or "")[:300],
            offer=(details.get("what_you_sell") or "")[:300],
            price_notes=details.get("pricing", ""), stop_limit="3 validated attempts without progress",
            status="queued")
        status = "queued (3 already active)"
    opp_id = created["opportunity"]["id"]
    details.update({"build_plan": plan_steps, "marketing_hooks": marketing_hooks,
                    "verdict": verdict, "engine_opportunity_id": opp_id})
    with db.connect() as conn:
        conn.execute(
            "UPDATE harvested_ideas SET details_json=?,verdict_json=?,engine_opportunity_id=?,"
            "category=?,arr_range=?,downloads_text=?,ib_index=? WHERE id=?",
            (json.dumps(details), json.dumps(verdict), opp_id,
             row["category"] or details.get("category", ""),
             row["arr_range"] or details.get("arr_range", ""),
             row["downloads_text"] or details.get("downloads_text", ""),
             details.get("ib_index") if details.get("ib_index") is not None else row.get("ib_index"),
             row["id"]))
    return {"idea": row["title"], "slug": row["slug"], "verdict": verdict,
            "engine_opportunity_id": opp_id, "pipeline_status": status,
            "build_plan": plan_steps, "marketing_hooks": marketing_hooks,
            "honest_note": ("Plan + pipeline opened. Building/monetising still needs Sir's "
                            "accounts, approvals and payment setup — JARVIS drafts and "
                            "prepares; Sir sends, spends, signs and collects.")}


def export_google() -> dict[str, Any]:
    """Save every harvested idea to Google Workspace (Sheets append when
    authorised+configured) and always write a local CSV artifact first."""
    import appsync

    with db.connect() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT slug,title,category,ib_index,downloads_text,arr_range,url,verdict_json,"
            "engine_opportunity_id,first_seen_at,last_seen_at FROM harvested_ideas "
            "ORDER BY first_seen_at").fetchall()]
    if not rows:
        raise IdeaHuntError("No harvested ideas yet — run ideabrowser_hunt first.")
    out_dir = _data_dir() / "idea_hunts"
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = utc_iso().replace(":", "").replace("-", "")[:15]
    csv_path = out_dir / f"idea_hunt_{stamp}.csv"
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["slug", "title", "category", "ib_index", "downloads", "arr_range",
                     "url", "verdict_total", "pursue", "engine_opportunity_id",
                     "first_seen", "last_seen"])
    sheet_rows: list[list[Any]] = []
    for row in rows:
        try:
            verdict = json.loads(row["verdict_json"] or "{}")
        except json.JSONDecodeError:
            verdict = {}
        cells = [row["slug"], row["title"], row["category"], row["ib_index"] or "",
                 row["downloads_text"], row["arr_range"], row["url"],
                 verdict.get("total", ""), verdict.get("pursue", ""),
                 row["engine_opportunity_id"], row["first_seen_at"], row["last_seen_at"]]
        writer.writerow(cells)
        sheet_rows.append(cells)
    csv_path.write_text(buffer.getvalue(), encoding="utf-8")

    google = appsync.google_status()
    cfg: dict[str, Any] = {}
    cfg_path = _data_dir() / "ideahunt_google.json"
    if cfg_path.exists():
        try:
            cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            cfg = {}
    spreadsheet_id = str(cfg.get("spreadsheet_id") or "").strip()
    if google.get("authorised") and spreadsheet_id and not spreadsheet_id.startswith("PASTE_"):
        appsync.gsheets_append(spreadsheet_id, str(cfg.get("range") or "A1"), sheet_rows)
        with db.connect() as conn:
            conn.execute("UPDATE harvested_ideas SET exported_at=?", (utc_iso(),))
        return {"ideas": len(rows), "artifact": str(csv_path),
                "google_sheet_appended": len(sheet_rows), "spreadsheet_id": spreadsheet_id,
                "note": "All harvested ideas appended to Sir's Google Sheet."}
    steps = []
    if not google.get("authorised"):
        steps.append("Connect Google once: python scripts/connect_google.py (guide docs/APP_INTEGRATIONS.md).")
    if not spreadsheet_id:
        steps.append("Create a Google Sheet (e.g. 'JARVIS Idea Hunts'), then paste its id into "
                     "data/ideahunt_google.json as {\"spreadsheet_id\": \"...\"}.")
    return {"ideas": len(rows), "artifact": str(csv_path),
            "google_sheet_appended": 0, "steps": steps,
            "note": ("Local CSV artifact written. Google export pending the steps above — "
                     "nothing was sent anywhere without authorisation.")}
