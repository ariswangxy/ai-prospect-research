# Signal coverage by source method (Phase 0, follow-up)

**Question.** Phase 0 found that the tracker's free sources (job-board adapters and RSS feeds) see almost nothing for qualified prospects. Before building the full signal pipeline, which further free methods add coverage, and how much?

**Measured on 2026-12-26** by `backend/evals/signal_methods.py` on the **36 verified buyers** in `backend/evals/data/verified_buyers.json`. Results: [signal_methods.json](signal_methods.json).
- **Who they are:** every company I manually classified as a buyer (class B) in the December live evaluations, for Different.ai (13), Artly AI (20) and Instawork (3).
- **"Verified buyer"** is a judgement from the company's own site, not a confirmed purchase.
- **One company counted twice:** VenuWorks appears for both Artly and Instawork, so there are 35 distinct companies.
- **Cost:** no model calls and no paid services; polite public requests only, through the tracker's own fetcher.

**Sample sizes are small:**
- Instawork's 3 support no conclusion.
- Differences of one or two companies are noise.
- The large, consistent gaps below are the findings.

## Methods, in the order credited
Each method is credited only with the companies the earlier ones missed.

| # | Method | What it reads |
|---|---|---|
| 0 | Tracker discovery (baseline) | Greenhouse, Lever and Ashby boards linked from the site; RSS/Atom feeds |
| 0b | Guessed boards, once a person confirms | The tracker already guesses Greenhouse, Lever and Ashby boards by company-name token, and holds them for confirmation. Counted only when the board's name matches the company |
| 1 | Careers page extraction | Job links on the careers page (found by discovery, or at `/careers`, `/jobs`…). A title needs a role word, and navigation links are dropped |
| 2 | JobPosting JSON-LD | schema.org `JobPosting` with `datePosted` on careers and job pages |
| 3 | Workday and Workable | Their public job APIs, for boards linked from the site |
| 4 | Newsroom, press and blog pages | Dated items in the listing (JSON-LD `datePublished`, `<time>`, written dates; deadlines are excluded), plus feeds linked from those pages |
| 5 | Technology on the company's own pages | Scripts, forms and link targets only ("observed on site"), and tools named in job postings ("mentioned") |

## Results

### Hiring: companies whose roles are readable

| Method (cumulative) | With posting dates | Readable at all | Added |
|---|---|---|---|
| 0. Tracker boards linked from the site | 2 | 2 | +2 |
| 0b. + guessed boards with a matching name | 5 | 5 | **+3** |
| 1. + careers page extraction | 5 | 6 | +1 |
| 2. + JobPosting JSON-LD | 6 | 6 | +0 (it dated the one from method 1) |
| 3. + Workday / Workable | 6 | 6 | **+0** |

- **The cheapest gain is a step the tracker already has.** Alloy, CoLab and Nasuni have the right Greenhouse board (18–21 roles posted in 90 days). It's held only because nobody has confirmed it. A matching board name, plus the board linking to the company's domain, could confirm a board automatically.
- **Careers-page extraction and JSON-LD added one company (Keepit).** It runs on Teamtailor, which publishes JSON-LD with dates.
  - Most careers pages either embed a script-rendered widget or link out to a system the fetcher can't read.
  - Before titles were required to contain a role word, 6 of 7 extractions were navigation links.
- **Workday and Workable: no buyer links to either from pages the fetcher reads.** The two Phase 0 hits were non-buyers. An adapter would add nothing measurable for this set.

### Launches and news: companies with dated items

| Method (cumulative) | Dated items readable | Added |
|---|---|---|
| 0. Tracker feeds (RSS/Atom) | 7 | |
| 4. + newsroom / press / blog pages | **17** | **+10** |

- Newsroom extraction is the largest free gain. Examples: Costa's press page (7 dates in 90 days), Delaware North's media site (5), Nasuni (11), MX (10), Talkdesk (22).
- **11 more newsrooms were read, but their listing has no dates in the HTML:** it is rendered by script (Rapid7, Paradies Lagardère, Philz, Areas, No1 Lounges…). Reading them would need a JavaScript renderer, or a paid source.
- Dated items are **candidate events**: an item isn't a buying signal until its relevance to the seller is graded (Phase 2). Apple's launch posts in Phase 0 were all irrelevant to Artly.

### Technology
- **Observed on their own pages: 18 of 35** companies use a tool in the seller's category:
  - Different.ai (marketing tools): **13 of 13**. HubSpot, Marketo, Pardot, 6sense, Demandbase, Qualified, ZoomInfo and others.
  - Artly (ordering and point of sale): 5 of 19. Shopify, Square, ChowNow.
  - Instawork (workforce tools): 0 of 3.
- **Mentioned in job postings:** 1 of 35. Few postings are readable.
- Observed-on-site is evidence of **use of a web tool**, not of adoption of the seller's category. A visible tool name is a mention, so visible text is never matched.

### Four signal states for a new prospect (90-day look-back, all sellers)

| State | Tracker sources only | All free methods |
|---|---|---|
| Candidate events found (relevance not graded yet) | 3 | 12 |
| No signals found (every type covered by a dated source) | 1 | 1 |
| Insufficient coverage | 32 | 23 |

**By seller: free methods work for B2B software buyers, not for hospitality and venue buyers.**

| Buyers of | Insufficient: tracker → all free | Hiring dated | News dated | Tech observed |
|---|---|---|---|---|
| Different.ai (B2B software, 13) | 10 → **3** | 1 → 5 | 5 → 11 | 13 |
| Artly AI (venues, coffee, hospitality, 20) | 19 → **17** | 1 → 1 | 2 → 6 | 5 |
| Instawork (hospitality and events, 3) | 3 → 3 | 0 → 0 | 0 → 0 | 0 |

Hospitality operators hire through systems their sites don't link as readable pages. Their newsrooms are often script-rendered. That's where paid sources are worth testing.

### Cost and latency
- **Requests per company:** median 27, max 38, including discovery's 21. The methods add about 6 requests.
- **Seconds per company:** median 22, max 208 (one slow site). Most of it is the one-second politeness gap per host.
- **Background work only:** it never runs inside a chat turn. Refreshes after the first discovery need 1–4 requests.

## Paid sources worth testing (desk research, 2026-12-26)
Prices are from vendor pages and third-party summaries, and they disagree in places. Confirm on the vendor's page before use. Each one below has a free tier or trial, so it can be tested on these 36 buyers without a subscription. The owner signs up, and the key stays in `backend/.env`.

| Source | What it adds | Free tier / entry price | Fit for the gap |
|---|---|---|---|
| [TheirStack](https://theirstack.com/en/job-posting-api) | Job postings aggregated across job systems and boards; technographics from postings | Free monthly credits (reported 200–350 jobs); 1 credit a job, 3 a company's tech stack; one-time credit packs, no subscription needed ([pricing summary](https://www.revenueflow.com/blog/theirstack-pricing)) | Hiring for hospitality and venue buyers |
| [PredictLeads](https://predictleads.com/blog/company-intelligence-api-gtm-teams/) | Job openings, news events (37 categories), technology detections, financing events | Reported as about 100 free calls a month or $20 sign-up credit, then about $0.04 a call; sources conflict on a $40 monthly minimum ([summary](https://cracked.ai/providers/predictleads)) | News, launches, funding and hiring in one call per company |
| [Coresignal](https://coresignal.com/solutions/jobs-data-api/) | Jobs and company records | 7-day trial, 2,000 credits; plans from $49 a month | A second opinion on hiring; the trial is time-limited |
| [Tavily](https://docs.tavily.com/documentation/api-credits.md) | Web and news search | 1,000 free credits a month; $0.008 per basic search pay-as-you-go | Phase 2 news search; the tracker already has a client |
| [Exa](https://hyperresearch.ai/guides/exa-api-pricing) | Neural web search | Reported monthly free credits; about $7 per 1,000 searches | Phase 2 news search, and search-strategy experiments |
| OpenAI web search (in use) | The model searches the web | $0.01 a call plus tokens | Current discovery |

**Test design:** the same 36 buyers and the same states. The metric is companies moved from "insufficient coverage" to a dated source, per dollar, split by type of buyer.

## What this changes
See [ROADMAP.md](../ROADMAP.md) (revised sequence) and [DECISIONS.md](../DECISIONS.md) D-010.
- **Build first (free, measured gains):**
  - newsroom and press extraction;
  - automatic confirmation of guessed boards whose name matches;
  - technology observed on site;
  - careers-page JSON-LD. Cheap, but small.
- **Defer:**
  - Workday and Workable adapters: +0 on buyers;
  - a JavaScript renderer: it costs a browser per company in a serverless deployment.
- **Test next:** paid hiring and news sources on the hospitality and venue buyers, where free methods leave 20 of 23 with insufficient coverage.

## Limits of this measurement
- **36 buyers from 3 sellers.** Venue buyers outnumber software buyers. Instawork's 3 are anecdotal.
- **Newsroom dates are read heuristically.** The tests cover deadlines and repeated dates, but a listing page's dates can include event dates. Items are counted as candidate events only.
- **"Relevant" hiring uses the tracker's title-to-function rules.** For Artly and Instawork, hourly titles fall under "Other", which is counted as relevant.
- **Sites change.** Rerun `backend/evals/signal_methods.py` before relying on these numbers.
