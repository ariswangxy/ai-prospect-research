# TheirStack first test: Nooks (nooks.ai)

Run on 2026-12-28, one company, before any connector code. The design these results feed is in [PROVIDERS.md](../PROVIDERS.md).

**Credits:** 17 of the approved 20.
- They came from the free plan's monthly 350; 333 are left.
- Nothing was bought, and auto-recharge was not turned on. The account has no card.
- The key came from `backend/.env` and was never printed.
- Raw responses stay in the session scratchpad and were not committed: TheirStack's data retention terms haven't been reviewed yet.

**Criteria:** Different.ai's four-required-criteria set from iteration E. All four are required, weight 25 each:
- B2B marketing team;
- Mid-market or enterprise size;
- Multi-channel campaigns;
- Use of marketing automation tools.

## Calls made

| # | Endpoint | Request | Credits | Seconds |
|---|---|---|---|---|
| 0 | `GET /v1/billing/credit-balance` | — (authentication check) | 0 | 0.5 |
| 1 | `POST /v2/jobs/insights` | company domain nooks.ai; posted 2025-01-01 to 2026-12-28; quarterly; segments marketing, sales and engineering by title regex | 1 | 0.8 |
| 2 | `POST /v1/companies/search` | `company_domain_or: [nooks.ai]`, limit 1, technology details expanded for 4 slugs | 3 | 0.5 |
| 3 | `POST /v1/companies/technologies` | `company_domain: nooks.ai`, limit 25 | 3 | 0.5 |
| 4 | `POST /v1/jobs/search` | marketing titles, posted since 2024-01-01, limit 5 | 5 | 0.6 |
| 5 | `POST /v1/jobs/search` | other titles, last 365 days, limit 5 | 5 | 0.5 |
| | **Total** | | **17** | 3.4 |

Every charge matched the `X-Credits-Charged` header and the balance before and after: 0 used, then 17. A local guard refused any call whose worst case (limit × cost per record) would pass 20.

## What came back

**Company** (`companies/search`, a `structured_record`):
- **Identity:** Nooks, nooks.ai, Software Development, San Francisco, United States.
- **Size:** `employee_count` 499, `employee_count_range` "201-500".
- **Funding:** $70,000,000 in total, `funding_stage` series_b, last round 2024-10-22.
- **Jobs:** `num_jobs` 1,275, `num_jobs_last_30_days` 36.
- **Technologies:** 177 found. Not a recruiting agency.

**Hiring trend** (`jobs/insights`, postings per quarter):

| Quarter | All | Marketing titles | Sales titles | Engineering titles |
|---|---|---|---|---|
| 2025 Q1 | 85 | 3 | 23 | 23 |
| 2025 Q2 | 83 | 8 | 22 | 18 |
| 2025 Q3 | 93 | 10 | 20 | 17 |
| 2025 Q4 | 135 | 8 | 20 | 60 |
| 2026 Q1 | 155 | 3 | 26 | 56 |
| 2026 Q2 | 193 | 13 | 31 | 81 |
| 2026 Q3 | 216 | 31 | 37 | 52 |
| 2026 Q4 (to 12-28) | 194 | 52 | 37 | 41 |

**Postings are counted once per source.**
- **Duplicates:** the same role appears on LinkedIn, Indeed and Ashby. Four of the five "other" postings returned were one "GTM Engineer, Customer Success" role. The totals overstate distinct roles several times: 1,154 postings, against 61 open roles on Nooks' own board today.
- **The trend direction is still informative:** marketing postings rose from 3–13 a quarter to 31 and then 52.

**Technographics** (`companies/technologies`, top 25 by confidence). The table shows the rows relevant to the criteria.

| Technology | Category | Confidence | Postings mentioning it | Last 30 days | First found | Last found |
|---|---|---|---|---|---|---|
| HubSpot | Marketing Automation Platforms | medium | 209 | 11 | 2024-02-01 | 2026-12-23 |
| Salesforce | CRM Platforms | high | 139 | 4 | 2024-02-01 | 2026-12-06 |
| SalesLoft | Sales Analytics | high | 145 | 4 | 2024-02-01 | 2026-12-06 |
| Gong | Sales Intelligence | high | 38 | 0 | 2024-09-25 | 2026-10-23 |
| Apollo.io | Revenue Analytics | high | 58 | 0 | 2024-05-03 | 2026-11-10 |
| Attribution | Marketing Attribution | high | 29 | 3 | 2025-08-04 | 2026-12-09 |
| Ashby | HRMS | high | 616 | 16 | 2025-02-03 | 2026-12-22 |

These are counts of postings that mention a tool, not detections on the company's site.

**Postings:**
- **Fields:** each has a title, `date_posted`, `closed_at`, location, seniority, source URL, `technology_slugs` and the full description (3,600–5,600 characters).
- **Marketing:** the five most recent are Head of Product Marketing, three Senior Product Marketing Managers, and a Social and Talent Brand Lead, all posted 2026-12-16 to 12-17 through LinkedIn.
- **Closed postings** carry `closed_at`. One Indeed copy of the GTM Engineer role closed on 2026-12-24.

## Compared with the website alone, and with Nooks' own job board
**Website alone:** our Phase 1a website provider, 4 page requests, $0.

**Nooks' own Ashby board:** one free request to the public posting API, as the tracker's Ashby adapter makes. It lists 61 open roles, 12 of them in the Marketing department:
- Demand Generation Lead;
- Performance Marketing Lead;
- Field Marketing Manager;
- Marketing Operations Lead;
- Content Lead;
- Head of Product Marketing;
- and others.

**Verification:** both TheirStack description quotes I checked, and its mention of HubSpot, are on the Ashby postings. A LinkedIn copy can therefore be verified on the company's own board.

| Criterion (all required) | Website only (today) | + its own Ashby board (free) | + TheirStack (17 credits) |
|---|---|---|---|
| B2B marketing team | **unknown** (careers page lists one engineering role) | **direct**: 12 postings in its Marketing department, e.g. "Demand Generation Lead" | indirect: marketing postings since 2025 (128 counted, with duplicates), 5 open now. Direct once verified on its board |
| Mid-market or enterprise size | **direct**: "Today, we are a 200+ person team" (about page) | — | corroborates: 499 employees, 201–500 (`structured_record`). No change of level |
| Multi-channel campaigns | **indirect**: 4 channels seen (webinars, events, ad tracking, marketing automation) | **direct, under a new fact kind** ("practice stated in its own posting"): "Our Digital Growth team brings buyers to Nooks through paid media, search and the website"; "Launch integrated regional and segment campaigns that combine in-person moments, outbound plays and direct mail" | the same descriptions through LinkedIn (indirect). Direct once verified on its board |
| Use of marketing automation tools | **indirect**: HubSpot loaded on its pages | **direct, if D-024 is approved**: "Own marketing automation" (Marketing Operations Lead) | indirect: HubSpot in 209 postings, 2024-02-01 to 2026-12-23 |

**What each source would give:**
- **Website only** (shipped rules): 1 of 4 required criteria direct, so **Needs review**.
- **With the company's own job board:** 2 direct under today's checks (marketing team via the function check, size). With the two proposed fact kinds, 4 of 4 would be direct (D-024, below), and the company would clear the evidence gate.
- **TheirStack on its own:** it moves no required criterion to direct under D-023, because a provider record counts at most as indirect. It does add size, funding, hiring history and tool usage over time. The website and a single job board can't give those.

**One fact matters for the competitor check, not for fit.**
- **The posting:** a product marketing posting (the same text on LinkedIn and Ashby) says a new product line "brings Nooks to a new buyer, the marketing and demand generation leader".
- **What it means:** Nooks is building for the buyer Different.ai serves.
- **How to treat it:** as a product_launch or expansion observation, to show next to the competitor check. Whether that makes Nooks a competitor is the seller's judgment, so the code doesn't decide it.

## What this says about TheirStack
- **Worth paying for:**
  - headcount;
  - funding;
  - dated hiring history by function;
  - closed postings;
  - tool mentions with first and last dates;
  - postings from boards we can't read, such as LinkedIn and Indeed.

  The second-last matters for the 6 venue buyers in the Phase 1a diagnostic. Their hourly roles aren't on their own sites, and this test didn't check those boards.
- **Not worth paying for when the company has a public ATS board:** current open roles and their text. The tracker's free Greenhouse, Lever and Ashby adapters give the same postings, verifiable on the company's own board.
- **Needs handling:**
  - deduplicate postings across sources (normalized title, location, about 30 days);
  - prefer the company's own ATS URL;
  - treat insights counts as relative, not as distinct roles.

## Cost if scaled
- **Free plan:** 350 credits a month, 25 results a page, 5 pages, 10 requests a minute, 400 a day.
- **One company, the way this test did it:** 17 credits.
- **The plan in PROVIDERS.md:** about 7–9 credits a company:
  - company search 3;
  - insights 1;
  - one filtered jobs search of up to 5 postings, only when no public board answered;
  - technographics 3, only when a technology criterion is still open.
- **At that rate:** the free plan covers about 40 companies a month. The smallest paid plan is $19 for 1,500 credits a month. Not bought: that needs your approval.

## Next, before scaling up
1. **The six diagnostic venues, about 45 credits.** Test whether TheirStack has hourly postings for them (company search plus a filtered jobs search each). That is the gap the free sources can't close.
2. **Decide D-024:** posting text verified on the company's own board can be direct.
3. **Build the connector** behind the provider contract (PROVIDERS.md), with recorded fixtures and no live calls in tests.
