# Phase 0 report

2026-12-26. No paid API calls were made; every request was a polite public GET.
- Deliverables: [PRODUCT_BLUEPRINT](../PRODUCT_BLUEPRINT.md), [ARCHITECTURE](../ARCHITECTURE.md) (with the data model, look-back design and reuse map), [PROMPT_INVENTORY](../PROMPT_INVENTORY.md), [ROADMAP](../ROADMAP.md), [DECISIONS](../DECISIONS.md) and `CLAUDE.md`.

## 1. Fit and signal scoring fixed (Buying Signal Tracker, branch `fix/fit-gate`)

**The problem.** The tracker's priority score added ICP fit to the signal score: fit was worth 0–20 of 100, and 10 when unknown. So a strong signal could make up for a poor fit.

**The fix.**
- **Signal score:** strength, relevance, recency and corroboration, 0–80. Act now is at 60, This week at 40, so an account with an unknown fit ranks exactly as before.
- **The fit gate in routing:**
  - Low leaves the queue;
  - Needs review stays on Watch, with a next step saying why;
  - High or Medium ranks;
  - no fit imported ranks, labelled "fit not assessed".
- **The queue** orders accounts by fit, then by signal.
- **The drawer** shows the score out of 80, with fit described as a gate.

Before and after, on the tracker's replay scenario and its strongest possible signal:

| Case | Before (main 202173d) | After (`fix/fit-gate` 49ad460) |
|---|---|---|
| Strongest signal, fit **Low** (ICP 20) | score 84, **Act now** | score 80, **excluded** ("ICP fit is Low: a buying signal doesn't make it a prospect") |
| Strongest signal, fit High (ICP 90) | 98, Act now | 80, Act now |
| Replay: Acme (High) | 93, Act now | 75, Act now |
| Replay: Globex (Medium) | 67, This week | 55, This week |
| Replay: Initech (Needs review), Walled Garden (Low), Hooli (Medium, no signal) | unchanged states | unchanged states |

**Tests and cost.**
- Backend: 199 passed, including new tests:
  - Low fit with the strongest signal is excluded;
  - Needs review stays on Watch;
  - qualified and unassessed fits rank;
  - the queue orders by fit;
  - decisions store the fit and the gate.
- Browser: 14/14 passed; screenshot layout checks found 0 failures.
- Cost and latency are unchanged: no model calls, and the same queries.

**Not pushed.** The branch exists only as a local commit in the tracker repository; `main` is untouched.

## 2. Free-source coverage on historical qualified prospects

**What was measured.**
- **Companies:** the 37 companies that Different.ai, Instawork and Artly AI runs scored High or Medium at least once, in the live evaluations of 2026-12-24/25 (main and #26; gpt-4.1-mini). That's 36 unique domains (Workday appears for two sellers).
  - Each has my manual class from that evaluation: B buyer, W weak, C competitor, A adjacent, E existing customer or logo, X can't judge.
  - Ten of the classes were assigned in Phase 0 from the name and the run explanation only.
  - List: `backend/evals/data/phase0_prospects.json`.
- **Method:** `backend/evals/signal_coverage.py` runs the tracker's own source discovery: careers links, job boards (Greenhouse, Lever, Ashby, linked or guessed), job systems without an adapter, feeds, sitemaps. Then it does a **90-day look-back** over what those sources hold.
- **Not measured:**
  - Funding: SEC EDGAR needs a contact email in the User-Agent, and the project has none.
  - News search: it is paid.
- **Run:** 2026-12-26 23:38 UTC, 98 s wall time; per company a median of 21 requests and 16 s (p90 32 s, max 38 s).
- **Raw results:** [signal_coverage.json](signal_coverage.json).

### Sources by type

| Seller | Companies | Reachable | Hiring: board linked | Hiring: guessed | Hiring: unsupported system | Hiring: none | Feed active | Feed stale | Sitemap only | No news source |
|---|---|---|---|---|---|---|---|---|---|---|
| Artly AI | 21 | 20 | 0 | 1 | 1 | 18 | 4 | 1 | 4 | 11 |
| Different | 9 | 9 | 1 | 1 | 0 | 7 | 3 | 0 | 5 | 1 |
| Instawork | 7 | 7 | 0 | 0 | 2 | 5 | 0 | 1 | 3 | 3 |
| All | 37 | 36 | 1 | 2 | 3 | 30 | 7 | 2 | 12 | 15 |

- "Board linked": a job board linked from the company's own site, which the tracker fetches.
- "Guessed": a board found by guessing its name, which a person must confirm before use (both guesses failed the name match).
- "Unsupported system": Workday or Workable, which have no adapter.

### What a look-back snapshot would report (90 days)

| Seller | Signals found (90 d) | No signals found | Insufficient coverage | Buyers (manual) with signals |
|---|---|---|---|---|
| Artly AI | 1 | 0 | 20 | 0/10 |
| Different | 2 | 0 | 7 | 0/2 |
| Instawork | 0 | 0 | 7 | 0/0 |
| All | 3 | 0 | 34 | 0/12 |

By signal type ("events" are candidate events whose relevance isn't graded yet; "insufficient" means no live source):

| Seller | Hiring: events | Hiring: none found | Hiring: insufficient | Launch/news: events | Launch/news: none found | Launch/news: insufficient |
|---|---|---|---|---|---|---|
| Artly AI | 0 | 0 | 21 | 1 | 3 | 17 |
| Different | 1 | 0 | 8 | 1 | 2 | 6 |
| Instawork | 0 | 0 | 7 | 0 | 0 | 7 |
| All | 1 | 0 | 36 | 2 | 5 | 30 |

### By company

| Seller | Company | Class | Fit | Hiring | Open roles | New 30 d / 90 d (relevant) | News | Feed items 30 d / 90 d (launch) | State (90 d) | Requests | Seconds |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Artly AI | airportdimensions.com | B | High | none | – | – | none | – | insufficient_coverage | 22 | 16.9 |
| Artly AI | apple.com | W | High | none | – | – | covered | 14 (4)/20 (5) | signals_found | 19 | 12.9 |
| Artly AI | companycoffeeshop.com | B | Medium | unreachable | – | – | unreachable | – | insufficient_coverage | 2 | 1.2 |
| Artly AI | delawarenorth.com | B | High | none | – | – | covered | 5 (0)/9 (0) | insufficient_coverage | 23 | 15.4 |
| Artly AI | hellogard.com | C | High | none | – | – | stale | – | insufficient_coverage | 21 | 15.5 |
| Artly AI | honeywell.com | W | High | none | – | – | none | – | insufficient_coverage | 34 | 27.6 |
| Artly AI | ibm.com | W | High | none | – | – | sitemap_only | – | insufficient_coverage | 29 | 33.0 |
| Artly AI | illyvending.com | A | High | none | – | – | none | – | insufficient_coverage | 18 | 15.0 |
| Artly AI | jpmorganchase.com | W | High | none | – | – | sitemap_only | – | insufficient_coverage | 26 | 21.8 |
| Artly AI | luckincoffee.com | B | High | none | – | – | none | – | insufficient_coverage | 20 | 15.5 |
| Artly AI | mataricoffee.com | B | High | none | – | – | none | – | insufficient_coverage | 19 | 14.9 |
| Artly AI | no1lounges.com | B | High | none | – | – | sitemap_only | – | insufficient_coverage | 19 | 15.1 |
| Artly AI | paradieslagardere.com | B | High | none | – | – | covered | 2 (0)/2 (0) | insufficient_coverage | 21 | 17.9 |
| Artly AI | pearlriverresort.com | B | Medium | none | – | – | none | – | insufficient_coverage | 21 | 15.0 |
| Artly AI | reliantcoffee.com | X | High | none | – | – | sitemap_only | – | insufficient_coverage | 23 | 16.8 |
| Artly AI | richtechrobotics.com | C | High | none | – | – | none | – | insufficient_coverage | 21 | 19.8 |
| Artly AI | sensrobocafe.com | C | High | none | – | – | none | – | insufficient_coverage | 21 | 16.7 |
| Artly AI | shibamcoffee.com | B | High | none | – | – | none | – | insufficient_coverage | 22 | 19.3 |
| Artly AI | tendedbar.com | C | High | none | – | – | covered | 6 (0)/6 (0) | insufficient_coverage | 15 | 11.1 |
| Artly AI | us.areas.com | B | High | needs_confirmation | – | – | none | – | insufficient_coverage | 26 | 31.7 |
| Artly AI | workday.com | E | High | not_supported (workday) | – | – | none | – | insufficient_coverage | 18 | 15.5 |
| Different | brevo.com | C | Medium | needs_confirmation | – | – | sitemap_only | – | insufficient_coverage | 33 | 37.5 |
| Different | campaigner.com | C | Medium | none | – | – | covered | 9 (0)/9 (0) | insufficient_coverage | 19 | 13.0 |
| Different | gradial.com | C | High | covered | 25 | 6 (1)/20 (3) | sitemap_only | – | signals_found | 18 | 13.0 |
| Different | lumen.com | W | Medium | none | – | – | sitemap_only | – | insufficient_coverage | 32 | 36.3 |
| Different | talkdesk.com | B | Medium | none | – | – | none | – | insufficient_coverage | 31 | 25.4 |
| Different | televerde.com | C | Medium | none | – | – | covered | 0 (0)/0 (0) | insufficient_coverage | 15 | 10.6 |
| Different | vsynergize.com | C | High | none | – | – | sitemap_only | – | insufficient_coverage | 31 | 30.1 |
| Different | workbooks.com | B | High | none | – | – | sitemap_only | – | insufficient_coverage | 20 | 23.8 |
| Different | zoho.com | C | High | none | – | – | covered | 10 (1)/10 (1) | signals_found | 21 | 14.8 |
| Instawork | hireapp.me | C | High | none | – | – | sitemap_only | – | insufficient_coverage | 25 | 19.0 |
| Instawork | jobble.com | C | High | not_supported (workable) | – | – | none | – | insufficient_coverage | 10 | 6.7 |
| Instawork | sidecarsocial.com | X | High | none | – | – | stale | – | insufficient_coverage | 18 | 16.2 |
| Instawork | sortationsolutions.com | X | High | none | – | – | none | – | insufficient_coverage | 19 | 13.7 |
| Instawork | veryableops.com | C | High | none | – | – | sitemap_only | – | insufficient_coverage | 26 | 19.7 |
| Instawork | workday.com | A | High | not_supported (workday) | – | – | none | – | insufficient_coverage | 18 | 15.5 |
| Instawork | workjam.com | A | High | none | – | – | sitemap_only | – | insufficient_coverage | 28 | 25.4 |

- Hiring and feed cells show new items in 30 / 90 days, with the relevant (hiring) or launch-worded (feeds) count in brackets.
- Relevant functions are an evaluation setting: Marketing for Different.ai; Operations and hourly roles for Instawork and Artly.

### Findings

1. **Free first-party sources cover very few of these prospects.**
   - Hiring: 1 of 36 sites links a readable job board (Gradial, a competitor of Different.ai).
   - Launches and news: 7 of 36 have a live feed.
   - **34 of 37 prospects would show "insufficient coverage"**, and none would honestly show "no signals found" overall.
   - Per type: hiring has 36 of 37 insufficient; launches and news have 30 of 37.
2. **Careers pages exist; readable boards don't.**
   - 21 of 36 sites link a careers page, but only 1 leads to a supported board, plus 2 guesses and 2 unsupported systems (Workday, Workable).
   - The rest list jobs on their own pages, or behind systems the tracker doesn't detect.
   - A **careers-page connector** (jobs listed in the page's own HTML or JSON-LD `JobPosting`) and more job-system adapters are the cheapest way to add hiring coverage.
3. **The prospect population matters.**
   - These are mostly small and mid-sized hospitality, coffee and staffing businesses, plus large enterprises with custom career sites.
   - The tracker's Phase 0 list (B2B software) had 12 of 20 with a board.
   - Signal coverage depends on the segment, so it must be reported per run, never assumed.
4. **Launch-worded feed items are not buying signals by themselves.**
   - Apple's newsroom had 5 launch posts in 90 days, all irrelevant to Artly's workflow.
   - Relevance grading (rules, then a model) is required before anything is shown as "why now".
5. **The qualified set itself is noisy.**
   - Of the 37 qualified, 12 are buyers, 13 competitors, 3 adjacent and 5 weak by my classification.
   - This is the pre-#28 behaviour that PR #28 targets. Signals must never rescue these: the fit gate (D-003) holds.
6. **Latency is dominated by source discovery** (polite pacing across up to about 30 requests). Sources are cached per company for 30 days, so later snapshots are 1–3 requests.

## 3. Look-back mechanism (design)
Specified in [ARCHITECTURE.md → Look-back](../ARCHITECTURE.md#look-back-for-newly-discovered-prospects).
- A company-level snapshot reads what sources already hold, within a 90-day window, dated by the source's own dates.
- Snapshots run only for High and Medium companies, as background work after fit research.
- Snapshot items are stored as baseline, so monitoring continues without duplicate alerts.
- A hiring surge needs history, so it is never claimed from a snapshot.
- Sitemaps have no usable dates and give coverage only.
- Each signal type records one of the four states.

## 4. Company intelligence schema (design)
Specified in [ARCHITECTURE.md → Company intelligence data model](../ARCHITECTURE.md#company-intelligence-data-model).
- **Company facts** (`companies`, `sources`, `items`, `observations`, `events`, `event_evidence`, `people`, `coverage_checks`) are kept apart from **seller assessments** (`fit_assessments`, `signal_assessments`).
- Every observation carries:
  - its source and source URL;
  - evidence (a quote, verified or not);
  - the observation date, first seen, last checked and last confirmed dates;
  - its verification status;
  - its method;
  - its refresh policy.
- Technology has three levels: mentioned, adopted, used.
- No table has been created.

## 5. Modules reused from Buying Signal Tracker
The full map is in [ARCHITECTURE.md → Reuse](../ARCHITECTURE.md#reuse-from-buying-signal-tracker).
- **Phase 1:**
  - the source adapters and their contract fixtures;
  - source discovery;
  - the fetcher's conditional GET and robots rules;
  - event fingerprints;
  - the hiring and launch rules;
  - coverage, the rules relevance grader and the fixed timing score.
- **Phase 4:** monitoring (`diff.py`, `pipeline.py`), versioned decisions, the spending reservation for background jobs, and the Queue UI.
- **Not reused as code:** the tracker's own seller research. Its signal-plan schema informs the ICP engine (Phase 3).

## 6. Recommendation for the next iteration
Before Phase 1, approve the live buyer-accuracy check for PR #28 ($0.60 cap, 6 turns). Signals only reorder qualified prospects, and the qualified set is still noisy (finding 5), so buyer precision is the first thing to confirm.

Then **Phase 1** as in [ROADMAP.md](../ROADMAP.md), with one change suggested by the coverage findings:
- **Phase 1a:** the company intelligence tables, the moved adapters and rules, the free-source look-back for High and Medium, the four states, and prioritization. $0 in model spend.
- **Phase 1.5:** a careers-page connector (JSON-LD `JobPosting` and on-page job lists) plus Workable and Workday adapters, measured with the same coverage script.
  - **Superseded 2026-12-26** by the measurement in [COVERAGE_METHODS.md](COVERAGE_METHODS.md). On 36 verified buyers, Workday and Workable added 0 and careers pages with JSON-LD added 1. Newsroom pages added 10 for news, and confirming guessed boards added 3 for hiring.
  - The goal is to move hiring coverage of qualified prospects from 1 of 36 to a measured share before any paid news search.
  - Phase 2's news search then fills funding, leadership and expansion, where no free source exists.
