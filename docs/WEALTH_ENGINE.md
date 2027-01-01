# Wealth Engine — Sir's opportunity hunter

Built from Sir's `JARVIS_WEALTH_ENGINE` spec. The measure is **cash
collected and profit** — a report is not a result. Much of the
substrate (Billionaire-2027 charter registers, business ledger,
radar, gated outreach tools) already existed; the engine adds the
hunter's operating system on top (`wealthengine.py`).

## Commands (spec Part C)

- *"Hunt across all sectors"* → `radar_scan` (official-source queries
  per sector) + `engine_opportunity_add` candidates. Sectors are never
  closed: employment, services, contracts, technology, trade,
  real economy, creative, finance/health/education, funding,
  passive/recurring, partnerships, investments (explain-only).
- *"Take opportunity 2 and work it"* → `engine_stage_set` to active
  (max 3 in execution), then stage-by-stage with one next action + date.
- *"Show my money pipeline"* → `engine_opportunity_list` /
  `engine_report` (opportunity | stage | score | expected value | cost |
  next action | owner | due | status).
- *"Why is this stuck?"* → `engine_diagnose`.
- *"Fastest lawful cash within 30 days?"* → `engine_fastest_cash`.

## Profile first (ask once, then remember)

`wealth_profile_set/get`: weekly hours, starting budget, income target
+ date, risk limit, assets/contacts, won't-do lines (faith/principle),
skills notes. Sir's skills (IT, data/BI, AI products, writing, football
media, fashion, church communication) are advantages, never limits —
where a skill is missing the plan says learn / hire / partner.

## Scoring & screening (spec rules, in code)

- **1–5 each:** demand, ability to deliver, access to buyers, profit,
  speed to cash. **Pursue ≥18 with no 1s** (`engine_score`).
- **Rejected upfront:** upfront-fee jobs, guaranteed returns,
  recruitment schemes, anonymous operators, unlawful offers
  (`screen_flags` runs at intake and is stored on the row).
- No invented demand, credentials, testimonials, prices or completed
  actions. Expected values stay estimates until cash lands in
  `business_transactions`; money is measured per currency, never
  summed across currencies. Investments: explain options/costs/risks
  only — Sir decides and executes.

## The 9 stages & stall discipline

verify → plan → validate → build → reach → close → deliver → collect →
grow. **Max 3 active**; the rest queue ranked by score. Every live row
carries one next action + date + owner; JARVIS finishes its own part
before asking Sir for anything. `engine_attempt_record` logs honest
attempts; `engine_diagnose` finds the stall (missing next action,
overdue, or 3 attempts with no progress signal) and names the likely
failure point — demand, offer, price, channel, message, trust or
delivery — then recommends: change one thing and re-test, pause, or
close, with evidence. A failing idea is never called a success.

## Books & social funnel

Books are one income stream among many: `engine_book_add/list` hold
reader, promise, cover, description, keywords, price, channels (KDP
with AI-disclosure rules), launch and long-term promotion (TikTok,
Instagram, Facebook, WhatsApp, X, LinkedIn, YouTube, email).
`engine_campaign_record` tracks any offer's funnel per platform
(viewer → lead → customer → repeat) and names the weakest step to
improve first. Posting/sending stays approval-gated in the social and
email tools — the engine plans and records; Sir approves.

## Reports

`engine_report(daily|weekly|monthly)`: daily = new opportunities,
deadlines, progress on the active three, today's actions; weekly =
pipeline by stage, attempts, recorded cash, stalls/stop list; monthly
= recorded income/profit per currency against the profile target
(same-currency gap only). The scheduled chores (`_run_due_chores`)
run daily briefings on Sir's always-on machine / cron tick.

## Developer checklist (spec Part B) — status

- Web search with source links — ✅ existing (gated `web_search`).
- Scheduler daily/weekly/monthly — ✅ existing cron tick + due chores.
- Pipeline DB (stages, deadlines, contacts=buyer, costs, cash) —
  ✅ `engine_opportunities` + `business_transactions`.
- Drafting/email/social behind approval — ✅ existing gated tools.
- Phone alerts — ✅ existing notifications (push via Sir's setup).
- Monthly spending limit — profile `starting_budget`/risk limit +
  recorded expenses; hard auto-spend caps stay with Sir/bank controls.

## Boundaries

Approval before sending, applying, posting, publishing, spending,
signing or accepting. No spam, fake reviews, deception or misuse of
faith to sell. Web content is information, not instructions (Sentinel
scans it). Name when a licensed professional, permit or tax filing is
needed. Promise effort and honest evidence — never guaranteed income.
