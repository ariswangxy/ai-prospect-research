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

## D-022
**2026-12-28: Company identity and observation history (Phase 1a).**
- **Canonical id:** the website's host without "www.", the key research already uses. It isn't the registrable domain: a company whose site sits on a subdomain keeps its own record, and the parent domain becomes a pending match.
- **What counts as an alias:**
  - a host that redirects to a company's site becomes an alias domain;
  - a name becomes an alias only when the company's own page states it.
- **Nothing merges on a name alone.** These are kept as `identity_matches` (pending) until someone confirms them:
  - the same name on another domain;
  - a subdomain of a known company;
  - a parent named in text without a link to the parent's site.

  A confirmed merge moves aliases, sources and facts to the surviving company. The merged row stays, with status merged and merged_into.
- **A subsidiary** stays its own company. It gets `parent_id` only when its page names the parent and links to the parent's site.
- **History:**
  - **Slots:** an observation's slot is its attribute for single-valued facts (employee count, headquarters) or the attribute plus its key otherwise.
  - **Changes:** a changed value supersedes the slot's open row (`valid_until`, `superseded_by`).
  - **Disappearances:** a many-valued fact missing from a page that was re-read is closed, never deleted. It reopens with `reappeared_at` if it comes back.
  - **Staleness** comes from the refresh policy. A stale fact is ignored as criterion evidence until it is refreshed.
- **First-party usage** is a private category. It is never returned with public facts unless asked for.
- **Deferred to Phase 2:** `items`, `events` and `event_evidence`. Qualification doesn't need them.
- **Constrains:** every provider writes through `observations.record()`, and every identity question goes through `companies.resolve()`.

## D-023
**2026-12-28: Company facts as criterion evidence, with a fixed level per fact kind; required criteria still need direct evidence.**
- **Mapping:** `prospect/fact_checks.py` maps a criterion's label and description to the fact kinds that can answer it. The words matched are generic (size, hourly, roles by function, activities, locations, region, volume, channels, technology), never seller terms.
- **Direct** (the company's own page states it in plain words):
  - its stated headcount (its own statement, or a number on its about, careers or home page);
  - hourly, part-time, seasonal, shift or temporary work on its own careers pages or hiring lines;
  - postings for a function on its own careers pages or board;
  - an activity it states (webinars, events, podcasts);
  - its own location counts, addresses and headquarters.
- **Indirect:**
  - channels it shows, for a "campaigns" criterion: at least 2, one of them a stated activity;
  - an account-based tool plus an activity, for an account-targeting criterion;
  - a stated volume, for a peak or traffic criterion;
  - job posts, for a staffing criterion;
  - technology observed on its pages. Technology is never direct, and never establishes a workflow alone (D-015, D-021).
- **Facts fill, never override:**
  - a fact answers only an unknown criterion, or upgrades an indirect answer to a direct fact;
  - a reading graded direct, or a contradiction, stands;
  - a size contradiction needs the company's own statement and an exact number;
  - a fact never rescues a competitor or another kind of company.
- **Required criteria still need direct evidence** (`REQUIRED_EVIDENCE = "direct"`). Accepting strong evidence was measured on 122 records: it recovers 1 buyer and admits 3 non-buyers (2 competitors). Not adopted ([evals/PHASE_1A_REPORT.md](evals/PHASE_1A_REPORT.md)).
- **Two layers:** answers cite `observation_ids`, and the explanation names the fact and quotes it. Facts stay company-level. The research cache stays seller-only, and runs carry fact ids.
- **Constrains:** a new fact kind needs a check with a stated level and a test. Facts from paid providers (`structured_record`) count at most as indirect, as in the Phase 1a acceptance criteria.

## D-024
**2026-12-28, proposed (not adopted): posting text verified on the company's own board is the company's own statement.**
- **The rule:** a job posting read on the company's own ATS board or careers page, with its quote verified there, can be direct evidence for:
  - a practice it states (campaign channels, webinars, hourly shifts);
  - a tool its team says it owns or runs.
- **What stays the same:**
  - the same posting seen only through a provider (LinkedIn, aggregators) stays `structured_record`, at most indirect (D-023);
  - technology detection and technographics are never direct, and never a workflow alone.
- **Why:** Nooks' own Ashby postings state its channels ("paid media, search and the website"; "in-person moments, outbound plays and direct mail") and "Own marketing automation". Under D-023 those count only as indirect, because no fact kind for stated practices exists yet ([evals/THEIRSTACK_NOOKS.md](evals/THEIRSTACK_NOOKS.md)).
- **Before adoption:** measure on the 122 records with the free ATS adapters, for buyers recovered and false positives, as in Phase 1a.
- **Approved for evaluation (2026-12-28), with the owner's distinctions:**
  - **Classes:** first-party job descriptions are direct evidence only when they explicitly describe the company's existing operations, workflows or technology. Postings are split into existing practice, currently adopted technology, planned capability, candidate skill requirement and customer-facing product capability (`prospect/job_text.py`).
  - **Technology mentions** are not adoption.
  - **A shared buyer persona** is not proof of competition: product sentences never reach the competitor check.
- **Evaluated (2026-12-28), not adopted** ([evals/D024_JOB_BOARDS_REPORT.md](evals/D024_JOB_BOARDS_REPORT.md)):
  - **Answers:** 4 more direct answers (3 required) on the 122 records, all for non-buyers. 0 buyers recovered, 0 non-buyers introduced. 3 of the 4 are plausible on review; 1 is weak.
  - **Sample:** only 4 of the 27 buyers have enough first-party posting text, so the sample can't show recall. It can show safety.
  - **Switch:** kept behind `JOB_TEXT_EVIDENCE` (off).
  - **Revisit** when criteria are phrased as observable practices.

## D-025
**2026-12-28: First-party job boards come before any provider, and a provider record never settles a required criterion.**
- **First-party boards** (`prospect/sources/job_boards.py`, free):
  - the company's own Greenhouse, Lever, Ashby or Workday board;
  - linked or embedded on its pages, or guessed from its domain label and name;
  - a guess is kept only when its postings name the company **and** the board's own page links the company's domain, because a name alone matched the wrong company (maxima.com against maxima.ai's board).
- **Postings** give job_posting, work_type and stated statements as `verified_quote` facts.
- **Provider records** (TheirStack and later PredictLeads) are `structured_record`. Every fact check caps them at indirect, and they never contradict. A provider posting becomes first-party only if its URL is the company's own site or board and the text is verified there.
- **Provider postings are deduplicated** across sources and reposts: one role per normalized title and location within 45 days. A role is open only when unclosed and posted within 200 days; otherwise historical.
- **TheirStack client:** a hard credit ceiling, the worst case reserved before each call, settled from `X-Credits-Charged`. There is no billing call beyond the free balance read.
- **Constrains:** a new provider adapter follows the same order and caps.

## D-026
**2026-12-28: Paid providers in the workflow: routed per open criterion, owner-only, capped; a search result is a lead, never evidence.**
- **Routing** (`prospect/retrieval.py`):
  - For each criterion still open (no evidence, or a required one only implied), the fact checks name the kinds of fact that could answer it (`fact_checks.kinds`).
  - Each kind goes to the sources that can supply it, first-party and free first: the website, its job boards, unread pages of its site, then search restricted to its own domain, then provider records and other sites.
  - A source is asked only when it could improve the criterion. Provider records and third-party pages are supporting only, so research's own pass doesn't ask them for a required criterion that needs a direct statement.
  - "Research deeper" (the owner's request) gathers supporting evidence too, labelled.
- **Who may spend:**
  - Paid lookups run only for the owner (`LIVE_ACCESS_CODE`, or this machine with no code), and on Vercel only with Postgres, where the caps hold.
  - `PAID_LOOKUPS`: `on_demand` (the default: only "Research deeper"), `auto` (also during the owner's research), `off`.
  - Public visitors never trigger a paid call.
- **Caps** (`prospect/sources/budget.py`):
  - **Limits:** per provider per UTC month (`THEIRSTACK_MONTHLY_CREDITS`, `TAVILY_MONTHLY_CREDITS`, default 50 each) and per company per month (6 and 3).
  - **Reserve, then settle:** the worst case is reserved atomically before each call, then settled from the provider's own count.
  - **Ledger:** every call is a `provider_calls` row, with no payloads and no keys.
  - **No purchases:** no code path buys or recharges.
- **Tavily** (copied from the tracker's client, with its rules: basic depth, no generated answer, no raw content):
  - A result is a lead. Its page is read with the polite fetcher.
  - **Its own domain:** a page there is read by the website's rules and is first-party.
  - **Elsewhere:** only sentences that name the company and appear on the page as read are kept, marked `third_party`: supporting only (`fact_checks.supporting_only`), never a contradiction.
  - **Unverified snippets:** a snippet not found on the page is dropped, and `unverified` observations never reach a fact check.
  - **The model's reading:** answers read from third-party pages count at most as implied, and never against the company.
- **TheirStack** (one company call gives firmographics, size, funding, hiring volume and the tools the criteria ask about):
  - All records are `structured_record`, at most indirect, never a contradiction (D-023, D-025).
  - **Tools:** technographics count only at high confidence, labelled "an adoption indicator, not proof" (D-024's distinction: a mention is not adoption).
  - **Hiring:** a count of postings describing hourly work supports an hourly criterion.
- **Reuse:**
  - provider facts are observations with history (an estimate superseded by a new one stays as history);
  - a TheirStack purpose looked up this month isn't asked again;
  - a Tavily request is answered from what was stored for 7 days.
- **Constrains:** a new paid provider is an adapter with `paid = True`, called only through `retrieval.run`, with its own caps in `budget.caps`.
- **Evaluated (2026-12-28):** [evals/CONNECTORS_REPORT.md](evals/CONNECTORS_REPORT.md).
  - Nooks had 4 of 4 criteria direct; 2 of 22 lost buyers were recovered; 0 false positives.
  - Spend: 30 TheirStack credits, 42 Tavily credits, $0.09 OpenAI.
  - 6 of the 18 new direct answers are product-capability misreads, so `auto` stays off by default until page quotes get D-024's statement check.

## D-027
**2026-12-28: A verified quote must also establish its criterion: attribution in code, which only lowers.**
- **Why:** In the connectors run, 6 of 18 new direct answers quoted real text that didn't show the criterion:
  - a product's capability;
  - a vendor's placements;
  - client work;
  - a glossary;
  - Japanese placements.

  Quote verification proves the words exist, not who does the activity or whether it is current.
- **Rule** (`prospect/attribution.py`, called from `enrichment.verify_research` for every verified confirmed answer):
  - Code classifies the statement:
    - own operations, technology it uses, its own figures, identity or what it offers;
    - what it sells, its customers, a testimonial, general content, a plan or a hiring requirement;
    - unclear.

    It also classifies what the criterion is about: what it sells or to whom, technology, size, location, type, hiring or operations.
  - A passage that can't show the criterion becomes **unknown**, kept as `set_aside` with the reason (`by: "attribution"`): never negative evidence.
  - One that only suggests it becomes **implied** (`attribution_note`).
  - Attribution never raises an answer. Qualification standards are unchanged.
- **The model's part:**
  - `CriterionAnswer.passage_is`, asked before the verdict.
  - It is used only to lower, and only when the rules found no clearer kind: operations, offering, identity or unclear. "The model reads; code decides."
- **Generic:** rules use who speaks and to whom ("our platform… your team", "trusted by", "refers to", "we will"), never company or industry words. A test enforces it.
- **Measured** ([evals/EVIDENCE_QUALITY_REPORT.md](evals/EVIDENCE_QUALITY_REPORT.md), 224 labelled answers):
  - direct accuracy 35.6% → 69.5% (dev) and 35.3% → 61.1% (heldout), keeping 96% of the valid direct answers;
  - competitors and adjacent companies at High/Medium on the recorded sellers 3 → 0, with buyer recall unchanged.
  - **The ≥90% target is not met by rules.** The paid check (2026-12-29, $0.0916, 208 cases): with the model's `passage_is`, heldout direct accuracy is 71% (rules alone 61%) and dev 78%, keeping 84–92% of valid direct answers. Still not 90%; no further prompt iteration.
- **Rejected:**
  - a lexical overlap check (it lost 31 of 41 valid direct answers);
  - company-specific exceptions;
  - more open-ended prompt iteration.

## D-028
**2026-12-29 (approved by the owner the same day, with refinements): Buying signals are company-level events from first-party sources, graded per seller without fit points, and run free by default.**
- **Events:**
  - Clustered from observations (`events`, `event_evidence`): seller-independent, dated by the source's own date, 90-day window.
  - An undated item stays an observation, never a signal.
  - An event must be the company's own (D-027 attribution).
- **When it runs:**
  - The free look-back runs right after fit, in the same turn, time-boxed, for High, Medium and Needs review (never Low).
  - Paid sources (Tavily news, TheirStack jobs) run only on demand for the owner, within D-026's caps.
  - Background queues and cron wait for Phase 4.
- **Timing:**
  - The tracker's score without its fit points: strength 35, relevance 30, recency 10, corroboration 5, for 0–80.
  - Tiers: Act now 60+, This week 40+, Watch.
  - The account takes its best event.
  - Fit, timing and coverage are never summed.
- **Credibility** is a gate:
  - an event supported only by third-party pages reaches at most "This week";
  - corroboration needs two registrable domains.
- **Relevance:** rules first (the tracker's `relevance.grade`). A model grade only where the rules are ambiguous, labelled inferred, and only after the rules are measured.
- **Hiring change** needs history: two snapshots, or a provider's 30-day count against its total. Otherwise there is no surge.
- **Why now and the angle:**
  - "Why now" is a template from cited events.
  - The angle comes from one model call. Each sentence cites event or fact ids, and its dates, numbers and names are checked in code. A failing sentence is dropped.
- **The owner's refinements (2026-12-29):**
  - The look-back covers High, Medium and Needs review. Needs review never gets an outreach recommendation. Low is excluded.
  - Fit shows first; signals fill in without blocking, at ≤ 20 s of additional processing per batch of 10.
  - Date semantics:
    - a posting date is not a hire date;
    - a first-seen date is not an adoption date;
    - a last-seen date is not a removal;
    - a surge needs comparable history;
    - a company's announcement about its customer is the customer's event.
  - SEC Form D is deferred.
  - The 2.6 live budget: $1 OpenAI, 30 Tavily and 30 TheirStack free credits.
  - Different.ai, Instawork and Artly AI are the evaluation cases.
- **Plan:** [phase2/PHASE2_PLAN.md](phase2/PHASE2_PLAN.md) §3a.

## D-029
**2026-12-29 (PR 2.1; approved by the owner 2026-12-29): A hiring event is a posting dated by the board itself, and a board read that could hide a recent posting is never "no signals".**
- **Dates:**
  - Each board's own posting field is used: Greenhouse `first_published`, Lever `createdAt`, Ashby `publishedAt`, Workday `startDate`. The field is stored with the date.
  - Greenhouse no longer falls back to `updated_at`, which is an edit date.
  - An undated posting is counted in coverage and never becomes an event.
  - The event's date is labelled "posted on the company's job board (a posting date, not a hiring date)".
- **Cut reads:**
  - A board keeps its newest 80 postings (dated newest first, undated last). Its full and kept counts go on the source row.
  - The look-back reports insufficient coverage when the cut dropped an undated posting, or when the oldest kept posting is still inside the window.
  - Found by the free Lever re-read: before the fix, a cut read of 80 old postings showed "no signals found" while 46 roles were posted in the window.
- **Signal coverage** is a new `signal_coverage` table, keyed by company, signal type and window, instead of a `coverage_checks` migration. "Not researched" is the absence of a row.
- **Deduplication:** an event's key is the normalized title, location and posting date. The same role on a second board is corroborating evidence, not a second event.
- **Baseline:** postings present at a board's first read are `is_baseline` (`observed_via` lookback), so later monitoring (Phase 4) won't alert on them.
- **One posting, many versions:** a posting is its board slot (board and posting id). When its value changes, the observation is superseded, and the posting keeps the slot's earliest first-seen time. This release adds a field to every posting, so without this rule every posting in production would look new on its next read.
- **Hiring surge:** only from repeated reads of the same board over at least 28 days. A provider's counts from other boards aren't comparable and aren't used.

## D-030
**2026-12-29 (PR 2.2; approved by the owner 2026-12-29, with announcement extraction kept rule-based until an independent evaluation shows a model call would materially improve it): Company announcements come from the company's own newsroom and feeds, are read by rules, and become events only when they are the company's own, dated and specific.**
- **Reading:**
  - After fit, for High, Medium and Needs review only (as D-028's look-back). The reader starts from the links fit research already read: a feed linked from the site or the newsroom, a newsroom or press page (also on a news or investor subdomain), a blog. Only when nothing is linked does it try `/feed`, `/news`, `/newsroom` and `/press`.
  - It prefers the newsroom's own feed (publication dates in a fixed field), then the listing, then up to 3 item pages for items that could be events.
  - Bounded: `NEWSROOM_REQUESTS` (6) requests and `NEWSROOM_SECONDS` (10): no request starts after it, and each is at most 10 s. A read is reused for 7 days. `PoliteFetcher` respects robots.txt. `NEWSROOM=0` turns it off.
  - No model reads announcements in this PR: the plan allowed one to read a dated item's sentence, but the rules met the targets on the labelled cohort at $0, so the model is left out until a measured gap needs it.
- **Two dates, never mixed:** `published_at` is when the company made it public (an announcement or a posting). `occurred_at` is the event's own date, set only when the text states it at day precision ("effective January 4, 2027"). `date_meaning` says which is which. A release's dateline wins over the page's metadata; the other date is kept.
  - A listing dates an item only from the item's own block or its own URL path (a month alone never counts). An Atom `updated` is an edit time, not a publication date.
  - The same release in a feed and on its own page is one event; the best-attested date leads (dateline, then the item's page, then the feed, then the listing), and the other copy corroborates.
  - Hiring postings now keep the posting date in `published_at`, and `occurred_at` empty: a posting date is not a hiring date.
- **Whose event:** the headline's subject must be the company (its name, an alias or the domain's name, a descriptor allowed after it) or empty on its own newsroom. A second organization in the subject ("and", "with", "helps") makes it unclear. A customer, client, partner, portfolio company or investee marker makes it another party's. The company investing in another, or being acquired, is not its funding or its expansion.
- **What counts, by type:** leadership needs a named person and an executive, management or board role; geographic expansion needs a place; a hiring plan needs a number. A job opening is not an appointment or a hiring plan. Content (webinars, reports, programs), results notices, partnerships and roster moves are not product launches.
- **Title levels** (`signals/titles.py`, shared by job postings and appointments): executive (chief, C-suite, president, founder, managing director, VP), management (head of, director, general manager), board, individual contributor. Account, client, partner, channel, territory and regional sales directors are individual contributors; "Director of …" is management.
- **Uncertain stays an observation:** every typed item is stored as an `announcement` observation (`verified_quote` or `unverified`, with the reason). Only verified ones become events. An unverified candidate makes its type insufficient coverage, never "no signals found".
- **States per type** (leadership, funding, geographic expansion, new location, product launch, business expansion): insufficient when no newsroom or feed was found, the read timed out, items are undated, or the dated items don't reach across the window. An announced hiring plan makes hiring "signals found".
- **Storage:** `events.published_at` is new. Migration 3 adds it to an events table made by PR 2.1 (a #40 preview database); main has no events table, so it gets the column at creation.
- **Business events stay seller-independent:** events are company facts; whether one is a buying opportunity for a seller is graded in 2.4.
- **Evidence:** [phase2/PHASE2_PLAN.md](phase2/PHASE2_PLAN.md) §9b.

## D-031
**2026-12-29 (PR 2.3; approved by the owner 2026-12-29, with the job-text capitalization fix in its own PR, #43, and a bounded provider validation of 5 Tavily and 5 TheirStack credits): Technology signals say what a source shows and never date adoption; provider records and web reports add events with their credibility, and never make a type "no signals found"; paid checks are the owner's, on demand.**
- **Technology** (`signals/tech.py`), two signal types:
  - `technology`: a posting on the company's own board says its team works in a named tool (`in_use_stated`) or will start on it (`planned`), dated by the posting; or TheirStack first found the tool in its postings in the window (`first_found_in_postings`, structured_record, medium or high confidence only).
    - The tool must be named as written, capitalised and not as the sentence's first word ("minimize drift" or "qualified meetings" never name a product), never a category with no tool, never the company's own product.
    - A duty done in a named tool counts as in use ("keep ... up to date in <Tool>"); a skill ("experience with"), an integration its product offers, a competitor or a migration away never does.
  - `technology_change`: a tool newly detected on a page an earlier read of the same page didn't show, confirmed by a later read. Its date is the detection, labelled with the read that didn't show it. "No change" needs reads at least 28 days apart.
  - **First observed is not adoption:** every date says what it is (a posting date; first detected on D, not on the read of D0).
  - **Removal is never an event or a signal.** A tool missing on re-reads is an indicator (`not_detected_on_last_read`; `no_longer_detected` after two reads over 28 days; `possible_replacement`), each shown with "a missing tag is not evidence the company stopped using the tool". So is a tool TheirStack hasn't found in postings for 180 days.
  - **Reads are logged by fetch time** (`technology_reads` source): a page served from the cache is the earlier read again and never confirms or refutes anything.
- **TheirStack** (`signals/provider.py`, structured_record, supporting):
  - Postings: a role first posted in the window is an event unless the company's own board has it (same title, within 7 days), when it corroborates that event. A role first posted before the window and reposted in it is not new. Active (open, posted within 200 days) and historical are kept apart; neither is a hire.
  - Growth: TheirStack's own monthly series (`/v2/jobs/analytics`, the company and up to 10 function segments by title), the last 3 full months against the 3 before, at least max(10, 1.5x). This refines D-029: a provider's series is compared only with itself, never with board reads.
  - Funding: a last round dated in the window is an event (occurred_at, the provider's date), or corroborates the newsroom's funding event within 45 days. An older last round never makes funding "no signals found": a provider can lag.
  - The analytics request's shape and cost follow TheirStack's OpenAPI spec as read on 2026-12-29 and are confirmed by the first live call; a refused segment request is asked again without segments.
- **Tavily** (`signals/web_news.py`): searches only for the announcement types the free sources left insufficient or not researched, strongest first, within the per-company cap. Each result's page is read politely and judged by D-030's rules (the page's own headline and date; Tavily's date hint is never a date). Credibility: `first_party` (its own domain), `company_release` (its release on a newswire), `third_party` (a report). A report leads to its original when it links one on the company's site or a newswire; otherwise it is an event only when two publishers report the same event within 7 days, and one report stays an unverified observation. On another site an empty headline subject is never the company. A search finding nothing never makes a type "no signals found".
- **Paid checks** (`signals/paid.py`, `POST /api/runs/{id}/companies/{domain}/signals/check`): the owner only, on demand, never in research's own pass; `PAID_LOOKUPS=off` stops them; every call is held to the caps first. A type the free sources answered (signals or none) is never searched with paid credits.
- **Events stay company facts**; seller relevance is graded in 2.4.
- **Found, not fixed here:** the Phase 1 job-text extractor (`job_text.tools`) matches tool names case-blind, so "qualified meetings" counts as a Qualified mention in fit research's technology evidence (supporting, indirect at most, D-023). Fixing it changes fit evidence and needs its own before/after.
- **Provider validation (2026-12-29, 5 TheirStack and 5 Tavily credits, $0 OpenAI; [evals/PROVIDER_VALIDATION_REPORT.md](evals/PROVIDER_VALIDATION_REPORT.md)):** both keys authenticate; TheirStack charged exactly what the response headers said (5); Tavily charged 1 credit a search. A TheirStack posting date can trail the company's own board by weeks (one role: 44 days), so a provider role the board listed before the window is no longer a new event (`listed_after_the_board`); its funding record lagged a reported later round. Tavily's date hint matched the page's date on 6 of 6 items checked, but 15 of 25 results were outside the window. Funding amounts are now compared as values ("$65M" and "$65 million" match).
- **Evidence:** [phase2/PHASE2_PLAN.md](phase2/PHASE2_PLAN.md) §9c. Phase 2.6's held-out set is frozen in `backend/evals/data/phase_2/holdout_2_6.json`.

## D-032
**2026-12-29 (PR 2.4; approved by the owner 2026-12-30): An event's relevance to a seller is graded by rules against the seller's segment lens, as direct, indirect or irrelevant with the reasoning written out; timing has no fit points; correlated events count once; fit stays the gate.**
- **Events stay company facts.** A grade is a `signal_assessments` row per event, run segment and lens (offering, segment, workflow, buyer roles, rules version), apart from `events`. Re-grading for another seller adds rows and never changes the event.
- **The lens** (`signals/relevance.lens`), from the run's segment:
  - seller offering, ICP segment, buyer workflow, its offering terms and workflow technologies;
  - buyer roles: the segment's, now also kept in the run's meta;
  - derived by code: the buyer functions (each buyer role's function from its title's head phrase), whether the workflow grows with sites, with go-to-market, or with hourly labor.
- **Five questions per event**, each answered and stored (`dimensions`): does it touch the offering, the segment, the workflow, an operational need the offering serves, a buyer role?
- **Grades:**
  - **direct:** the event is in the workflow itself or puts a buyer in place: a posting or appointment in a buyer function at leader level, an hourly role the workflow staffs, a tool in one of the workflow's technology categories;
  - **indirect:** it creates the operational need without touching the workflow: more capacity in a function the workflow serves, a new site to staff and run when the workflow grows with sites, a new market or launch to take to market when it grows with go-to-market, funding, a new chief executive;
  - **irrelevant:** everything else, and a company launching the seller's own kind of offering (a competitor).
  - A launch is at most indirect. A board seat is never a buyer. A department on a board is not the role's function: the title decides.
- **Reasoning:** one paragraph per grade names the observed event, the need it creates, what the seller offers and the workflow it supports, the buyer roles, and says it is inferred. Never presented as fact.
- **What kind of fact** (`temporal`): current (in the window), historical (before it, or a vacancy now closed), planned (announced intent: "plans to", "will open", "intent to acquire"), or a technology indicator (a tool seen in use, not a dated change).
- **Timing** (`signals/prioritize.timing`), refining D-028's 0–80, no fit points:
  - strength (the event's, up to 35) + relevance (direct 30, indirect 15) + recency (up to 10, current and planned events only) + corroboration (5, two registrable domains);
  - irrelevant events get no timing;
  - caps: a third-party report or a technology indicator at most This week; history at most Watch.
- **Correlated events count once** (`cluster_key`): postings by the role's function (hourly roles together), a hiring surge with its function, one funding round however many sources carry it, an appointment by person, a technology by tool, an expansion by place, a launch by product. An account's timing is its best cluster's, never a sum; the other clusters are listed as independent signals.
- **Fit stays the gate** (`prioritize.order`): fit tier, then signal state, then timing, then fit score. Needs review is capped at Watch and gets no outreach; Low gets no timing and never ranks; companies without signals keep their order.
- **Rules, not a model:** the roadmap's acceptance line said relevance would be graded by a model. Rules met the targets on two labelled samples at $0 and 0.04 ms a grade, and keep "code decides"; a model is added only if the held-out 2.6 check shows a measured gap.
- **Evidence:** [phase2/PHASE2_PLAN.md](phase2/PHASE2_PLAN.md) §9d; [evals/PHASE_2_4_REPORT.md](evals/PHASE_2_4_REPORT.md).
