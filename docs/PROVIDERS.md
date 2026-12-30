# Data providers: audit and design (Phase 1a contract, Phase 1c adapters)

Dated 2026-12-28.

**Goal:** one provider interface for the company's website, free job boards, TheirStack, PredictLeads and Tavily, with Hunter next to it for people.

**Builds on:**
- `prospect/sources/` (Phase 1a);
- [ARCHITECTURE.md, "Data providers"](ARCHITECTURE.md#data-providers-one-contract-replaceable);
- [D-022](DECISIONS.md#d-022) and [D-023](DECISIONS.md#d-023).

**First measurement:** [evals/THEIRSTACK_NOOKS.md](evals/THEIRSTACK_NOOKS.md).

**Status (2026-12-28, Phase 1c connectors brought forward, [D-026](DECISIONS.md#d-026)):**
- **Built and in the workflow:**
  - **First-party job boards:** Greenhouse, Lever, Ashby, Workday (`prospect/sources/job_boards.py`, D-025). Free, run with every company's facts.
  - **TheirStack:** `prospect/sources/theirstack.py`, `TheirStackProvider`. Company search (firmographics, size, funding, hiring volume, the tools asked for), job counts and samples (hourly, by function), the hiring trend.
  - **Tavily:** `prospect/sources/tavily.py`, adapted from the tracker's client. Search on the company's own domain, on other sites and for news. Every result is read and verified on its page.
  - **Validated live 2026-12-29** (5 credits each, [evals/PROVIDER_VALIDATION_REPORT.md](evals/PROVIDER_VALIDATION_REPORT.md)): both keys authenticate; TheirStack charges what its response headers say and balance reads are free; Tavily charges 1 credit a basic search and its `published_date` matched the page on 6 of 6 items, but most results fall outside a 90-day window. TheirStack's posting date can trail the company's own board (by 44 days in one case) and its funding record can lag a later round. `/v2/jobs/analytics` was not called: its cost can't be bounded in advance.
  - **The routing:** `prospect/retrieval.py`. The second look of research and "Research deeper" ask paid providers only for open criteria they could improve.
  - **The shared caps:** `prospect/sources/budget.py`, tables `provider_usage` and `provider_calls`. Per provider per month and per company per month.
- **Measured:** [evals/D024_JOB_BOARDS_REPORT.md](evals/D024_JOB_BOARDS_REPORT.md) (boards, six venues) and [evals/CONNECTORS_REPORT.md](evals/CONNECTORS_REPORT.md) (Nooks and the lost buyers).
- **Not built yet:**
  - PredictLeads (no key);
  - the queued background work of Phase 1c (paid lookups run inside the second look or the owner's request, never for visitors);
  - headcount history beyond what each company lookup records.

## Audit: what exists

### Prospect Research (this repository)

| Piece | Where | What it does | Reuse |
|---|---|---|---|
| Hunter client | `backend/prospect/hunter.py` | `http.client` to a fixed host (`api.hunter.io`), key in an `X-API-KEY` header, no redirects or retries; documented error codes mapped to our messages, provider error text never passed on. Also: a monthly request cap (`hunter_usage`), a 7-day per-person cache (`hunter_cache`), a lease against duplicate lookups, owner-only (`LIVE_ACCESS_CODE`), results a private overlay never written to runs | **Kept as is.** People and emails aren't company facts. Its cap, lease and cache pattern becomes the shared budget code below. Hunter moves behind the contract only with people in Phase 5 |
| Email waterfall | `backend/prospect/email_waterfall.py` | Free email checks for every contact | Unchanged |
| Provider contract | `backend/prospect/sources/__init__.py` | `Provider` (key, categories, verification, refresh_policy, `available()`, `lookup()`), `Lookup` (observations, pages read, requests, cost), `register`, `gather` ("not available" for a provider without a key) | **The interface for all providers** (extended below) |
| Website provider | `backend/prospect/sources/website.py`, `site_facts.py` | Pages and rules, no key | First in every category it covers |
| Polite fetcher | `backend/prospect/scraper.py` | robots.txt, public IPs only, crawl delay, timeouts, LinkedIn never fetched | Every page read, including verification of a provider's quote |
| Observations and identity | `observations.py`, `companies.py` | Shared schema, history, `coverage_checks`, canonical companies | Every provider writes here |
| OpenAI spend control | `policy.py`, `access.spent_today` | Per-turn and daily dollar caps | Unchanged. Provider credits get their own ledger |

### Buying Signal Tracker (separate repository, not changed)

| Piece | Where | What it does | Reuse |
|---|---|---|---|
| Tavily client | `backend/tracker/tavily_client.py` | `requests` POST to `api.tavily.com/search` with a Bearer key. Always `basic` depth (1 credit), `auto_parameters`, `include_answer` and `include_raw_content` off, at most 20 results, `include_usage`. Plan-limit codes 432 and 433 handled | **Copied** into `prospect/sources/tavily.py` with the same rules (copy, don't import: CLAUDE.md) |
| Usage and caps | `backend/tracker/usage.py` | `reserve` (raises `LimitReached` before a call that would cross a cap), `settle` (records what the call actually used), `log` (outcome, units, latency, request id), `cache_get`/`cache_put`, per-provider periods (day or month) | **Copied** as `prospect/sources/budget.py`, generalised to credits per provider |
| ATS adapters | `backend/tracker/sources/{greenhouse,lever,ashby}.py`, `base.py` | Public posting APIs, no key: board locators found in page links, fetch, parse into `Item`s. `UNSUPPORTED_ATS` lists systems with no adapter yet | **Copied** as free providers (`prospect/sources/ats.py`), ahead of the paid ones for hiring |
| Feeds and sitemaps | `backend/tracker/sources/{feeds,sitemap}.py` | Newsroom and changelog items | Phase 2 (dated items) |
| Polite fetcher | `backend/tracker/fetcher.py` | Same rules as ours | Ours is used |

### Credentials: by name only, values never printed

| Variable | `ai-prospect-research/backend/.env` | Tracker local env (`.env.local`) | Used by |
|---|---|---|---|
| `OPENAI_API_KEY` | set | — | agent and tools |
| `AGENT_MODEL` | set | — | agent model |
| `THEIRSTACK_API_KEY` | **set** (verified: free plan, 350 credits a month) | — | the new TheirStack adapter |
| `TAVILY_API_KEY` | **missing** | **missing** (`.env.local` holds only `VERCEL_OIDC_TOKEN`) | tracker discovery; Phase 2 news here |
| `HUNTER_API_KEY` | **missing** locally | — | owner-only email lookups. Production may have it in Vercel; not checked |
| `LIVE_ACCESS_CODE` | **missing** locally | — | needed with Hunter |
| PredictLeads key and token | **missing** | — | not integrated yet. PredictLeads documents two headers, a key and a token: confirm when the account exists |

Vercel's project settings weren't read, so production values aren't known here. The tracker's Tavily key is probably set only in its Vercel project.

## Design

### The interface (extends `prospect/sources/__init__.py`)
```python
class Provider(Protocol):
    key: str                 # "website", "ats", "theirstack", "predictleads", "tavily"
    categories: tuple        # observation categories it can supply
    verification: str        # "verified_quote" | "structured_record" | "observed_on_site" | "unverified"
    refresh_policy: str      # prospect.observations.REFRESH_DAYS key
    cost: Cost               # NEW: unit ("credit", "request", "search"), per_call, per_record, period cap env name
    terms: Terms             # NEW: may_store_raw, retention_days, attribution text

    def available(self) -> tuple: ...                 # (False, "no THEIRSTACK_API_KEY") is not an error
    def plan(self, company, wanted, known) -> list:   # NEW: the calls it would make and their worst-case cost
    def lookup(self, company_id, categories, context) -> Lookup: ...
```

**`Lookup`** gains:
- `charges`: one entry per call, giving the endpoint, units reserved, units charged (from the provider's own header) and its request id;
- `provider_ids`: the provider's record ids, kept as evidence.

### Shared infrastructure, `prospect/sources/budget.py`
Copied from the tracker's `usage.py` and Hunter's pattern. Two new tables in both dialects, through `store.MIGRATIONS`:
- `provider_usage`: provider, period, cap, reserved, used, updated_at.
- `provider_calls`: provider, endpoint, company_id, units reserved and charged, outcome, latency, request id, at. No payloads.

**The rules:**
- **Reserve before every call:** the worst case, limit × cost per record (TheirStack: 1 a job, 3 a company), against:
  - the period cap (`THEIRSTACK_MONTHLY_CREDITS`, default 300, below the free 350);
  - a per-company cap (`THEIRSTACK_CREDITS_PER_COMPANY`, default 10).

  A call that would cross either is not made: `LimitReached`, and coverage records "insufficient coverage: credit cap".
- **Settle from the provider's own count** (`X-Credits-Charged`), and check the balance endpoint (free) once a day.
- **Never buy or recharge.** No code path touches billing, beyond reading the balance.
- **Cache:** the normalized result is cached per company and request hash for the provider's refresh policy. A second seller costs nothing (the Phase 1a reuse rule). Facts are cached as observations, not as raw payloads, until each provider's terms are reviewed.
- **Who may spend:**
  - paid lookups run only for an owner session (as Hunter does) or an approved evaluation with a stated budget;
  - never for public visitors;
  - never inside the turn's latency budget: they run as background work after the free providers, as Phase 1c's queue.

### Order per category (registry data, not code)

| Category | 1st (free) | 2nd (free) | 3rd (paid) | 4th (paid) |
|---|---|---|---|---|
| headcount | website (its own statement) | — | TheirStack company search (`employee_count`, range) | PredictLeads |
| firmographic | website | — | TheirStack (industry, headquarters, founded) | PredictLeads |
| funding | — | — | TheirStack (total, stage, last round date) | PredictLeads events; Tavily news (Phase 2) |
| hiring | website careers pages | **ATS adapters** (Greenhouse, Lever, Ashby; Workday next) | TheirStack jobs (other boards, closed postings, history) | PredictLeads job openings |
| technology | website tags | postings' text (ATS) | TheirStack technographics | PredictLeads technology detections |
| leadership, expansion, product_launch | website pages | feeds and sitemaps (Phase 2) | PredictLeads events | Tavily news (Phase 2) |
| people (Phase 5) | team pages | email waterfall | Hunter (owner only) | — |

**A paid provider runs only for what is still open:**
- a criterion the free providers left unknown or indirect;
- a company that has passed identity checks;
- within the caps.

`coverage_checks.sources_used` records which providers ran, and which were "not available".

### TheirStack connector, `prospect/sources/theirstack.py`
**Calls, in order, each only if needed** (at most about 9 credits a company):

| Need open after the free providers | Call | Worst case |
|---|---|---|
| size, firmographics or funding | `POST /v1/companies/search` `{company_domain_or: [domain], limit: 1}` | 3 |
| a hiring history or trend (Phase 2 signals; criteria about growth) | `POST /v2/jobs/analytics` (monthly, 12 months, up to 10 segments per function by title; `/v2/jobs/insights` is deprecated). Cost not stated in the docs: reserved at 1 and settled from `X-Credits-Charged` | 1 |
| Phase 2.3 signals, the newest postings in the window | `POST /v1/jobs/search` `{company_domain_or, posted_at_gte, limit: 2}` | 2 |
| hiring by function, or hourly or part-time roles, with no public board answering | `POST /v1/jobs/search` `{company_domain_or, posted_at_gte, job_title_pattern_or: <function patterns>, limit: 5}` | 5 |
| a technology criterion still open | `POST /v1/companies/technologies` `{company_domain}` | 3 |

**Mapping to observations** (all `structured_record`, method `provider:theirstack:<endpoint>`, `evidence = {provider_id, field}`):

| TheirStack field | Observation | Value |
|---|---|---|
| `employee_count`, `employee_count_range` | headcount `employee_count` (single-valued slot: a new number supersedes the old, so history accrues) | `{min, max, range, as_reported_on}` |
| `industry`, `city`, `country` | firmographic `industry`, `headquarters` | as given |
| `total_funding_usd`, `funding_stage`, `last_funding_round_date` | funding `round` | `{stage, total_usd, date}` |
| job: `job_title`, `date_posted`, `closed_at`, `location`, `seniority`, `source_url` | hiring `job_posting`, key = deduplicated role | `{title, function, work_types, posted, closed, location, seniority, sources: [...]}` |
| insights series | hiring `posting_volume`, slot per period and segment | `{period, segment, postings}`, labelled "postings across sources, not distinct roles" |
| technographics row | technology `<category>` | `{tool, level: "mentioned_in_postings", confidence, jobs, jobs_30d, first_found, last_found}` |
| a posting stating a product or market move | product_launch or expansion candidate | a quote, verified only on the company's own pages |

**Deduplication:** a posting is one role per normalized title, location and company within 30 days. Its source URLs are merged, and the company's own ATS or careers URL is preferred.

**Verification:**
- **A posting whose URL is the company's own ATS board or careers page:** the polite fetcher reads it, and the quote is verified there. The observation becomes `verified_quote` and can be direct evidence.
- **A posting only on LinkedIn or an aggregator:** stays `structured_record`, at most indirect. LinkedIn is never fetched.

### PredictLeads and Tavily
**PredictLeads** (no key yet). A future adapter with the same shape:
- company events (hiring, funding, expansion, launches), each a dated observation with a source URL;
- job openings;
- technology detections;
- news.

Its events become Phase 2 `events` with a provider-record verification. Measure its coverage with `evals/signal_methods.py` before turning it on (D-010).

**Tavily** (no key here):
- the tracker's client is copied with its rules;
- results are `unverified` until the page is read and the quote found;
- used for news (funding, leadership, launches) in Phase 2, not for qualification.

### Evidence levels (D-023, plus D-024, proposed)
- **D-023 keeps:**
  - `structured_record` is at most indirect;
  - technology from tags or technographics is never direct, and never a workflow alone.
- **D-024, proposed, needs your approval:** text from a posting, verified on the company's own board or careers page, is the company's own statement.
  - **A practice it states** ("we run webinars, paid media and direct mail campaigns") answers a practice criterion directly.
  - **A tool its own team says it owns or runs** ("Own marketing automation") answers a criterion about using that kind of tool directly.
  - **Neither can establish the workflow alone** when the criterion asks about the work and the text names only a tool.

### Tests (no live calls)
- **Contract tests:**
  - with recorded responses from the Nooks test, reduced to fields we keep and with no personal data;
  - without a key → "not available";
  - an HTTP 402 or 429 → coverage "insufficient", no retry.
- **Budget tests:**
  - a call over the period or company cap is not made;
  - settling uses the header;
  - the cache means a second seller costs 0.
- **Mapping tests:** deduplication across sources, supersede on a changed headcount, a LinkedIn-only posting stays indirect, an ATS-verified one can be direct.

## Configuration check (2026-12-28)
- **Keys:** read from the environment by `sources.env_key`, with whitespace, newlines and wrapping quotes removed. A missing key makes the provider "not available": the plan and the company panel say so, and nothing fails.
- **Who can check:** `GET /api/config` gives the owner (with the access code) `providers`:
  - per provider: `configured`, `reason` and `ready`, plus credits left this month when the caps are usable;
  - overall: `mode` and `caps_shared`.

  Visitors get `null`. No value is ever returned or logged.
- **Ready** needs the key, `PAID_LOOKUPS` other than `off`, and, on Vercel, Postgres (`DATABASE_URL`), so the caps hold across instances. A preview without Postgres shows `caps_shared: false` and never spends.
- **TheirStack technology slugs** come from `prospect/data/theirstack_slugs.json`, checked against TheirStack's free catalog. Never derive one from a name: an unknown slug makes the whole company lookup fail with HTTP 422.

