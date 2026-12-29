# Product blueprint: GTM Intelligence

The long-term product direction for this repository. Every development session works against this
blueprint, [ARCHITECTURE.md](ARCHITECTURE.md), [ROADMAP.md](ROADMAP.md) and [DECISIONS.md](DECISIONS.md).
A change that moves away from them updates them in the same pull request, with a decision entry.

Decided 2026-12-26 ([D-001](DECISIONS.md#d-001)): one unified platform, built step by step inside
Prospect Research. Buying Signal Tracker's monitoring moves in over time; its repository stays as it is
until then.

## The five questions

| # | Question | Capability | Status |
|---|---|---|---|
| 1 | **Who should I target?** | ICP generation: seller research → evidence-backed segments, each with its workflow and buyer roles | Built (PR #26 and #28) |
| 2 | **Can they be my customer?** | Company qualification: ICP fit from verified website evidence, with competitors and vendors kept out | Built (PR #28), then the Q2 fix, company facts, connectors and evidence attribution (in production 2026-12-29). **Not yet accurate enough**: direct-evidence accuracy is 61–70% offline against a 90% target (D-027); iteration E qualified 5 of 43 returned buyers before these fixes ([ROADMAP](ROADMAP.md)) |
| 3 | **Why this company?** | Evidence-backed reasoning: what the company does, how the seller's offering fits that work, with quotes | Partly built: the company panel shows a "Why this company" assembled from verified quotes, the company's facts with their sources and dates, and what is missing, with "Research deeper" (2026-12-28). The written reasoning is Phase 1b |
| 4 | **Why now?** | Buying signals: recent, dated, verified events, graded for relevance as inferences | Monitoring exists in the tracker; the look-back for new prospects is Phase 2, on the connectors of Phase 1c (now in production). Plan: [phase2/PHASE2_PLAN.md](phase2/PHASE2_PLAN.md) |
| 5 | **Who should I contact?** | Buyer identification: the role that owns the workflow, then verified people and published emails | Built (contacts, Hunter for the owner); advanced contact intelligence and drafts are Phase 5 |

## The intelligence layer
One company record, reused across sellers, built from observations (Phase 1a on):
- firmographics;
- employee count and historical headcount;
- hiring;
- technology adoption;
- leadership changes;
- funding and expansion;
- product launches and news;
- in future, authorized first-party product usage (Phase 6).

Every observation records:
- its source;
- its evidence: a verified quote, or a provider record;
- the observation date;
- the last checked date;
- its verification status;
- its refresh policy.

Seller assessments (fit, relevance, why this company, why now, angle) are kept apart and cite observations. Providers
are replaceable behind one interface ([ARCHITECTURE](ARCHITECTURE.md#data-providers-one-contract-replaceable)). Over
time the platform watches chosen accounts continuously (Phase 4).

## Who it is for
A founder, SDR or GTM engineer at a B2B company who wants to know which accounts to work, why each one
fits, why now, and whom to contact. They don't have the hours to read every company's website, careers
page and news.

## What each prospect shows

| Field | Kind | Source |
|---|---|---|
| ICP fit (High / Medium / Low / Needs review) and score | Derived, deterministic | Fit engine: verified quotes against the segment's criteria |
| Why this company? | Inferred, grounded | Its own quoted activities, the seller's offering and the need; never generic |
| Supporting evidence | Observed | Each criterion with a verbatim quote and a source link |
| Recent buying signals | Observed | Dated events: job postings, launches, funding, leadership, expansion. Each has its event date, source link and quote |
| Signal status | Derived | Not researched · Insufficient coverage · No signals found · Signals found |
| Why now? | Inferred, labelled | How the observed event relates to the seller's workflow |
| Relevance and recency | Derived; relevance is inferred | Relevance grade (labelled inferred) and age in days |
| Recommended buyer | Inferred, then verified | The segment's buyer role that owns the workflow; a named person only when a page shows them |
| Suggested outreach angle | Inferred, labelled | The verified event plus the company's own workflow quote. Never claims budget, intent or pain that isn't quoted |
| Missing information | Derived | Criteria with no evidence, what was checked for each, sources not covered, assumptions still unverified. "Research deeper" asks the sources that could still answer them (paid ones for the owner, within caps) |

## Principles (non-negotiable)

1. **Evidence or it didn't happen.**
   - Every observed fact carries a source URL and a verbatim quote, verified in code on the fetched page, or a structured source record.
   - A model answer whose quote isn't on the page is discarded.
2. **Observed facts and inferences are kept apart:**
   - in storage: company observations vs seller-specific assessments;
   - in the UI: inferences are labelled "likely" or "inferred";
   - in replies.

   Inferred buying intent is never presented as a fact.
3. **Three independent dimensions:**
   - **ICP fit**: can they be a customer?
   - **Signal strength and timing**: why now?
   - **Evidence coverage**: how much could we check?

   They are never added together.
4. **Fit is a gate.**
   - Strong signals cannot make up for a poor fit.
   - Signals only reorder companies within the qualified fit tiers (High, then Medium).
   - Low fit never becomes a priority.
   - Needs review shows its signals, but no outreach angle until a person confirms the fit.
5. **Missing evidence is never negative evidence.**
   - Not finding a signal means "no signals found" only when sources covered the window. Otherwise it means "insufficient coverage".
   - Neither lowers fit or priority.
6. **Four signal states:**
   - **Not researched**: we haven't looked;
   - **Insufficient coverage**: no readable source for that signal type, or the site refused us;
   - **No signals found**: live sources covered the window and showed nothing relevant;
   - **Signals found**.
7. **Needs over resemblance.** A prospect does the work the seller's offering supports. These are not buyers:
   - companies that only resemble the seller's customers;
   - companies that sell the same thing (competitors);
   - companies that sell to the people who do that work (adjacent vendors);
   - logo-only names.
8. **Industry-agnostic.** No company names, industries or seller-specific exceptions in product code. A test enforces it.
9. **Reuse before re-research.**
   - Company facts are stored once and reused across sellers and segments.
   - Model calls run only on new or changed content, and only for prospects worth it (e.g. signals only for qualified companies).
10. **First-party before providers.**
    - The company's own pages and its own job boards come first.
    - A provider record (a paid job or company database) supports a criterion but never settles a required one, and never counts against a company.
    - A job posting is the company's own statement only about its existing practice or the technology its team runs. A skill a candidate needs, a plan, or a product claim is not.
    - A shared buyer persona is not proof of competition.
    - A search result is a lead, never evidence: its page is read and the passage verified there. A passage on another site supports, never settles or contradicts ([D-026](DECISIONS.md#d-026)).
11. **Bounded cost, visible cost.**
    - Every paid call reserves its worst case against a cap first.
    - Costs and latency are reported per run and per phase.

## Discovery modes

**A. Company-first** (the default; built up to fit):
ICP → discover companies → evaluate fit → look back for recent signals (qualified companies only) → prioritize.

**B. Signal-first** (Phase 3):
ICP → signal plan (events that suggest the need for this workflow) → find companies with those events in a date window → evaluate fit (the gate) → prioritize.
- The event found during discovery is stored as that company's signal, so it isn't researched again.

**Monitoring** (Phase 4): watch chosen accounts daily for new events, with the same engines, evidence and scoring.

## Prioritization
Accounts are ordered by these keys, in this order:
1. **Fit tier:** High, then Medium. Needs review and Low are shown apart.
2. **Signal state:** Signals found, then the other three, which rank together. "No signals found" is not a penalty.
3. **Timing score:** strength, relevance, recency and corroboration of the best signal.
4. **Fit score.**

Evidence coverage is shown beside them, never folded in.

## Non-goals
- Claiming intent, budget or a decision to buy that no source states.
- Guessing or constructing email addresses.
- Reading sites that require a login, or LinkedIn.
- Sending outreach. The product suggests an angle and, from Phase 5, writes a draft from verified facts; a person edits and sends ([D-016](DECISIONS.md#d-016), proposed).
- First-party product usage data before an explicit, authorized integration exists. The data model reserves a place for it.

## How success is measured
The offline evaluation runs on every change; live runs happen only with approval and a budget. Metrics:
- **Buyer precision:** High/Medium prospects a reviewer agrees are buyers.
- **Buyer recall within evaluated candidates,** and qualified buyers per search.
- **Competitor and vendor leakage** into High/Medium.
- **Evidence:** High/Medium with a quote showing the workflow.
- **Signals:** coverage, and the share of qualified prospects with a verified, dated, relevant signal.
- **Unsupported claims** in replies.
- **Cost per qualified prospect, and latency.**
