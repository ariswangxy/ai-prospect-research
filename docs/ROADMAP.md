# Roadmap

Phases toward [PRODUCT_BLUEPRINT.md](PRODUCT_BLUEPRINT.md). Each phase is one or more pull requests. None is
merged or deployed to production without the owner's approval.

## How each phase is run
1. **Acceptance criteria**, written before code (in this file).
2. **Implementation** on its own branch. Existing behaviour is preserved unless a criterion says otherwise.
3. **Regression tests:** unit tests, the offline evaluation (`backend/evals/`) and the offline browser suites (`e2e/`). Everything runs without paid calls.
4. **Before/after evaluation:** offline first. A live evaluation only with approval and a stated budget.
5. **Cost and latency impact:** measured or estimated per run and per qualified prospect.
6. **Known limitations:** stated in the PR and here.
7. **Decision log:** [DECISIONS.md](DECISIONS.md) gets an entry for every choice that constrains later phases.
8. **Prompt inventory:** regenerated when a prompt, tool description or schema changes.

## Status

| Phase | Scope | State |
|---|---|---|
| Earlier work | Conversation-first agent (#24), proactive assistant (#25), customer evidence and segments (#26) | Merged |
| Buyer accuracy | Needs over resemblance, competitors and vendors out of High/Medium, workflow evidence (#28); malformed citation URLs (#27) | Merged by the owner 2026-12-26; in production. Live check **blocked**: the OpenAI account ran out of credits during turn 1 |
| **Phase 0** | Blueprint, architecture, prompt inventory, tracker fit gate, signal coverage, look-back and schema design, reuse map | **Done 2026-12-26**: [phase0/PHASE0_REPORT.md](phase0/PHASE0_REPORT.md) |
| Phase 0 follow-up | Coverage by source method on 36 verified buyers; paid-source shortlist; unknown fit can't be Act now | **Done 2026-12-26**: [phase0/COVERAGE_METHODS.md](phase0/COVERAGE_METHODS.md) |
| **Iteration E (paid, ≤ $5)** | Buyer accuracy live check; models for ICP and discovery; search strategies; paid-source trials; cost per verified qualified prospect | **Next, when API credits are replenished** |
| Phase 1 | Company intelligence tables + free-source look-back (tracker sources, newsroom pages, confirmed guessed boards, technology observed) + the four signal states | After iteration E |
| Phase 1b | "Why this company?" | Planned |
| Phase 2 | News, relevance and timing | Planned |
| Phase 3 | Signal-first discovery | Planned |
| Phase 4 | Continuous monitoring | Planned |

## Phase 0: foundations (done)

**Acceptance criteria:**
- Blueprint, architecture, roadmap, decision log and prompt inventory exist, and `CLAUDE.md` references them.
- The tracker's fit/signal scoring keeps the dimensions independent:
  - fit is a gate;
  - a Low fit with the strongest signal never reaches the queue;
  - tests prove it.
- Free-source coverage is measured on historical qualified prospects (Different.ai, Instawork, Artly AI), by source type and company. No paid calls.
- The look-back mechanism and the company intelligence schema are designed before any table is built.
- The modules reused from the tracker are identified.

**Result:** [phase0/PHASE0_REPORT.md](phase0/PHASE0_REPORT.md).

## Iteration E: accuracy experiments (paid, up to $5; $20 total)
Accuracy first, then cost. Every run goes in [evals/SPENDING_LOG.md](evals/SPENDING_LOG.md), and results are reported after each experiment. No subscriptions.

**Primary metric: cost per genuinely qualified prospect.**
- That is the total spend of a run, divided by the High and Medium prospects I classify as buyers (class B).
- Each prospect's class comes from its own site, recorded per company with the reason.
- Reported with precision and recall at High: lost buyers, meaning buyers seen at Needs review or Low, are tracked too.

| # | Experiment | Design | Estimated cost |
|---|---|---|---|
| E1 | Buyer accuracy of `main` (#28) | Different.ai, Instawork, Artly AI × 2 runs, gpt-4.1-mini, against the #26 baseline (10 turns) | about $0.50 |
| E2 | Models for ICP generation and discovery | The agent model (it writes the segments and runs discovery) across 3–4 models on the same sellers. Prices are confirmed on OpenAI's pricing page before a run; a model without a confirmed price isn't run | about $1.50–2.50 |
| E3 | Search strategies | Need-based query (current) vs workflow and job-title queries vs a lookalike query from confirmed customers vs a second search provider (Tavily or Exa free tier). The same sellers, compared on buyers found per search and per dollar | about $0.50–1.00 |
| E4 | Paid data sources | TheirStack and PredictLeads free tiers on the 36 verified buyers (`evals/signal_methods.py` framework): companies moved out of "insufficient coverage", by buyer type | $0 (free tiers; the owner signs up) |
| E5 | Cost per qualified prospect | Computed for E1–E3 from the same classifications | — |

**Acceptance criteria:**
- Buyer precision at High of at least 80%, with competitors under 10% of High/Medium.
- Sample sizes reported. A target counts as met only if the evidence holds across sellers, not from one run.

**Before (the #26 live runs, 10 turns for these three sellers):**
- buyers at High: 1 of 12;
- buyers at High/Medium: 2 of 16;
- competitors at High/Medium: 5 of 16; adjacent vendors at High/Medium: 2 of 16;
- Needs review: 45 of 77;
- buyers that didn't reach High/Medium: 11 of 13;
- evidence quotes verified: 163 of 207;
- cost $0.078 a turn, median 71 s.

## Phase 1: company intelligence + free-source look-back
**Acceptance criteria:**
- Tables `companies`, `sources`, `items`, `observations`, `events`, `event_evidence` and `coverage_checks` exist in both dialects.
  - Company facts carry no seller-specific text (a test checks it).
- The tracker's adapters (Greenhouse, Lever, Ashby, feeds, sitemaps), source discovery and hiring/launch rules are moved into `prospect/sources/` and `prospect/signals/`, with their contract tests and fixtures.
  - The tracker repository is unchanged.
- After fit research, High and Medium companies get a look-back snapshot (90 days, free sources) as queued background work:
  - the table shows fit first;
  - a turn's latency is unchanged (measured);
  - no model calls.
- Every company shows one signal state per signal type, and an overall one: not researched / insufficient coverage / no signals found / signals found. The reason says which sources were checked.
- Snapshot items are stored as baseline, so later monitoring doesn't re-alert (a test checks it).
- Prioritization sorts by fit tier, signal state, timing score, then fit score:
  - Low never ranks;
  - Needs review gets no angle;
  - the order doesn't change when signals are missing (tests check all three).
- Offline evaluation: the recorded coverage fixture reproduces Phase 0's numbers; the existing evaluations are unchanged.

- **Free methods, in the order measured** in [phase0/COVERAGE_METHODS.md](phase0/COVERAGE_METHODS.md):
  - newsroom, press and blog pages, with dated items (+10 of 35 buyers for news);
  - automatic confirmation of guessed job boards whose name matches the company (+3 for hiring);
  - JobPosting JSON-LD on careers pages (+1);
  - technology observed on the company's own pages (18 of 35).

**Out of scope:**
- news search, and model grading (Phase 2);
- Workday and Workable adapters (+0 on verified buyers);
- a JavaScript renderer for script-built newsrooms (11 of 35). Revisit if E4's paid sources don't cover them.

**Cost:** $0 in model spend. About 21 requests per company on first discovery, then 1–3.

## Phase 1b: "Why this company?"
**Acceptance criteria:**
- Each prospect gets:
  - a 2–3 sentence reasoning, written in the existing research call (no extra call) from its verified quotes;
  - the supporting evidence;
  - a use case, labelled inferred;
  - a buyer role, labelled inferred, verified when a person is found;
  - missing information.
- Text that states a number, budget, team size or intent not in the quotes is dropped.
- Research cached before the change keeps its data. Its reasoning is assembled from stored quotes, with no re-research.
- A "Why this company" column in the table; the full reasoning in the company panel.

## Phase 2: news, relevance and timing
**Acceptance criteria:**
- One capped news search per qualified company (OpenAI web search or Tavily, decided by measured cost and coverage).
- Events are extracted with a verified quote and date; funding, leadership and expansion events are added.
- Relevance is graded by a model, labelled inferred.
- "Why now" and the outreach angle use only observed events plus the company's workflow quote.
- A live evaluation within an approved budget, on Different.ai and Artly.

## Phase 3: signal-first discovery
**Acceptance criteria:**
- Each segment has a signal plan: the events that suggest the workflow's need, with search phrases and whether we can detect them.
- Event search over a date window → candidates carry their event → fit research (the gate) → prioritized.
- Measured against company-first on qualified prospects per dollar and buyer precision.

## Phase 4: continuous monitoring
**Acceptance criteria:**
- Watchlists from the results ("Monitor these").
- The tracker's daily pipeline (diff, claims, drains, cron) runs on the platform's tables, with a digest.
- The tracker's data is migrated, and its separate deployment is retired with the owner's approval.

## Known limitations carried forward
- Live buyer accuracy of #28 is unmeasured: the check stopped when the account ran out of credits. It is in production.
- **Free sources cover B2B software buyers, not hospitality and venue buyers.**
  - With all free methods, 3 of Different.ai's 13 buyers have insufficient coverage. For Artly and Instawork it's 20 of 23.
  - Paid sources are tested in E4.
- **Tracker:** an ICP score without a fit label isn't a qualification, so imported accounts with only a score are capped at This week until their fit is set.
- Funding has no free source: SEC Form D needs a project contact email.
