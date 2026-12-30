# Phase 2.4: signal relevance and account prioritization

**Date:** 2026-12-29. **Branch:** `phase-2/relevance` (PR 2.4, onto main). **Decision:** D-032 (approved by the owner 2026-12-30).
**Cost:** $0: no model call, no paid call, no network request. **Data:** `backend/evals/data/phase_2/relevance_2_4.json`, reproduced by `backend/evals/relevance_eval.py` (a test checks it offline).

## What was built
- **Events stay company facts.** A grade is a separate `signal_assessments` row for each event, run segment and lens. The lens records the offering, segment, workflow, buyer roles and rules version. Grading the same event for another seller adds a row and leaves the event unchanged.
- **Each event is checked against five questions**, and every answer is stored:
  - Does it touch the seller's offering?
  - Does it touch the ICP segment?
  - Does it touch the buyer workflow?
  - Does it create an operational need the offering serves?
  - Does it involve a relevant buyer role?
- **Grades:** direct, indirect or irrelevant. Each grade comes with a paragraph that connects the observed event to the seller's possible opportunity, ending with "This is inferred: the event doesn't state a need, a budget or an intent to buy."
- **What kind of fact:** current, historical, planned, or a technology indicator. History is capped at Watch. A technology indicator and a third-party report are capped at This week.
- **Timing (0–80) gives no points for fit:**
  - strength, up to 35;
  - relevance: direct 30, indirect 15;
  - recency, up to 10, for current and planned events only;
  - corroboration, 5, across two domains.
- **Correlated events count once.**
  - Postings are grouped by the role's function, with hourly roles in one group.
  - One funding round is one signal, however many sources carry it.
  - An appointment is grouped by person, a tool by name, an expansion by place, a launch by product.
  - An account takes its best group's score, never a sum.
- **Fit stays the gate.** The order is fit tier, then signal state, then timing, then fit score.
  - Needs review is capped at Watch and gets no outreach.
  - Low gets no timing and never ranks.
  - Companies without signals keep their order.

## The three sellers' lenses
These come from the iteration E records (`relevance_sellers.json`). Each offering is the first two sentences of the seller's profile. Each segment and workflow is the one that appears most often in its records. **The buyer roles were assumed and written by Claude.**

| Seller | Workflow | Buyer roles (assumed) |
|---|---|---|
| Different.ai | planning, creating, orchestrating and optimizing demand generation campaigns across email, ads and landing pages | VP of Marketing, Head of Demand Generation, Marketing Operations Manager |
| Instawork | running events, conferences, games and venue operations that require shifting hourly labor across dates and peaks | Director of Operations, General Manager, Event Operations Manager |
| Artly AI | operating bars, lounges, hotels, cruise ships and entertainment venues that serve cocktails and other mixed drinks | Food and Beverage Director, Director of Operations, General Manager |

## Relevance accuracy (against hand labels)
- **Graded:** 498 events from the 2.3 replay (117 companies), each graded for all three sellers.
- **Labels:** Claude wrote them in `relevance_labels.json`, one reader.
  - First sample: 57 events × 3 sellers = 171 labels.
  - Second sample: 34 role postings never in the first sample, 102 labels. These were written after the rules were tuned on the first sample, and before the rules ran on them.

| Sample, measurement | Accuracy | Direct P / R | Indirect P / R | Irrelevant P / R | False direct | Missed direct | Shown but labelled irrelevant |
|---|---|---|---|---|---|---|---|
| First, first measurement | 77.2% | 42% / 73% | 51% / 85% | 94% / 76% | 11 | 3 | — |
| First, tuned | 94.7% | 90% / 82% | 88% / 85% | 96% / 98% | 1 | 2 | 3 |
| **Second, untuned (the honest number)** | **91.2%** | **44% / 80%** | **71% / 63%** | **98% / 94%** | **5** | **1** | **5** |
| Second, after one more fix | 96.1% | 80% / 80% | 88% / 88% | 98% / 98% | 1 | 1 | 2 |

- **The first measurement's errors** led to the tuning. "Associate" was read as an hourly title. A board's department was taken as the role's function. Any hourly role was counted for work that is a service rather than labor. A new headquarters or a software market entry was read as a new site. Acquisitions with no sites were read as on-site growth.
- **The second sample's untuned errors** led to one more fix: a role's function now comes from its title's head phrase.
  - "Growth" in a sales or engineering title was read as marketing.
  - "People Operations" was read as operations.
  - The direct grade's precision on unseen postings was 44% before the fix. The 2.6 held-out check is the real test.
- **Remaining errors** (13 of 273):
  - postings whose title doesn't name the function: "Head of Narrative", "Traffic Controller", "Area Vice President, Key Accounts", "Strategic Industry Lead";
  - an individual contributor in an operations function graded indirect for Artly ("Ticket Operations", "Crew Member");
  - a factory opening graded indirect for Artly;
  - a misread appointment headline from 2.2 (the person and role weren't separated).

## Cross-seller: the same event, different grades
- **Events graded differently by at least two sellers:** 202 of 498.
- **Grades by seller:**
  - Different: 34 direct, 153 indirect.
  - Instawork: 14 direct, 1 indirect.
  - Artly AI: 1 direct, 10 indirect.
- **Patterns:**
  - 296 events are irrelevant to all three.
  - 187 matter only to Different.
  - 9 are direct for Instawork and indirect for Artly.
  - 4 matter only to Instawork.
  - 1 is direct for both.

| Event (company, credibility) | Different | Instawork | Artly AI |
|---|---|---|---|
| Posted "Head of Growth Marketing" (otter.ai, its own board) | **direct**, 66, Act now | irrelevant | irrelevant |
| Posted "Bartender - Baxter Arena $15/hr + Tips" (legendsglobal.com, own board) | irrelevant | **direct**, 53, This week | **direct**, 53, This week |
| "Primo Brands Opens New Mountain Valley Factory" (own newsroom) | irrelevant | **indirect**, 40, This week | **indirect**, 40, This week (labelled irrelevant: a factory has no bar) |
| A posting says its team works in HubSpot (beamery.com) | **direct**, technology indicator, 45, This week (capped) | irrelevant | irrelevant |
| "Okta introduces Auth for Personal Agents" (own newsroom) | **indirect** (a launch is marketed), 25, Watch | irrelevant | irrelevant |
| Posted "Event Operations Crew Member (Part-Time)" (sofistadium.com, TheirStack, closed) | irrelevant | **direct**, historical, 50, capped at Watch | indirect, historical, 35, Watch |
| A company launching the seller's own kind of offering (test) | irrelevant, competitor | — | — |

## Event-level assessments (verbatim)

**"Head of Growth Marketing" at otter.ai, for Different.ai:** direct, current.
- Five questions: offering ✗, segment ✓, workflow ✓, operational need ✓, buyer role ✓.
- Timing: strength 30 + relevance 30 + recency 6 + corroboration 0 = **66, Act now**.
- Reasoning: "Posted "Head of Growth Marketing". Directly relevant: a management role in marketing, which buys for the workflow (buyer roles: VP of Marketing, Head of Demand Generation, Marketing Operations Manager). What the seller offers: Different offers an AI marketing system that enables B2B marketing teams to create, orchestrate, and optimize demand generation campaigns across multiple channels… The workflow it supports: planning, creating, orchestrating, and optimizing demand generation campaigns across email, ads, and landing pages. … This is inferred: the event doesn't state a need, a budget or an intent to buy."
- **For Instawork:** irrelevant. "Not a signal for this seller: a new leader in marketing (a posting for "Head of Growth Marketing"): new leaders often set the team's tools — the workflow doesn't depend on it."

**"Bartender - Baxter Arena $15/hr + Tips" at legendsglobal.com, for Instawork:** direct, current.
- Five questions: workflow ✓, operational need ✓, buyer role ✗ (an hourly role, not a buyer).
- Timing: 20 + 30 + 3 + 0 = **53, This week**.
- Reasoning: "Directly relevant: a frontline role, and the work is frontline. What the seller offers: Instawork is an AI-powered staffing platform that connects businesses with vetted hourly and frontline workers… The workflow it supports: They run events, conferences, games, and venue operations that require shifting hourly labor across dates and peaks. … This is inferred…"
- **For Different:** irrelevant.

**"Primo Brands Opens New Mountain Valley Factory As Demand Grows", for Instawork:** indirect, current.
- Five questions: operational need ✓ only.
- Timing: 25 + 15 + 0 + 0 = **40, This week**.
- Reasoning: "Indirectly relevant: a new site: a new site has to be staffed and run."
- **For Different:** "Not a signal for this seller: a new site: the workflow doesn't grow with sites."

## Account prioritization and scoring breakdowns

**What the replay contains:**
- Different: 75 rows (72 Needs review, 3 Low).
- Instawork: 29 rows (27 Needs review, 1 Medium, 1 Low).
- Artly AI: 18 rows (14 Needs review, 2 High, 2 Medium).

The iteration E fit results are almost all Needs review, so ranking within High and Medium is thin here. Every account with a relevant signal (Different 26, Instawork 3, Artly 0) is Needs review and is capped at Watch. With every signal removed, the order is unchanged for all three sellers.

**okta.com for Different.ai** (Needs review): 61 events assessed, 38 irrelevant, **3 independent signals**.

| Group (independent signal) | Events folded in | Best event | Grade | Strength | Relevance | Recency | Corroboration | Score | Tier |
|---|---|---|---|---|---|---|---|---|---|
| hiring: marketing | 7 | Director, Product Marketing - Analyst Relations & Market Influence | direct | 30 | 30 | 6 | 0 | **66** | Act now |
| hiring: sales | 15 | Enterprise Account Executive, Auth0 | indirect | 20 | 15 | 10 | 0 | 45 | This week |
| launch: Auth | 1 | Okta introduces Auth for Personal Agents | indirect | 10 | 15 | 0 | 0 | 25 | Watch |

- **Account:** timing 66, the best group's score and not a sum. Its tier is **Watch**, because "fit needs review: a person confirms the fit first". No outreach.
- **Strong signals don't make up for fit.** The same events scored as if Okta's fit were each tier:

| As if fit were | Tier | Timing | Outreach allowed |
|---|---|---|---|
| High | Act now | 66 | yes |
| Medium | Act now | 66 | yes |
| Needs review | Watch (capped) | 66 | no |
| Low | none | none | no; never ranked |

**sofistadium.com for Instawork** (Needs review): 5 events, 1 irrelevant, **2 independent signals**.
- "hiring: operations" ("Specialist, Ticket Operations"): 20 + 30 + 3 = 53, This week.
- "hiring: frontline": 3 hourly postings folded into one, best 50, capped at Watch ("history, not a current event").
- Before the grouping was fixed, these were 4 separate signals.

**The order for Artly AI** (no relevant signals): High thefewhospitality.com and venetianlasvegas.com, then Medium hotelmonteleone.com and sodexolive.us, each by fit score. The 14 Needs review companies are listed apart. Signals had nothing to reorder.

## Cost and latency
- $0. No model calls, paid calls or network requests.
- Grading takes 0.04 ms per event and seller. The whole evaluation, including building the replay, takes about 10 s.
- Grading runs in `run_view` from stored events; it adds no request to research.

## Provider validation (before 2.4)
Details are in [PROVIDER_VALIDATION_REPORT.md](PROVIDER_VALIDATION_REPORT.md).
- **Spend:** 5 TheirStack and 5 Tavily credits, $0 OpenAI, counted inside the Phase 2.6 allowance.
- **Phase 2.6 allowance left:** $1 OpenAI, 25 Tavily, 25 TheirStack.
- No verified event fell in the window from those 10 credits. Cost per verified event can't be measured from this validation.

## Limitations
- **The labels are one reader's (Claude's).** Both samples were tuned on afterwards, so the tuned numbers are optimistic. The untuned 91.2% (direct precision 44%) on the second sample is the honest figure until the 2.6 held-out check.
- **The buyer roles are assumed,** not taken from the sellers. A seller's real roles change the direct grades.
- **Titles that don't name a function** ("Head of Narrative") are missed. The rules read English titles and headlines.
- **2.2's appointment and product parsing** feeds the reasoning text. A misparsed headline shows up as an odd product name ("Auth") or role.
- **The replay's fit is almost all Needs review,** so prioritization within High and Medium is shown with unit tests rather than measured.
- **The 32 held-out companies** (`holdout_2_6.json`) were not read. They are kept for Phase 2.6, after 2.5.
