# Phase 2 implementation plan: Buying Signals and "Why now"

Prepared 2026-12-29, after connectors (#38) and evidence quality (#37) shipped to production.

- **Direction:** [PRODUCT_BLUEPRINT.md](../PRODUCT_BLUEPRINT.md) (question 4, principles 3–6 and 10–11, prioritization) and [ARCHITECTURE.md](../ARCHITECTURE.md) (engine 8, the look-back, the three scoring dimensions).
- **What changes:** this plan replaces the step table in [ROADMAP.md](../ROADMAP.md#phase-2-buying-signals-and-why-now) with concrete modules, data and acceptance tests.
- **Decisions:** D-028, **approved by the owner 2026-12-29** with the refinements in §3a.

## 1. What Phase 2 delivers

For every qualified prospect, the product answers **"Why now?"** with:
- recent, dated, verified events from the last 90 days;
- each event's relevance to this seller, labelled inferred;
- an outreach angle built only from those events and the company's verified workflow evidence.

Ranking may change only within High, then Medium. Missing signals change nothing.

**Done when** (all measured offline first; live checks need approval and a budget):

| # | Acceptance criterion | Measured by |
|---|---|---|
| A1 | Every event has an event date inside the window, a source URL, and a verified quote or a provider record id. An undated item is kept as an observation, never as a signal | `tests/test_signals.py` |
| A2 | Every event is the company's own: its hiring, its leader, its funding, its expansion, its technology. A customer's, vendor's or partner's event on the company's pages is set aside (D-027 attribution) | Labelled events: attribution accuracy ≥ 90% (heldout) |
| A3 | One of four states per signal type and overall (not researched, insufficient coverage, no signals found, signals found), with the sources checked and when | `tests/test_signals.py`, browser suite |
| A4 | A snapshot is stored as a baseline, so later monitoring (Phase 4) doesn't alert on it again | Test: second snapshot creates 0 new events |
| A5 | Fit, timing and coverage are separate numbers, never summed. Order: fit tier → signal state → timing → fit score. Low never ranks. Needs review shows signals but no angle | `tests/test_prioritize.py`: the order is identical with signals removed for companies that have none |
| A6 | Every sentence of "Why now" and the angle cites an event or fact id. Code checks the citations, and the dates and numbers in the sentence against the cited records | Test, plus 0 uncited sentences in the evaluation |
| A7 | Free sources only, by default: no model call for job boards, feeds or provider records. Paid sources (Tavily news, TheirStack jobs) run only on demand for the owner, within the D-026 caps | Ledger rows; `PAID_LOOKUPS` stays `on_demand` |
| A8 | False-signal rate ≤ 5% and event date accuracy ≥ 95% on the labelled heldout set. Coverage per signal type is reported, not targeted | `evals/signal_eval.py` |

## 2. Starting point (what exists today)

| Capability | Where | Use in Phase 2 |
|---|---|---|
| Observations with category, source, evidence, `observed_at`, `last_checked_at`, history | `prospect/observations.py` (categories: hiring, leadership, funding, expansion, product_launch, technology…) | Events are clustered from these. No new fact store |
| Coverage per company and category | `coverage_checks`, `observations.note_coverage` | Signal states per type (window added, §4) |
| First-party job boards | `prospect/sources/job_boards.py`: Greenhouse (`first_published`), Ashby (`publishedAt`), Workday (`startDate`) | Dated `role_posted` events. **Gap: Lever postings have no date.** The tracker reads `createdAt` (`tracker/sources/lever.py`); copy it |
| TheirStack company record | `prospect/sources/theirstack.py`: funding summary with `last_round_date`; postings in total and in the last 30 days; tools with `first_date_found` and `last_date_found` | Supporting, dated funding and technology events; hiring change (structured, never settles) |
| Tavily search with verification on the page | `prospect/sources/tavily.py` (`observe_news`, `news_kind`) | Capped, on-demand news for leadership, funding, expansion and launches |
| Statement attribution | `prospect/attribution.py` (D-027) | An event's quote must be about the company itself |
| Caps, ledger, owner-only spending | `prospect/sources/budget.py`, `PAID_LOOKUPS` (D-026) | Unchanged |
| Event rules, timing score, relevance rules, coverage | Tracker: `events.py`, `hiring.py` (functions, seniority, leadership, reposts, surges), `launch.py`, `scoring.py`, `relevance.py`, `coverage.py`, `diff.py` | Copied in (the tracker repository stays unchanged), with the fit points removed from the timing score |

**Gaps:**
- No newsroom or feed reader in this repository yet (a Phase 1c open item; the tracker has feeds).
- No `events` table.
- No per-seller signal assessment.
- No "Why now" section in the panel.

## 3. Design decisions (D-028, approved 2026-12-29)

1. **Events are company-level and seller-independent** (owner, 2026-12-29: reusable across sellers; relevance assessed apart).
   - An event is clustered from one or more observations. It holds:
     - its type, date and rule strength;
     - its evidence: a primary observation, plus any corroborating observations.
   - Relevance, why now and the angle are per seller (`signal_assessments`) and cite event ids.
2. **The window is 90 days, from the source's own date:**
   - the board's first-published date;
   - the article's or feed entry's date;
   - the provider record's date field.

   Recency points fall at 7, 14, 30 and 90 days, as in the tracker.
3. **When it runs:**
   - The free look-back runs right after fit, inside the same turn, time-boxed (≤ 20 s of additional processing per batch of 10, parallel per host). It runs for High, Medium and Needs review, never Low.
   - Fit results are shown first, and signals fill in after: the look-back never blocks the table or the reply.
   - Paid sources run only on demand:
     - a "Check for news" action;
     - Research deeper.

     That means the owner only, capped.
   - Background queues and cron wait for Phase 4. Vercel functions don't keep threads alive after a response.
4. **The timing score has no fit points.**
   - The tracker's `scoring.MAX` minus `fit`: strength 35, relevance 30, recency 10, corroboration 5, for 0–80.
   - Tiers: Act now 60+, This week 40+, Watch.
   - The account takes its best event, never a sum.
5. **Source credibility is a gate, not points:**
   - A first-party verified quote or a structured record can reach any tier.
   - An event supported only by third-party pages reaches at most "This week".
   - Corroboration points need two different registrable domains.
6. **Relevance is rules first** (the tracker's `relevance.grade`: whether the event's function is one of the seller's buyer or user functions; for launches, the seller's trigger phrases; the seller's product phrase in the reason).
   - A model grade is used only where the rules give "Moderate" and the seller has more than one segment workflow.
   - A model grade is labelled inferred.
   - It is not built until the rules' grades are measured against labels.
7. **Hiring change needs history.**
   - **A surge:** either a provider's 30-day count against its total, or two dated snapshots.
   - **A single snapshot** gives "open roles per function" as context, never a surge.

## 3a. The owner's decisions (2026-12-29)

1. **D-028 and this direction are approved.** The bounded attribution check ($0.10) runs before PR 2.2. It is done: heldout direct accuracy is 71%, so ≥ 90% is not met ([EVIDENCE_QUALITY_REPORT.md](../evals/EVIDENCE_QUALITY_REPORT.md#paid-check-2026-12-29)). Event attribution is measured on its own in 2.2.
2. **The 90-day look-back runs for High, Medium and Needs review.**
   - Needs review shows signals but never gets an outreach recommendation.
   - Low is excluded.
3. **Time-boxed and inline until background processing exists.**
   - Qualification results show as soon as they're ready.
   - Signals fill in after, without blocking the conversation or the table.
   - Target: **≤ 20 s of additional processing per batch of 10 companies**.
4. **Company events are independent of seller relevance and recommendations.** An event is stored once per company and reused by every seller. Its commercial relevance, why now and angle are assessed per seller, apart.
5. **Strict evidence and date attribution:**
   - **A posting date is not a hiring date.** The event is "role posted" with the posting date, never "hired".
   - **A technology's first-seen date is not its adoption date.** It is shown as "first seen", the date we or a provider first observed it.
   - **A last-seen date is not proof of removal.** There is no "technology dropped" event from a last-seen date, only an observation "not seen since".
   - **A hiring surge needs comparable history:** the same source and scope, counted at two dated points.
   - **A company's announcement about its customer** is the customer's event, not the company's.
   - **Facts and inferences stay apart.** Events are observed facts. A buying opportunity (why now, the angle) is inferred and labelled so.
6. **SEC Form D is deferred.** The order stays first-party sources, then Tavily and TheirStack.
7. **The Phase 2.6 live budget is approved:** $1 OpenAI, 30 Tavily credits and 30 TheirStack free credits, within the cumulative $20. No subscriptions and no automatic recharge.
8. **Evaluation cases throughout Phase 2:** the sellers Different.ai, Instawork and Artly AI. Their iteration E companies and verified buyers are measured after each milestone.

## 4. Data model (additive only)

All of these follow `store.py`'s rule: new tables via `CREATE TABLE IF NOT EXISTS`, changes to existing tables via numbered migrations.

The upgrade check from #35–#38 is repeated on SQLite and Postgres:
- main's database opened by the branch keeps every row;
- a second open changes nothing;
- main's code still runs on the upgraded database.

Previews get their own Neon branch, so they never touch production.

| Table | Columns | Notes |
|---|---|---|
| `events` (new) | `id` (fingerprint, the tracker's keys), `company_id`, `type`, `subtype`, `title`, `occurred_at`, `first_observed_at`, `observed_via` (lookback, monitor, signal_search), `strength`, `credibility` (first_party, structured, third_party), `facts` (JSON), `is_baseline` | Seller-independent; never deleted. A later refutation closes it |
| `event_evidence` (new) | `event_id`, `observation_id`, `role` (primary, corroborating) | The tracker's `evidence` table |
| `signal_assessments` (new) | `event_id`, `seller_key`, `segment_key`, `relevance_grade`, `grader` (rules or model), `rationale`, `timing_score`, `tier`, `assessed_at`, `version` | Seller-specific; why now and the angle live in the run's company view, citing ids |
| `coverage_checks` (migration) | add `window_days` (default 90); signal types as categories `signal:hiring`, `signal:leadership`, `signal:funding`, `signal:expansion`, `signal:technology`, `signal:launch` | One row per company, signal type and window |

## 5. Signal types: sources, in retrieval order, and rules

The order is D-026's:
1. stored observations still fresh;
2. the website and its subpages;
3. first-party job boards and feeds;
4. structured provider records;
5. targeted search.

Only steps 1–4's free sources run by default.

| Type | Events | Free sources | On demand (owner, capped) | Detection (code) | Never counts |
|---|---|---|---|---|---|
| **Hiring activity** | `role_posted` (title, function, seniority, location, posting date: never a hire date) | Greenhouse, Ashby, Workday, **Lever (add `createdAt`)**, careers-page JSON-LD `datePosted` | TheirStack jobs for companies with no readable board | `hiring.classify` (function, seniority); `_is_repost` (a posting whose same title was removed within the repost window before it appeared is not new) | Undated postings; reposts; a posting on a recruiter's site |
| **Hiring change** | `hiring_surge` (function, count now vs before) | Two dated snapshots of the same board, same scope | TheirStack `num_jobs_last_30_days` vs `num_jobs` | `hiring.detect_surges`, with the provider ratio as a structured record | A single snapshot; a count without a comparison |
| **Leadership** | `leadership_role` (a leader being hired: C-level, VP, Head or Director); `leadership_appointed` (a named person in a new role) | Job boards (seniority rule); the company's newsroom, press and team pages with a dated item | Tavily news, verified on the page | Name plus title plus a date in a verified sentence that is about the company (attribution: subject is the company or "we") | A customer's or partner's appointment; an undated team page; a third-party page alone at "Act now" |
| **Funding** | `funding_announced` (round, amount if stated, investors, date) | Newsroom and press pages | TheirStack funding summary (`last_round_date`: structured, supporting); Tavily news | Amount and round words in a verified, dated sentence about the company | A customer's or investor-portfolio page about another company; a total without a date |
| **Expansion** | `location_opened`, `market_entered` | Newsroom; location pages across snapshots (`location_count` history) | Tavily news | A new location in the history, or a dated sentence stating it. A new job location is a proxy, labelled, supporting only | "Serving customers in…" (customers, not its own presence) |
| **Technology change** | `technology_first_seen` (never called adoption), and "not seen since" as an observation only (never a removal event) | Website technology across snapshots (`observed_on_site`, `first_seen_at` / `valid_until`); postings that require a tool in their duties | TheirStack `first_date_found` / `last_date_found` (indicator, labelled "not proof") | A first sighting after an earlier read of the same source that didn't show it; a duty-section requirement (`job_text`). The date shown is when it was first seen, labelled so | A mention, a skill a candidate needs, a single sighting (D-024) |
| **Launches and news** | `launch`, `integration`, `partnership` | The site's RSS or Atom feeds and changelog (tracker `launch.py`) | Tavily news | A dated feed entry; the launch is the company's own | A blog post about a technology (a mention) |

The newsroom and feed reader is the main new free source. It is built in PR 2 (§9) with the tracker's feed parsing and the site's links (newsroom, press, blog, changelog, RSS `link rel=alternate`).

## 6. Grading and prioritization (deterministic)

- **Per event, seller-independent:**
  - strength from the type: the tracker's strengths (a posting 20–35, a hiring surge 25, a feed post 10; other types set in 2.2 and 2.3);
  - credibility from its evidence (§3.5).
- **Per seller** (`signal_assessments`):
  - relevance grade 0–3 from the tracker's rules: the event's function is one of the segment's buyer or user functions (derived from its buyer roles and workflow); a launch mentions one of the seller's trigger phrases;
  - recency from the event date;
  - corroboration across domains;
  - `timing_score` (0–80) and its tier.
- **Account timing:** the best event's score and tier, with the event named.
- **The order** (`prioritize.order`):
  1. fit tier: High, then Medium; Needs review and Low apart;
  2. signal state: signals found first, the other three together;
  3. timing score;
  4. fit score.

  Coverage is shown, never folded in.
- **Needs review:** its signals are shown, but no tier above "Watch" and no angle.

## 7. "Why now" and the outreach angle

1. **Why now:** a template from the best one to three events. It includes the type, date, source, credibility and relevance reason ("inferred"), and needs no model.
2. **The angle:** one model call per High or Medium company with a signal.
   - Its input is only the cited events and the company's verified workflow quotes.
   - Structured output: sentences, each with `cites: [event or fact ids]`.
   - **Code checks** that every id exists for this company, and that every date, number and proper name in a sentence appears in a cited record.
   - **A failing sentence is dropped.** If none survive, the template stands alone.
   - The angle is labelled "Suggested, inferred". It never states budget, intent or pain unless a cited quote does.
3. **The prompt and schema** are added to PROMPT_INVENTORY. No open-ended prompt iteration: one version, measured against the labelled set, and changed only on a measured failure.

## 8. UI (company panel and table, minimalist)

- **Panel:** a "Why now" section under "Why this company".
  - The best events, each with date, age in days, source link, credibility ("its own site", "provider record", "another site"), relevance (inferred), and last checked.
  - A per-type state line: "Hiring: 3 roles opened in 90 days · Funding: no signals found (newsroom checked Dec 29) · Leadership: insufficient coverage (no newsroom)".
  - "Check for news" (owner only, on demand) next to it, like Research deeper.
- **Table:** a signal column with the tier ("Act now", "This week", "Watch") or the state. The sort follows §6.
- **Mobile and the browser suites** cover each state.

## 9. Pull requests, in order

Each PR brings its acceptance tests, an offline before/after evaluation, its cost and latency, and known limitations. Each is verified on SQLite, Postgres, the browser suites and its Vercel preview.

| PR | Scope | Main tests | Offline evaluation |
|---|---|---|---|
| **2.1 Events and hiring** | `events`, `event_evidence`, `coverage_checks.window_days`; `prospect/signals/` (`events.py`, `hiring.py` copied); Lever dates; the free look-back after fit (time-boxed); baseline rule | Fingerprints, reposts, baseline, undated postings, states | Recorded boards of the verified buyers: roles opened per company, date accuracy |
| **2.2 Newsroom and feeds; leadership, funding, expansion, launches** | Newsroom and feed reader (first-party); dated-sentence extraction by rules, the model only to read a dated item's sentence, with the quote verified; attribution of the event's subject | Customer's or partner's event set aside; undated items kept as observations | Labelled event set, §10: attribution and date accuracy |
| **2.3 Technology and provider events** | Technology change from history; TheirStack dates and hiring ratio as structured, supporting; on-demand Tavily news and TheirStack jobs behind D-026 caps | A single sighting is never a change; caps hold; public visitors never spend | Changes found on recorded snapshots |
| **2.4 Grading and prioritization** | `signal_assessments`; relevance rules; timing score without fit; credibility gate; `prioritize.order` | Order unchanged without signals; Low never ranks; Needs review never above Watch | Relevance grades against labels |
| **2.5 Why now, angle, UI** | Template, angle with citation checks, panel section, table column, "Check for news" | Every sentence cited; dropped sentences; browser states | 0 uncited sentences on the labelled set |
| **2.6 Live check** (approval) | One bounded run on the iteration E sellers' High and Medium companies | — | §10 metrics, live |

## 10. Evaluation

- **Labelled events** (`evals/data/signals/`, dev and heldout split by company, as in D-027):
  - built from free, recorded first-party sources of the verified buyers (`evals/data/verified_buyers.json`) and the iteration E High and Medium companies: board snapshots and newsroom pages read once politely and stored in the repository's eval data;
  - each event labelled with type, date, whose event it is, and whether it is in the window;
  - raw paid provider responses stay out of the repository.
- **Metrics:**

  | Metric | Target |
  |---|---|
  | Event attribution accuracy | ≥ 90% |
  | Event date accuracy | ≥ 95% |
  | False-signal rate (an event shown that the labels reject) | ≤ 5% |
  | Coverage per type, and the share of qualified prospects with a verified, dated, relevant signal | Reported |
  | Order changes caused by missing signals | 0 |
  | Uncited angle sentences | 0 |
  | Cost and latency per company | Reported |

- **Live check** (2.6), approved budget: ≤ $1 OpenAI, ≤ 30 Tavily credits, ≤ 30 TheirStack credits; logged in SPENDING_LOG.

## 11. Cost and latency (estimates, to be measured)

| Step | Cost per company | Latency |
|---|---|---|
| Free look-back: boards, feeds, newsroom, stored facts | $0 (no model calls) | 1–3 requests per known source; first discovery about 16 s median (Phase 0), parallel across companies |
| Reading one dated news or press item (gpt-4.1-mini, quote verified) | about $0.001 | about 2 s |
| Angle (one call, High or Medium with a signal) | about $0.0005 | about 2 s |
| On-demand Tavily news | 1 credit | about 3 s |
| On-demand TheirStack jobs | credits per record returned, capped per company | about 2 s |

## 12. Dependencies, risks, and decisions for the owner

- **Dependencies:**
  - **D-027's bounded paid check** ran on 2026-12-29: $0.0916, heldout 71%. 2.2 measures event attribution on its own.
  - **Lever dates** are a small fix in 2.1.
- **Risks:**
  - **Undated pages:** many newsrooms and boards give no date. They will show as insufficient coverage, and that is honest.
  - **Reposted jobs:** handled by the tracker's repost rule.
  - **Time limits on Vercel:** the look-back is time-boxed, and a cut-off company shows "not researched" for the types it didn't reach.
  - **Look-alike events:** a customer's funding or appointment on the company's own site. Handled by attribution, and measured.
- **Decisions needed from you:**
  1. ~~Approve D-028 as proposed (§3)~~ Approved 2026-12-29 (§3a), including:
     - the free look-back for Needs review companies too (signals shown, no angle);
     - the time-boxed inline look-back instead of a background queue until Phase 4.
  2. ~~SEC Form D~~ Deferred (§3a.6).
  3. ~~The live-check budget~~ Approved (§3a.7).
