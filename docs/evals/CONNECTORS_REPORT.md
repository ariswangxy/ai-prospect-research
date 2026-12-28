# Phase 1c connectors in the workflow: Nooks, then the lost buyers

Branch `phase-1c/connectors` (from `phase-1a/company-intelligence`), 2026-12-28. Decision: [D-026](../DECISIONS.md#d-026).

**Cost** (within the owner's caps of 50 TheirStack credits, 50 Tavily credits and $1 OpenAI):

| Provider | Used | Cap | Cash | Balance after (free reads) |
|---|---|---|---|---|
| TheirStack | 30 credits | 50 | $0 (free monthly credits) | 293 of 350 left |
| Tavily | 42 credits | 50 | $0 (free plan credits) | 42 of 1,500 plan credits used; no pay-as-you-go limit set |
| OpenAI (gpt-4.1-mini for reading pages) | $0.0899, 46 calls | $1.00 | $0.0899 | — |

- No purchases, subscriptions or recharges. No code path can make one.
- The run's database ledger (`provider_calls`) and the providers' own balance endpoints agree.

## Summary
- **Paid providers are now part of research, not just of the evaluations.** Each open criterion is routed to the sources that could answer it, first-party first. Paid calls run only for the owner and within monthly and per-company caps.
- **Nooks:** all 4 criteria now have direct evidence. The one left open ("Multi-channel campaign management", which needs a direct statement) was settled by a page from its own site, `/ai-sequencing`. It took 1 Tavily credit, 22 s and $0.006. TheirStack was skipped on purpose, because a provider record can't settle a required criterion.
- **Lost buyers (22 across Different.ai, Instawork and Artly AI):**
  - **2 recovered:** Walt Disney World and Tao Group (Artly AI), both from Needs review to Medium. Each rests on a quote found on the company's own page by the own-site search.
  - **0 false positives** among the 10 controls.
  - Qualification standards are unchanged.
- **Where the gain came from:**
  - **Tavily:** nearly all of it, through its own-site search (pages of the company's site that its links don't reach).
  - **TheirStack:** 6 criteria, all supporting (indirect) by design.
  - **First-party boards:** 1 criterion.
- **Precision caveat:** of the 18 criteria that moved to direct evidence, I judge 12 sound and 6 misreads by the model. A product's capability was read as the company's own practice, a glossary page was taken as a fact about the company, and vendors were read as venue operators. None changed a fit, because other criteria stayed open, but they would at a larger scale. See [Known limitations](#known-limitations).
- **Cost:**
  - **Cash:** $0.0899, all of it OpenAI. That is $0.045 per recovered buyer.
  - **With credits priced at their paid-plan rates:** $0.81 for the run, $0.40 per recovered buyer.
  - **Tavily and the model alone** recovered both buyers: $0.43, $0.21 per buyer.

## What was built (acceptance criteria from the owner's request)

| Requirement | Where | State |
|---|---|---|
| Verify both keys without exposing them | `evals/connectors_eval.py` `_env`, `_balances` (free balance endpoints) | Done. Values never printed. `backend/.env` line 4 was missing its `=` and was fixed without printing the value |
| First-party boards, TheirStack, Tavily in the workflow | `prospect/sources/{job_boards,theirstack,tavily}.py`, `prospect/retrieval.py`, `research.py` `_follow_up` | Done. Tavily is copied from the tracker's client, with its rules; the tracker is unchanged |
| Retrieval follows the evidence, selectively | `retrieval.open_criteria` → `plan` → `run`, then the model's second look at the pages found, then re-scoring | Done. Each step records checked, planned, skipped (with why), done, blocked, failed or reused |
| Source routing | `retrieval.ROUTES`, `fact_checks.kinds` | Done. TheirStack: firmographics, size, funding, hiring counts and trend, tools. Tavily: own-site and web searches, news (leadership, funding, expansion, launches). Snippets are leads, never evidence |
| Company intelligence storage | `observations` (source, URL, quote, observed and last-checked dates, verification, refresh policy), `sources`, `provider_usage`, `provider_calls` | Done. Values are deduplicated, history is kept on change, and stored searches and provider purposes are reused |
| Company panel | `frontend/src/components/research/company-panel.tsx`, `prospect/company_view.py` | Done, in the existing style. "Why this company", evidence per criterion with its source and date, "Missing information" with **Research deeper**, and "Company intelligence" |
| Cost controls | `prospect/sources/budget.py`, `config.PAID_LOOKUPS` (default `on_demand`) | Done. Caps are reserved atomically before each call. Public visitors never spend |

**Tests:**
- 923 pass on SQLite and 995 on Postgres.
- `tests/test_connectors.py` covers caps, the absence of billing paths, mappings, routing, owner-only access, reuse, the panel, the endpoint guards, and the two bugs this run found.
- The browser suites pass: agent 30/30 (with a new Research deeper scenario), mobile 3/3, assistant 4/4, conversation 10/10, hunter 8/8.

## Method
- **Nooks** ran live through the whole workflow: website, boards, the model's reading, then the second look, with paid lookups on (`auto`).
- **The lost buyers and controls** replayed their recorded Q2 answers and stored website and board facts, then ran the same second look live (`connectors_eval collect`).
  - The set: 22 lost buyers (class B) and 10 controls. The controls are competitors and non-buyers: Different 4, Instawork 3, Artly 3.
  - Each condition below is scored offline from the same run by keeping only the evidence that came from its sources (`connectors_eval score`).
  - Both Q2 thresholds were scored; the tables show `q2_lower` (`q2_upper` gave the same recoveries and false positives).
- **The first collect crashed after the model's reading** for 22 companies. The second look had no stored site record to append its pages to (`KeyError: 'pages'`).
  - It was fixed with a regression test, and only the failed rows were rerun in the same database. The stored searches answered every Tavily request, so the rerun used **0 Tavily credits**.
  - The first attempt's model reading for those rows ($0.04) was lost; it is counted in the cost above.
- **TheirStack refused every company lookup that named tools** (`HTTP 422`, charged nothing). The provider now asks again without the tool names, and does not mark a refused purpose as checked. The rerun recovered the company records for 8 companies at 3 credits each.

## Results

### Nooks first

| Condition | Criteria with direct evidence | What settled the open one |
|---|---|---|
| Website only (Phase 1a) | 3 of 4 | "Multi-channel campaign management" needed a direct statement |
| All sources | **4 of 4** | "Unify calling, emailing, and enrichment into a single workspace…" from `nooks.ai/ai-sequencing`. The own-site search found it (1 credit); the site's own links also led there |

- **Correction (D-027, [EVIDENCE_QUALITY_REPORT.md](EVIDENCE_QUALITY_REPORT.md)):** "4 of 4 direct" overstated the evidence. The quote above describes Nooks' product, not a campaign Nooks runs. Graded by what each statement is, two answers are implied (its market, its customers' number) and two are set aside (a product capability, a testimonial).
- **Membership:** in segment.
- **Cost:** 22.3 s, $0.006 for the model, 1 Tavily credit, 0 TheirStack credits. Its TheirStack facts were reused from the first Nooks test.

### Lost buyers, per condition

| Condition | Criteria with evidence | Required criteria now direct | Criteria gained | Buyers recovered | False positives (controls) |
|---|---|---|---|---|---|
| Website only | 52 | 8 | — | 0 of 22 | 0 |
| + first-party boards | 53 | 9 | 1 | 0 | 0 |
| + TheirStack | 58 | 8 | 6 (all supporting) | 0 | 0 |
| + Tavily | 72 | 16 | 22 | **2** | 0 |
| **All sources** | **78** | **17** | **28** | **2** (Disney World, Tao Group) | **0** |

| Seller | Lost buyers | Gained (all sources) | Recovered | Main gap left |
|---|---|---|---|---|
| Different.ai | 7 | 10 criteria | 0 | Size and B2B marketing focus, stated only indirectly |
| Instawork | 9 | 11 | 0 | Hourly workforce, where it isn't stated on the site. State Farm Stadium and Legends now have every required criterion directly, but stay Needs review: optional criteria still missing could change their tier |
| Artly AI | 6 | 7 | **2** | "On-site bar program" where search found no page (Carnival, NCL) |

**Controls:**
- 5 criteria gained (all through Tavily) and 0 fits changed.
- 4 of the 5 are misreads (below), so the zero false positives here is partly luck.

### Quality of the new direct evidence (read by hand)

| Verdict | Count | Examples |
|---|---|---|
| Sound | 12 | Disney World Sand Bar page; Tao Group's Fleur Room page; State Farm Stadium's employment page ("cashier to grill cook, stand worker…"); Legends' venue-management press release; Iowa Events Center's "Part-Time Catering Server"; City Experiences' list of cities |
| Product capability read as own practice | 3 | trackstreet ("Customizable automation" describes its product), beamery ("AI-powered platform"), coframe (an acquisition journey it builds for customers) |
| A page about a concept, not the company | 1 | hubspot (a glossary definition of B2B marketing) |
| A vendor read as a venue operator | 2 | tendedbar (where its unit is installed), yokaiexpress (where its machines are placed) |

### Latency and cost

| Measure | Value |
|---|---|
| Second look per company (with live searches), median / max | 6.0 s / 22.4 s |
| Second look on a rerun (searches stored), median / max | 4.3 s / 23.3 s |
| Tavily search | about 2 s each |
| TheirStack company call | about 0.9 s |
| Credits per company (cap) | TheirStack 0 to 3 (3); Tavily 0 to 2 (2) |
| Cash cost | $0.0899, $0.045 per recovered buyer |
| Credits priced at plan rates (TheirStack $19 / 1,500, Tavily $0.008) | $0.81 in all, $0.40 per recovered buyer |

**Latency in the product:**
- Research's own pass only plans paid steps in `auto` mode; the default is `on_demand`.
- In the default mode, the extra time appears only when the owner presses **Research deeper**, and it streams.

## Known limitations
1. **The model reads product capabilities as practice** (6 of 18 new direct answers).
   - This is the D-024 distinction again, now on web pages instead of postings.
   - **Next step:** apply `job_text`'s statement classes to quotes from second-look pages before they can count as direct. That is a code check, no new prompt.
   - Until then, the controls' zero false positives should not be read as a precision guarantee.
2. **TheirStack technographics are unproven.** Every company lookup that named tools was refused (`HTTP 422`). The retry without tools works, but this run produced no technology rows.
   - **Diagnosed afterwards (free):** I checked TheirStack's free catalog (`GET /v0/catalog/keywords`, 0 credits; the balance read 57 used before and after). 16 of the 59 slugs derived from our tool names don't exist there (e.g. `chili-piper` is `chilipiper-com`, `toast` is `toast-pos`, `meta-pixel` is `facebook-pixel`), and one unknown slug fails the whole request.
   - **Fixed on this branch:** slugs now come from a checked map, `prospect/data/theirstack_slugs.json`: 55 slugs for 59 tools, with an empty list for the tools TheirStack doesn't track.
   - Technographics are still unmeasured live; that needs a paid run.
3. **Coverage gaps are real gaps.**
   - Carnival and NCL: no page states a bar program in words the reading accepts.
   - Stadiums: hourly hiring is posted on third-party systems that the boards don't reach.
   - These stay "Needs review". They are never counted against the company.
4. **Stored searches keep only URLs and titles,** never snippets. A rerun can re-read the pages, but can't rebuild third-party sentence checks that needed the snippet. This is by design, to keep provider text out of the database.
5. **Sample size:** 22 lost buyers and 10 controls; 2 recoveries is not a rate.

## Recommendation
- **Keep `PAID_LOOKUPS=on_demand` in production.** Research deeper is useful on its own (Nooks, Disney World, Tao Group).
- **Next work, in order:**
  1. The page-quote statement check (limitation 1). It is offline and free, and must come before any `auto` default.
  2. ~~Validate the TheirStack technology slugs~~ (done, free).
  3. Phase 1b, which can now cite these facts.
- **Data:**
  - compact run: `backend/evals/data/phase_1c/connectors_eval.json`;
  - scores: `backend/evals/data/phase_1c/connectors_score.json`;
  - raw provider responses stay out of the repository.
