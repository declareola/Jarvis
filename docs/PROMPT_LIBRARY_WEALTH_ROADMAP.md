# Prompt Library v2 + Billionaire 2027 — build record and roadmap

**Sources (filed in `docs/`):**
- `JARVIS_Omega_Prompt_Library_v2.pdf` — "J.A.R.V.I.S. OMEGA Master Prompt
  Library and Specialist Agent Operating Standard v2.0" (38 pp.)
- `BILLIONAIRE_2027_Wealth_Charter.pdf` — "BILLIONAIRE 2027 Personal Wealth
  Intelligence, Business Development and Execution Charter v3.0" (33 pp.; the
  supplied filename said Writing2)

**Built (this change):** `agentframework.py`, `wealth.py`, `lifeops.py`,
`contentwork.py`; 15 new tables + helpers in `db.py`; 46 new tools (300 total;
`repurpose_text` extended, not duplicated); ~45 endpoints under
`/api/library/*`, `/api/wealth/*`, `/api/life/*`, `/api/content/*`; 11 new
specialists (29 total); framework bound into every system prompt
(`core_prompt`); wealth section in the daily briefing + a "Wealth 2027"
frontend view; `tests/test_prompt_library_wealth.py` (32 tests; suite 193).

## Writing 1 audit — what already existed vs what was built

| # | Specialist mega-prompt | Delivered by | Status |
|---|---|---|---|
| 01 | Email intelligence | **new** `email_triage` tool + `email` specialist (briefing division) | Built; needs email config to read live mail |
| 02 | Meeting intelligence | **new** `process_meeting` (owner/deadline extraction) + `meetings` specialist | Built |
| 03 | Executive reporting / BI | existing business/finance + **new** `reporting` specialist | Built (addendum) |
| 04 | Personal executive / daily ops | existing `operations` + briefing | Already existed |
| 05 | Skills-to-income | existing `mentor` + **new** `income` specialist; wealth service portfolio | Built |
| 06 | Client acquisition / proposals | existing `business` + **new** `sales` specialist; grant/proposal drafting in `wealth` | Built |
| 07 | Pricing / cost / profitability | **new** `price_analysis` + `pricing` specialist | Built |
| 08 | Career / CV / jobs | **new** job applications + `cv_match` (named gaps) + `career` specialist | Built |
| 09 | Content strategy | existing `author` + **new** `content_plan` + `content` specialist | Built |
| 10 | Hooks / openings | **new** `generate_hooks` (templates; statistics never invented) | Built |
| 11 | Editing / rewriting | existing `chief_editor` + **new** `edit_text` (mechanical, readability measured) | Built |
| 12 | Multi-format repurposing | existing `repurpose_text` **extended** with Writing-1 formats | Built |
| 13 | Personal finance / budget | existing `finance` division + wealth positions | Already existed |
| 14 | Bill / contract / document intelligence | existing `legal` + documents + **new** `contracts` specialist | Built (addendum) |
| 15 | Meal / household / shopping | **new** household inventory, meal planner (allergy-aware) + `household` specialist | Built |
| 16 | Travel / logistics | **new** `build_itinerary` (buffer validation; booking stays Sir's L3) | Built |
| 17 | Personal teacher | existing `mentor`/`learning` + **new** `teacher` specialist | Built (addendum) |
| 18 | Research / verification / fact-checking | existing JSII `research` division | Already existed |

**Framework pieces built:** operating principles + 7-stage protocol +
L1–L4 permissions + memory categories bound into every prompt
(`agentframework.framework_prompt`); 18 mega-prompts seeded as agent
definitions (`register_library_agents`); 100-point scorecard with
security-violation override (`evaluate_agent`); deterministic delegation
(`route_task`); technology evaluation register with the ten named candidates
seeded as *candidates, none adopted* (`seed_tech_candidates`); output QA
checklist helper.

## Writing 2 audit — charter parts

- **Principal profile (Assignment A):** recorded in `wealth.PRINCIPAL_PROFILE`
  from the charter text, with `facts_requiring_confirmation` (ITECH GROUPS
  relationship, current employment constraints, verified net worth,
  billionaire-currency definition, legal entities/IP). Nothing assumed.
- **Opportunity radar (§9):** official-source register (BOI, NITDA, FMCIDE,
  iDICE, SMEDAN, BPE + international bodies); `wealth_radar_scan` stages
  scored records. **Honest state:** needs a search provider
  (`JARVIS_SEARXNG_URL` / Brave) — otherwise it fails plainly with the
  source list. Daily/weekly/monthly cadence rides the existing scheduler;
  no monitoring is claimed between sessions without a live process.
- **Assessment & ranking (§10):** the exact 100-point weights (eligibility
  15, demand 15, value 15, execution 15, speed 10, capital efficiency 10,
  scalability 10, strategic 5, advantage 5) + four gates
  (demand/competence/economics/validation). Missing criteria score zero
  and are named; a large amount alone cannot inflate the score.
- **Grant office (§11):** 9-stage workflow, 19-document package skeleton,
  integrity rules (no fabricated registration/partnerships/awards/matching
  funds). Submission remains approval-gated at Stage 7→8.
- **Immediate revenue (§12):** 12-service candidate portfolio with
  competence classes (4 demonstrated, 6 developing, 2 potential) — candidates
  to validate with Sir, **not** advertised offers.
- **Portfolio (§13–15):** 9 existing projects seeded as commercialisation
  assessments (AfriScope AI, Decision Layer, PAIOS, Enterprise/Strategic
  Intelligence Institute, Prime Time World, OLAR Couture, publishing/IP, IT
  consulting, and **ITECH GROUPS NIGERIA** — Sir-confirmed new business,
  pre-revenue) with classes A–F to be confirmed; pricing unpriced
  (`unknown`) until Sir/market evidence supplies it.
- **Business measurement (Sir, Dec 2026):** `business_transactions` ledger +
  `business_performance` measure ITECH (and any business) per currency —
  income, expenses, net, monthly series — from an honest zero baseline.
  Currencies are never summed together.
- **Target (Sir-confirmed, Dec 2026): USD 1 billion** by 2027-12-31, recorded
  confirmed in the target register through the approval flow; NGN shows
  "not chosen".
- **Wealth strategy (§14):** ownership-first valuation helper — a multiple
  must be supplied from comparables, never invented; paper value labelled
  not-liquid-wealth.
- **Command centre (§16):** five dashboards computed live from registers
  (positions/invoices/opportunities/assessments/target). Mixed-currency
  warning; verified vs recorded net worth separated.
- **Transparency (§17):** enforced structurally — send/submit/sign/pay tools
  remain approval-gated; `set_wealth_target` is approval-gated precisely
  because the ₦1bn-vs-$1bn definition is Sir's decision.
- **Daily briefing (§23) / weekly review (§24):** daily briefing tool +
  briefing-card integration built; weekly review composes from the same
  registers on request (no unattended claim).
- **Legal/ethical (§18):** jurisdiction watchlist recorded in the charter
  profile; document specialist flags professional review instead of giving
  legal advice.

## Decisions only Sir can make (blocking honest progress)

1. ~~**Billionaire definition:** ₦1bn or US$1bn?~~ **DONE — USD 1bn confirmed by Sir (Dec 2026)**, recorded in the target register; gap now computes against recorded verified net worth.
2. **Starting position:** verified assets/liabilities per currency to seed
   `wealth_position_add` (verified flag needs a source note). Until seeded,
   the gap correctly shows the full USD 1bn.
3. ~~**ITECH GROUPS NIGERIA relationship?**~~ **DONE — Sir's new business, pre-revenue**; measurement ledger live from an honest zero. Registration/tax formalisation details remain to be recorded as they happen.
4. **First services:** confirm which of the 4 demonstrated services to
   productise first, with real delivery capacity and pricing.
5. **Providers:** web search (radar), email reading (triage) — config in
   `.env`, same Sir-side list as before.

Full production/go-live instructions for every remaining item:
`docs/GO_LIVE_2027.md`.

## Deliberately not built (would be dishonest or unsafe)

- Auto-submission of grants/proposals, auto-sending email, auto-posting
  content, booking/purchasing — all L3/L4 by both documents' own rules.
- Invented prices, statistics, company valuations, or "ten opportunities"
  to hit a quota (charter Assignment C forbids manufacturing).
- Continuous background monitoring claims without a live scheduled process.
