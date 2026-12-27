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
- **Revised by D-010** after measuring each method on verified buyers.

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
- **Phase 1 builds** the free methods with gains.
- **Deferred:** Workday and Workable adapters, and a JavaScript renderer.
- **Free methods leave 20 of 23 hospitality and venue buyers with insufficient coverage,** so paid hiring and news sources are tested (iteration E4) before a paid integration is chosen.
- **Every new source** is measured with the same framework before it ships.

## D-011
**2026-12-26: Evaluations optimize accuracy first, then cost per genuinely qualified prospect.**
- **Budget (the owner):** $20 total for live evaluations, up to $5 per iteration; no subscriptions; logged in `docs/evals/SPENDING_LOG.md`.
- **The cost metric** is spend per High/Medium prospect manually classified as a buyer, not spend per call.
- **Reported with each result:** precision at High, competitor and adjacent contamination, lost buyers, and sample sizes.
