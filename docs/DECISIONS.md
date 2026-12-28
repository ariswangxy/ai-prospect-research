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
**2026-12-27, approved by the owner the same day: the agent model becomes gpt-5.4-mini; the tool model stays gpt-4.1-mini.**
- **Refinement (the owner):** gpt-5.4-mini is the configurable default. `AGENT_MODEL` switches it without a code change (any model with a price; `MODEL_PRICES_JSON` adds prices). Implemented in the Q2 fix.
- **Production:** the default applies only where `AGENT_MODEL` isn't set. If the deployment sets it, changing it is a production setting for the owner.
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
**2026-12-27, approved by the owner the same day, with refinements: negative verdicts need a contradiction; the competitor check and technology evidence are code-checked.**
- **Refinements (the owner):**
  - five evidence levels: direct, strong supporting, weak supporting, contradictory, unknown ([D-019](#d-019));
  - missing or irrelevant evidence never produces a negative verdict;
  - technology detection is supporting evidence of adoption or activity. It never proves an internal workflow, purchasing authority or buying intent on its own;
  - the competitor check uses seller-derived terms, with no seller-specific rules;
  - adjacent vendors that do the buyer's work themselves aren't excluded automatically;
  - false positives and false negatives are measured separately.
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
**2026-12-27, approved by the owner the same day: outreach means drafts. The product never sends.**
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

## D-019
**2026-12-27: Qualification answers seven separate questions, each with an evidence level.**
- **The questions** (`prospect/qualification.py`):
  1. Is this the correct company?
  2. What does it sell?
  3. Does it do the relevant work itself?
  4. Is there evidence of the operational need?
  5. Does it meet the required criteria?
  6. Is it a competitor, an adjacent vendor or a potential buyer?
  7. What is still unknown?
- **The levels:**
  - **direct:** states it about this company in plain words;
  - **strong supporting:** implies it, or two independent supports agree (technology for the work plus a need confirmed directly);
  - **weak supporting:** related but not enough alone (a passage set aside, technology alone);
  - **contradictory:** states the opposite in plain words;
  - **unknown.**

  Only a contradictory answer counts against a company.
- **The workflow and High:** High needs the workflow shown directly. Strong support allows Medium at most. Weak support or nothing means Needs review.
- **Evidence references** have the Phase 1a observation shape: kind, category, attribute, value, quote, source URL, verification, observed_at, level. Phase 1a stores them as company facts without a new format.
- **The scorer** (`prospect/scoring.py`) stays the one place that turns answers into a fit. It returns the answers with every result (`qualification`).

## D-020
**2026-12-27: The contradiction rules are enforced where new research is verified; research from before scores as it did.**
- **Where:** `enrichment.verify_research` keeps a rejection only when graded direct, otherwise its passage is set aside. `enrichment.verify_segment` keeps "outside" only with the other kind named, otherwise "unclear".
- **Why there:** an older answer can't be told apart from an ungraded new one, and the scoring invariant "research from before scores exactly as it did" stays. Cached research expires within `CACHE_TTL_DAYS` (7).
- **Constrains:** offline replays of recorded answers report two bounds (the model grades every recorded negative direct, or none), not one number.

## D-021
**2026-12-27: Two limits on Q2's evidence rules, found in the Q2 live check and replay.**
- **An "outside" verdict that names the segment's own kind is set aside.** If the named kind's head noun matches the segment's, the verdict becomes "unclear" (`qualification.shared_kind`, applied in `enrichment.verify_segment`). Example: a "B2B software vendor" said to be outside "B2B software companies". It contradicts nothing. Whether the company runs the work is a criterion question, not a segment one. A different head ("B2B marketing agency") stands.
- **Technology can lift only a company judged a buyer.** An adjacent vendor's marketing tags show its own marketing, not the work the seller supports. Technology plus a need confirmed directly allows Medium only when the role is buyer. Otherwise the result is Needs review.
- **Constrains:**
  - Segment summaries should name the kind of organisation as their head noun.
  - Technology stays supporting evidence (D-015) until Phase 1a makes it criterion evidence with its own level.
- **Open:** the agent's offering terms are its own product phrasing and catch 1 of 28 known competitors offline ([evals/Q2_REPORT.md](evals/Q2_REPORT.md)). The `offering_terms` description should ask for the category words competitors use for themselves. Proposed; not changed yet.
- **Offering-term wording, measured (2026-12-27, `exp/offering-terms`, $0.0141):**
  - **Test:** gpt-5.4-mini wrote terms from each seller's saved profile, 2 samples per wording, with the agent's context left out. The proposed wording asks for the category's usual names, never the seller's product phrasing.
  - **Results** (replay competitor check over all 212 records):
    - the old wording caught 0 of 28 known competitors, both samples;
    - the proposed wording caught 2 of 28, both held-out;
    - buyers flagged: 0;
    - non-buyers flagged: 1 or 2 (salesforce W, demanddrive A);
    - precision at High/Medium: unchanged at 5/8.
  - **Adopted on that branch:** a small, consistent gain, and no buyer harmed.
  - **What it doesn't fix:** competitors are still missed mostly because the model's one-line "sells" rarely uses category words. Phase 1a's "what it sells" observation from the company's own pages is the lasting fix.
