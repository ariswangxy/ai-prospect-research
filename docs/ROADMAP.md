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
| Buyer accuracy | Needs over resemblance, competitors and vendors out of High/Medium, workflow evidence (#28); malformed citation URLs (#27) | PRs open, offline-verified; live check pending approval |
| **Phase 0** | Blueprint, architecture, prompt inventory, tracker fit gate, signal coverage, look-back and schema design, reuse map | **Done 2026-12-26**: [phase0/PHASE0_REPORT.md](phase0/PHASE0_REPORT.md) |
| Phase 1 | Company intelligence tables + free-source look-back for qualified prospects + the four signal states | Next, pending approval |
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

**Out of scope:**
- news search;
- model grading;
- new job-system adapters. Those are Phase 2, or Phase 1.5 if coverage demands it (see the Phase 0 report).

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
- Live buyer accuracy of #28 is unmeasured (a paid check is pending approval).
- Free sources cover few prospects (Phase 0): hiring 1 of 36 sites by linked board, launches and news 7 of 36 by live feed.
- Funding has no free source: SEC Form D needs a project contact email.
