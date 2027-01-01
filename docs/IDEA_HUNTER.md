# Idea Hunter — IdeaBrowser, every day, into Google Workspace

JARVIS reverse-engineers the **public** structure of
[ideabrowser.com](https://www.ideabrowser.com), hunts it daily for new ideas,
stores full detail on each, scores them with the Wealth Engine screen,
exports them to Sir's Google Workspace, and — when Sir promotes one —
opens it as a Wealth Engine opportunity with a concrete build + marketing
plan.

## The hard boundary (read this first)

**Anonymous public pages only.** The harvester reads:

- the homepage — today's free idea in full, plus the numbered public cards;
- public `/idea/{slug}` report pages (the free public sections).

It **never** logs in, never uses credentials, and never touches the Pro
paywall (US$1,499/yr unlocks the 2,000+ idea database, filters and the
Research Agent). `_fetch_html` refuses any URL outside ideabrowser.com,
caps responses at 2 MB, and identifies as `JARVIS-IdeaHunter/1.0`. If the
site is unreachable JARVIS says so plainly — it never invents ideas.

## What each idea page publishes (the reverse-engineered schema)

From the public pages: title, **IB Index** (its own score), category
(e.g. `SaaS`, `B2B2C · SaaS`), **ARR ceiling range**, monthly downloads,
demands (Hosting / Local sales / Operations / Content / Technical),
realities (first revenue window, **capital in**, difficulty), the pitch,
who it's for, the gap, why now, at-a-glance (pricing, year-one, ceiling),
what you sell, biggest risk, competitors, and pain receipts scored x/10
with sourced quotes. That is the detail JARVIS captures.

## Daily hunt

- Runs once per UTC day from the server's due-chore sweep
  (`ideabrowser.daily_hunt`), and on demand via `ideabrowser_hunt`.
- New slugs are stored in `harvested_ideas` (deduped by slug) with IB
  Index, ARR, downloads, category, summary; full detail is fetched when
  an idea is promoted.
- Sir gets a notification when new ideas land.

## "Is it worth building?" — the verdict

`verdict_for` maps IdeaBrowser's published metrics onto the Wealth Engine
screen **transparently** (the mapping rationale is returned with every
verdict):

- profit ← ARR ceiling (≥$2M→5 … < $500K→2)
- speed ← first-revenue window (≤45d→5 … >180d→2)
- demand ← pain score + downloads
- ability ← needs (technical SaaS 4, local-sales ops 2, content 3)
- access ← needs (local sales 2, content 4, default 3)

Then the real Wealth Engine rules apply: pursue needs ≥18/25 with no 0s
or 1s, and the red-flag screen (upfront fees, guaranteed returns,
recruitment, anonymous, unlawful) rejects outright. `ideabrowser_shortlist`
lists only ideas that pass.

## Google Workspace export

`idea_export_google` exports the hunted ideas into Sir's Google
Workspace. JARVIS writes a local CSV artifact (`data/idea_hunts/`) as the
always-available record, and **also appends to Sir's Google Sheet** when
Google is authorised and the sheet id is configured
(`data/ideahunt_google.json`), e.g. `{"spreadsheet_id": "…"}`. The export
tool is approval-gated (Sir approves the write). Setup: authorise Google
once through the existing Google connector, create a sheet titled
"IdeaBrowser hunts", paste its id into `data/ideahunt_google.json`.
Without that config JARVIS returns the exact steps instead of pretending.

## Promote → build → market → money (the honest pipeline)

`idea_promote` fetches the full public report, re-scores it, refuses
red-flagged ideas, and opens a **Wealth Engine opportunity** (active if a
slot is free, otherwise queued) with:

1. a five-step build plan (validate via the receipts → MVP around
   "what you sell" → content/demo reach with Sir approving sends →
   collect revenue via Sir-approved rails → watch the named biggest risk);
2. marketing hooks drafted for the idea (Sir approves every send);
3. the opportunity then flows through the normal Wealth Engine stages —
   attempts logged, stalls diagnosed, reports over **recorded** cash only.

JARVIS will not fake revenue, send marketing, or collect payments
silently: every money/send step stops at Sir's approval, per standing
rules. The pipeline is real; the cash is Sir's to approve and record.

## Tools

| Tool | Approval | Purpose |
|---|---|---|
| `ideabrowser_hunt` | no (read) | Hunt now; returns new ids |
| `ideabrowser_ideas_list` | no (read, L1) | Stored ideas |
| `ideabrowser_shortlist` | no (read, L1) | Ideas passing the Wealth screen |
| `idea_promote` | no (internal) | Full report → Wealth Engine opportunity + build/marketing plan |
| `idea_export_google` | **yes (L3)** | CSV artifact + Google Sheets append |

Governance: `idea_hunter` is an L2 cognition domain; the list/shortlist
reads are L1 (auto-approved inside their bounds).
