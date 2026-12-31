# Five difficult cases — second live run, 31 Dec 2026 (rerun)

Sir asked for the same five analyses again. Same constructed facts as
`docs/CASE_RUN_2026-12-31.md`, driven through JARVIS's live HTTP API in this
sandbox. For a clean, comparable pass the **sandbox register was reset**
first (this sandbox's database only — Sir's PC is untouched). Two changes
since the first run are now in force and under test here: the cashflow
forecast fix (`eea38f5`) and Sir's Investigative Communication Protocol
(`90e3285`). As before, no chat model is configured in this sandbox, so
JARVIS was operated through its own API/tool layer; every figure below is
JARVIS's computed output on labelled scenario inputs.

**Headline:** all five analytical outcomes reproduced exactly. The forecast
worked first-pass this time, the protocol sections are live in dossiers,
exports, briefing and digest, and the rerun caught one real bug — a silently
dropped date field — now fixed and regression-tested (see "Error found").

## Case 1 — "Operation BlueHarbour" (Institute, forensic)

Investigation `a14f1ce63b37`. Ledger identical to run 1: 8 items
(3 verified_fact, 1 official_allegation, 3 third_party_allegation,
1 unverified), primary share 50%, 6 independent families, 1 contradiction,
**no finding corroborated** (the three blogs are one `blog-network` family).
Confidence **LOW, score 1** with the same three reasons. Same-role verify
refused (HTTP 400); independent fact-checker **conditional**; published and
exported (`investigative_dossier-cfb5d6ff2199.html`) through approval gates.

New since run 1 — the protocol layer, live in the dossier:

- **What/why/how** populated from the ledger (question, established claims,
  affected subject, consequences by financial/legal/reputational class).
- **5 follow-up questions**, each derived from a genuine gap: second-family
  confirmation for the three single-family findings, what resolves the
  authority-statement contradiction, and how to settle the unverified
  "rival firm's dredgers" claim.
- **4 structured recommendations** (3 immediate: independent verification,
  seek confirmation, address the contradiction; 1 medium: resolve the
  unverified item), each with reason, expected outcome, owner and
  information still required.
- Export carries all 14 sections, including "What, why and how", "Findings
  explained — meaning, limits and action", "Follow-up questions for Sir"
  and "Recommendations".

## Case 2 — "Circular 2026" (Policy bureau)

Investigation `eb85cbac4e2b`. Confidence **HIGH, score 4** (capital claim
corroborated by gazette + regulator site), verification **pass**, published
as regulatory alert `60599f37b036` — identical to run 1. Protocol fields at
dossier-build: 2 follow-ups (the liquidity-reporting claim still rests on
one family; verifier assignment — asked at build time, before the
fact-checker pass ran, so the dossier snapshot honestly shows the gap as it
stood then) and 3 immediate recommendations. The merger warning stayed an
allegation and the ₦2–4bn compliance cost an inference, as designed.

## Case 3 — HarbourWatch bid (decision engine + digital twin)

Identical arithmetic: Partner ₦26.1m EV > Solo ₦25.65m > Skip ₦0;
recommendation **Partner with incumbent**. Twin: partnered 1,280 min /
₦1.48m per cycle vs solo 1,980 min / ₦4.23m (bottleneck "Build &
integrate") — partnered fastest **and** cheapest, agreeing with the
decision engine from independent inputs.

## Case 4 — Money stress

Correct **first-pass** this time (correct field names seeded up front):

- Actual income ₦16.9m · projected unpaid ₦3.4m (INV-7781, overdue) ·
  committed debts ₦6.0m — the separation held immediately.
- Budgets over: operations ₦430k/₦400k, tools ₦240k/₦50k.
- Anomaly fired first-pass: transport ₦890k vs ₦92.5k prior-3-month average
  = **9.62×**.
- **Forecast fix verified live:** `months_observed` is now the trailing
  window 2026-07…2026-12. Income: moving average, last ₦2.2m, in-sample
  MAPE 62.1% (the engine continues to report honestly that lumpy income
  forecasts poorly). Expenses: linear trend, last ₦1.56m, slope
  +₦273k/month; next steps ₦1.60m / ₦1.87m / ₦2.15m.

## Case 5 — Convergence week

Project `87a0e0a79feb` stalled 45 days with the same 6-step recovery plan;
overdue retainer commitment (Ada — bank COO); "Morning run" below target.
Proactive scan: the same 7 alerts (2 budget breaches, legal deadline +
invoice overdue on INV-7781, commitment overdue, stalled project,
subscription renewing). Re-scan proof: `alert_count 7,
notifications_sent 0, dedupe_suppressed 7` — no repeat nagging.

Briefing now recommends in structured form, live from the registers:
"Clear the overdue commitment: Send signed retainer to bank client"
(immediate, owner Sir, still required: with Ada), plus medium-priority
reviews of both breached budgets (tools at 480% asks Sir's raise-or-cut
decision). The weekly digest generated cleanly and its protocol fields were
**empty — correctly**: its questions/recommendations derive only from the
verification backlog and overdue watch topics, both zero after the two
publications. No material gaps, no questions asked (§4 working as designed).

## Error found by this rerun — and corrected

**What was wrong.** HTTP `POST /api/tasks` silently ignored the `due`
field (the name the *tool* layer accepts) and stored `due_at = null`. The
rerun driver used `due`, as the first run's fix-up had, so the board-prep
task was dateless and the 2 Jan same-day conflict was **missed** on the
first dashboard read. Diagnosis corrected a run-1 misattribution: the
first run's record blamed "strict schemas rejecting `due_at`"; in fact
`due_at` was accepted all along (that main-pass task is what produced run
1's conflict once the commitment was seeded), and `due` was the field being
silently dropped — the dangerous kind of failure, because nothing complained.

**Effect.** Case 5's conflict detection only; no other case used `due` on
HTTP (commitments and invoices consistently use `due_at`).

**Fix.** `TaskIn` now forbids unknown fields (HTTP 422, plain failure) and
accepts `due` on both POST and PATCH, parsed through the same
`parse_lagos_time` the tool layer uses; giving both `due` and `due_at`, or
an unparseable `due`, returns 400. Regression test added
(`test_task_due_field_honoured_and_unknown_fields_rejected`); suite now
**141 passed**. Live proof on the very task that exposed it: PATCH with
`due` stored `due_at 2027-01-02T16:17:11Z`; an unknown-field POST returned
422; the dashboard then reported the 2 Jan conflict (bid defence 12:17Z vs
board prep 16:17Z — same Lagos day).

**Do prior findings need reconsideration?** Run 1's Case 5 conflict
conclusion stands — it was produced by a correctly stored task. Run 1's
*explanation* of the seeding failures is corrected by this note. No
published product is affected. One residual: other request models may share
the silent-drop pattern; an audit is queued in `TODO.md`.

## Wrap-up

Institute: 2 investigations published, 13 evidence items, 54% primary-source
share. Capability map 26/26. Analytical outcomes **identical to run 1** on
all five cases; the deltas are the forecast working first-pass, protocol
sections live throughout, and one real bug found, fixed and proven.
