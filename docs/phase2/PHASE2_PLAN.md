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
| `events` (new, 2.1) | `id` (fingerprint of company, type and key), `company_id`, `type`, `subtype`, `title`, `occurred_at`, `date_meaning` (what the date is, e.g. "posted on the company's job board (a posting date, not a hiring date)"), `first_observed_at`, `last_checked_at`, `observed_via` (lookback, monitor; signal_search later), `is_baseline`, `strength`, `credibility` (first_party, structured_record, third_party), `facts` (JSON), `method` | Seller-independent; never deleted or rewritten. A second look-back confirms it (`last_checked_at`) |
| `event_evidence` (new, 2.1) | `event_id`, `observation_id`, `role` (primary, corroborating), `source_url`, `quote` | The tracker's `evidence` table; the same role on a second board is corroborating |
| `signal_assessments` (new) | `event_id`, `seller_key`, `segment_key`, `relevance_grade`, `grader` (rules or model), `rationale`, `timing_score`, `tier`, `assessed_at`, `version` | Seller-specific; why now and the angle live in the run's company view, citing ids |
| `signal_coverage` (new, 2.1) | `company_id`, `signal_type` (hiring, hiring_change; later leadership, funding, expansion, technology, launch), `window_days`, `checked_at`, `state`, `reason`, `sources_used`, `counts` | One row per company, signal type and window. A new table instead of a `coverage_checks` migration: a migration adding a column that `TABLES` also declares would fail on new databases, and company-fact coverage keeps its own meaning |
| `sources.meta.boards` (2.1, JSON, no migration) | per board read: `postings`, `recorded`, `undated`, `undated_recorded` | Says when a read was cut at the 80-posting cap, so a cut never reads as "no signals" |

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
| **2.1 Events and hiring** (built, §9a) | `events`, `event_evidence`, `signal_coverage`; `prospect/signals/` (`events.py`, `hiring.py`, `lookback.py`, `view.py`); Lever and Greenhouse dates; the store-only look-back after fit; baseline rule | Fingerprints, reposts, baseline, undated postings, cut reads, states, Low excluded | The iteration E boards of the three sellers, replayed; one free Lever re-read |
| **2.2 Newsroom and feeds; leadership, funding, expansion, launches** (built, §9b) | Newsroom and feed reader (first-party); dated-sentence extraction by rules, the model only to read a dated item's sentence, with the quote verified; attribution of the event's subject | Customer's or partner's event set aside; undated items kept as observations | Labelled event set, §10: attribution and date accuracy |
| **2.3 Technology and provider events** (built, §9c) | Technology change from history; TheirStack dates and hiring ratio as structured, supporting; on-demand Tavily news and TheirStack jobs behind D-026 caps | A single sighting is never a change; caps hold; public visitors never spend | Changes found on recorded snapshots |
| **2.4 Grading and prioritization** (built, §9d) | `signal_assessments`; relevance rules; timing score without fit; credibility gate; `prioritize.order` | Order unchanged without signals; Low never ranks; Needs review never above Watch | Relevance grades against labels |
| **2.5 Why now, angle, UI** | Template, angle with citation checks, panel section, table column, "Check for news" | Every sentence cited; dropped sentences; browser states | 0 uncited sentences on the labelled set |
| **2.6 Live check** (approval) | One bounded run on the iteration E sellers' High and Medium companies | — | §10 metrics, live |

## 9a. PR 2.1 result (2026-12-29)

`backend/evals/signal_eval.py` replays the Phase 1a board snapshot (collected 2026-12-28) for the three sellers' companies whose fit after attribution is High, Medium or Needs review. No model, no paid calls. The one network read was a re-read of the snapshot's only Lever board (free public API, 1 request).

| | Different.ai | Instawork | Artly AI |
|---|---|---|---|
| Companies (fit: High / Medium / Needs review / Low) | 75 (0 / 0 / 72 / 3) | 29 (0 / 1 / 27 / 1) | 18 (2 / 2 / 14 / 0) |
| Looked back (Low excluded) | 70 (2 not in the snapshot) | 28 | 18 |
| Hiring: signals found / no signals / insufficient | 19 / 1 / 50 | 2 / 0 / 26 | 0 / 0 / 18 |
| Role events (leadership) | 456 (52) | 16 (1) | 0 |
| Open board postings: dated / undated | 676 / 134 | 19 / 17 | 0 / 0 |
| Why insufficient | no board 42; careers page only (undated) 7; cut read 1 | no board 21; careers page only 5 | no board 18 |
| Hiring change | insufficient (one read; needs 28 days) | insufficient | insufficient |

- **Before 2.1:** no events and no signal states; every company was "not researched".
- **Dates:**
  - Greenhouse and Ashby postings are all dated (first published).
  - Workday is dated only for the detailed postings: 71 of 100 are undated.
  - Lever had 0 of 80 dated before the fix. Re-read with it: 315 of 315 dated, 46 posted in the last 90 days.
  - Greenhouse no longer falls back to `updated_at`.
- **Cut reads:** the re-read found a bug before it shipped.
  - Boards are capped at 80 postings, and Lever returns them in no date order. The kept 80 were all older than the window, so the look-back said "no signals found" while 46 roles were posted in it.
  - Fixed: postings are kept newest first, each board's full count is stored, and a cut that could hide a dated posting is insufficient coverage.
  - The same company now has 46 events, one for each posting in the window.
- **Upgrades and changed postings:** the re-read also showed that a posting whose stored value changes (a field added by this release, a new work type) is superseded, not new.
  - Before the fix, 8 of the 46 were taken as reposts of their own earlier version (38 events).
  - A posting now keeps its board slot's earliest first-seen time, so it keeps its baseline and is never a repost or part of a surge.
- **Baseline and deduplication:**
  - A second look-back created 0 new events.
  - 472 events with 480 evidence rows: 8 more postings of a role already recorded.
- **Latency:**
  - 1.7 ms median per company and 85 ms at most.
  - 0.37 s for the slowest batch of 10, against a 20 s target.
  - The look-back runs after the qualification result is shown, so it never delays it.
- **Cost:** $0.
- **Limitations:**
  - Hiring coverage is bounded by board discovery: most of these companies have no board found on their site, and the Artly AI set has none.
  - TheirStack (paid, on demand) and newsroom reading come in 2.2–2.3.
  - Hiring change needs four weeks of repeated reads of the same board, so it starts as insufficient everywhere.
  - Board reads aren't logged one by one, so the history is a floor.
  - Seniority comes from titles: "Strategic Account Director" counts as leadership.
  - Strengths are provisional until 2.4.

## 9b. PR 2.2 result (2026-12-29)

`backend/evals/newsroom_collect.py` read the cohort's newsrooms and feeds once (free, first-party, robots.txt respected, 261 requests, 36 s across 10 workers), stored in `evals/data/phase_2/newsroom_snapshot.json`. `backend/evals/announcement_eval.py` replays it on top of the §9a board replay. No model, no paid calls.

- **Labels:** `evals/data/phase_2/announcement_labels.json`. 68 items: the 63 typed items in the window, plus 5 own events the first rules missed, found by reading the 364 untyped dated items. Each label has whether it is an event, whose it is, its type and its true publication date. **Written by Claude from the stored text, not reviewed by a person.** Dev and heldout are split by company as in D-027.
- **Two measurements:** the first rules (v1) were measured once before any fix. The fixes were then made after reading every label, so the current numbers (v2) are tuned on the same data and optimistic. Both are kept (`announcements_2_2_v1.json`, `announcements_2_2.json`).

| Coverage (rows: seller × company) | Before (2.1, boards) | After (2.2) |
|---|---|---|
| Different.ai: insufficient on every signal type | 52 of 72 | 35 |
| Instawork | 26 of 28 | 15 |
| Artly AI | 18 of 18 | 12 |
| **All rows** | **96 of 118** | **62** |
| Distinct companies insufficient everywhere | 95 of 117 | 62 (33 newly covered) |
| Companies with a verified event | 21 | 32 (16 from the newsroom) |

| Verified events by type (in the 90-day window) | Count |
|---|---|
| Product launch | 14 |
| Business expansion (acquisitions) | 3 |
| Leadership appointment | 2 |
| New location | 2 |
| Geographic expansion | 2 |
| Funding | 0 |
| **Total** | **23** |

| Accuracy (all labels) | Target | v1 (first) | v2 (tuned) | v2 heldout |
|---|---|---|---|---|
| Verified events | | 22 | 23 | 9 |
| Attribution | ≥ 90% | 100% | 100% | 100% |
| Publication date | ≥ 95% | 90.5% (19/21) | 100% (23/23) | 100% |
| False positives | ≤ 5% | 9.1% (2/22) | 0% | 0% |
| Own events left unverified (kept as observations) | | 13 | 12 | 4 |
| Own events not typed at all | | 5 | 4 | 2 |

- **v1 errors and their fixes:** two dates came from page metadata a day off the release's dateline (the dateline now wins); "now available in FigJam" was taken as a market (a place is now required); "Release Josh Ross" (a roster move) was a product; a trailing "Press release" label matched "release"; "NVIDIA and AWS" was read as NVIDIA alone.
- **Unverified own events (12):** 6 undated, 6 with a second organization or another brand in the subject (joint appointments, "NVIDIA and AWS", "Snapchat" for Snap, "Sodexo" for Sodexo Live). They stay observations and make their type insufficient.
- **Not typed (4):** headlines with no event verb ("Nectar MCP: …", "… Brings … to ChatGPT"), "Announces Its Biggest … Leap", a service-capability expansion.
- **Why rows stay insufficient (product launch, 62 companies):** no newsroom or feed found 40 (pages built in the browser, investor sites that refuse robots, or none); every item undated 14; dated items not reaching back 90 days 14; typed items undated 6.
- **Latency:** per company 1.46 s median, 11.4 s at most (the 10 s cap; no request starts after it); slowest batch of 10 in parallel 11.4 s, against the 20 s target. It runs after the qualification result is shown.
- **Cost:** $0.
- **Limitations:** rules read headlines in English; recall is bounded by discovery and by undated newsrooms; brand names other than the company's name aren't known yet; labels are one reader's; v2 is tuned on its own labels, so a held-out cohort or the 2.6 live check is the honest test.

## 9c. PR 2.3 result (2026-12-29)

`backend/evals/provider_signal_eval.py` builds on the §9b replay in three stages, on the same 117 companies (118 seller rows). No model and no paid call. Two free first-party reads were made for it, robots.txt respected: the cohort's 23 job boards once more through the production reader (41 requests; technology statements only, `board_tech.json`), and the pages where Phase 1a saw a tool plus each homepage (172 requests; tools only, `tech_reread.json`). TheirStack is measured on the records the Phase 1c run already paid for (12 cohort companies, 30 credits). Tavily has no recorded news search for the cohort, so it isn't measured offline.

| Coverage (117 companies) | 2.2 | + free technology | + TheirStack (recorded) |
|---|---|---|---|
| Rows insufficient on every type (of 118) | 62 | 62 | 62 |
| Companies insufficient on every type | 62 | 62 | 62 |
| Companies with a verified event | 32 | 32 | 33 |

- **The free sources answer companies that already had a board or newsroom:** technology reads "signals found" for 3 and "no signals found" for 13, all already covered. The 62 with nothing have no board, no posting text and no newsroom; only paid search can reach them, which Phase 2.6 measures.
- **New events (in the window):** 3 technology (`in_use_stated`, first-party), 6 TheirStack postings (5 role, 1 leadership; structured_record; 1 active, 5 historical). None corroborated a board event (the two companies have no board found).

| Accuracy | Events | Attribution | Date | Precision | Recall |
|---|---|---|---|---|---|
| Technology from postings (current rules) | 3 | 100% | 100% | 100% | 75% (3 of 4 labelled in-use statements) |
| Technology, first measurement (snapshot quotes) | 6 | — | — | 0% | — |
| Technology, strict rules on production reads | 0 | — | — | — | 0% |
| TheirStack postings (recorded) | 6 | 100% | not checkable offline | 100% | — |
| Business events, all sources (2.2 labels) | 23 | 100% | 100% | 100% (0 false positives) | 59% (23 of 39 own events) |

- **Labels:** `provider_labels.json`, written by Claude after the rules changed on the same data, so the current numbers are optimistic. The first two measurements are kept in `providers_2_3.json`: snapshot quotes gave 6 events, all wrong (common words read as tool names, categories without a tool); strict rules found none of the 4 real in-use statements, because the posting classifier leaves duties done in a tool unclear. The duty-in-a-named-tool rule and the own-product guard came from that.
- **Missed:** the in-use line "Segment for event collection" (the tool is the line's first word); 16 own business events (12 left unverified: 6 undated, 6 naming a brand or second organization; 4 headlines with no event verb).
- **Site tags:** 0 of 76 tools seen on 2026-12-28 were missing 1.8 days later, and 1 new one appeared. Two days can't test removal; the rule that a missing tag is never removal stands on its own, and technology change stays insufficient until reads are 28 days apart (114 companies).
- **Cost:** free sources $0. TheirStack, recorded: 30 credits for 12 companies gave 6 additional events, 5 credits per event; those credits were spent for criteria, not signals. Tavily: not measured offline.
- **Latency:** the look-back with the 2.3 rules is 9.4 ms median and 69 ms at most per company (store-only). TheirStack's recorded calls took 0.48 s median; a page read 0.61 s median. Paid checks run only on demand.
- **Phase 2.6's held-out set** (`holdout_2_6.json`, frozen 2026-12-29): 32 verified buyers no Phase 2 rule has read, items published after the freeze, and labels written before the rules' output is seen and reviewed by someone other than their author. A test keeps them out of every Phase 2 evaluation file.
- **Limitations:** coverage is bounded by what the free sources can reach; the technology rules are measured on 4 statements; provider dates can't be checked offline; the analytics request's shape and cost are unconfirmed until the first live call.

## 9d. PR 2.4 result (2026-12-29)

`backend/evals/relevance_eval.py` grades the 498 events of the §9c replay (117 companies) for Different.ai, Instawork and Artly AI, and orders each seller's rows. No model, no paid call, no request. Full report: [../evals/PHASE_2_4_REPORT.md](../evals/PHASE_2_4_REPORT.md). Decision: D-032 (approved by the owner 2026-12-30).

- **Relevance by rules** against the run's segment lens (offering, segment, workflow, buyer roles): direct, indirect or irrelevant, with the five answers stored and the reasoning written out, labelled inferred. Grades live in `signal_assessments`, apart from events.
- **Accuracy** (Claude's labels; `relevance_labels.json`):

  | Sample | Labels | Accuracy | Direct P / R | False direct |
  |---|---|---|---|---|
  | First, first measurement | 171 | 77.2% | 42% / 73% | 11 |
  | First, tuned | 171 | 94.7% | 90% / 82% | 1 |
  | Second, untuned | 102 | 91.2% | 44% / 80% | 5 |
  | Second, after one fix (title head phrase) | 102 | 96.1% | 80% / 80% | 1 |

- **Cross-seller:** 202 of 498 events get different grades from different sellers (the same bartender posting: irrelevant for Different, direct for Instawork and Artly; a marketing leader's posting: direct for Different only).
- **Prioritization:** every account with a relevant signal in the replay is Needs review (Different 26, Instawork 3, Artly 0), so all are capped at Watch; the order without signals is unchanged for all three. Correlated postings fold into one signal per function (Okta: 61 events, 3 independent signals).
- **Cost and latency:** $0; 0.04 ms a grade, in `run_view` from stored events.
- **Limitations:** one reader's labels, tuned on; buyer roles assumed; titles that don't name a function are missed; within-High ranking isn't measurable on this replay. The 2.6 held-out check is the honest test.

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
  - **Lever dates:** fixed in 2.1 (`createdAt`), measured in §9a.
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
