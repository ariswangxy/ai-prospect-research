# Decision log

Newest last. Each entry says what was decided, why, and what it constrains. When a decision is replaced,
the old entry gets "Superseded by D-xxx". It is never deleted.

## D-001
**2026-12-26: One unified GTM Intelligence platform, built step by step inside Prospect Research.**
- **Options considered:**
  1. Signals built into Prospect Research.
  2. Two apps with a shared research engine.
  3. One unified app with Discovery and Monitoring.
- **Decided:** option 3, approved by the owner.
- **Why:**
  - One seller profile, one company record, research done once.
  - The two apps already share stack, patterns and look.
  - A shared package across two repositories and two deployments would add versioning work and keep two seller profiles.
- **Constrains:**
  - New capabilities go into this repository.
  - Buying Signal Tracker stays intact until its monitoring has moved in (Phase 4).

## D-002
**2026-12-26: A modular monolith on the existing stack.**
- Next.js, FastAPI and PostgreSQL (SQLite locally), one Vercel project.
- Engines are packages with function interfaces, and each owns its tables.
- No microservices, no new framework, no rewrite of working modules.

## D-003
**2026-12-26: ICP fit, signal timing and evidence coverage are independent dimensions. Fit is a gate.**
- Never added together.
- Signals reorder accounts only within High, then Medium.
- Low fit never enters the queue; Needs review gets no outreach angle.
- **Fixed in the tracker** (branch `fix/fit-gate`): fit used to add 0–20 points, so a Low-fit account with a strong signal reached Act now (about 84).

## D-004
**2026-12-26: Four signal states, per signal type.**
- not_researched, insufficient_coverage, no_signals_found, signals_found.
- "No signals found" requires a live source that covered the window.
- Missing evidence is never negative evidence, and no state lowers fit.

## D-005
**2026-12-26: Company facts and seller assessments are separate layers.**
- Observations and events are company-level, reusable, and carry source, evidence, dates, verification and a refresh policy.
- Fit, relevance, why now and angle are seller-specific assessments that cite facts.
- Technology has three levels: mentioned, adopted, used (first-party only).

## D-006
**2026-12-26: Look-back snapshots for newly found prospects; monitoring for watched accounts.**
- A snapshot reads what sources already hold in a 90-day window, dated by the source's own dates.
- Snapshot items are stored as baseline, so monitoring continues without duplicate alerts.
- In company-first mode, snapshots run only for High and Medium companies.

## D-007
**2026-12-26: The prompt inventory is generated from code.**
- `backend/scripts/prompt_inventory.py` fills the exact prompt text, schemas and tool descriptions in `docs/PROMPT_INVENTORY.md`.
- A test fails when the Prospect Research blocks are out of date.
- The notes around each block (purpose, validation, failure modes) are written by hand.

## D-008
**2026-12-26: Free-source signals alone are not enough; Phase 1 still ships them, with honest states.**
- Phase 0 coverage: on 36 qualified prospects, 1 had a readable linked job board and 7 a live feed.
- The look-back ships with "insufficient coverage" shown plainly.
- Phase 2 adds news search. Additional job-system adapters (careers pages, Workday, Workable…) are weighed against the coverage they add.
- **Revised by D-010** after measuring each method on verified buyers. Phase numbers revised by D-013.

## D-009
**2026-12-26: An account with an unassessed fit can't be Act now until it is qualified.**
- In the tracker (branch `fix/fit-gate`), a signal score of 60 or more with no fit label is capped at This week. Its next step is "Qualify the fit first".
- Act now needs a High or Medium fit.
- An ICP score without a fit label isn't a qualification: what a score means depends on the seller.
- The platform's prioritization follows the same rule: no fit assessment, no top tier.

## D-010
**2026-12-26: Signal sources are built in the order of measured coverage on verified buyers, not by expected value.**
- **Measured** (`backend/evals/signal_methods.py`, 36 buyers):
  - newsroom pages +10 for news;
  - confirmed guessed boards +3 for hiring;
  - careers-page JSON-LD +1;
  - Workday and Workable +0;
  - technology observed on site 18 of 35.
- **Phase 1 builds** the free methods with gains (Phase 1c since D-013).
- **Deferred:** Workday and Workable adapters, and a JavaScript renderer.
- **Free methods leave 20 of 23 hospitality and venue buyers with insufficient coverage,** so paid hiring and news sources are tested (iteration E4) before a paid integration is chosen.
- **Every new source** is measured with the same framework before it ships.

## D-011
**2026-12-26: Evaluations optimize accuracy first, then cost per genuinely qualified prospect.**
- **Budget (the owner):** $20 total for live evaluations, up to $5 per iteration; no subscriptions; logged in `docs/evals/SPENDING_LOG.md`.
- **The cost metric** is spend per High/Medium prospect manually classified as a buyer, not spend per call.
- **Reported with each result:** precision at High, competitor and adjacent contamination, lost buyers, and sample sizes.

## D-012
**2026-12-27: Qualification accuracy is fixed before the Company Intelligence Database.**
- **Measured (iteration E, 24 live turns):**
  - 5 of 43 returned buyers reached High/Medium, 0 of 23 for Different.ai;
  - precision at High/Medium was 5 of 8;
  - competitors at High/Medium were 2 of 8.
- **Why first:** signals and facts only help companies that pass the fit gate, and the gate rejects most buyers today. The owner set accuracy first (D-011).
- **Constrains:** the Q2 fix is the next PR (ROADMAP). Phase 1a starts after its live check.

## D-013
**2026-12-27: The roadmap follows the owner's phases.**
- **The phases:**
  - 1a: Company Intelligence Database;
  - 1b: "Why this company?";
  - 1c: Data connectors and coverage expansion;
  - 2: Buying signals and "Why now";
  - 3: Signal-first discovery;
  - 4: Continuous monitoring;
  - 5: Advanced contact intelligence and outreach;
  - 6: CRM and authorized first-party integrations.
- **The old Phase 1 is split:**
  - tables and website facts go to 1a;
  - the tracker's adapters and free methods go to 1c;
  - the look-back, events and the four signal states go to 2.
- **Constrains:**
  - D-008 and D-010's "Phase 1" now means 1c for sources and 2 for signal states;
  - every observation carries its source, evidence, observation date, last checked date, verification status and refresh policy, from 1a on.

## D-014
**2026-12-27, proposed (pending the owner's approval): the agent model becomes gpt-5.4-mini; the tool model stays gpt-4.1-mini.**
- **Measured:**
  - **gpt-5.4-mini as agent:** buyers among returned prospects were 3/9 for Different.ai, 8/8 for Artly and 10/15 for Instawork, against 5/31, 2/10 and 0/14 with gpt-4.1-mini.
  - **Cost per qualified buyer** for Artly fell from $0.15 to $0.06. The cost is about +$0.02 a turn.
  - **gpt-6.2-sol as agent** cost 2× and drifted to agencies.
  - **gpt-4.1 as the tool model** cost 4.4× for the fewest buyers.
- **The tools pass `temperature=0`,** so a reasoning model can't be the tool model without a code change. Nothing measured makes that worth doing now.
- **Constrains:**
  - prices are kept in `pricing.py`;
  - the per-turn cap stays $0.20;
  - no further model experiments until the Q2 fix is measured.

## D-015
**2026-12-27, proposed (pending the owner's approval): negative verdicts need a contradiction; the competitor check and technology evidence are code-checked.**
- **Rules:** see [ARCHITECTURE.md](ARCHITECTURE.md#facts-as-qualification-evidence).
  - "outside" needs the other kind plus a quote about what the company is or sells;
  - "rejected" needs a direct statement;
  - otherwise both mean missing evidence (principle 5).
- **Offering terms:**
  - generated by the ICP step from the seller's own site, stored as seller data;
  - code matches them on the company's own "sells" and overlap text;
  - on iteration E's companies, with hand-written stand-in terms, this caught 11 of 15 competitors against the model's 3, and flagged 5 of 27 buyers against 4.
- **Technology catalogue:**
  - a reference data file of script and form signatures by category (`prospect/data/`);
  - vendor names there are reference data for detection, not seller logic or exceptions;
  - the industry-agnostic tests keep covering the Python code.
- **Constrains:** a model's negative answer never makes a company Low on its own, without code-checked support.

## D-016
**2026-12-27, proposed (pending the owner's approval): outreach means drafts. The product never sends.**
- This resolves Phase 5 ("outreach") against the blueprint's non-goal "Sending outreach".
- Drafts cite only verified facts and events. A person edits and sends, from their own tools or an authorized integration (Phase 6).
- **Constrains:** no email sending, sequencing or automation in the product without a new decision.

## D-017
**2026-12-27: Data providers sit behind one contract. A missing key never blocks progress.**
- **The contract:** [ARCHITECTURE.md](ARCHITECTURE.md#data-providers-one-contract-replaceable). A `Provider` with categories, verification, cost and terms, plus `available()` and `lookup()`, returning shared `Observation`s.
- **Without credentials,** a provider is "not available", and coverage is "insufficient coverage", never "no signals found".
- **Companies are identified by registrable domain.** Provider records never match on name alone.
- **Each provider** is measured on the verified buyers before it is turned on (D-010).
- **No subscription** without the owner's approval.

## D-018
**2026-12-27: The live evaluation set lives in the repository and grows with each phase.**
- **Contents:** compact runs and manual classes, with reasons (`backend/evals/data/iteration_e/`); the harness `evals/live_eval.py`; the metrics `evals/live_metrics.py`.
- **Metric definitions:**
  - **Recall** is within evaluated candidates: buyers at High/Medium out of buyers returned.
  - **Yield** is qualified buyers per web search.
  - **Cost** is per genuinely qualified buyer (a High/Medium company classified B).
- **Constrains:** each phase reports these against the previous phase, with sample sizes.
