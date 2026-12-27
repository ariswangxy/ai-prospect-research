# Iteration E: buyer accuracy, models and discovery strategies (live, 2026-12-27)

Budget: up to $5 for this iteration, $20 in total ([SPENDING_LOG.md](SPENDING_LOG.md)). **Spent: $2.7331** across 24
turns. The cumulative total is now $5.4963 of $20.

Data: compact runs and the manual class for every company, with its reason, are in
[`backend/evals/data/iteration_e/`](../../backend/evals/data/iteration_e/). Each figure below can be recomputed with
`cd backend && .venv/bin/python -m evals.live_metrics`. The harness is `backend/evals/live_eval.py`.

## Summary
1. **Where discovery finds buyers, qualification is now precise.**
   - Artly AI with the gpt-5.4-mini agent: 3 of 3 High/Medium are buyers, with no competitor returned at all.
   - All of iteration E: 5 of 8 High/Medium are buyers, against 2 of 16 in #26.
   - Competitors at High/Medium fell from 5 of 16 to 2 of 8.
   - The precision target (80%, competitors under 10%) is **not met across sellers**. The samples are small (8 qualified prospects in all).
2. **Recall is the bottleneck, and it is lost at the qualification gate, not at discovery.**
   - Iteration E returned 43 buyers (class B), and only 5 reached High/Medium.
   - **Different.ai:** 0 qualified buyers in 16 turns across every model and strategy, although 7 distinct buyers were returned 23 times.
   - **Two causes:**
     1. *Negative verdicts from irrelevant quotes* (11 of Different.ai's 23 losses). Examples are "Nasuni employees are our No. 1 asset" read as "outside the segment", and "Aurora AI Leverage the power of scale" read as "rejected: uses AI marketing tools". This breaks principle 5: missing evidence is never negative evidence.
     2. *Facts homepages don't state:* size, an in-house marketing team, an hourly workforce, peak demand. These are facts the company-intelligence layer can supply: firmographics, technology observed and hiring.
3. **Model:** the gpt-5.4-mini agent is the one change worth adopting.
   - Its segments and discovery are better: buyers were 3 of 9 returned prospects for Different.ai, 8 of 8 for Artly and 10 of 15 for Instawork.
   - It costs about $0.02 more per turn.
   - Larger models (gpt-6.2-sol as agent, gpt-4.1 as the tool model) cost 2–4× more and found fewer buyers.
4. **Discovery strategies:**
   - The recent-events query (S3) returned the most buyers for Different.ai: 6 of 19, against 5 of 31 for the current query. It also returned 4 competitors.
   - No strategy produced a qualified buyer, because the gate blocks them.
   - Strategy work should wait until the gate is fixed.
5. **Two free tests point to the fix:**
   - **Competitors:** a code check that the company's own "sells" text names the seller's offering terms catches 11 of 15 competitors (the model alone: 3 of 15). It wrongly flags 5 of 27 buyers, against 4 today.
   - **Workflow evidence:** marketing technology loaded on the company's own pages is present on 13 of 15 Different.ai buyers and 0 of 7 unrelated companies. It is evidence of doing the work, not of being a buyer: 9 of 13 competitors load it too.
6. **E4 (TheirStack, PredictLeads, Tavily)** was not run: no keys are in `backend/.env`. Nothing else depended on it.

## Setup
- **Code:** `main` at 29c5134, the same product code as production. #26's baseline is 15380cf.
- **Each turn:** a seller's bare domain as a new conversation's first message, through the `/api/chat` code path, in a fresh database (no cache).
- **Per-turn cap:** $0.20 (production), with a reserve so later turns keep room.
- **Classes:** each company's own site, by hand (B buyer, W weak, C competitor, A adjacent vendor or agency, U unrelated, E existing customer). They are a judgement, not a confirmed purchase. Every class has a reason in `classes.json`; 213 companies in all, none unclassified.
- **Metrics** (`evals/live_metrics.py`):
  - **Precision:** buyers among High, and among High/Medium.
  - **Leakage:** competitors and adjacent vendors at High/Medium.
  - **Recall within evaluated candidates:** buyers at High/Medium, out of all buyers returned.
  - **Yield:** qualified buyers per web search.
  - **Cost per genuinely qualified buyer:** turn cost ÷ High/Medium buyers.
  - **Latency:** the median turn.
- **Prices:** OpenAI's published prices (2026-12-27), set through `MODEL_PRICES_JSON`.

## E1: PR #28 at production settings vs #26

| | Turns | Precision at High | Precision at High/Medium | Competitors at H/M | Adjacent at H/M | Recall | Needs review | Quotes verified | Cost | Per qualified buyer | Median |
|---|---|---|---|---|---|---|---|---|---|---|---|
| #26 (3 sellers) | 10 | 1/12 | 2/16 | 5/16 | 2/16 | 2/13 | 45/77 | 163/207 | $0.781 | $0.39 | 71 s |
| **E1 (#28)** | 8 | 1/2 | 1/3 | 1/3 | 1/3 | 1/7 | 22/55 | 119/154 | $0.650 | $0.65 | 69 s |

- **#28 did what it set out to do:** High/Medium went from 16 to 3, and competitors from 5 to 1.
  - It also qualified fewer buyers. #26 had 2 Different.ai buyers at High/Medium (of 5); E1 had none, on new runs.
  - The one competitor left, **Zoho** (High), was judged "adjacent": it sells marketing automation.
  - The adjacent one left is **memoryBlue** (Medium), an outsourced sales-development agency.
- **Artly AI:** Sodexo Live! at High, a buyer.
- **Instawork:** every High/Medium candidate was removed. They were staffing vendors and marketplaces; none of the buyers was qualified.

## E2: models (Different.ai, 2 turns each)

| Configuration | Prospects | Buyers returned | High/Medium | Quotes verified | Cost per turn | Median |
|---|---|---|---|---|---|---|
| Production: agent and tools gpt-4.1-mini (E1) | 31 (4 turns) | 5 (16%) | 0 buyers of 2 | 75% | $0.077 | 66 s |
| **Agent gpt-5.4-mini** | 9 | 3 (33%) | 0 | 81% | $0.097 | 63 s |
| Agent gpt-6.2-sol | 12 | 2 (17%) | 0 | 68% | $0.156 | 71 s |
| Tools gpt-4.1 | 20 | 1 (5%) | 0 | 100% | $0.342 | 50 s |

- **gpt-5.4-mini** wrote segments as company types plus the buyer roles in them. Discovery then returned fewer, better companies.
- **gpt-6.2-sol** drifted to agencies and vendors.
- **gpt-4.1 as the tool model** verified every quote but cost 4.4× more, with the fewest buyers.
- **gpt-6.3-astra** was skipped: at $8/$40 per million tokens, one turn would cost about $0.60.

## E3: discovery strategies (Different.ai, gpt-4.1-mini, 2 turns each)
Each strategy replaced discovery's query with a generic template, naming no seller or industry.

| Strategy | Query template | Prospects | Buyers | Competitors | Qualified | Cost per turn |
|---|---|---|---|---|---|---|
| S0 (current) | the agent's need-based query | 31 (4 turns) | 5 (16%) | 6 | 0 | $0.077 |
| S1 hiring roles | companies hiring a {buyer roles} ({segment}) | 18 | 3 (17%) | 3 | 0 | $0.081 |
| S2 lookalikes | companies similar to {confirmed customers}: {segment} | 14 | 3 (21%) | 2 | 0 | $0.075 |
| S3 recent events | {segment} that raised funding, launched a product or expanded in the last 6 months | 19 | **6 (32%)** | 4 | 0 | $0.097 |

The same few buyers recur across strategies: Keepit, Arctic Wolf, e2open and Nasuni. Each of them was lost at the gate every time.

## E2v: overfitting check of the gpt-5.4-mini agent (Artly AI and Instawork, 2 turns each)

| Seller | Agent | Precision at H/M | Competitors at H/M | Recall | Quotes verified | Per qualified buyer | Median |
|---|---|---|---|---|---|---|---|
| Artly AI | gpt-4.1-mini (E1) | 1/1 | 0 | 1/2 | 76% | $0.152 | 78 s |
| Artly AI | **gpt-5.4-mini** | **3/3** | 0 (none returned) | 3/8 | 86% | **$0.057** | 61 s |
| Instawork | gpt-4.1-mini (E1) | 0/0 | 0 | 0/0 | 82% | — | 75 s |
| Instawork | **gpt-5.4-mini** | 1/2 | 1/2 | 1/10 | 66% | $0.218 | 55 s |

**Qualified with gpt-5.4-mini:**

| Seller | Company | Fit | Why it is a buyer |
|---|---|---|---|
| Artly AI | [The Few Hospitality](https://thefewhospitality.com) | High | Operates bars and lounges |
| Artly AI | [The Venetian Las Vegas](https://venetianlasvegas.com) | High | Resort with many bars, lounges and cafés |
| Artly AI | [Hotel Monteleone](https://hotelmonteleone.com) | Medium | Hotel with bars and event venues |
| Instawork | [ICC Los Angeles (icclos.com)](https://icclos.com) | Medium | Convention centre running events with hourly event staff |

- **False positive:** [SnapChef](https://snapchef.com) for Instawork, at High. It is a culinary staffing agency (a competitor). It was judged "adjacent".
- **Lost buyers (Needs review):**
  - Artly: Carnival, NCL, City Experiences, Walt Disney World, Tao Group.
  - Instawork: Nissan Stadium, State Farm Stadium, the Vikings, Legends, SoFi Stadium, Raymond James Stadium, Iowa Events Center, Santa Barbara Catering, Chipotle.
  - The criteria left unknown were "hourly workforce", "peak demand", "high guest traffic" and "automation team". A careers page or job postings would show them.
- **Wrong competitor call:** Chipotle was judged "same" as Instawork.

**Conclusion:** the gpt-5.4-mini agent generalizes; it isn't tuned to Different.ai. It improved Artly's precision and its cost per qualified buyer, and moved Instawork's discovery from vendors to venues.

## E5: cost per genuinely qualified buyer and yield per search

| Run | Seller | Turns | Searches | Buyers returned | Qualified buyers | Qualified per search | Cost | Per qualified buyer |
|---|---|---|---|---|---|---|---|---|
| #26 | all three | 10 | 20 | 13 | 2 | 0.10 | $0.781 | $0.39 |
| E1 | Different.ai | 4 | 8 | 5 | 0 | 0 | $0.306 | — |
| E1 | Artly AI | 2 | 4 | 2 | 1 | 0.25 | $0.152 | $0.15 |
| E1 | Instawork | 2 | 4 | 0 | 0 | 0 | $0.192 | — |
| E2 (3 configurations) | Different.ai | 6 | 11 | 6 | 0 | 0 | $1.190 | — |
| E3 (3 strategies) | Different.ai | 6 | 12 | 12 | 0 | 0 | $0.505 | — |
| E2v gpt-5.4-mini | Artly AI | 2 | 2 | 8 | 3 | 1.50 | $0.171 | **$0.06** |
| E2v gpt-5.4-mini | Instawork | 2 | 4 | 10 | 1 | 0.25 | $0.218 | $0.22 |
| **All iteration E** | | 24 | 45 | 43 | 5 | 0.11 | $2.733 | $0.55 |

Cost per qualified buyer is set by how many qualified buyers a turn yields. Turn cost varies much less ($0.075–0.34). So recall at the gate is also the cost lever.

## Why buyers are lost (all iteration E runs)

| Seller | Lost buyers | Forced Low by "outside" | A criterion "rejected" | Criteria unknown | Wrong "same" (competitor) | No workflow quote |
|---|---|---|---|---|---|---|
| Different.ai | 23 | 9 | 7 | 6 | 1 | 0 |
| Artly AI | 6 | 0 | 0 | 4 | 1 | 1 |
| Instawork | 9 | 0 | 0 | 9 | 0 | 0 |

- **"Outside" is accepted on any quote that is on the page** (`enrichment.verify_segment`), and scoring then forces Low.
  - The quotes were: Nasuni's "employees are our No. 1 asset"; Arctic Wolf's insurance partner programme; Beamery's "at enterprises in finance, energy…".
  - None of them shows another kind of company.
- **"Rejected" was given for passages that don't address the criterion.**
  - Arctic Wolf "Aurora AI…" and Keepit "the rise of AI…" (both product text) were rejected against "uses AI marketing tools".
  - Nasuni's "No results found" page was rejected against "owned webinar calendar".
  - Signifyd's fraud-product text was rejected against "marketing automation tools".
- **Unknown most often:**
  - mid-market or enterprise size (10 times);
  - hourly workforce (7);
  - B2B or in-house marketing team (9);
  - multi-channel campaigns (12, across wordings);
  - peak demand (6).

  These facts are rarely stated on a homepage. Firmographics, technology observed and job postings hold them.

## Free tests on recorded data

**1. Competitor check by offering terms.**
- **Test:** for every company in iteration E, does its own "sells" or overlap text name the seller's offering? The terms were written by hand for this estimate, for example "marketing automation" and "demand generation" for Different.ai, "robotic" and "barista" for Artly, "staffing" and "shift" for Instawork. In the product they would come from the seller's own site, in ICP generation.

| Class | Companies | Model said "same" | Terms match | Either |
|---|---|---|---|---|
| Competitors | 15 | 3 | 8 | **11** |
| Buyers | 27 | 4 | 2 | 5 |
| Adjacent | 21 | 0 | 2 | 2 |
| Weak | 41 | 1 | 1 | 2 |

**2. Technology loaded on the company's own pages** (a demand-gen tool, Different.ai prospects from #26 and iteration E; a one-off check with the signatures in `evals/signal_methods.py`).

| Class | Tool loaded |
|---|---|
| Buyers | 13/15 |
| Weak | 12/35 |
| Competitors | 9/13 |
| Adjacent | 7/13 |
| Unrelated | 0/7 |

- **Use it as workflow evidence:** the company does the work.
- **Don't use it as buyer evidence:** the competitor check is what separates buyers from competitors.

## Recommendations
1. **Fix the qualification gate before Phase 1a** (the next PR; see [ROADMAP.md](../ROADMAP.md), "Q2 fix"):
   - **Negative verdicts need a contradiction:**
     - "outside" needs the kind of organisation it is instead, plus a quote about what it is or sells;
     - "rejected" needs a direct statement against the criterion;
     - otherwise both become unknown or unclear (Needs review, never Low).
   - **Competitor check:**
     - add seller offering terms to the ICP;
     - code matches them on the company's own "sells" and overlap text;
     - a match, or the model's "same", is a competitor;
     - a "same" with no match and with a workflow quote goes to Needs review.
   - **Technology observed on site** counts as workflow evidence (structured, code-detected, labelled observed).
   - **Discovery:** reject placeholder and generic names, and require the site to name the company (identity resolution).
   - **Model:** make gpt-5.4-mini the default `AGENT_MODEL`. It adds about $0.02 a turn.
2. **Then Phase 1a/1c:** firmographics (size), hiring (hourly roles, marketing roles) and technology as stored observations that fit criteria can cite. This is what the Instawork and Artly lost buyers need.
3. **Hold:**
   - more model or strategy experiments, until the gate is fixed;
   - paid providers, until keys exist. Then run E4 through the same coverage framework.
4. **Re-measure after the fix:** the recorded cases as offline fixtures, then about $1 live on all three sellers.

## Limits of this evaluation
- **Small samples:** 24 turns and 8 qualified prospects in all. One company can move a rate by 30 points.
- **The classes are one reviewer's reading of each site,** not confirmed purchases.
- **Recall is measured within the candidates returned.** Buyers that discovery never found aren't counted.
- **The competitor-term test used hand-written terms.** Generated terms must be measured again.
- **Live web search isn't deterministic.** The same configuration returned different companies on each turn.
