# Phase 1a: Company Intelligence Database (results)

Branch `phase-1a/company-intelligence`, from `fix/q2-qualification`, dated 2026-12-28.

**Cost:** $0.00. No paid call was made: the website facts come from rules, and the evaluation replays the recorded research offline. Fetching the sites was free.

**Decisions:**
- [D-022](../DECISIONS.md#d-022): identity and history;
- [D-023](../DECISIONS.md#d-023): facts as criterion evidence.

## Summary
- **Built:**
  - a company intelligence layer: canonical companies, aliases, identity matches, sources, observations with history, and coverage;
  - a provider-independent connector contract, with the website as its first provider;
  - rules that read facts from deeper pages: About, Careers, job boards, Locations, Events, Resources and News;
  - criteria answered from those facts at a stated evidence level.

  Research cached before 1a works unchanged.
- **Facts answer criteria, but no buyer is recovered.**
  - **Answers from facts:** 57 criterion answers (40 of them required) across 42 company and seller pairs. That is 14 direct answers and 43 indirect.
  - **Fits:** no fit changed:
    - 0 buyers recovered;
    - 0 false positives;
    - Needs review unchanged.
  - **The diagnostic 22:** 8 now have a criterion answered by a fact. 4 of those are one required criterion away from qualifying.
- **Evidence rule kept:** a required criterion still needs direct evidence. Allowing strong evidence recovers 1 buyer and admits 3 non-buyers (2 of them competitors), so it isn't adopted (D-023).
- **Cost to a research turn:** about 2.5 extra page requests per new company, and $0. They run in the background while the model call runs. A second seller reuses the facts with 0 requests.
- **Why no fit moved:** most of the remaining required criteria ask for things the pages read don't state. Each needs either:
  - hourly hiring on job boards hosted elsewhere;
  - a stated company size;
  - a workflow described in a job description, not only in a job title.

  These need Phase 1c's structured job-board connectors, not more rules on the same pages.

## What was built

| Part | Module | What it does |
|---|---|---|
| Company identity | `prospect/companies.py` | One record per company (canonical id is the host without "www.") and a verified domain. Redirects become alias domains, and names become aliases only when the site states them. Name collisions, subdomains and a parent named in text are kept as pending identity matches, never merged automatically. Confirmed merges keep the merged row, pointing at the survivor. A subsidiary is linked to its parent only when its page links the parent's site |
| Observations | `prospect/observations.py` | One fact per row, in 10 categories, each with its value, source, source URL, evidence, observed and checked dates, verification status, method and refresh policy. Changed values supersede old ones, and facts gone from a re-read page are closed, never deleted (history). Staleness comes from the refresh policy. First-party usage is a private category, never mixed into public facts |
| Provider contract | `prospect/sources/` | `Provider.available()` and `Provider.lookup()` return observations in the shared schema. `gather()` runs available providers per category and reports "not available" for one without a key |
| Website provider | `prospect/sources/website.py`, `prospect/site_facts.py` | Reads up to 5 fact pages (careers, a job board, about, locations, events, resources, news) beyond the pages research reads. Rules, no model, extract: stated headcount, locations, markets and headquarters; careers status, job postings with function and work type, active hiring; events, webinars, gated content, podcasts, newsletters and stated volumes; a named parent company; technology from page assets |
| Facts as evidence | `prospect/fact_checks.py`, `prospect/scoring.py`, `prospect/qualification.py` | Maps a criterion's wording to the fact kinds that can answer it, at a fixed level per kind. Facts only fill unknown answers or upgrade indirect ones to a direct fact, never override a reading. They cite observation ids |
| Research integration | `prospect/intelligence.py`, `prospect/research.py` | Facts are refreshed in a background thread during the research model call (up to `FACT_SECONDS`, 25 s). Fresh facts are reused across sellers. The research cache stays seller-only, and runs carry fact ids. A run view loads the facts with their as-of date |
| Store | `prospect/store.py` | 6 new tables in both dialects, a schema-version table and `migrate()`, plus generic row helpers |

`events`, `event_evidence` and `items` are deferred to Phase 2. Qualification doesn't need them, and building them now would start the signal engine.

## Evaluation

**Set:**
- **Companies:** the 122 records Q2 scored, from iteration E (3 sellers: Different.ai, Artly AI, Instawork), with their manual classes and the dev and held-out split from Q2. Fresh facts were collected for those companies on 2026-12-28, at no cost.
- **Scoring:** the recorded research was replayed with and without the facts (`evals/company_facts_eval.py`).
- **The two bounds:** as in Q2. q2_lower assumes every recorded negative is graded direct; q2_upper assumes none is (D-020).

**Collection** (`evals/data/phase_1a/facts_snapshot.json`):

| Measure | Value |
|---|---|
| Companies read | 120 of 121 (1 homepage failed) |
| Observations | 550 |
| Extra requests per company | 2.52 (303 in all) |
| Seconds for facts, median / p90 | 3.2 / 6.1. They run in parallel with the research model call, so the turn doesn't wait for them |
| Cost | $0.00 |
| Second seller reusing the facts | 120 of 120 companies, 0 requests, the same facts |
| Identity | 120 companies, 119 alias domains, 2 pending matches (a parent named in text: concur.com → SAP, infor.com → Koch Industries) |
| Coverage (found / checked) | business activity 64/120, technology 55/120, firmographic 47/120, hiring 42/120, headcount 15/120 |

**Observations by attribute:**

| Category | Attribute | Count |
|---|---|---|
| hiring | job_posting | 174 |
| hiring | actively_hiring | 33 |
| hiring | work_type | 10 |
| firmographic | location | 70 |
| firmographic | market_count | 23 |
| firmographic | headquarters | 13 |
| firmographic | location_count | 9 |
| firmographic | parent_company | 3 |
| business_activity | events | 41 |
| business_activity | webinars | 30 |
| business_activity | gated_content | 19 |
| business_activity | hosts_events | 11 |
| business_activity | podcast | 9 |
| business_activity | newsletter | 8 |
| business_activity | volume | 2 |
| technology | applicant_tracking | 20 |
| technology | marketing_automation | 20 |
| technology | advertising_tracking | 10 |
| technology | other categories | 30 |
| headcount | employee_count | 15 |

### Before and after
Precision at High is buyers among High. Precision at High/Medium and recall count buyers (class B). "Competitors" and "adjacent" are non-buyers at High or Medium.

**q2_lower** (every recorded negative taken as direct):

| Split | Measure | Before | After | Strong what-if (not adopted) |
|---|---|---|---|---|
| dev (85) | Precision at High | 2/4 | 2/4 | 2/4 |
| | Precision at High/Medium | 4/7 | 4/7 | 4/8 |
| | Recall | 4/23 | 4/23 | 4/23 |
| | Competitors / adjacent at High/Medium | 2 / 1 | 2 / 1 | 2 / 2 |
| | Needs review | 74/85 | 74/85 | 73/85 |
| held-out (37) | Precision at High | 1/1 | 1/1 | 1/1 |
| | Precision at High/Medium | 1/1 | 1/1 | 2/4 |
| | Recall | 1/4 | 1/4 | 2/4 |
| | Competitors / adjacent at High/Medium | 0 / 0 | 0 / 0 | 2 / 0 |
| | Needs review | 36/37 | 36/37 | 32/37 |
| all (122) | Precision at High/Medium | 5/8 | 5/8 | 6/12 |
| | Recall | 5/27 | 5/27 | 6/27 |
| | Needs review | 110/122 | 110/122 | 105/122 |

**q2_upper** (no recorded negative taken as direct): the same before and after on every measure. Needs review stays at 42/85 (dev), 16/37 (held-out) and 58/122 (all). The strong what-if gives the same recoveries and false positives as under q2_lower.

**Criteria answered from facts (q2_lower):**

| Split | Answers | Required | Direct | Indirect | Company and seller pairs |
|---|---|---|---|---|---|
| dev | 38 | 28 | 10 | 28 | 27 |
| held-out | 19 | 12 | 4 | 15 | 15 |
| all | 57 | 40 | 14 | 43 | 42 |

No fit moved in either direction, and no qualified company was lost.

**By seller (q2_lower):** Needs review is unchanged:
- Different.ai 70/75;
- Artly AI 14/18;
- Instawork 26/29.

**The strong what-if** lets a required criterion pass on strong (indirect) evidence. It recovers taogroup (B, held-out). It also admits gradial (C), monaco (C) and ukg (A), so precision at High/Medium falls from 5/8 to 6/12. Not adopted (D-023).

**Accuracy of the answers:**
- **Every fact's evidence is real.** Each quote was found on the fetched page, and each technology fact was seen in a page asset.
- **All 14 direct answers are correct,** checked by hand against their quotes.
- **The 43 indirect answers:**
  - 3 rest on a generous reading of a real fact: a newsletter counted as a campaign channel, a podcast editor's post as campaign work, and courses and webinars as paid demand generation;
  - the rest are reasonable;
  - none can satisfy a required criterion alone.
- **Errors found and fixed in review** (each has a test):
  - pricing text ("first 50 employees are on us") read as company size;
  - customer counts ("servicing 10,000 locations") read as the company's locations;
  - "There are no upcoming events" and "earnings conference call" read as events;
  - a domain name read as a careers page;
  - a mission paragraph on a careers page read as hourly work;
  - "Flexible schedules" read as shift work;
  - a company named as its own parent;
  - webinars and newsletters read as account targeting. Account targeting now needs an account-based tool on the site.

### The diagnostic 22
These are the 22 buyers Q2's stricter rules kept from High or Medium (q2_lower). The table shows what each one still needs after the facts.

| Seller | Company | Split | Facts | Answered from facts | Still open (required) | Workflow before → after | Needs |
|---|---|---|---|---|---|---|---|
| Different.ai | signifyd | dev | 11 | B2B marketing team (direct, from a "Demand Generation Marketing Manager" posting); multi-channel campaigns (indirect); target account marketing (indirect) | multi-channel campaigns (indirect) | unknown → strong | A job description that states its channels (1c: ATS APIs) |
| Different.ai | nasuni | dev | 8 | B2B marketing software user (indirect, HubSpot on site); multi-channel campaigns (indirect) | B2B marketing software user (indirect) | weak → strong | A posting that requires the tool (adoption) |
| Different.ai | e2open | dev | 9 | B2B marketing software user (indirect); multi-channel campaigns (indirect) | software user (indirect), size (missing) | weak → strong | Size; adoption |
| Different.ai | keepit | dev | 5 | multi-channel campaigns (indirect) | B2B marketing focus, size (missing) | unknown → strong | Size; marketing roles |
| Different.ai | trackstreet | dev | 3 | multi-channel campaigns (indirect), AI or automation in marketing (indirect) | 4 criteria | weak → weak | Size; marketing roles |
| Different.ai | arcticwolf | dev | 1 | — | 4 criteria (missing) | unknown | Careers on an ATS the rules didn't reach |
| Different.ai | beamery | dev | 3 | — | 3 criteria (missing) | unknown | Marketing roles |
| Instawork | legendsglobal | held-out | 17 | Hourly workforce (direct, "Part-Time Housekeeping Team Members") | Event operations (missing) | unknown → direct | An events page about its own operations |
| Instawork | statefarmstadium | held-out | 6 | Peak demand (indirect, "120 Events Per Year") | Hourly workforce (missing) | unknown → direct | Hourly postings on an off-site board |
| Instawork | santabarbaracatering | dev | 11 | Job openings for hourly staff (direct, "Team members commit to as few as two shifts a month") | — | direct | Judgment: the model called its overlap "same" |
| Instawork | iowaeventscenter, nashvillestadium, raymondjamesstadium, sofistadium, vikings | dev | 2–4 | — | Hourly workforce (missing) | mostly unknown → direct | Hourly postings, which these venues list on outside boards |
| Instawork | chipotle | dev | 0 | — | — | direct | Judgment ("same") |
| Artly AI | taogroup | held-out | 3 | — | On-site bar program (indirect) | direct | A menu or venue page |
| Artly AI | carnival, disneyworld | dev | 0–1 | — | On-site bar program (missing) | direct | Bar and venue pages |
| Artly AI | cityexperiences, noir.coffee | dev | 0–1 | — | — | direct / unknown | Judgment ("same") |
| Artly AI | ncl | dev | 0 | — | — | unknown | Its workflow on bar pages |

**Totals:**
- **18 of 22** have at least one fact.
- **8** have a criterion answered by a fact.
- **4** are one required criterion from qualifying: signifyd, nasuni, legendsglobal and taogroup.
- **0** are recovered.

**What still blocks them:**

| Cause | Buyers | Source that would answer it |
|---|---|---|
| Hourly hiring not on the site's own pages (venues and teams post on outside job boards) | 6 | Phase 1c: structured job boards (the tracker's Greenhouse, Lever, Ashby and Workday adapters) and outside careers boards linked from the site |
| Marketing work stated only in job descriptions, not job titles; company size not stated | 7 | Phase 1c: full posting text from ATS APIs (a posting requiring a tool is adoption, D-015). A headcount provider for size (paid; measure first) |
| Bar program and venue pages not chosen | 4 | Deeper page choice for the criterion's own nouns (menus, venues): a small 1a follow-up |
| Overlap judged "same" for a company that does the work | 4 | Judgment, not data. PR #34's offering-term wording and the "what it sells" observation |
| Event operations not stated | 1 | Its events pages |

## Observation records and how they change qualification
Records from the snapshot, trimmed to their fields. The dates are 2026-12-28 (UTC).

**1. signifyd.com: a job posting answers "B2B marketing team" directly (Different.ai)**
```json
{"id": "77e68cdb1789d479e1a3", "category": "hiring", "attribute": "job_posting",
 "value": {"title": "Demand Generation Marketing Manager", "function": "marketing", "work_types": []},
 "source_url": "https://www.signifyd.com/careers", "evidence": {"quote": "Demand Generation Marketing Manager"},
 "verification": "verified_quote", "method": "rule:site_facts:1",
 "observed_at": "2026-12-28 06:00", "last_checked_at": "2026-12-28 06:00", "refresh_policy": "page_7d"}
```
- **Before:** Needs review, score 0, evidence on 0% of the criteria. "B2B marketing team" and "multi-channel campaigns" had no evidence.
- **After:** Needs review, score 37, evidence on 75%.
  - "B2B marketing team" is confirmed: the company posts marketing roles on its own careers pages.
  - "multi-channel campaigns" is implied: the site shows 2 channels, gated content and webinars (a `gated_content` and a `webinars` observation, quoted).
  - It stays Needs review because "multi-channel campaigns" is required and only implied. The workflow moves from unknown to strong.

**2. legendsglobal.com: a work type answers "Hourly workforce" directly (Instawork)**
```json
{"id": "920eba356c213c77d5fd", "category": "hiring", "attribute": "work_type", "value": {"type": "part_time"},
 "source_url": "https://legendsglobal.com/careers", "evidence": {"quote": "Part-Time Housekeeping Team Members"},
 "verification": "verified_quote", "method": "rule:site_facts:1", "refresh_policy": "page_7d"}
```
- **Before:** Needs review, score 0. The required "Event operations" and "Hourly workforce" had no evidence.
- **After:** Needs review, score 20. "Hourly workforce" is confirmed: its own careers pages state part-time work. The workflow moves from unknown to direct. Only "Event operations" (required) is left.

**3. nasuni.com: technology stays supporting evidence (Different.ai)**
```json
{"id": "48645d9f7267d232722c", "category": "technology", "attribute": "marketing_automation",
 "value": {"tool": "HubSpot", "level": "adopted"}, "source_url": "https://www.nasuni.com/about-us",
 "evidence": {"asset": "https://js.hs-scripts.com/3316942.js"}, "verification": "observed_on_site",
 "method": "rule:site_facts:1", "refresh_policy": "monthly"}
```
- **Before:** Needs review, score 16. The required "B2B marketing software user" had no evidence, its only passage set aside.
- **After:** Needs review, score 25. "B2B marketing software user" is implied: "its site loads HubSpot: supporting evidence, not proof".
  - A tag on a page isn't direct evidence of the work, so the required criterion stays open, as the evidence hierarchy requires.
  - "Runs multi-channel campaigns" is implied from 4 channels: gated content, webinars, marketing automation and conversational marketing. At least one of them is an activity the site states.

**4. infor.com: a stated headcount answers a size criterion directly (Different.ai, a non-buyer W)**
```json
{"id": "bad0751886db9a751789", "category": "headcount", "attribute": "employee_count",
 "value": {"min": 18000, "max": 18000, "approximate": false, "self": true, "page_kind": "careers"},
 "source_url": "https://www.infor.com/about/careers",
 "evidence": {"quote": "As one of our 18,000 employees, you will help develop products and services for more than 60,000 organizations worldwide ..."},
 "verification": "verified_quote", "refresh_policy": "monthly"}
```
- **Before:** "Mid-market or enterprise size" was only implied.
- **After:** confirmed ("its site states 18,000 employees"), and the score goes from 0 to 40.
- **Fit:** still Needs review, correctly, because "B2B marketing team" has no evidence.
- **The page also states** "Infor becomes a wholly-owned, standalone subsidiary of Koch Industries". That is kept as a pending parent match, not linked, because the page doesn't link the parent's site.

**5. statefarmstadium.com: a stated volume is indirect evidence of peak demand (Instawork)**
```json
{"id": "bf085bf043ffee62cfc7", "category": "business_activity", "attribute": "volume",
 "value": {"count": 120, "unit": "events", "period": "year"}, "source_url": "https://www.statefarmstadium.com/about",
 "evidence": {"quote": "120 Events Per Year"}, "verification": "verified_quote", "refresh_policy": "monthly"}
```
- **Before:** score 35.
- **After:** score 43. "Peak demand" is implied ("its site states 120 events a year").
- **Fit:** still Needs review. The required "Hourly workforce" isn't on its pages, because its jobs are on an outside board.

**What a fact cannot do** (tested):
- override a direct reading or a contradiction;
- rescue a competitor or another kind of company through its own hiring;
- establish a workflow from technology alone;
- answer a size criterion from someone else's numbers: customers, pricing tiers, or "with 500 employees" said of clients.

A size contradiction needs the company's own statement and an exact number.

## Engineering checks
- **pytest:**
  - SQLite: 889 passed, 64 skipped. The skipped tests need Postgres.
  - PostgreSQL (`TEST_DATABASE_URL`, local cluster): 953 passed.
  - New tests: `tests/test_company_intelligence.py`, 33 of them (16 run on both stores):
    - migrations from a pre-1a database;
    - deduplication and identity cases;
    - supersede, close and reappear history, and staleness;
    - the provider contract, including a provider without a key;
    - extraction rules, and the false positives found in review;
    - evidence levels;
    - pre-1a research unchanged;
    - cross-seller reuse without fetches;
    - the research cache carrying no facts.
- **Browser suites** (offline, `e2e/mock_backend.py`, rerun after the final changes):
  - agent_ui 29/29;
  - mobile_ui 3/3;
  - hunter_ui 8/8;
  - assistant_ui 4/4;
  - conversation_ui 10/10.
- **Prompt inventory:** unchanged. No prompt, tool description or schema changed.

## Cost and latency impact
- **No model call added.** The facts come from rules.
- **Requests:** about 2.5 extra polite requests per newly researched company (up to 6). A fresh company's facts are reused for 7 days by any seller, and many-valued facts last up to 90 days.
- **Latency:** the facts thread runs alongside the research model call (median 3.2 s, p90 6.1 s, against a model call of 10 s or more). It waits at most 25 s, then research goes on without the facts. The live turn latency wasn't measured: no paid run.
- **Storage:** about 4.5 observations per company.

## Known limitations
- **No buyer recovered.** The remaining gaps are data the sites don't put on the pages read (see the diagnostic table). The live effect is unmeasured.
- **Job postings are read from titles on careers pages and a single job-board page.** Postings rendered by JavaScript and outside boards aren't read. Workday was detected on 8 companies and not parsed.
- **Headcount is stated on few sites** (15 of 120).
- **Rules are English-only** and tuned on this set. The errors found in review were fixed with tests, and held-out companies weren't used to tune them.
- **One reviewer's classes,** as in Q2.
- **Identity:** the canonical id is the host without "www.", not the registrable domain. A company whose site is on a subdomain (disneyworld.disney.go.com) gets its own record, and the parent domain is a pending match. Pending matches have no UI yet.

## Recommendation
1. **Next is Phase 1c, starting with structured job boards.**
   - Move the tracker's Greenhouse, Lever and Ashby adapters behind the provider contract, and add Workday. Follow job-board links that leave the company's site.
   - Read full posting text, so a posting that requires a tool counts as adoption.

   That addresses 13 of the 22 diagnostic buyers.
2. **A small 1a follow-up:** choose deeper pages by the criterion's own nouns (menus, venues, operations). That addresses 4 more.
3. **Phrase criteria as observable facts** ("posts hourly roles", "lists webinars") in the ICP step. Facts can then answer them directly, not through interpretation.
4. **Keep requiring direct evidence for required criteria.** The what-if shows the cost of relaxing it.
5. **A live check** of this branch, before merge, to measure turn latency and the live effect. It needs your approval and a budget: about $0.50 for 6 turns, as in Q2.
