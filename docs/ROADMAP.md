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

Restructured 2026-12-27 to the owner's roadmap ([D-013](DECISIONS.md#d-013)). The previous Phase 1 is split across
1a (the database), 1c (connectors) and 2 (signals).

| Phase | Answers | Scope | State |
|---|---|---|---|
| Earlier work | Q1, Q5 | Conversation-first agent (#24), proactive assistant (#25), customer evidence and segments (#26), buyer accuracy (#28), citations (#27) | Merged; in production |
| Phase 0 | — | Blueprint, architecture, prompt inventory, tracker fit gate, coverage by source method | **Done 2026-12-26**: [phase0/PHASE0_REPORT.md](phase0/PHASE0_REPORT.md), [phase0/COVERAGE_METHODS.md](phase0/COVERAGE_METHODS.md) |
| Iteration E (paid, $2.73 of $5) | Q1, Q2 | Live buyer accuracy of #28; models; discovery strategies; cost per qualified buyer | **Done 2026-12-27**: [evals/ITERATION_E_REPORT.md](evals/ITERATION_E_REPORT.md). E4 (paid providers) waits for keys |
| **Q2 fix: qualification accuracy** | Q2 | Negative verdicts need a contradiction; evidence levels and seven separate questions; code-checked competitor terms; technology observed as supporting evidence; identity checks; gpt-5.4-mini agent default | **Implemented, targets not met** on `fix/q2-qualification` (2026-12-27; $0.46 live). No research fact counts against a company without a contradiction. Different.ai still had 0 qualified buyers; 18 of 22 lost buyers need company data. Next: Phase 1a. [evals/Q2_REPORT.md](evals/Q2_REPORT.md) |
| **Phase 1a** | Q2, Q3 | Company Intelligence Database: tables, identity resolution, provider contract, website facts (firmographics, technology), fit criteria citing observations | **Implemented, offline** on `phase-1a/company-intelligence` (2026-12-28, $0). 57 criterion answers from facts (14 direct), 0 fits changed: 0 buyers recovered, 0 false positives. Reuse across sellers with 0 requests. The gaps need off-site job boards and posting text: Phase 1c. [evals/PHASE_1A_REPORT.md](evals/PHASE_1A_REPORT.md) |
| Phase 1b | Q3 | "Why this company?" from stored facts and quotes | **Partly built** (2026-12-28, with 1c's panel): "Why this company" assembled from stored quotes, evidence per criterion, missing information. Still to do: the reasoning written in the research call, the use case and buyer role, and the table column |
| **Phase 1c (connectors brought forward)** | Q2, Q4 | Data connectors and coverage expansion: tracker job boards, careers pages, newsrooms, paid providers behind the contract, headcount history | **Connectors in the workflow** on `phase-1c/connectors` (2026-12-28): first-party boards, TheirStack and Tavily, routed per open criterion, owner-only, capped (D-026). Research deeper and the company panel are built. Live: 2 of 22 lost buyers recovered, 0 false positives; 30 TheirStack + 42 Tavily free credits, $0.09 OpenAI. (Nooks "4 of 4 direct" was overstated: D-027 grades them 2 implied, 2 set aside.) TheirStack tool slugs now checked against its free catalogue. Still planned: newsrooms, Workday text, background queue, headcount history. [evals/CONNECTORS_REPORT.md](evals/CONNECTORS_REPORT.md) |
| **Evidence quality (D-027)** | Q2, Q3 | A verified quote must also establish its criterion: statement attribution in code, the model's `passage_is` (lowers only), 224 labelled answers, the panel's attribution and last-read date | **Implemented, offline** on `phase-1c/evidence-quality` (2026-12-28, $0). Direct accuracy 35.6% → 69.5% dev, 35.3% → 61.1% heldout; 96% of valid direct answers kept; competitors and adjacent at High/Medium 3 → 0, buyer recall unchanged. **≥90% not met by rules**; next: a ≤$0.10 paid check of the model's field (needs approval). [evals/EVIDENCE_QUALITY_REPORT.md](evals/EVIDENCE_QUALITY_REPORT.md) |
| Phase 2 | Q4 | Buying signals and "Why now": events, 90-day look-back, the four signal states, news, relevance, timing, prioritization, angle | Planned |
| Phase 3 | Q1, Q4 | Signal-first discovery | Planned |
| Phase 4 | Q4 | Continuous monitoring; the tracker moves in | Planned |
| Phase 5 | Q5 | Advanced contact intelligence and outreach drafts | Planned |
| Phase 6 | all | CRM and authorized first-party integrations | Planned |

**Always on, in every phase:**
- **Facts are kept apart from seller assessments.**
  - Every observation carries its source, its evidence (a verified quote or a provider record id), `observed_at`, `last_checked_at`, its verification status and its refresh policy.
  - Fit, relevance, why now and angle are per seller and cite facts.
- **Fit, timing and coverage stay independent.** Fit is a gate.
- **Providers sit behind one interface** ([ARCHITECTURE.md](ARCHITECTURE.md#data-providers-one-contract-replaceable)). A missing key means "not available" and insufficient coverage; it never blocks a phase.
- **The labelled evaluation set grows with each phase:**
  - `backend/evals/data/iteration_e/` holds classes for 213 companies;
  - `evals/live_metrics.py` computes buyer precision, recall within evaluated candidates, competitor and adjacent leakage, qualified buyers per search, evidence quality and coverage, cost per genuinely qualified buyer, and latency.

## Reconciliation with the owner's roadmap (2026-12-27)

| Issue | Where | Resolution |
|---|---|---|
| Q2 was marked "Built", but iteration E measured 5 of 43 returned buyers qualified, 0 of 23 for Different.ai | Blueprint | Status changed to "Built, not yet accurate". The Q2 fix comes before 1a |
| The old Phase 1 bundled the database, the look-back and the four signal states | Roadmap | Split: 1a database and facts, 1c connectors, 2 look-back, events and states |
| "Answers will cite observation ids (Phase 1b)" | Architecture, engine 7 | Moved to 1a. Fit evidence from facts is what recovers the lost buyers |
| The tracker's signal engine "moves in (Phase 1)" | Architecture, engine 8 | Adapters and source discovery move in 1c, and event rules, scoring and routing in 2 |
| Phase 5 "outreach" vs the non-goal "Sending outreach" | Blueprint | Drafts only: the product writes a draft from verified facts; a person edits and sends ([D-016](DECISIONS.md#d-016)) |
| Phase 6 vs the non-goal "First-party data before an authorized integration" | Blueprint | Consistent: Phase 6 is that authorized integration |
| Phases 5 and 6 | Roadmap | Added below |

**Components no document had, now assigned:**
- **Provider contract:** [ARCHITECTURE.md](ARCHITECTURE.md#data-providers-one-contract-replaceable), built in 1a.
- **Company identity resolution:** [ARCHITECTURE.md](ARCHITECTURE.md#company-identity-resolution). The discovery part is in the Q2 fix; the resolver is in 1a.
- **Facts as fit evidence** (technology, size, hiring): [ARCHITECTURE.md](ARCHITECTURE.md#facts-as-qualification-evidence), in the Q2 fix and 1a.
- **A permanent labelled evaluation set and a live runner:** started in this iteration (`evals/live_eval.py`, `evals/live_metrics.py`). Each phase adds its own cases.
- **A background job runner** (work-item queue, claims, caps): designed in ARCHITECTURE (the tracker's pattern). Built in 1c, when facts are fetched after a turn.
- **A signals and coverage UI** (states per signal type, sources checked, staleness): Phase 2.
- **Retention and deletion for people data:** Phase 5, before people are stored beyond a run.
- **Matching against existing customers in a CRM:** Phase 6.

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

## Iteration E: accuracy experiments (done 2026-12-27)
$2.7331 of the $5 iteration budget; $5.4963 of $20 in total. Full results: [evals/ITERATION_E_REPORT.md](evals/ITERATION_E_REPORT.md).
- **E1 (#28 vs #26):**
  - precision at High/Medium went from 2/16 to 1/3;
  - competitors from 5/16 to 1/3;
  - recall from 2/13 to 1/7.
- **E2 models:**
  - the gpt-5.4-mini agent found the most buyers per prospect for about +$0.02 a turn;
  - larger models cost 2–4× more for fewer buyers.
- **E2v, validated on Artly AI and Instawork:**
  - Artly: 3/3 at $0.06 per qualified buyer;
  - Instawork: 1/2.
- **E3 strategies:** recent events returned the most buyers (6/19), but none qualified: the gate blocked them.
- **E4:** not run (no provider keys).
- **E5:** $0.55 per genuinely qualified buyer across iteration E; 0.11 qualified buyers per search.
- **Root cause:** negative verdicts from irrelevant quotes, and facts homepages don't state. Hence the Q2 fix, then Phase 1a.

## Q2 fix: qualification accuracy
Findings: [evals/ITERATION_E_REPORT.md](evals/ITERATION_E_REPORT.md).

**Acceptance criteria:**
- **A negative verdict needs a contradiction.**
  - Segment "outside" stands only with the kind of organisation it is instead and a verified quote about what it is or sells. Otherwise it is "unclear": Needs review, never Low.
  - A criterion "rejected" stands only when the quote states the opposite in plain words (strength direct). Otherwise it is unknown, and the passage is kept as set aside.
  - Tests use the recorded cases: Nasuni, Arctic Wolf, Beamery, Keepit, Signifyd.
- **Competitor check in code.**
  - The ICP step writes the seller's offering terms from the seller's own site. This is seller data, not code.
  - A company whose own "sells" or overlap text matches a term is a competitor, as is one the model judged "same" with a verified quote.
  - A "same" without a match but with a workflow quote goes to Needs review.
  - Tests use the recorded cases: Zoho, SnapChef, Pipedrive (caught); Keepit, Chipotle (not caught).
- **Technology observed as workflow evidence.**
  - The ICP step names the workflow's technology categories.
  - Code detects the signatures on the pages already fetched, using a reference catalogue in `prospect/data/` (D-015).
  - A match counts as workflow evidence, labelled "observed on site" and never "used".
  - It can't make a competitor High or Medium.
- **Discovery identity.**
  - Candidates with placeholder or generic names (e.g. "Company C") are dropped.
  - A candidate is kept only if its site names it.
- **Model:** `AGENT_MODEL` defaults to gpt-5.4-mini (D-014), with its price in `pricing.py`.
- **Industry-agnostic:** no company or industry from these cases appears in `backend/prospect/`. The existing tests are extended.
- **Evaluation:**
  - **Offline:** the replay fixtures and the existing suites pass.
  - **Live (about $1, within the remaining budget, with approval):** Different.ai, Artly AI and Instawork, 2 turns each.
  - **Targets:**
    - buyer precision at High/Medium of 80% or more;
    - competitors under 10% of High/Medium;
    - Different.ai has at least one qualified buyer;
    - recall within candidates above iteration E's 5 of 43;
    - cost per qualified buyer under $0.30;
    - median turn under 75 s.
- **Cost impact:** about +$0.02 a turn (the agent model). The checks are code, and no call is added.
- **Prompt inventory** regenerated.

**Result (2026-12-27):**
- **Targets not met:**
  - precision at High/Medium was 5/8 offline, the same as main;
  - competitors 2/8;
  - Different.ai 0 qualified;
  - $0.463 per qualified buyer;
  - median 78 s.
- **What held:**
  - no research fact counts against a company without a contradiction;
  - Zoho no longer reaches High with category terms;
  - the seven answers are in the Phase 1a shape.
- **Known limitations:**
  - **The agent's offering terms are product phrasing.** They catch 1 of 28 competitors offline (D-021, open).
  - **Needs review is 73% live.**
  - **18 of 22 lost buyers need facts homepages don't state:**
    - hiring (7);
    - size and marketing activity (7);
    - deeper pages (4).

  These go to Phase 1a and 1c. Don't add prompt iterations for them. See [evals/Q2_REPORT.md](evals/Q2_REPORT.md).

## Phase 1a: Company Intelligence Database
**Acceptance criteria:**
- **Tables** `companies`, `company_aliases`, `sources`, `items`, `observations`, `events`, `event_evidence` and `coverage_checks` exist in both dialects.
  - Company facts carry no seller-specific text (a test checks it).
- **Every observation has:**
  - a category (firmographic, headcount, hiring, technology, leadership, funding, expansion, product_launch, business_activity, first_party_usage);
  - a typed value;
  - its source;
  - its evidence: a verified quote, or a provider record id;
  - `observed_at`, `first_seen_at` and `last_checked_at`;
  - a verification status (`verified_quote` or `structured_record`);
  - a refresh policy.

  A stale observation is shown with its date and refreshed before it's used for a new decision.
- **Identity resolution:**
  - the registrable domain is canonical;
  - aliases are recorded;
  - provider records never match on name alone.
- **The provider contract** (`prospect/sources/`): the website is the first provider. A missing key reports "not available", and a test checks it.
- **Website facts** are written during research, with no extra model call:
  - stated employee count and locations (firmographic);
  - technology observed on site;
  - what the company sells.
- **Fit criterion answers can cite an observation id.**
  - A structured observation counts at most as indirect evidence.
  - Seller assessments are stored apart and keyed by company × seller profile version × segment.
- **Reuse:**
  - a second seller researching the same company makes no fetch for facts that are still fresh (a test checks it);
  - research cached before 1a keeps working.
- **Evaluation:**
  - offline: fixtures reproduce the Q2 fix's results;
  - the turn's latency and cost are unchanged (measured).

**Result (2026-12-28):** [evals/PHASE_1A_REPORT.md](evals/PHASE_1A_REPORT.md), [D-022](DECISIONS.md#d-022), [D-023](DECISIONS.md#d-023).
- **Met:**
  - the tables `companies`, `company_aliases`, `identity_matches`, `sources`, `observations` and `coverage_checks` exist in both dialects, with migrations;
  - observations carry every field above, plus history (supersede, close, reappear);
  - identity rules with pending matches;
  - the provider contract with the website provider, and "not available" tested;
  - website facts from deeper pages, with no model call;
  - answers cite observation ids, and structured or technology facts count at most as indirect;
  - reuse with 0 fetches, tested;
  - pre-1a research unchanged, tested.
- **Changed from the criteria:**
  - the canonical id is the host without "www." (D-022);
  - `items`, `events` and `event_evidence` move to Phase 2;
  - seller assessments stay in the research cache and runs, keyed as before, with no `fit_assessments` table yet;
  - verification adds `observed_on_site` for technology.
- **Evaluation:**
  - offline, 122 records: 57 answers from facts, 0 fits changed;
  - the "strong for required" what-if was rejected;
  - 0 paid calls, about 2.5 extra requests per new company, in the background;
  - live latency not measured.
- **Follow-up in 1a scope (small):** choose deeper pages by the criterion's own nouns (menus, venues), for 4 of the diagnostic 22.
- **Follow-up done (2026-12-28):** first-party job boards and the D-024 and TheirStack evaluation ([evals/D024_JOB_BOARDS_REPORT.md](evals/D024_JOB_BOARDS_REPORT.md)).
  - **Boards:** a free provider. 23 of 119 companies have one, but only 4 of 27 buyers.
  - **D-024:** 4 direct answers, 0 buyers recovered, 0 false positives. Kept off.
  - **TheirStack for six venues:** 10 credits. Hourly evidence for 2, all indirect, 0 recovered.
  - **Recommendation:** Phase 1b next. The hiring connectors in 1c stay where they are.

## Phase 1b: "Why this company?"
**Acceptance criteria:**
- **Each prospect gets:**
  - a 2–3 sentence reasoning, written in the existing research call (no extra call) and citing stored facts and verified quotes;
  - the supporting evidence;
  - a use case, labelled inferred;
  - a buyer role, labelled inferred, verified when a person is found;
  - missing information.
- **Text that states a number, budget, team size or intent not in the facts is dropped** (code-checked).
- **Earlier research** keeps its data. Its reasoning is assembled from stored quotes, with no re-research.
- **UI:** a "Why this company" column in the table; the full reasoning in the company panel.

## Phase 1c: data connectors and coverage expansion
**Acceptance criteria:**
- **First, structured job boards** (Phase 1a's diagnosis: 13 of the 22 lost buyers need hiring facts or posting text, [evals/PHASE_1A_REPORT.md](evals/PHASE_1A_REPORT.md)):
  - the tracker's adapters (Greenhouse, Lever, Ashby), feeds, sitemaps and source discovery move into `prospect/sources/` behind the provider contract, with their contract tests and fixtures, as `structured_record` observations;
  - add Workday, detected on 8 of 120 companies, and follow careers links that leave the company's site;
  - read the full text of each posting, so a posting that requires a tool counts as adoption.

  The tracker repository is unchanged.
- **Provider design and the first TheirStack test:** [PROVIDERS.md](PROVIDERS.md), [evals/THEIRSTACK_NOOKS.md](evals/THEIRSTACK_NOOKS.md). Free job boards come first, and TheirStack runs only for what they leave open, within credit caps (D-024 proposed).
- **Free methods are added in the order of measured coverage** (D-010):
  - newsroom pages, with dated items;
  - confirmation of guessed boards;
  - careers-page JSON-LD.
- **Fetching runs as queued background work** (a work-item queue with claims and caps), after the turn. The turn's latency is unchanged (measured).
- **Paid providers** (TheirStack, PredictLeads, Tavily, Coresignal):
  - each is an adapter plus a registry entry, used only when its key exists;
  - each is measured with `evals/signal_methods.py` on the verified buyers, by buyer type, with cost per covered company, before it is turned on;
  - no subscription without the owner's approval.
- **Headcount history** comes from providers that offer it, as dated headcount observations. Without one, it shows "insufficient coverage".
- **Coverage** is reported per company and category (`coverage_checks`). The free-method target for hospitality and venue buyers is set from E4's measurement.

- **Brought forward (2026-12-28), the owner's request:** first-party boards, TheirStack and Tavily in the research workflow ([D-026](DECISIONS.md#d-026), [evals/CONNECTORS_REPORT.md](evals/CONNECTORS_REPORT.md)).
  - **Done:**
    - routing per open criterion, first-party first;
    - owner-only paid lookups (`PAID_LOOKUPS`, default `on_demand`);
    - monthly and per-company caps with a ledger;
    - Tavily results as leads, verified on the page;
    - TheirStack records as supporting evidence;
    - stored, deduplicated observations with history;
    - Research deeper, and the company panel (why, evidence with its source and date, missing information, company intelligence).
  - **Measured:** Nooks 4 of 4 direct. Lost buyers: 2 of 22 recovered (both by own-site search), 0 false positives in 10 controls.
  - **Cost:** 30 TheirStack and 42 Tavily free credits, $0.09 OpenAI.
  - **Since then:**
    - page quotes get a statement check (D-027, [evals/EVIDENCE_QUALITY_REPORT.md](evals/EVIDENCE_QUALITY_REPORT.md));
    - TheirStack tool slugs are checked against its free catalogue (`prospect/data/theirstack_slugs.json`), so one unknown slug no longer fails the whole request with `HTTP 422`. Technographics stay unmeasured until a live check is approved.
  - **Open:** the remaining 1c items above (Workday text, newsrooms, background queue, headcount history).

## Phase 2: buying signals and "Why now"
**Acceptance criteria:**
- **Events** are clustered from observations, with a verified quote or record, and an event date:
  - posting opened;
  - leadership hire;
  - funding;
  - expansion;
  - launch;
  - technology adopted.
- **A 90-day look-back** runs for High and Medium companies after fit research, as background work, with no model calls for free sources.
  - Snapshot items are stored as baseline, so later monitoring doesn't re-alert (a test checks it).
- **Signal states:** every company shows one state per signal type and overall (not researched, insufficient coverage, no signals found, signals found), with the sources checked.
- **News search:** one capped search per qualified company, with OpenAI web search or Tavily chosen by measured cost and coverage.
- **Relevance and timing:**
  - relevance is graded by a model, labelled inferred;
  - the timing score comes from the tracker's rules.
- **Prioritization:** fit tier, then signal state, timing score and fit score.
  - Low never ranks.
  - Needs review gets no angle.
  - The order doesn't change when signals are missing.
- **"Why now" and the angle** use only observed events plus the company's workflow evidence.
- **UI:** signal states and coverage, with each source's last checked date.
- **Live evaluation** within an approved budget: the share of qualified prospects with a verified, dated, relevant signal, and the false-signal rate.

### Phase 2 implementation plan (2026-12-28)
The direction is [PRODUCT_BLUEPRINT.md](PRODUCT_BLUEPRINT.md) and [ARCHITECTURE.md](ARCHITECTURE.md#look-back-for-newly-discovered-prospects) (engine 8, Buying Signal Engine).
- **What it reuses:** the connectors' retrieval order and caps (D-026), and attribution (D-027).
- **No prompt experimentation:** rules first. The model only extracts, with a verified quote and a date, and writes from cited events.
- **Prerequisite:** D-027 merged, and its paid check passed (≥90% direct accuracy on heldout). Signal quotes go through the same attribution.

| Step | Scope | Modules (moved from the tracker where named) | Done when |
|---|---|---|---|
| **2a. Events and the look-back** | `events` (company-level: type, `occurred_at`, `observed_at`, `observed_via`, source kind and URL, quote or record id, observation ids, fingerprint, `is_baseline`) and `signal_assessments` (per seller). Additive migrations only. `lookback.snapshot(company, window_days=90)` | `prospect/signals/` (`events.py`, `diff.py`) | Upgrade test keeps all rows. A snapshot stored as baseline creates no duplicate alerts on the next run (test) |
| **2b. Hiring activity and changes** | A posting opened in the window becomes `role_opened`, dated by the board's first-published date. A change needs history: open roles per function against an earlier snapshot, or a provider's monthly job counts. Otherwise "insufficient coverage", never a surge from one snapshot | `hiring.py`, `coverage.py` | Fixture boards give dated events. Undated postings stay observations |
| **2c. Leadership appointments** | Leadership postings (tracker rule), and newsroom or press items with a verified quote that names a person and a new title | `hiring.py`, newsroom reader (1c) | The appointment must be the company's own. A customer's or vendor's appointment is set aside (D-027) |
| **2d. Funding and expansion** | First-party newsroom items, provider funding records (structured, supporting), and a capped news search for what stays open, owner only (D-026) | `launch.py`, `sources/tavily.py`, `sources/theirstack.py` | Every event has a date in the window and a verified quote or a record id. Older items are rejected |
| **2e. Technology changes** | First seen and last seen dates for a tool, from provider technographics and website technology across snapshots. A posting that requires a new tool is an adoption indicator, never proof | `technology.py`, `sources/theirstack.py` | A change needs two dated observations. A single mention is not adoption (D-024) |
| **2f. Grading** | Each event is graded on its own, in deterministic code. Relevance is per seller: event type and function mapped to the seller's ICP workflow criteria, with a model grade only for ambiguous cases, labelled inferred. Recency: 7, 14, 30 and 90 days. Credibility: a first-party verified quote, then a structured record, then a verified third-party page. Unverified items are dropped | `relevance.py`, `scoring.py`, `decisions.py` | Signal states are not researched, insufficient coverage, no signals found and signals found, per type and overall, with the sources checked |
| **2g. Independent assessments and order** | Fit (the existing gate), timing and coverage are reported separately, never summed. The order: fit tier, then signal state, timing, fit score. Low never ranks. Missing signals never change the order | `routing.py` | A test shows the same order with and without signals for companies that have none |
| **2h. Why now and outreach** | "Why now" and a recommended angle are built only from the top cited events plus the company's verified fit evidence. Each sentence cites an event id or fact id, and code checks the citations. Needs review gets no angle. Inferred intent is labelled, never stated as fact | `explanation.py` | Every recommendation sentence resolves to a cited event or fact (test) |
| **2i. UI** | A "Why now" section in the company panel: signal state per type, events with date, source and credibility, each source's last checked date, and "No signals in 90 days (sources checked: …)" versus "insufficient coverage". The minimalist style and Research deeper stay | `company-panel.tsx` | Browser suite covers each state |
| **2j. Evaluation** | Offline first: labelled first-party pages and boards with known events (dev and heldout by company). Metrics: event attribution accuracy (≥90%), date accuracy, false-signal rate, coverage per type, share of qualified prospects with a verified, dated, relevant signal, cost and latency per company. A live check only with an approved budget (proposed: ≤$1 OpenAI, ≤30 TheirStack and ≤30 Tavily free credits) | `evals/signal_eval.py` | Before and after table, sample sizes and limitations, in `evals/PHASE_2_REPORT.md` |

PRs: 2a–2b, then 2c–2d, then 2e–2f, then 2g–2i, each with its tests and offline evaluation. 2j's live check comes last, after approval.

## Phase 3: signal-first discovery
**Acceptance criteria:**
- **Each segment has a signal plan:** the events that suggest the workflow's need, with search phrases and whether we can detect them.
- **Flow:** event search over a date window, then candidates carrying their event, then fit research (the gate), then prioritization. The event is stored, so it isn't researched again.
- **Measured against company-first** on:
  - qualified buyers per search;
  - cost per genuinely qualified buyer;
  - buyer precision.

## Phase 4: continuous monitoring
**Acceptance criteria:**
- **Watchlists from the results** ("Monitor these").
- **The tracker's daily pipeline** (diff, claims, drains, cron) runs on the platform's tables, with refresh policies and a digest.
- **The tracker's data is migrated,** and its separate deployment is retired with the owner's approval.

## Phase 5: advanced contact intelligence and outreach drafts
**Acceptance criteria:**
- **The buyer role** comes from the segment and the company's facts (who owns the workflow).
- **People:**
  - a named person only from a page or provider record that shows them, with its source and date;
  - emails only as published or verified by a provider;
  - never constructed.
- **Retention and deletion rules for people data** are written and enforced before people are stored beyond a run.
- **Outreach drafts** cite only verified facts, events and quotes.
  - The product never sends (D-016): a person edits and sends.
  - A draft that claims intent, budget or pain not in the facts is rejected in code.

## Phase 6: CRM and authorized first-party integrations
**Acceptance criteria:**
- **CRM connectors** are authorized by the owner, with OAuth and least privilege:
  - existing customers and open deals come in to exclude and match;
  - qualified prospects go out only when the user asks.
- **First-party product usage** is the only source for the technology level "used" and for `first_party_usage` observations, through the provider contract.
- **Every connector** has its terms, retention and deletion recorded, and can be disconnected.

## Known limitations carried forward
- **Q2 isn't yet accurate.** In iteration E, 5 of 43 returned buyers were qualified, 0 for Different.ai; precision was 5 of 8. The Q2 fix is next.
- **Free sources cover B2B software buyers, not hospitality and venue buyers.**
  - With all free methods, 3 of Different.ai's 13 buyers have insufficient coverage. For Artly and Instawork it's 20 of 23.
  - Paid sources wait for keys (E4).
- **Tracker:** an ICP score without a fit label isn't a qualification, so imported accounts with only a score are capped at This week until their fit is set (PR #6, open).
- **Funding** has no free source: SEC Form D needs a project contact email.
- **Live samples are small:** 24 turns in iteration E. Targets count as met only across sellers.
