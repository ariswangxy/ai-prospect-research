# Architecture: GTM Intelligence platform

The target architecture behind [PRODUCT_BLUEPRINT.md](PRODUCT_BLUEPRINT.md):
- the engines and their boundaries;
- the company intelligence data model;
- the scoring architecture;
- the look-back mechanism for new prospects;
- what is reused from Buying Signal Tracker.

How today's code works in detail is in [ARCHITECTURE_CURRENT.md](ARCHITECTURE_CURRENT.md). Prompts are in [PROMPT_INVENTORY.md](PROMPT_INVENTORY.md).

Status: designed in Phase 0 (2026-12-26). The new tables below are a design: none exist yet. They are built phase by phase ([ROADMAP.md](ROADMAP.md)).

## Shape: a modular monolith

- **Stack, unchanged:**
  - Next.js frontend;
  - FastAPI backend;
  - PostgreSQL (Neon) in production, SQLite locally, through `store.py`'s dialect map;
  - one Vercel project with two services and Vercel Cron.
- **One Python package, `backend/prospect/`, divided into engines.** An engine owns its tables and exposes plain functions. Other engines call those functions; they never read another engine's tables directly.
  - Engines grow as subpackages (`prospect/signals/`, `prospect/intel/`, `prospect/sources/`) when their code moves or is written.
  - Existing modules stay where they are until a phase needs to touch them. **No rewrite for its own sake.**
- **Two kinds of work, one codebase:**
  1. **The interactive turn:** the agent and its policy, streaming, with caps per turn. This is today's `/api/chat`.
  2. **Background jobs:** monitoring drains, look-back snapshots and refreshes. These run from cron or queued after a turn, through a work-item queue with claims (the tracker's `pipeline.py` pattern), with caps per day and per month.

  Both use the same engines.
- **Rules that hold everywhere:**
  - The model reads; code decides.
  - Every model answer that claims a fact is verified against the fetched text.
  - Scores, routing and prioritization are deterministic Python.

```
                         ┌────────────────────────── Next.js ───────────────────────────┐
                         │ Conversation · Prospects table · Company panel · Queue/Monitor │
                         └──────────────────────────────┬───────────────────────────────┘
                                                        │ /api
 ┌──────────────────────────────────────── FastAPI (modular monolith) ─────────────────────────────────────────┐
 │  Agent turn (research_agent + policy)                    Background jobs (cron / queued work items)          │
 │        │                                                        │                                           │
 │  ┌─────▼────────────┐  ┌──────────────┐  ┌──────────────────┐  ┌▼─────────────────┐  ┌───────────────────┐   │
 │  │ 1 Seller Research│─▶│ 2 ICP Engine │─▶│ 3 Company        │─▶│ 7 ICP Fit Engine │─▶│ 8 Buying Signal   │   │
 │  │   Engine         │  │  segments,   │  │   Discovery      │  │  criteria, kind, │  │   Engine          │   │
 │  │  profile, facts, │  │  workflow,   │  │  company-first / │  │  workflow, comp. │  │  look-back,       │   │
 │  │  customers       │  │  buyer roles,│  │  signal-first    │  │  → fit (a gate)  │  │  events, timing,  │   │
 │  └──────────────────┘  │  signal plan │  └────────┬─────────┘  └────────┬─────────┘  │  relevance        │   │
 │                        └──────────────┘           │                     │            └─────────┬─────────┘   │
 │                                                   ▼                     ▼                      ▼             │
 │   ┌──────────────────────────── 4 Company Intelligence Database (company-level, reusable) ───────────────┐   │
 │   │ companies · sources · items · observations · events · evidence · people                              │   │
 │   └───────────────▲──────────────────────────────────▲─────────────────────────────────▲─────────────────┘   │
 │                   │                                  │                                 │                     │
 │   ┌───────────────┴──────────┐   ┌───────────────────┴────────┐   ┌────────────────────┴──────────┐          │
 │   │ 5 Data Source Connectors │──▶│ 6 Evidence Verification    │   │ 9 Contact Discovery           │          │
 │   │ website, job boards,     │   │ quote-on-page, dates,      │   │ team pages, web, persona rank,│          │
 │   │ feeds, sitemaps, news,   │   │ subject check, dedupe      │   │ published emails (Hunter: owner)│        │
 │   │ SEC, (first-party later) │   └────────────────────────────┘   └───────────────────────────────┘          │
 │   └──────────────────────────┘                                                                               │
 │                     10 Continuous Monitoring: schedules, diffs, refresh policies, digest (Phase 4)           │
 │   Seller-specific assessments (fit, signal relevance, why now, angle) live apart from company facts.         │
 └──────────────────────────────────────────────────────────────────────────────────────────────────────────────┘
```

## The ten engines

| # | Engine | Owns | Today (where the code is) | Reuse / change |
|---|---|---|---|---|
| 1 | **Seller Research Engine** | Seller profile: facts with quotes, offerings, customers with relationships (customer, partner, investor, press, mentioned) | `website.py`, `customers.py`, `toolkit.save_seller`, `seller_cache.py` | Keep. The tracker's `seller_research.py` is **not** a second seller engine; its signal-plan schema feeds engine 2 |
| 2 | **ICP Engine** | Segments: kind, offering, need, **workflow**, criteria (need/fit, required), buyer roles, evidence, rank; later a **signal plan** per segment | `toolkit.set_target`, `_segment_problems`, `rank_segments`, `icp.py` | Keep. Add the signal plan (Phase 3), adapted from the tracker's `signals[].events` |
| 3 | **Company Discovery** | Finding candidate companies: company-first web search, later signal-first event search; confirming official sites; look-alike and customer exclusion; diversity | `discovery.py`, `toolkit.discover_companies` | Keep. Signal-first search added in Phase 3 |
| 4 | **Company Intelligence Database** | Company-level facts reused across sellers: companies, sources, items, observations, events, evidence, people | Scattered: the scrape cache, the research cache keyed by criteria, run JSON, the tracker's tables | **New** (Phase 1a), from the tracker's `items`, `events` and `evidence` tables and the schema below |
| 5 | **Data Source Connectors** | Fetching politely and normalizing to items: website pages, job boards (Greenhouse, Lever, Ashby; more later), RSS/Atom feeds, sitemaps, news search, SEC Form D, first-party (future) | `scraper.py` (pages); tracker: `fetcher.py`, `sources/*`, `discovery.py` | Move the tracker's adapters and source discovery in. Add conditional GET to the polite fetcher |
| 6 | **Evidence Verification** | A quote found on the fetched page; the event date; the subject is the company; corroboration; dedupe fingerprints | `enrichment.quote_is_supported`, `verify_segment`; tracker: `textutil.quote_in`, `events.fingerprint` | One shared module. The tracker's dedupe fingerprints become the standard |
| 7 | **ICP Fit Engine** | Per company × segment: criterion answers, membership, overlap (competitor or adjacent vendor), workflow evidence → fit, score, coverage, explanation | `research.py`, `enrichment.py`, `scoring.py` | Keep. Negative verdicts need a contradiction, and the competitor check is code-checked (Q2 fix); answers cite observation ids (Phase 1a) |
| 8 | **Buying Signal Engine** | Look-back snapshots, event detection (rules, then model), coverage and the four states, timing score, seller-specific relevance, why now, angle | Tracker: `hiring.py`, `launch.py`, `relevance.py`, `scoring.py`, `coverage.py`, `routing.py`, `decisions.py` | Move in (event rules, scoring, routing: Phase 2), with the fit gate already fixed in the tracker (branch `fix/fit-gate`) |
| 9 | **Contact Discovery** | People at a company (company-level), persona judgement per seller (seller-specific), published emails, the owner's Hunter lookups | `contacts.py`, `team.py`, `personas.py`, `email_waterfall.py`, `hunter.py` | Keep. People move into engine 4's tables later |
| 10 | **Continuous Monitoring** | Watchlists, schedules, diffs against history, refresh policies, digest | Tracker: `pipeline.py`, `diff.py`, `workspace.py`, cron routes | Move in (Phase 4) |

Cross-cutting, kept as they are:
- `policy.py`: limits per turn and the review of replies;
- `access.py` and `limits.py`;
- `pricing.py` and `telemetry.py`.

Background jobs adopt the tracker's reserve-then-settle cap (`usage.py`, `openai_client.py`) for budgets per day and per month.

## Company intelligence data model

### Two layers

| Layer | Holds | Keyed by | Reused across sellers? |
|---|---|---|---|
| **Company facts** (engine 4) | What is observably true about a company: firmographics, headcount over time, job postings, technology, leadership, funding, expansion, launches, business activities, people | company | **Yes.** Researched once and refreshed by policy |
| **Seller assessments** (engines 7 and 8) | How a company relates to one seller's segment: fit, signal relevance, why this company, why now, the angle, persona fit | company × seller profile version × segment | No. Recomputed when the seller, segment or facts change |

Assessments cite fact ids; facts never point to a seller. A company researched for one seller gives a second seller its facts at no cost. Only the assessment is new.

### Tables

All tables live in the same `store.py` `TABLES` map, with both dialects. `store.migrate()` applies numbered migrations once, and the version is kept in `meta`.

**Built in Phase 1a** ([D-022](DECISIONS.md#d-022), [D-023](DECISIONS.md#d-023)):
- `companies` (with `parent_id` and `domain_verified`);
- `company_aliases` (kind domain or name);
- `identity_matches` (pending, confirmed or rejected);
- `sources`;
- `observations`;
- `coverage_checks` (one row per company and category).

**Still a design:** `items`, `events` and `event_evidence` (Phase 2), `people` (Phase 5), `fit_assessments` and `signal_assessments`. Below is the full design. Where 1a built something different, it says so.

**`companies`**: the company identity.
- `id`: canonical. As built: the host without "www." (D-022).
- `name`. Aliases and other domains live in `company_aliases` (kind, value, company_id, source); uncertain matches live in `identity_matches`.
- `parent_id`: set only when the page links the parent's site. `domain_verified`: the site names the company.
- `status`: active / merged / gone.
- `merged_into`, `first_seen_at`, `updated_at`.

**`sources`**: where facts come from, one per company and source.
- `id`, `company_id`.
- `kind`: `website`, `job_board:greenhouse|lever|ashby|…`, `careers_page`, `feed`, `sitemap`, `news_search`, `sec_form_d`, `first_party:<connector>`.
- `locator`, `public_url`.
- `discovered_by`: site_link / guess / search / user.
- `status`: active / needs_confirmation / stale / failing / unsupported / unreachable / disabled.
- `etag`, `last_modified`, `last_checked_at`, `last_changed_at`.
- `refresh_policy`: a key into the table below.
- `meta` (JSON).

**`items`**: raw documents as fetched: a job posting, a feed entry, a page, an article.
- `id`, `source_id`, `external_id` (stable), `url`, `title`.
- `published_at`: as the source states it.
- `fetched_at`, `content_hash`, `text_excerpt`.
- `is_baseline`: the first fetch of a source, or a look-back.
- `removed_at`.

**`observations`**: one fact about one company, the atomic unit.
- `id`, `company_id`.
- `category`: one of firmographic, headcount, hiring, technology, leadership, funding, expansion, product_launch, business_activity, first_party_usage.
- `attribute`: e.g. `employee_count`, `job_posting`, `tech`, `executive`, `round`, `location`.
- `value`: JSON, typed per attribute.
- `observed_at`: when the fact happened or was stated; for an event, its date.
- `first_seen_at`, `last_checked_at`, `last_confirmed_at`.
- `valid_until`: set when superseded or refuted.
- `superseded_by`.
- `source_id`, `source_url`, `item_id`.
- `evidence`: JSON with `quote`, `context`, `quote_verified`.
- `verification`: one of
  - `verified_quote`: the quote was found on the fetched page;
  - `structured_record`: an API or registry field such as a job board API or SEC;
  - `observed_on_site`: technology seen in a page's assets, with the asset URL as evidence (built in 1a);
  - `unverified`: a search snippet whose page wasn't read;
  - `refuted`.
- `method`: `rule:<name>` or `model:<model>:<prompt_version>`.
- `refresh_policy`, `fingerprint` (unique, for dedupe).
- As built: the `id` is the fingerprint (company, category, slot, value). `slot` names what a new value replaces: the attribute for a single-valued fact, otherwise the attribute and its key. A value missing from a page that was re-read is closed, never deleted (`valid_until`), and can reappear.

**`events`**: dated changes clustered from observations: posting opened, leadership hire, funding announced, Form D filed, launch, expansion, technology adopted.
- `id`, `company_id`, `type`, `subtype`.
- `fingerprint` (unique, the tracker's keys).
- `occurred_at`, `first_observed_at`.
- `observed_via`: monitor (diff) / lookback / signal_search.
- `facts` (JSON), `strength`: rule strength, seller-independent.

**`event_evidence`**: `event_id`, `observation_id`, `role` (primary or corroborating). This is the tracker's `evidence` table.

**`people`**: `id`, `company_id`, `name`, `title`, `source_url`, `verification`, `emails` (JSON with status and source), `linkedin`, `last_checked_at`. Contacts move here from runs.

**`fit_assessments`**: the seller-specific fit.
- `company_id`, `segment_key` (segment, criteria hash, seller version), `research_key`.
- `answers`: JSON, each citing observation ids.
- `membership`: JSON with kind, overlap and workflow.
- `fit`, `score`, `coverage`, `scoring_version`, `assessed_at`.

Today this is the research cache plus `runs.companies`.

**`signal_assessments`**: the seller-specific relevance of a signal.
- `event_id`, `seller_version`, `segment_key`.
- `relevance_grade` with `grader` (rules or model) and `rationale`. Inferred.
- `why_now`, `angle`, `buyer_role`. Inferred.
- `prompt_version`, `assessed_at`.

**`coverage_checks`**: one row per company × signal type × window.
- `company_id`, `signal_type`, `window_days`, `checked_at`.
- `state`: not_researched / insufficient_coverage / no_signals_found / signals_found.
- `sources_used` (JSON), `reason`.

**`monitors`** (Phase 4): `company_id`, `seller_id`, `cadence`, `added_at`, `paused`.

### Observation categories

| Category | Attributes (examples) | Typical sources | Verification | Refresh policy |
|---|---|---|---|---|
| Firmographics | name, industry (as stated), offering, customers served, locations, founded | Website pages | verified_quote | 90 days |
| Headcount | `employee_count` (exact or as phrased) | Website, registries, job board size (proxy, labelled) | verified_quote / structured_record | 30 days; history is every dated observation (a view, no extra table) |
| Hiring | `job_posting` (title, function, seniority, location, first published), open roles per function | Job board APIs, careers pages | structured_record / verified_quote | Daily when monitored; look-back on demand |
| Technology | `tech` with `level` (see below) | Website, job postings, integration pages, case studies; first-party later | By level | 30 days |
| Leadership | `executive` (name, title, start date if stated) | Team pages, press releases, news | verified_quote | 30 days; news 7 days |
| Funding | `round` (type, amount, date, investors), `form_d` | Press, news, SEC Form D | verified_quote / structured_record | 30 days; news 7 days |
| Expansion | `location_opened`, `market_entered` | Press, news, job locations (proxy, labelled) | verified_quote | 30 days |
| Product launches and activities | `launch`, `integration`, `pricing_change`, `partnership` | Changelog, blog, newsroom feeds | verified_quote | Daily when monitored |
| First-party usage (future) | `product_usage` (metric, value, period) | Authorized connectors only (CRM, product analytics), scoped to the owner's workspace | structured_record | By connector; never mixed with public facts |

### Technology: mention, adoption, usage

Three distinct levels, never merged:

| Level | Means | Counts as evidence when | Example |
|---|---|---|---|
| `mentioned` | The company's text names the technology | The quote is on its page. A blog post, a list or a comparison is only a mention | "Read our guide to Salesforce reports" |
| `adopted` | The company states it uses it, or requires it in its own work | A job posting requires it ("you will administer our Salesforce instance"), an integration or stack page lists it as theirs, or a case study names them as a user | A posting for a Salesforce administrator |
| `used` | Measured use inside the product | Only an authorized first-party connector | Seats active last month (future) |

Criteria and signals choose the level they need. A "mentioned" fact never satisfies a criterion that asks for adoption.

### Refresh policies

| Policy | TTL | Applies to |
|---|---|---|
| `page_7d` | 7 days | Website pages (today's scrape cache) |
| `firmographic_90d` | 90 days | Firmographics |
| `monthly` | 30 days | Headcount, technology, leadership, funding, expansion, source discovery |
| `news_7d` | 7 days | News search per company |
| `daily_monitored` | 1 day, conditional GET | Job boards, feeds and sitemaps of monitored companies |
| `on_demand` | Checked when an assessment needs it and the last check is older than its TTL | Everything else |

A stale observation is still shown, with its `last_checked_at`. It isn't treated as false, and it is refreshed before it is used for a new decision.

## Scoring architecture: three independent dimensions

| Dimension | Computed by | Inputs | Output |
|---|---|---|---|
| **ICP fit** | `scoring.score_company` (exists) | Criterion answers, membership, overlap, workflow quote | High / Medium / Low / Needs review, score 0–100, explanation |
| **Signal strength and timing** | Signal engine, `timing.score` (moved from the tracker's fixed `scoring.py`) | Event rule strength, relevance grade (inferred), recency, corroboration | 0–80 and a tier (Act now 60+, This week 40+, Watch), per event; the account takes its best event, never a sum |
| **Evidence coverage** | Fit engine (criteria coverage exists); signal engine (the four states per signal type) | Criteria with evidence by weight; sources live per signal type | Coverage % and the signal state per type |

**Prioritization** (`prioritize.order`, deterministic) sorts with these keys, in this order:
1. **Fit tier:** High, then Medium; then Needs review and Low, shown apart.
2. **Signal state:** Signals found first; the other three states rank together.
3. **Timing score.**
4. **Fit score.**

**The fit gate:**
- Low fit never enters the outreach queue.
- Needs review shows its signals, without an angle or Act now.

Within Buying Signal Tracker today, fit is imported, so an account without a fit is ranked, labelled "fit not assessed". Inside the platform, every account has a fit.

## Look-back for newly discovered prospects

Problem: monitoring detects change. A source's first fetch is a baseline with no events, so a prospect found today would always show nothing. The look-back reads what sources already hold, within a window.

```
snapshot(company, signal_types, window_days=90)          # company-level, cached, reused across sellers
  1. sources  ← discover_sources(company)                # tracker discovery.py; cached 30 days in `sources`
  2. for each live job board:  fetch postings (1 request) → postings whose first-published date is in the window
        → `job_posting` observations (structured_record) → `role_opened` / `leadership_role` events
           observed_via=lookback, occurred_at = first published date
        (a hiring surge needs history: in a snapshot, report open roles per function as an observation,
         never as a surge event)
  3. for each live feed:  entries published in the window → candidate `launch_post` events (unclassified)
  4. sitemaps:  no usable dates → count as coverage for monitoring, never as a dated signal
  5. (Phase 2, paid) news: one capped search per qualified company with the window as a date range
        → model extraction with a verified quote and event date; older than the window → rejected
  6. store every fetched item with is_baseline = true → monitoring starts from this snapshot,
     with no duplicate alerts later (same fingerprints)
  7. coverage_checks per signal type: signals_found | no_signals_found (a live source covered the window)
     | insufficient_coverage (no live source, or unreachable); never-run types stay not_researched
```

- **When it runs:**
  - Company-first: after fit research, only for High and Medium. Queued work items let the table show fit first; signals fill in.
  - Signal-first: the discovered event is the first signal, and the snapshot adds the rest.
- **Event dates:** taken from the source's own date: the job board's first-published field, the feed's published date, the article date. An item without a date is kept as an observation but is never a timing signal.
- **Windows:** 90 days for coverage and context; recency points for 7, 14 and 30 days (unchanged). The tracker's rule "reject news more than 45 days older than first observation" applies to monitoring; the look-back uses its window instead.
- **Cost:** free sources need no model calls. Phase 0 measured a median of 21 requests and 16 s per company to discover sources from scratch (p90 32 s), mostly polite pacing. Once sources are known, a refresh is 1–3 requests. Companies run in parallel; each host gets one request at a time.
- **Relevance:** graded per seller after the snapshot (rules first, the model later), stored in `signal_assessments`. The snapshot itself is seller-independent.

## Facts as qualification evidence

Iteration E lost 38 of 43 returned buyers at the fit gate ([evals/ITERATION_E_REPORT.md](evals/ITERATION_E_REPORT.md)).
The Q2 fix (D-015, D-019, D-020) answers the qualification questions separately, each with an evidence level,
in `prospect/qualification.py`; `prospect/scoring.py` turns them into the fit.

| # | Question | Answered from | Levels |
|---|---|---|---|
| 1 | Is this the correct company? | Discovery's name vs the name its site gives; placeholder names rejected in discovery | confirmed, mismatch, placeholder (Low) |
| 2 | What does it sell? | The model's reading of its own text, with the passage | direct with a quote, weak without |
| 3 | Does it do the work itself? | A verified workflow passage; technology for that work observed on its pages | direct (passage), strong (technology + a need confirmed directly), weak (technology alone), unknown |
| 4 | Evidence of the need? | The need criteria | the best of their levels |
| 5 | Required criteria met? | The required criteria | met, open, failed (a contradiction) |
| 6 | Competitor, adjacent vendor or buyer? | Its own text against the seller's offering terms; the model's quoted overlap and kind | competitor, possible competitor, adjacent vendor (doing the work itself or not), other kind (doing the work or not), buyer, unclear |
| 7 | What is unknown? | All of the above | a list |

**Evidence levels:**
- **direct:** states it in plain words;
- **strong supporting:** implies it, or two independent supports agree;
- **weak supporting:** related, not enough alone;
- **contradictory:** states the opposite in plain words;
- **unknown.**

Only contradictory evidence counts against a company. Every answer cites references in the Phase 1a observation shape (kind, category, attribute, value, quote, source URL, verification, observed_at, level).

**Negative verdicts need a contradiction** (enforced in `enrichment.verify_research` and `verify_segment`, D-020):

| Verdict | Stands only when | Otherwise |
|---|---|---|
| Criterion "rejected" | Graded direct: the quote states the opposite in plain words | unknown, its passage set aside ("doesn't contradict it") |
| Segment "outside" | The model names the kind of organisation it is instead, with a verified quote, and that kind's head noun differs from the segment's (D-021) | "unclear" (Needs review at most) |

**Fit rules from the answers:**

| Answer | Fit |
|---|---|
| Competitor: its own "sells" or overlap text names one of the seller's offering terms, with a quoted passage (without terms: the model's quoted "same", as before) | Low; Needs review if a passage shows it does the work itself |
| Possible competitor: the model said "same", but no offering term appears | High and Medium become Needs review |
| Adjacent vendor (sells to the people who do the work) | Scored as usual and labelled: "a buyer only for its own use" |
| Other kind (named and quoted) | Low; Needs review if a passage shows it does the work itself (not excluded automatically) |
| Workflow direct / strong / weak or unknown | High allowed / Medium at most, and only for a company judged a buyer (an adjacent vendor's tags show its own marketing) / Needs review |
| Placeholder name | Low |

**Seller-specific inputs come from the ICP step and are stored as seller data, never written in code:**
- **Offering terms:** written by the agent in `set_target` and grounded in code: at least half of each term's words must be in the seller's saved profile. Ungrounded terms are dropped and reported.
- **Workflow technology categories:** from the catalogue `prospect/data/technology_signatures.json`.

**Technology observed on site** (`prospect/technology.py`):
- signatures are matched on the URLs of a page's scripts, frames, forms, links and inline scripts (`Page.assets`);
- each match is a company fact with `verification: observed_on_site`, level "observed", and a monthly refresh;
- it is supporting evidence only: never proof of a workflow, purchasing authority or intent;
- pages read before assets were kept give "not checked", never "absent".

**Criteria answered by stored company facts (Phase 1a, [D-023](DECISIONS.md#d-023)):**

`prospect/fact_checks.py` maps each criterion to the fact kinds that can answer it, at a fixed level.

| Check | Fact used | Level |
|---|---|---|
| size | the stated employee count: its own statement, or a number on its about, careers or home page | direct; contradicts only with its own statement and an exact number |
| hourly_work | hourly, part-time, seasonal, shift or temporary work on its own careers pages | direct |
| function | its postings for a function (marketing, sales, operations...) | direct |
| activity | webinars, events, podcasts or newsletters it states | direct |
| locations, region | its location counts, addresses, headquarters | direct |
| campaign_channels | at least 2 channels, at least one of them a stated activity. Account targeting needs an account-based tool | indirect |
| volume | a stated volume ("120 events per year") | indirect |
| staffing | its own job posts | indirect |
| technology | a tool observed on its pages | indirect, never direct; never a workflow alone |

**How facts are used:**
- **Fill, never override:** facts fill unknown answers, or upgrade an indirect one to a direct fact. They never override a reading or a contradiction.
- **Freshness:** a stale or closed fact is ignored.
- **Workflow:** a direct activity or hourly-work fact can establish the workflow. Other facts make it strong at most, and only for a company judged a buyer.
- **Citations:** answers cite `observation_ids`, and the explanation quotes the fact.
- **Providers:** a structured provider record will count at most as indirect.

## Data providers: one contract, replaceable

**Built in 1a:** `prospect/sources/__init__.py` (`Lookup`, `Provider`, `register`, `gather`) with `WebsiteProvider` and `JobBoardProvider` (first-party boards, D-025). `prospect/sources/theirstack.py` holds the TheirStack client, not yet registered. See [PROVIDERS.md](PROVIDERS.md). The shape below is the design. As built, `available()` returns `(ok, why)`, `lookup(company_id, categories, context)` returns a `Lookup` (observations, pages read, requests, cost), and cost and terms are added with the first paid adapter.

Every outside data source sits behind the same interface in engine 5 (`prospect/sources/`). The rest of the product never imports a provider:
- the company's own website and careers pages;
- job boards, feeds and sitemaps;
- news search: OpenAI web search or Tavily;
- job and company APIs: TheirStack, PredictLeads, Coresignal;
- registries: SEC;
- authorized first-party connectors (Phase 6).

```
class Provider(Protocol):
    key: str                                 # "website", "greenhouse", "theirstack", "predictleads", "tavily", ...
    categories: set[str]                     # observation categories it can supply (hiring, technology, funding, ...)
    verification: str                        # "verified_quote" (we read the page) | "structured_record" (provider field)
    cost: CostModel                          # per call / per record / free; reserved against caps before a call
    terms: Terms                             # attribution, caching and retention limits from the provider's licence

    def available(self) -> bool: ...         # credentials present and not over quota; missing keys = skipped, never an error
    def lookup(self, company: CompanyRef, categories, window) -> list[Observation]: ...
```

- **Normalization in, not out.**
  - A provider returns `Observation`s in the shared schema: category, attribute, typed value, `observed_at`, source URL, evidence or the provider record id, and verification. It also returns its own `refresh_policy`.
  - Provider-specific fields stay in `value.raw`. Nothing outside the adapter reads them.
- **Selection is data, not code.** A provider registry lists, per category, the providers in order of preference. Engines ask for "hiring for company X in the last 90 days". The registry runs providers that are available and within budget, then records what was checked in `coverage_checks.sources_used`.
  - Adding or replacing a provider is a new adapter plus a registry entry, with its contract tests and recorded fixtures.
- **Missing credentials degrade honestly.** A provider without a key is reported as "not available". The signal state is then "insufficient coverage", never "no signals found". The rest of the product runs on the providers it has.
- **Provenance is kept.**
  - An observation from a provider is `structured_record`, attributed to that provider.
  - Where the provider gives a URL, the page is read and the quote verified before the observation is used as evidence for fit; it is then `verified_quote`.
  - Two providers agreeing raises corroboration, never verification.
- **Measured before adopted.** A provider ships only after the coverage framework (`backend/evals/signal_methods.py`) shows its incremental coverage on the verified buyers, by buyer type, with cost per covered company (D-010).

## Company identity resolution

Discovery and providers name companies in many ways. Iteration E showed two failures: placeholder names ("Company C") accepted because `companyc.com` exists, and names resolved to the wrong site. Engine 4 owns one resolver:
- **Canonical id:** the host without "www." (D-022, `prospect/companies.py`). Aliases and other domains are kept per company; mergers are recorded. A name, a subdomain or a parent named in text is never enough to merge: it is kept as a pending identity match.
- **A candidate is accepted only if** the site's own title, header or about text names the company, and the name isn't a placeholder or generic phrase.
- **Provider records match on domain first, then on name plus location, and are never matched on name alone.**

## Reuse from Buying Signal Tracker

| Tracker module | Target | How |
|---|---|---|
| `fetcher.py` (robots per RFC 9309, conditional GET, size caps, redirect SSRF checks) | 5 Connectors | Merge into the polite fetcher: conditional GET and the 5xx-robots rule are new here |
| `sources/` (`base.Item`/`Adapter`, `greenhouse`, `lever`, `ashby`, `feeds`, `sitemap`) + its contract tests | 5 Connectors | Move as is, with their recorded fixtures |
| `discovery.py` (careers links, board detection and guessing, unsupported job systems, feeds, sitemaps, bot check) | 5 Connectors | Move as is |
| `events.py` (fingerprint, record, corroboration) | 4 Database, 6 Evidence | Adapt to `events` and `event_evidence` |
| `textutil.py` (`quote_in`, normalization, canonical URL) | 6 Evidence | Merge with `enrichment._normalize` and `quote_is_supported` (one implementation) |
| `hiring.py` (title → function and seniority, posting rules, surges, reposts) | 8 Signals | Move. Surges stay monitoring-only |
| `launch.py` (launch words, section kind) | 8 Signals | Move |
| `coverage.py` | 8 Signals | Adapt to the four states plus detail |
| `relevance.py` (the rules grader; the guarded rationale) | 8 Signals | Move. The model grader in Phase 2 |
| `scoring.py` (as fixed: fit removed) | 8 Signals: timing | Move |
| `routing.py`, `decisions.py` (gates, versioned decisions keyed by an input hash) | 8 Signals and prioritization | Adapt: versioned decisions are worth keeping |
| `diff.py`, `pipeline.py` (queue, claims, drains, cron) | 10 Monitoring | Move in Phase 4 |
| `usage.py`, `openai_client.py` (reserve and settle, cache, `store: false`) | Cross-cutting (jobs) | Adopt for background jobs |
| `tavily_client.py` | 5 Connectors: news | Option for Phase 2, against OpenAI web search (decision then) |
| `seller_research.py` signal plans (event, industry, persona, search phrases, detectability) | 2 ICP Engine | Adapt the schema ideas; don't run a second seller research |
| `importer.py` | — | CSV import for outside lists only; not needed between engines |
| `workspace.py`, the Queue and Signals UI | Frontend, Phase 4 | Port components (same design language) |

## Boundaries and conventions
- Engines call each other through functions, never through another engine's tables.
- **Company facts never hold seller-specific text.** "Relevant to Acme" lives in an assessment.
- Every model call:
  - is listed in [PROMPT_INVENTORY.md](PROMPT_INVENTORY.md), regenerated with `backend/scripts/prompt_inventory.py`;
  - has a structured output;
  - has its quotes verified in code;
  - is versioned in its cache key.
- **Offline first.** Recorded fixtures and fake clients. Paid calls only in approved live evaluations, under a stated budget.
