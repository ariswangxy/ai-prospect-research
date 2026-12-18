# GTM agent enhancement plan

How the single research agent gets from "a list of look-alike companies" to "prospects worth contacting, and why". Each phase keeps the architecture as it is: one agent, the seven tools (`read_website`, `save_seller`, `set_target`, `discover_companies`, `research_companies`, `find_contacts`, `query_results`), the policy layer, the budget limits and the current UI. Each phase changes instructions, schemas and code only where it must.

**Status:** Phase 0 done · Phase 1 done (offline, review findings fixed; live check pending) · Phase 2 done (offline) · Performance pass done (offline; progressive results in review) · Discovery yield done · Evidence collection done (offline) · Qualification scoring and evidence assessment merged · Phases 3–6 not started

| Phase | Goal | Status |
|---|---|---|
| 0 | Audit agent quality, from the StepFun test | ✅ Completed |
| 1 | Comprehensive seller research | ✅ Implemented and tested offline, review findings fixed; live check pending |
| 2 | Distinct customer segments (multiple ICPs) | ✅ Implemented and tested offline |
| 2b | Performance: under 60 s and $0.10 per standard research request; progressive results | ✅ Implemented and tested offline; second round (progressive results) in review; live measurement pending |
| 2c, 2d | Discovery yield; ten companies per segment | ✅ Implemented and tested offline |
| 2e | Evidence collection: pages chosen for the criteria, page cache, targeted follow-up (qualification PR 1) | ✅ Implemented and tested offline |
| 2f | Qualification quality: required vs. signal, need vs. fit, evidence strength, scoring and explanations (qualification PRs 2 and 3) | ✅ Implemented, tested offline and merged |
| 3 | Fit vs. intent scoring, with evidence-backed signals | ⏳ Not started |
| 4 | Commercial relevance: exclude existing customers, partners and unreachable giants | ⏳ Not started |
| 5 | Diagnosis-driven refinement within budget | ⏳ Not started |
| 6 | "Why contact" explanations | ⏳ Not started |

Rules for every phase:
- Never fabricate company information, buying intent, evidence, people or email addresses.
- Keep verified facts apart from inferences.
- Don't hardcode companies or industries.
- No paid API calls, commits, pushes or deploys without the user's approval.

---

## Phase 0: Agent-quality audit ✅ Completed

**What happened.** For "I work at StepFun. Find me potential customers.", the agent returned Samsung (100), Motorola (60) and HONOR (60).

**Root causes found:**
1. **The seller was misread.** StepFun's homepage is JavaScript-only, so the agent fell back to news search results that frame StepFun as a supplier to phone and car makers. It never found the product sites that describe its model API, speech models, coding agent and plans. The flat `save_seller` schema (a summary plus a list of facts) had nowhere to record offerings, business model or customers, so the summary narrowed everything after it.
2. **The criteria restated the segment** ("smartphone brand" 60 plus "AI integration" 40), so any phone maker scored High.
3. **Famous brands came first in discovery.** Nothing weighed whether a company could realistically become a customer.
4. **An existing partner wasn't excluded.** HONOR was in the seller's own facts.
5. **Discovery's evidence was thrown away.** There were no buying signals, and there was no distinction between fit and intent.
6. **Nothing was refined** when no company scored High.

**Changes proposed:** A–F, which became Phases 1–6 below.

---

## Phase 1: Comprehensive seller research ✅ Implemented (offline)

### Requirements
- Identify the seller's:
  - distinct products and services;
  - capabilities and use cases;
  - business models and how it charges;
  - value propositions;
  - verified existing customers and partners;
  - geographic markets and languages;
  - potential commercial applications.
- Keep verified company facts clearly apart from inferred commercial opportunities.
- Keep each fact's source URL and supporting quote.
- Don't let a marketing headline or a news story narrow the profile.
- Generic: nothing specific to one company or industry.

### Acceptance criteria

| # | Criterion | Result |
|---|---|---|
| 1.1 | A thin (JavaScript-only) homepage leads to the organisation's same-name product sites, not straight to web search | ✅ `test_a_thin_homepage_leads_to_the_same_name_product_site` |
| 1.2 | It falls back to web search only when no same-name site is readable | ✅ `test_with_no_readable_same_name_site_it_still_points_to_web_search` |
| 1.3 | Pages about the offering (products, pricing, docs, customers) are listed first | ✅ `test_pages_about_the_offering_are_listed_first` |
| 1.4 | Same-name sites never name another organisation, and the policy still blocks prospects' sites | ✅ `test_same_name_sites_never_name_another_organisation`, `test_the_policy_lets_the_agent_read_the_sellers_same_name_sites` |
| 1.4a | A site on a hosting service (`acme.github.io`) never leads to the hosting company's sites | ✅ `test_a_subdomain_is_the_owners_but_a_hosting_services_customers_are_separate`, `test_a_thin_site_on_a_hosting_service_never_leads_to_the_hosting_company` |
| 1.4b | A same-name site with another ending (`acme.ai` for `acme.com`) is used only when a site already shown to be the seller's links or redirects to it | ✅ `test_a_same_name_site_with_another_ending_counts_only_when_the_owners_site_links_to_it` |
| 1.4c | A redirect to a site with another name (an acquirer, a parking page) is refused, for sites and single pages | ✅ `test_a_redirect_to_another_organisation_is_refused` |
| 1.4d | Checking which same-name sites exist takes 3 seconds at most | ✅ `test_checking_which_same_name_sites_exist_is_time_limited` |
| 1.5 | The profile records facts in 8 categories, each with a source; a fact is verified only if its quote is on a page that was read on the seller's own site | ✅ `test_facts_from_pages_are_verified_and_search_results_are_not`, `test_a_quote_not_on_the_page_or_a_source_never_seen_is_not_evidence`, `test_quotes_verify_only_on_the_sellers_own_sites` |
| 1.6 | Opportunities are labelled as inferred and must build on saved facts | ✅ `test_opportunities_are_inferences_built_on_saved_facts` |
| 1.7 | A repeat save for the same seller adds to the profile without duplicates; a different seller starts a new profile | ✅ `test_saving_the_seller_again_adds_to_the_profile`, `test_a_different_seller_starts_a_new_profile` |
| 1.8 | Missing categories are reported, so the agent can fill them from pages and never from memory | ✅ `test_gaps_are_reported_so_the_agent_can_fill_them` |
| 1.9 | **StepFun offline case:** the profile can capture its model API, speech, multimodal, coding and embedded (vehicle and IoT) applications, all verified from its own pages | ✅ `test_the_profile_covers_every_offering_the_pages_show` |
| 1.10 | Later turns see the profile grouped by category, with opportunities marked as inferred | ✅ `test_the_briefing_groups_facts_and_marks_opportunities_as_inferred` |
| 1.11 | No company or industry is hardcoded in `prospect/` | ✅ `test_no_company_or_industry_is_hardcoded` |
| 1.12 | Live: a real model, given "I work at StepFun…", builds a broad profile | ⏳ Approved: one `stepfun` run, capped at $0.20 (`AGENT_MAX_TURN_USD`). Checks are in `evals/agent_evals.py` (`seller_checks`). Not run yet: the machine with the review fixes has no API key |

### Implementation
- **`backend/prospect/website.py`:**
  - When a site has less than 400 characters of text, `read_website` tries up to 3 same-name hosts that exist in DNS: `platform.`, `developers.`, `developer.`, `docs.`, `open.` and `app.` subdomains, then the same name with `.ai`, `.com`, `.io` or `.co`.
  - It returns the first readable one, with a note, plus `related_sites` for the others.
  - Whose site it is: a subdomain belongs to the owner of its registered site, but a hosting service's customers (`acme.github.io`) are separate, and a subdomain or hosting customer gets no same-name sites. Another ending (`acme.ai`) is read only when a site already shown to be the owner's links or redirects to it.
  - Existence checks run together, 3 seconds at most.
  - A redirect to a site with another name is refused. Same-organisation redirects (e.g. `x.ai` → `platform.x.ai`) are cached under both names, so quotes verify either way.
  - It reports the same-name sites each read links or redirects to (`owner_links`, kept in the session, not shown to the model).
  - `other_pages` are ranked: offering pages first; blog, legal and sign-in pages last.
- **`backend/prospect/toolkit.py`:**
  - `save_seller` takes:
    - categorised `facts`: `category`, `text`, `offering`, `source_url` and `quote`;
    - separate `opportunities`: `application`, `rationale` and `based_on`.
  - A quote is verified only on the seller's own sites: its website, and same-name sites one of them links or redirects to (`owned_sites`). Quotes from other sites are kept as unverified, and the tool says why (`not_verified`).
  - Facts keep their verified quote. Facts are capped at 40 and opportunities at 8.
  - Saving the same seller again merges the profile.
  - It returns `offerings`, `coverage`, `gaps` and a `next` hint.
  - `ToolContext.resolve` is new (DNS check, injectable).
- **`backend/prospect/research_agent.py`:**
  - Step 1 of the instructions now asks for research of the whole company:
    - follow same-name sites and offering pages;
    - record every product, how it charges, and its customers, partners and markets;
    - don't let a headline narrow the profile;
    - keep opportunities as separate inferences;
    - fill gaps from pages, never from memory.
  - `seller_brief()` groups facts by category for later turns.
- **Unchanged:** `set_target`, scoring, discovery, contacts, the policy, budgets and the UI.

### Known limitations
- Reading still needs server-rendered HTML. A seller whose product sites are also JavaScript-only falls back to web search, whose facts stay unverified.
- Seller website trust: the `website` given to `save_seller` is taken as the seller's own when the user named the company or the site, as before. Only the same-name sites found from it need links.
- A seller whose site links to none of its other-ending sites (and doesn't redirect to them) gets those quotes unverified.
- Same-name guessing covers common patterns only. A product site under a different brand name (e.g. `acme.com` → `acmecloud.io`) is found only through web search or a link.
- The agent still decides how many pages to read (`AGENT_MAX_SITE_READS` = 5 per turn). A large catalogue may be only partly covered, and the reported gaps say so.
- Customers and partners usually come from news or case studies, so they are often unverified search-result facts. They are labelled that way.
- Whether a real model fills every category is unmeasured until the live evaluation (1.12).

---

## Phase 2: Distinct customer segments (multiple ICPs) ✅ Implemented (offline)

### Requirements
- From the seller profile, propose 2–3 distinct segments, each tied to a specific offering and need. Don't merge industries into one segment.
- Each segment has its own criteria and its own results table. The user can switch between them in the existing UI.

### Acceptance criteria

| # | Criterion | Result |
|---|---|---|
| 2.1 | For a multi-product seller (StepFun profile), the segments differ in kind of organisation and in the offering they would buy | ✅ `test_a_multi_product_seller_gets_segments_that_differ_in_kind_and_offering`, `test_segments_must_not_buy_the_same_offering_or_be_the_same_kind` |
| 2.2 | Each segment names an offering from the seller profile, and the need it meets | ✅ `test_each_segment_names_an_offering_the_seller_profile_has` |
| 2.3 | No criterion merely restates the segment (the Phase 0 "smartphone brand" case is refused) | ✅ `test_no_criterion_may_merely_restate_its_segment` |
| 2.4 | Each segment fills its own results table; a company found for one isn't found again for another | ✅ `test_each_segment_fills_its_own_results_table`, `test_a_company_already_found_for_one_segment_is_not_found_again_for_another` |
| 2.5 | Setting the same segments again keeps their tables; changed criteria start a new one for that segment only | ✅ `test_setting_the_same_segments_again_keeps_their_tables` |
| 2.6 | The user switches segments in the UI, for free, and the choice survives a reload | ✅ `test_the_user_switches_segments_for_free`, e2e `each_customer_segment_has_its_own_table` |
| 2.7 | Budget: discovery for extra segments stays within the turn's discoveries, the turn budget and the daily cap | ✅ `test_discovery_for_extra_segments_counts_toward_the_turns_discoveries`, `test_discovery_for_another_segment_stops_at_the_turn_budget`, `test_discovery_for_another_segment_stops_at_the_daily_cap` |
| 2.8 | One segment still works as before (a single-offering seller, or one kind asked for) | ✅ `test_one_segment_still_works_as_before`, all earlier agent tests |
| 2.9 | Works with gpt-6.2-sol as `AGENT_MODEL` (production): every tool schema, nested segments included, meets strict function calling; a Sol turn fills two segments' tables, sends no temperature, and keeps extraction on `OPENAI_MODEL` | ✅ `test_every_tool_schema_meets_strict_function_calling`, `test_sol_runs_a_turn_across_two_segments` (offline, faked model) |
| 2.10 | Live: a real model proposes distinct segments for StepFun | ⏳ Not run (no paid calls yet) |

### Implementation
- **`backend/prospect/toolkit.py`:**
  - `set_target` takes the first segment's fields plus `offering`, `need` and `other_segments` (up to 2 more, same fields).
  - It refuses the call when a criterion's words are all the segment's words (`restates`), when an offering isn't in the seller profile, or when two segments are the same kind or buy the same offering. With several segments, each must name its offering.
  - `discover_companies` and `research_companies` take `segment` (a name). A new results table belongs to the segment in use.
- **`backend/prospect/state.py`:**
  - The session keeps `segments` (each: target, icp, run_id, buyer_roles) and `segment` (the index in use).
  - The top-level `target`, `icp`, `run_id` and `buyer_roles` mirror the segment in use, so discovery, research, contacts, criteria editing and the stream work unchanged. `save()` writes them back.
- **`backend/prospect/policy.py`:** refuses an unknown segment name before anything is charged, and more than 3 segments. The caps are unchanged and shared by all segments in a turn (2 discoveries, 6 companies, $0.20, the daily cap).
- **`backend/prospect/research_agent.py`:** step 2 asks for 2–3 distinct segments when the seller has several offerings, never merged industries, and criteria that don't restate the segment. Later turns see every segment with its offering, criteria and table size.
- **`backend/api.py`:** `POST /api/sessions/{id}/segment` switches the segment in use (free, no AI).
- **Frontend:** a row of segment tabs above the Prospects table (segment, offering, "not searched"). A segment not searched yet shows its criteria and asks the user to have the agent search it.

### Known limitations
- The restatement check is by words, so a criterion that restates the segment in other words ("Phone maker" for "smartphone brands") gets through. An AI check would cost a call per target.
- "Never merge industries" is in the instructions only. A segment named "banks and insurers" isn't refused by code, because "and" also appears in single kinds ("research and development labs").
- Within one message, only the first segment is searched unless the user asks for more (Phase 2b); the others are offered.
- With gpt-6.2-sol, a research turn is estimated at $0.08–0.25 against the $0.20 turn budget (`docs/PRODUCTION_READINESS.md`), so a second segment will rarely be searched in the same message. The user can ask for it in the next one.

---

## Phase 2b: Performance ✅ Implemented (offline)

The audited StepFun run took 21 counted AI calls (6 enrichment calls weren't counted), 3 web searches, $0.1749 and 102 s for 2 segments. Target: under 60 s and under $0.10 per standard research request, with the same prospect quality, the hybrid models (gpt-6.2-sol orchestrates, gpt-4.1-mini extracts, Python scores) and no change to the limits.

### Acceptance criteria

| # | Criterion | Result |
|---|---|---|
| P.1 | Every AI call is logged with its actual model, tool, stage, input, cached, output and reasoning tokens, cost and latency; the turn's call counter counts every call | ✅ `test_every_model_call_is_logged_with_its_model_stage_tokens_and_time` |
| P.2 | Tool latency is split into model time and the rest (fetching, scoring) | ✅ `test_tool_time_is_split_into_model_time_and_the_rest` |
| P.3 | Up to 3 segments are proposed; only the first is researched unless the user asks for more (all, both, the second, or by name); the others stay as tabs, ready to search | ✅ `test_only_the_first_segment_is_researched_unless_the_user_asks`, `test_asking_for_more_segments_allows_them`, `test_what_counts_as_asking_for_a_segment` |
| P.4 | Discovery finds, confirms and researches in one tool call, and reserves enough budget for the research | ✅ `test_discovery_finds_confirms_and_researches_in_one_call`, `test_discovery_reserves_enough_to_research_what_it_finds` |
| P.5 | Candidate homepages are fetched at once; one look-alike check covers them all; the search's order is kept | ✅ `test_candidate_homepages_are_fetched_at_once`, `test_one_look_alike_check_covers_every_candidate` |
| P.6 | Independent read-only tool calls run at once, reads of one site one at a time; paid and stateful tools run alone, in order; budget checks are atomic | ✅ `test_independent_reads_run_together_and_reads_of_one_site_wait`, `test_paid_and_stateful_tools_never_run_together`, `test_budget_checks_are_atomic_under_concurrency` |
| P.7 | Page text leaves the conversation once the seller is saved (addresses and titles stay; the saved quotes are the evidence); the seller isn't saved twice without new reading | ✅ `test_page_text_leaves_the_conversation_once_the_seller_is_saved`, `test_the_seller_is_saved_again_only_after_reading_more` |
| P.8 | Reasoning effort `low` goes to reasoning models only | ✅ `test_reasoning_effort_goes_only_to_reasoning_models`, `test_sol_turns_send_the_reasoning_effort` |
| P.9 | A verified seller profile is reused for 7 days by sessions that name the company; an explicit refresh researches it again; only verified public facts are stored | ✅ `test_a_later_session_reuses_the_profile_without_reading_the_site`, `test_the_cache_expires_after_seven_days`, `test_an_explicit_refresh_researches_the_seller_again`, `test_only_verified_public_facts_are_cached`, `test_a_different_company_is_not_handed_the_cached_profile` |
| P.10 | Live: a standard StepFun request under 60 s and $0.10, with prospects as good as before | ⏳ Not measured (needs approval for paid calls). The turn log (`prospect.turns`) gives the breakdown |

### Implementation
- **Observability (`prospect/telemetry.py`):** `Traced` wraps the OpenAI client for the agent and for each tool call, and records every call into the turn's `CallLog`. The summary (by stage, model and tool, plus each tool's model and other time) is kept in the session's `turn_logs` (last 5, internal) and logged as one JSON line on the `prospect.turns` logger. Research now adds its whole usage to the turn, not just its cost.
- **One segment, one call (`toolkit.py`, `policy.py`):**
  - `discover_companies` researches what it confirms (`_research_queued`, shared with `research_companies`, which now handles the user's websites and leftovers). This saves one agent call per search.
  - The policy refuses discovery or research of a second segment in a message unless the latest message asks for it (`asks_for_segment`).
  - The discovery reserve now includes one researched company.
- **Parallel work (`discovery.py`, `research_agent.py`):**
  - `confirm_candidates` checks candidates in waves of a few more than are still needed. A wave's homepages are fetched at once, one request per site. One `_Kinds` call checks the whole wave for look-alikes, replacing one call per candidate.
  - The agent's read-only calls from one response (`read_website`, `query_results`) run at once, with reads of the same site in one lane. Each call is still checked in order under the policy's lock first.
- **Fewer tokens:**
  - After a successful `save_seller`, earlier `read_website` outputs are cut to their addresses and titles.
  - A second save needs new reading first.
  - Quotes are asked to be at most 20 words.
  - `AGENT_REASONING_EFFORT` (default `low`) is sent to reasoning models.
  - The instructions ask for the seller's page reads in one step, and for one save.
- **Seller cache (`prospect/seller_cache.py`):**
  - A save with verified facts stores the company, website and verified facts by site (`seller:<root>`), with a name index.
  - A later session that names the company or website, and has no seller yet, gets the profile offered in its briefing. Naming it in `set_target` takes it, with no extra tool call.
  - "Refresh/re-research … profile/site/company" skips the cache and clears the session's seller.

- **No search left (visitors):** at the start of a visitor's turn the policy checks, without using one, whether a free search is left today (`limits.has_left`).
  - If none is left, the agent is offered only `query_results`: no web search, no seller research, no target, no paid tool and no grace steps. A note tells it to answer from what's known.
  - A research request then costs one short call, where it used to research the seller (about $0.08 in the case seen) before the search was refused.
  - Questions about existing results, greetings and owners with `LIVE_ACCESS_CODE` are unaffected, and the $0.05 / $0.20 budgets are unchanged (`tests/test_no_search_left.py`).

### Estimated effect (offline; to confirm live)
These are estimates from the audit's token sizes and Sol's prices, not measurements.
- **New seller, one segment:** about 6 Sol calls instead of about 10. The calls: read, more pages together, save, set_target, discover-and-research, reply. Estimated $0.10–0.14 and 40–60 s.
- **Known seller (cache) or a follow-up message:** about 3 Sol calls. Estimated $0.05–0.08 and 20–35 s.
- **Per-search costs:** discovery's mini search is about $0.027 and research about $0.003 per company. Candidate checks drop from 5–10 s to about 2 s.

### Known limitations
- **The $0.10 target may be missed on a new seller.** Seller research is the costliest part, and it stays on gpt-6.2-sol by design. Moving the profile extraction to gpt-4.1-mini would change the hybrid split, so it needs the user's decision.
- **Reasoning effort `low` hasn't been checked live.** It is set by an environment variable, so it can be changed without a deploy.
- **Asking for a segment is detected by words** ("all", "both", "the second", or the segment's own words). Other phrasings fall back to one segment, and the reply offers the rest.
- **The cache is keyed by site.** A company that changes its domain is researched again. A profile cached before the site changed is reused until it is 7 days old, unless the user asks for a refresh.

### Second round: progressive results (performance PR, in review)

**Goal:** results the user sees sooner, from the latency audit of 2026-12-18 (recommendations 0, 1, 2, 3, 5 and 6). Targets: first company visible within 10 s, first scored within 15 s, 10 companies within 30 s. Models, evidence standards, quote verification, scoring, the 10-company target, the $0.20 per-turn and $2 daily limits and robots.txt compliance are unchanged. Recommendations 4, 7, 8 and 9 are not in this round.

#### What the audit found
- **No milestones were recorded.** The turn log had totals per call and tool, but not when the first company appeared, was scored, or when all 10 were done.
- **Research ran 4 companies at a time**, so 10 took three rounds, though each company is its own website.
- **A follow-up hid the first score.** A company was marked done only after its follow-up, 3–6 s later.
- **The criteria showed only at the end of the turn.** The stream sent the session state once, after the reply.
- **One slow candidate could hold a wave of checks** for up to about 40 s (timeouts on robots.txt and the homepage, bare and www).
- **Homepages and robots.txt were fetched twice**, once to verify a candidate and again to research it.
- **Second-search companies waited** for the slowest company of the first batch.

#### Implementation
- **Milestones (`telemetry.py`, `api.py`):** `CallLog.mark` and `CallLog.company` record seconds from when the server received the message. Recorded: first progress, seller saved, criteria ready, search started, candidates found, first company visible, research started, each company's stages (visible, scraping, extracting, scored, refining, final) and the reply. Derived: first scored, all scored, first final, all done, companies researched and how many were refined. They go to the turn log, the session's `turn_logs` and the stream's `done` event.
- **Segments and criteria at once (`toolkit.py`, `api.py`):** `ToolContext.publish` sends a `state` event when the seller is saved, the segments and criteria are set, a segment is switched to, or its table is created. The results pane shows the segment and its criteria above the progress steps while the search runs, and the segment tabs appear.
- **Concurrent research (`config.PARALLEL_RESEARCH`):** up to 10 companies at once, bounded at 16. Budget holds are unchanged: each company's worst-case cost is still held before it starts. Contact search keeps 4 at a time (`PARALLEL_COMPANIES`). A second search's companies start as soon as they are confirmed, in their own batch. Each batch claims its companies, so none is researched twice, and the run is done only when every batch is.
- **Preliminary scores (`research.py`):** when a follow-up is granted, the first answers are stored as done with `refining: true` before its pages are read. The table shows the fit with a spinner ("Preliminary: still collecting evidence"); the company panel says which criteria it is still reading pages for. The final answers clear the flag; only they are cached. A turn cut off mid-follow-up keeps the preliminary answers.
- **Slow candidate sites (`discovery.confirm_candidates`):** each check has a deadline (`CONFIRM_WAVE_SECONDS`, 6 s). A site past its deadline gives up its place in the wave; it is decided when it answers, or listed as not needed if enough companies checked out meanwhile. The search's order is kept within each decision.
- **Fetches reused (`scraper.py`, `evidence.py`, `discovery.py`):** verification keeps the homepage it read as a record (`verified:<domain>`, not a site record, so `read_website` never sees a homepage-only site). Research starts from it and reads only the pages the criteria call for; a retry reads everything again. Fetchers of one site share its robots.txt (re-read after 15 minutes) and the time of its last request, so the site's delay now holds across verification, research and follow-ups.

#### Measured
Offline (mock backend, 3 companies, fake model calls of 0.6–2.4 s): criteria ready at 1.9 s, first company visible at 3.1 s, first scored at 4.4 s (the preliminary score of a company whose follow-up ran until 6.8 s), reply at 7.4 s.

Real websites, no model calls (12 sites fetched in parallel, the production fetch code, one sample each):

| | Before | After |
|---|---|---|
| Page collection per company, median | 4.1 s | 2.6 s |
| Site with a 10 s crawl delay | 31 s | 20 s |
| All 12 sites, wall time | 32.7 s | 22.0 s |

#### Estimated effect (to confirm live)
- **10 companies:** one round of about 7–12 s after they are confirmed, instead of three rounds (about 20–45 s). A site with a long crawl delay still takes its own time, but holds only its row.
- **First scored company:** 3–8 s earlier when its follow-up runs.
- **Criteria:** visible about 20–40 s before the reply on a new seller.
- **The 10 s and 15 s targets** still need the search and two agent calls first: about 18–35 s to the first company for a known seller. Recommendations 4, 8 and 9 address that.

#### Tests
- `tests/test_progressive_results.py`: milestones and their order; state published at once and streamed before the reply; 10 at once and the bound; a slow first-batch site not holding the retry's companies, each company researched once; preliminary score during a follow-up, none without one, kept when cut off; slow candidates not holding a wave and still decided when needed; homepage and robots.txt fetched once; a retry reading again; shared robots.txt and delay across fetchers, its expiry, and a cached robots.txt still refusing.
- `e2e/agent_ui.py` `results_arrive_progressively`: criteria and segment tabs before the first company, a preliminary mark that goes once the follow-up is read, and the company panel's note.

#### Known limitations
- **Not measured live.** The milestones will show the real numbers on the next production turns.
- **Crawl delays are respected**, so a site that asks for 10 s between requests still takes about 20 s to research.
- **OpenAI rate limits** for 10 concurrent extraction calls haven't been checked live; `PARALLEL_RESEARCH` can be lowered without a deploy.

---

## Phase 2c: Discovery yield ✅ Implemented (offline)

A production StepFun test returned 1 qualified company (49 s, $0.041). An audit found four causes:
- Discovery asked for at most 3 companies.
- It only searched again when the search returned too few *candidates*, never when too few *checked out*.
- The look-alike rule treated companies that "integrate" the excluded kind as competitors, which drops most buyers of an AI-model seller.
- The search's own snippet-based label dropped candidates without reading their website.

A test of the verification step against 16 real AI-startup sites passed 14; the 2 failures were bot walls (HTTP 403).

**Goal:** 3–5 relevant, verified companies per searched segment when they exist, within the existing limits ($0.20 per message, $2 per day, 2 discoveries and 6 researched companies per message). Never fabricated, with evidence standards unchanged.

### Implementation
- **More per search:** `MAX_DISCOVERED_COMPANIES` is now 5 (the user's decision). Research stays capped at 6 per message.
- **Adaptive retry (`toolkit.discover_companies`, `Policy.retry_discovery`):**
  - When fewer than 3 companies check out, the tool searches once more, with different terms and sources, skipping every name and site already tried. Then it verifies and researches what it finds.
  - The retry takes the turn's second discovery atomically, and only if the remaining budget covers a discovery and a researched company, 60 s are left, and the daily cap isn't reached.
  - Each pass's cost is recorded before the next is decided. This replaces the old second pass that ran on too few *candidates*, so a discovery runs at most two search passes.
  - If still fewer than 3, the agent is told to report them with the rejection reasons, and never to add unconfirmed companies.
- **Competitors vs. buyers (`discovery.py`):**
  - Only organisations whose business is selling or reselling the excluded kind are competitors. Those that use, build on or integrate it may be buyers, and when unsure the rule is not to exclude.
  - The search is told the same.
  - The search's own exclusion label is a hint: those candidates are checked last, by their homepage, in the same batched check, and the log records the hint.
- **Verification (`_homepage`):**
  - When `https://domain` doesn't answer (no DNS name, connection refused, timeout, bad certificate), `https://www.domain` is tried.
  - A refusal by the site (any HTTP status), robots.txt and non-public addresses are never retried.
  - Each address goes through the public-address check and its own robots.txt.
  - The name must still appear on the page.
- **Funnel:**
  - Each discovery reports candidates, duplicates, competitors excluded, verification failures, verified, spare, discovery passes, researched and qualified (High or Medium).
  - It's stored with the run (`funnel`), added to the turn log (`prospect.turns`, key `discovery`), and returned to the agent.
- **Replies (`rich-text.tsx`, `policy.ground_links`):**
  - Markdown links, bare http(s) addresses, **bold** and lists render. Everything stays React text, and links open in a new tab with `noopener noreferrer nofollow`.
  - The server keeps links only to sites the conversation's tools saw or the user wrote. Others become plain text.
- **Tables and tabs:**
  - The checkboxes and the Company column stay in view while the table scrolls sideways, with an edge shadow once scrolled.
  - A fade on the right shows more columns, even where scrollbars are hidden.
  - Columns are a little narrower.
  - Segment tabs wrap onto more lines.

### Tests
- `tests/test_discovery_yield.py` (18): retry, budget, time and the daily cap; the discovery count and the 6-company cap; competitors vs. integrators; search hints; the www. fallback with security and robots.txt; the funnel; link grounding.
- e2e: `replies_render_links_bold_and_lists`, `a_wide_table_scrolls_with_the_company_column_in_view`, `segment_tabs_wrap_instead_of_hiding`.
- The mobile flow checks the wrapping tabs and the pinned column.

### Known limitations
- **Bot walls (HTTP 403)** still reject a candidate: a site that can't be read can't be verified. From Vercel's datacenter addresses this happens more often than from a home connection.
- **The competitor rule is still a model's judgement.** It's now told to keep a company when unsure.
- **Not measured live.** Whether 3–5 companies arrive depends on the live search, so it needs a paid run.

---

## Phase 2d: Ten companies per segment ✅ Implemented (offline)

**Goal:** up to 10 verified, researched companies per searched segment, within the same limits ($0.20 per message, $2 per day, 2 discoveries per message, hybrid models). There are fewer when the evidence or the budget doesn't allow 10. Qualification logic is unchanged.

### Implementation
- **Limits:** `MAX_DISCOVERED_COMPANIES` and `AGENT_MAX_RESEARCHED` go from 5 and 6 to 10. The agent leaves `count` empty unless the user asked for a number, so 10 is the default target.
  - Contacts stay at 6 companies per search (`AGENT_MAX_CONTACT_COMPANIES`).
  - `/api/config` reports `max_researched_per_message`.
- **Adaptive discovery:**
  - If the first search confirms fewer than the target, a second search runs with different terms and sources, skipping every name and site already tried. It uses the turn's second discovery, as in Phase 2c, but now triggers below the target rather than below 3.
  - A discovery runs at most two search passes.
- **First results at once:**
  - The first search's confirmed companies go into the table straight away, and their research starts in the background, 4 at a time.
  - The second search runs meanwhile. What it confirms is added to the table and researched next.
  - The stream re-reads the table every tick, so companies appear, then fill in one by one.
- **Atomic budget while overlapping (`Policy.hold` / `release`):**
  - Before research starts, its worst-case cost (`RESERVE_PER_RESEARCHED_USD` per company) is held, and the companies count toward the 10 at once.
  - Every check made meanwhile, including the retry's, sees only what's left. The hold is released when the real cost is recorded.
  - The run's metadata is changed under a lock, since two threads now write it.
- **No duplicates:** within a search, across the two searches (by name and site, before any fetch) and across segments (sites already in any of the session's tables are "Already found").
- **Fewer, honestly:**
  - If fewer than asked are confirmed, the agent reports "N of the M asked for checked out" with the rejection reasons, and is told never to add unconfirmed companies.
  - Confirmed companies the budget couldn't research are reported (`not_researched`), with an offer to continue.
  - The funnel records `asked`.

### Cost and time (estimated, offline)
- **Research:** about $0.003 per company, held at $0.006 worst case.
- **Discovery:** a search pass is about $0.015–0.03.
- **New seller:** with the seller researched in the same message (about $0.05–0.08 of agent calls), 10 companies fit in $0.20 in most cases. Otherwise research stops at what the budget allows.
- **Known seller:** with a cached seller or a follow-up message, 10 fit comfortably.
- **Time:** research of 10 is 3 rounds of 4 in parallel, about 25–35 s, overlapping the second search.

### Tests
`tests/test_discovery_yield.py`, plus the earlier ones:
- 10 by default over two searches;
- the 10-per-message cap;
- the first results in the table, with their research under way, before the second search;
- the hold keeps the retry within budget;
- fewer researched when the budget runs out;
- no company returned twice across searches.

### Known limitations
- **Not measured live.** Whether 10 arrive depends on the live search and on how many sites can be read (bot walls). This needs a paid run.
- **The legacy non-agent "find companies" flow** also uses `MAX_DISCOVERED_COMPANIES`, so it now looks for up to 10 too. It has no per-message budget, only the daily cap; at about $0.003 per company plus the search, a run stays around $0.05–0.08.

---

## Phase 2e: Evidence collection (qualification PR 1) ✅ Implemented (offline)

**Goal:** read the pages where each criterion's evidence is, and take a second look when the evidence isn't enough, without changing scoring, discovery, the hybrid models or the spending limits. Scoring changes (required vs. signal criteria, need vs. fit, evidence strength) are PR 2.

**Audit finding it fixes:** research read the homepage plus "about", "services" and "team" pages found by fixed keywords written for advisory firms. Artly AI's homepage matched none of them, so only the homepage was read. "Meet" matched casinos' Meetings pages, and "team" matched careers pages. Pricing, docs and customer pages were never chosen.

### Implementation
- **Pages chosen for the criteria (`prospect/evidence.py`, no AI):**
  - Each homepage link is scored by the words of the criteria it matches (weighted by the criterion's weight) plus general evidence cues: product, pricing, docs, customers, integrations, use cases, about.
  - Careers, contact, legal and old posts come last.
  - Pages are picked one at a time, preferring criteria and sections not yet covered.
  - The owner's docs or developer subdomain counts too (`docs.acme.com`), read with its own robots.txt.
  - Two spare links stand in for pages that fail or redirect to one already read.
  - The agent's `read_website` keeps the old choice.
- **Page-level cache:**
  - Every page read is stored on its own, in the shape `read_website` already uses for a single page, and the site record keeps the homepage's links.
  - A second segment, a follow-up or the agent reuses those pages, and only new pages are fetched.
  - The agent's quote checks see research's pages too. Retry still re-reads everything.
- **Targeted follow-up:**
  - Only for a company that would be "Needs review", and only if an unread page matches one of its unknown criteria.
  - Up to `FOLLOW_UP_PAGES` (2) pages chosen for those criteria, then one small `gpt-4.1-mini` call covering only those criteria and pages (`FollowUpResearch`, logged as stage `follow_up`).
  - It can only turn unknown into confirmed or rejected, with a quote verified on those pages. Earlier answers are never changed.
  - The company records what was done (`follow_up`: pages, criteria, resolved, or why it was skipped).
- **Budget (`Policy.take_follow_up`):**
  - A follow-up holds `RESERVE_PER_FOLLOW_UP_USD` ($0.003) until the batch's real cost is recorded, like research.
  - It runs only when the turn can spare that after a search under way (its discovery reserve) and the companies found but not yet researched.
  - It also needs 30 s left and the daily cap not reached.
  - Otherwise the company stays "Needs review". The legacy pipeline and Retry don't follow up.

### Measured offline (`backend/evals/qualification_eval.py`)
- **Fixtures** (`evals/qualification_fixtures.py`): 11 prospects in 3 segments.
  - StepFun → AI agent startups.
  - StepFun → robotics companies, with Artly AI as a prospect: verbatim excerpts of its public pages, read 2026-12-18.
  - Artly AI selling Bartender Bot → casino resorts.
  - Fictional prospects use `.example` domains.
- **Method:** the real pipeline runs, with only the model replaced by an extractor that answers when a page containing the evidence sentence was read.

| Metric | Before | After |
|---|---|---|
| Evidence coverage (mean) | 19% | 75% |
| Distinct scores | 5 | 6 |
| Companies sharing a score in their segment | 82% | 0% |
| Needs review | 100% | 27% |
| Agreement with expected tier | 0% | 64% |
| Pages read per company | 2.3 | 4.3 |
| AI calls (11 companies) | 11 | 13 |
| Estimated extraction cost | $0.0059 | $0.0068 |

- **Fixed by better evidence:**
  - Artly AI as a robotics prospect: Needs review → High. Robot School, Research and Applications are now read.
  - Harbor Crown: Needs review → High, with a follow-up reading its Shows and mobile ordering pages.
  - Quill: Needs review → High, with a follow-up reading its Enterprise usage page.
- **Not fixed (left for PR 2 scoring):**
  - Forgebots stays Medium, though it clearly rejects natural-language control (the must-have).
  - Pine Hollow and Brightdesk stay "Needs review", though their missing evidence would only matter if a must-have were met.
- **Not fixed (a limit of evidence collection):** Bayview's evidence sits behind links whose words say nothing ("Experiences", "The Stage"), so it stays "Needs review" rather than a guess.
- **Real sites (free page reads, no AI), with the agent-startup criteria:** research now reads Lindy's docs and pricing instead of `/product/meetings`, Vapi's docs and pricing instead of only `/customers`, Relevance AI's customers, docs and pricing instead of `/careers`, and Artly's Robot School, Research and Applications instead of nothing.

### Tests
`tests/test_evidence.py`:
- pages chosen for the criteria;
- spread across criteria and sections;
- the docs subdomain with its own robots.txt;
- the default choice unchanged;
- spares for broken pages;
- pages shared between segments;
- Retry re-reads;
- follow-up only for "Needs review", never overturning an answer, quotes checked, skipped without budget or a matching page, and switchable off;
- `take_follow_up` keeps the shares of a search under way and of companies waiting, plus time and the daily cap;
- the agent's research holds and releases follow-up budget;
- the before/after regression on the fixtures.

### Known limitations
- **The fixtures were written alongside the page picker.** They show the mechanism works and guard against regressions; they don't prove the gain on real sites. A paid live run (with approval) would measure that.
- **Link words only:** evidence behind vague links ("Experiences") isn't found. A follow-up needs a link that matches a missing criterion.
- **Reading more pages costs a little more per company** (up to 4 pages of 6,000 characters, as before, but now more often all 4): about $0.003–0.004 instead of about $0.002–0.003, still within the $0.006 worst case held per company.

---

## Phase 2f: Qualification scoring (qualification PR 2) ✅ Implemented (offline); second round merged

**Goal:** scores that separate commercially relevant prospects from look-alikes, with every point explained, and research made earlier scoring exactly as it did. Evidence collection, discovery, the hybrid models, quote verification and the spending limits are unchanged. Buying intent is not part of this (Phase 3).

### Investigation: the Wealth.com run (10 companies, 4 at exactly 100)
- **The criteria made ties certain.** Its scores (Acanto 40, NRACPA 25, EP Wealth 75, Analog 65, Bull Run 35) imply 3 criteria weighted 40/35/25: "Estate plan review", "Attorney coordination" and one cut off at "Bu…". Three yes/no criteria allow at most 2³ = 8 distinct scores, so 10 companies had to share some.
- **The criteria described the kind, not the need.** Estate plan review and attorney coordination are what almost every RIA that offers planning says, so they saturate: every firm that is a good example of the segment scores 100. None asks whether the firm has the problem Wealth.com's software solves (many high-net-worth clients with estates to plan, a team that delivers it at scale), and none is a gate. A broker-dealer's advisers or a two-person practice for clients just starting out meet all three just as well.
- **Unknown criteria sent most companies to review** (6 of 10 "Needs review"), because any unknown weight that could change the tier meant review.
- **Reconstructed offline** (`evals/scoring_fixtures.py`, invented RIAs): with the production criteria and main's scoring, a broker-dealer firm (Maple Street) and a two-advisor practice (Oakmont) score 100 and High, while three strong firms are "Needs review" at 75 because the third criterion's page wasn't read. Agreement with an analyst's tiers: 0 of 9.
- **Conclusion:** scoring alone can't fix it (same criteria with the new scoring: 1 of 9). It takes criteria that gate on what a buyer must be and measure need, which is what set_target now requires, plus scoring that respects them: 8 of 9.

### Implementation
- **Criteria (`prospect/icp.py`):**
  - Each criterion is `required` (a gate) or a signal, and has a `basis`: `need` (shows it has the problem the offering solves) or `fit` (shows it can buy and use it).
  - Weights are capped at 40% when there are three or more criteria, with the excess shared in proportion.
  - Neither field changes `criteria_hash`, so marking a criterion required rescores cached research without researching again.
  - ICPs saved earlier load as all signals with no basis.
- **set_target (`prospect/toolkit.py`):**
  - Every criterion must carry `required` and `basis` (strict schema).
  - A segment is refused unless it has 3–5 criteria, 1–2 required ones and at least one `need`.
  - A criterion that restates the segment is allowed only as a required gate (it catches look-alikes, e.g. "Independent RIA"); as a signal it is still refused.
  - Instructions explain the rules (`prospect/research_agent.py`, step 2).
- **Evidence strength (`prospect/enrichment.py`):**
  - The extractor marks each confirmed answer `direct` (the quote states it) or `indirect` (it only implies it; when unsure, indirect).
  - Quote verification is unchanged. Earlier answers have no strength and count as direct.
- **Scoring (`prospect/scoring.py`, deterministic, no AI):**
  - Direct evidence earns full points. Indirect earns half (rounded down) for a signal, and nothing for a required criterion.
  - Fit:
    - a rejected required criterion → **Low**, whatever the score;
    - a required criterion not confirmed directly (unknown, or only implied) → **Needs review**;
    - otherwise the tier of the score, and "Needs review" only when unknown signals could still change it (as before).
  - Each breakdown line carries `required`, `basis`, `strength` and a `reason`. The explanation names the gate that decided the fit, with its quote, and lists implied criteria separately.
- **UI (layout unchanged):**
  - The company panel marks required criteria and explains implied evidence when a criterion is opened. It also says why a company needs review or is Low because of a gate.
  - Editing criteria keeps `required` and `basis`; criteria the user adds are signals. The user may still set any weight.

### Measured offline (`backend/evals/scoring_eval.py`)
- **Method:**
  - Each segment's prospects are researched once with the real pipeline, with the model replaced by the offline extractor.
  - The same companies are then scored with main's scoring (frozen in the eval) and with the new scoring, so only scoring differs.
- **Holdout:**
  - Two invented sellers and segments: Rotawise (shift scheduling) → restaurant groups, and Sentrylab (phishing training) → credit unions.
  - Their expected tiers were committed (`46c92a9`) before any scoring code changed, and were not used to adjust it.

| Metric | Tuning before | Tuning after | Holdout before | Holdout after |
|---|---|---|---|---|
| Companies | 29 | 29 | 10 | 10 |
| Evidence coverage (mean) | 79.0% | 79.0% | 83.5% | 83.5% |
| Distinct scores | 10 | 12 | 6 | 7 |
| Companies sharing a score in their segment | 38% | 31% | 30% | 20% |
| Companies at exactly 100 | 8 | 7 | 0 | 0 |
| Needs review | 45% | 28% | 30% | 40% |
| Agreement with expected tier | 41% | 62% | 50% | 70% |
| Low fits | 0 | 6 | 0 | 2 |

The tuning set is StepFun → agent startups, StepFun → robotics (Artly AI), Artly AI → casino resorts, and Wealth.com → RIAs with the production criteria and with criteria under the new rules.

- **Fixed:**
  - Forgebots (rejects natural-language control, the must-have): Medium → Low.
  - Pine Hollow (no bar): Needs review → Low.
  - Maple Street (a broker-dealer's advisers), with the new criteria: Needs review → Low.
  - Harvest State Bank (a bank, not a credit union): Medium → Low.
  - Copper Kettle (locations implied, never counted): High 90 → Needs review.
- **By segment:**
  - Wealth.com with the new criteria: 56% → 89% agreement, Needs review 44% → 11%.
  - Wealth.com with the production criteria: 0% → 11%. Scoring alone doesn't fix bad criteria.
- **Holdout Needs review went up (30% → 40%):**
  - Lakeshore Federal says "member-owned financial cooperative" but never "credit union", so the required gate is only implied: Needs review, where an analyst would say High.
  - Two companies (Saltwater, Pioneer Teachers) stay in review because unknown signals could still lift them a tier, the rule kept from before.
  - Dropping that rule when every required criterion is confirmed would raise holdout agreement. It was found on the holdout, so it isn't adopted here: it needs a fresh holdout to test.
- **Ties that remain are real:** companies that meet every criterion directly (Harborline and Bluefin, both 100) are equal on the evidence asked for. Separating them needs more criteria or intent signals (Phase 3), not arithmetic.

### Tests
`tests/test_qualification_scoring.py` (100 cases):
- full, half and no points;
- rounding;
- each gate rule;
- every combination of 4 legacy criteria scores exactly as main's scoring did (81 cases);
- older answers count as direct;
- the weight cap;
- required and basis don't trigger new research;
- set_target refuses 2 or 6 criteria, no or 3 required, and no need criterion;
- weights capped;
- a restating gate allowed;
- the schema;
- the before/after evaluation as a regression guard.

The mock backend and e2e moved to three criteria (40/40/20) with a required one.

### Known limitations
- **The fixtures were written by the same author as the rules,** and the expected tiers are one analyst's judgement. The holdout was fixed first and not tuned on, but it is small (10 companies). A paid live run, with approval, would measure real models and sites.
- **Strength comes from the model.** Whether it marks "implied" consistently is untested until a live run. The instruction says to prefer indirect when unsure, which leans toward review.
- **Required gates are strict:** a site that only implies a required criterion (Lakeshore) goes to review rather than High.
- **Old sessions keep their old criteria** (no required gates) until new criteria are set.

### Second round: evidence assessment (qualification PR 3, merged in #10)

**Goal:** scores that follow what the evidence means, not which words it shares, with the score, the evidence coverage, need and fit kept apart, and the agent's reply in agreement with the table. Discovery, the 10-company target, the hybrid models, quote verification, the $0.20 per-turn and $2 daily limits, the two-panel UI and contact enrichment are unchanged. Buying intent is still Phase 3.

#### Investigation: two production runs (2026-12-18)
- **StepFun** (10 companies: 3 High, 0 Medium, 1 Low, 6 Needs review; 71% coverage; $0.0722, 60 s) and **Wealth.com** (10: 8 High, 0 Medium, 0 Low, 2 Needs review; 82% coverage).
- **Score equalled coverage for every Wealth.com company.** The score is the weight of confirmed criteria and coverage the weight of answered ones, so they are equal exactly when nothing is marked indirect or contradicting. The extractor never used either: whatever it found was a direct confirmation. Root cause: evidence was matched, not assessed.
- **Teloz scored 100 on "barge-in"** about supervisors joining calls to coach staff, for a criterion about callers interrupting the voice agent. **ConnectTo scored 100 on call transfers**, which the agent's own reply said don't show interruption handling. Root causes: the extractor judged a passage by its words, with no step that states what the passage means and about whom; and the agent could see that a quote was weak but had no way to act on it, so its reply and the scores disagreed.
- **No Medium in either run.** Medium needs a company whose shortfall is known. With no indirect or contradicting evidence, every company was either fully confirmed (High) or had unknowns, and the rule "Needs review whenever unknowns could change the tier" sent all of those to review. The tiers weren't wrong by design; they had no evidence to separate on.
- **Identical scores for Wealth.com:** the same cause, plus criteria that saturate (Phase 2f, first round).

#### Implementation
- **Extraction (`prospect/enrichment.py`):**
  - The model writes, per criterion, the passage, then `reading` (what it says and about whom), then the verdict. The instructions say to judge meaning, not words: another subject (a customer, partner or staff), another sense of a word, or a related but different capability doesn't confirm a criterion.
  - A passage that only looks relevant is answered unknown with its quote kept: stored as `set_aside`, shown and never scored. Its quote must still be on the page.
  - Each verified answer keeps `context`, the line around its quote on the page.
  - Research cached by the earlier extraction isn't reused for new runs (`EXTRACTION_VERSION` in the cache key). Runs that already hold it keep it and are rescored by the new rules.
- **Scoring (`prospect/scoring.py`, deterministic):**
  - Each criterion's evidence is `direct`, `indirect`, `contradicts` or `missing`. Points as before: direct full, indirect half (none if required).
  - Three separate numbers: `score`, `coverage` (weight with evidence either way) and `ceiling` (the score if every missing criterion were confirmed).
  - **Need vs. fit:** High needs a need criterion confirmed directly; a company that only fits is Medium at most. The explanation gives need points and fit points apart.
  - **Missing evidence stays unknown:** with every required criterion confirmed, the fit is the score's tier, and the explanation names what is missing and how many points it could add. Missing evidence never makes a company Low: if the evidence so far is Low but the missing criteria could lift it, it is Needs review. Criteria with no required ones (older research) keep the earlier rule exactly.
  - A contradicted required criterion still means Low; a required criterion not confirmed directly still means Needs review.
  - The explanation: the fit and why, score and coverage, need and fit points, what is confirmed, implied, contradicted (with quotes), set aside (with quotes), and missing (with the points it could add).
- **The agent's reply and the scores agree (`prospect/toolkit.py`, `prospect/research_agent.py`):**
  - Research results give the agent each company's `why` (the explanation) and each criterion's kind of evidence, quote and reading.
  - New free tool `set_aside_evidence(company, criterion, reason)`: a confirmed or rejected answer becomes unknown, its quote kept as set aside with the reason, and the company is rescored. It can't confirm anything, so it only makes a score more cautious.
  - The instructions say to report fit and score as given, with the reason, to set aside a quote that doesn't show its criterion before replying, and never to call a scored quote weak while leaving its points.
  - set_target instructions: each criterion's description says what the website must state and names look-alike wording that doesn't count.
- **Evidence collection (`prospect/evidence.py`, `prospect/research.py`):**
  - A criterion about hiring or staffing (any industry) may read jobs and careers pages, which are otherwise read last. Other criteria are unaffected.
  - The follow-up runs whenever missing evidence could change the tier (the same companies it ran for before), not only for Needs review, so a Medium that could be High still gets its second look.
- **UI (layout unchanged):** the company panel shows the explanation under the score; an opened criterion shows the extractor's reading, "the website shows it isn't met" for a contradiction, and set-aside quotes struck through with the reason. The results table no longer warns about sorting by a score column that isn't shown yet.

#### Measured offline (`backend/evals/scoring_eval.py`)
- **Unseen cases** (`evals/unseen_fixtures.py`, committed in `bfae804` before any change, never tuned on): 23 invented prospects in 5 segments: StepFun → voice AI platforms (with the Teloz and ConnectTo patterns), Wealth.com → other RIAs, Artly AI → campus dining, and two unrelated industries (Coldtrace cold-chain sensors → food distributors, Ledgerly AP automation → manufacturers).
- **Reading:** "naive" reproduces what production did (everything found counts as a direct confirmation, including passages that only share the words); "careful" reads as the new instructions ask. Only a live run can show how often the model reads carefully.
- **Versions:** *main* = main's page collection, follow-up and scoring with naive reading (measured before this round's collection changes); *before* = main's scoring on this branch's page collection; *scoring only* = new scoring, naive reading; *after* = new scoring, careful reading.

| Unseen (23 companies) | Main | Before | Scoring only | After |
|---|---|---|---|---|
| Agreement with expected tier | 43% | 52% | 70% | **74%** |
| Needs review | 43% | 30% | 4% | **17%** |
| Companies sharing a score in their segment | 39% | 30% | 30% | **17%** |
| Score equals coverage | 74% | 74% | 74% | **57%** |
| Evidence coverage (mean) | 78.3% | 83.0% | 83.0% | 74.6% |
| Distinct scores | 12 | 11 | 11 | 13 |
| Fits (High / Medium / Low / Needs review) | 11 / 1 / 1 / 10 | 14 / 1 / 1 / 7 | 14 / 4 / 4 / 1 | 8 / 7 / 4 / 4 |
| Estimated extraction cost | $0.0149 | $0.0149 | $0.0149 | $0.0180 |

| Earlier sets, after vs. before | Tuning (29) | Holdout (10) |
|---|---|---|
| Agreement | 41% → 62% | 50% → 80% |
| Needs review | 45% → 28% | 30% → 20% |
| Sharing a score | 38% → 31% | 20% → **40%** |
| Score equals coverage | 52% → 45% | 40% → 20% |

- **Fixed:**
  - Parlant (the Teloz pattern): High 100 → Medium 62, the supervisor "barge-in" set aside.
  - Relaydesk (the ConnectTo pattern): High 80 → Medium 55, call transfers set aside.
  - Fulton Trading, a distributor ("components made by 40 manufacturers"): High 85 → Needs review.
  - Quietline (recorded phone menus, "not AI"): Medium → Low.
  - Hillcrest, Voxen: Needs review or High → Medium, as expected.
- **Coverage drops** (83% → 75%) because passages that only shared words no longer count as evidence. That is the intended effect: the earlier coverage counted them.
- **Medium appears** in every unseen segment where an analyst expects it, without any target distribution.
- **Holdout ties rose** (20% → 40%): Mediums with the same evidence now share a score instead of being spread over "Needs review". They are equal on the evidence asked for.
- **Disagreements that remain:**
  - Indirect evidence earns half points, so Lantern (wealth "significant", never a number) and Harbor Seafood (trucks implied) are Medium where an analyst says High.
  - A required criterion whose only passage was set aside is Needs review, not Low (Bayside Catering, Metro Food Brokers, Fulton): missing evidence stays unknown.
- **The new rule for missing signals** was chosen on the tuning and holdout sets (where it is about even: 62% → 59% and 70% → 70% at the time) and adopted because it raised unseen agreement from 48% to 65% with unseen Needs review from 57% to 17%. The unseen fixtures and their expected tiers were not changed afterwards.
- **Cost:** the `reading` adds about 20 output tokens per criterion: about $0.00013 more per company with gpt-4.1-mini, about $0.0015 per 10-company run (the StepFun run would have cost about $0.074 instead of $0.072). The worst case held per company ($0.006) and the turn and daily limits are unchanged. Research cached by the earlier extraction is researched again when next needed.

#### Tests
`tests/test_evidence_assessment.py` (18):
- the model reads the passage before judging it;
- Teloz regression: the supervisor "barge-in" passage is set aside, earns nothing and is named in the explanation;
- a set-aside quote must be on the page;
- context around a quote;
- research cached by the old extraction isn't reused;
- the four kinds of evidence; coverage apart from the score; the ceiling;
- missing evidence never makes Low; a contradicted required criterion prevents High;
- High needs a need criterion confirmed directly;
- tiers follow from evidence alone (no distribution);
- the explanation says why and what is missing;
- ConnectTo regression: the agent sets call transfers aside and the table and the reply give the same rescored fit; set-aside never confirms and needs a reason; the instructions and the free policy check;
- jobs pages for hiring criteria only; the follow-up for companies whose missing evidence could change the tier.

`tests/test_qualification_scoring.py`: the evaluation guard now covers the unseen group, the Teloz and ConnectTo patterns (High with naive reading, Medium after) and Fulton; research from before PR #9 still scores exactly as it did (81 cases).

#### Known limitations
- **The careful reading is an assumption until a live run.** Offline, the extractor is told which passages only share words. Whether gpt-4.1-mini sets them aside as often on real sites is unmeasured. The agent's set-aside tool is the second line of defence, and it too depends on the model.
- **The fixtures were written by the same author as the rules,** and expected tiers are one analyst's judgement. The unseen set (23) was fixed first and not tuned on, but it is small.
- **Indirect evidence is strict:** half points can keep a strong company at Medium.
- **The agent can only lower certainty.** If the extractor sets aside a passage that did show the criterion, nothing restores it but Retry.
- **Old cached research is redone** on next use, at normal research cost, within the same limits.

#### Ready for Phase 3?
Not until one live run confirms the reading. The offline results support the rules, but the production errors came from the model's reading, which can't be measured offline. Suggested gate: one StepFun and one Wealth.com run (about $0.15 together, within the $0.20 per-turn limit each), checking that Teloz- and ConnectTo-like passages are set aside, that score and coverage differ, and that the reply and the table agree. If they do, Phase 3 can build on these fields: intent signals would be a new basis next to need and fit.

---

## Phase 3: Fit vs. intent scoring, with evidence-backed signals ⏳ Not started

### Requirements
- Two kinds of criteria:
  - **fit:** what the organisation is; required criteria act as gates (**done in Phase 2f**);
  - **intent:** signals that it needs the offering now, such as hiring, launches, migrations or public statements.
- A separate intent score.
- Signals are quoted from discovery pages, plus news and careers pages.

### Acceptance criteria
- A company that fails a required fit criterion can't be High.
- An intent signal always has a quote and a URL.
- The UI shows intent. **Decided:** the results table gets an Intent column, and each company a Signals section listing its quoted signals.

---

## Phase 4: Commercial relevance ⏳ Not started

### Requirements
- By default, exclude only the seller's confirmed (verified) existing customers and partners from the Phase 1 profile, and its competitors. **Decided.**
- Keep unverified existing customers and partners (from search results or other sites) in the results, flagged "Potential existing relationship — needs verification." **Decided.**
- Don't exclude famous, very large companies by default. **Decided.**

### Acceptance criteria
- A verified customer or partner in the seller profile never appears as a prospect.
- An unverified one stays in the results, flagged "Potential existing relationship — needs verification."
- A company is never excluded only for being famous or large, unless the user asks.
- The reason for every exclusion is visible.

---

## Phase 5: Diagnosis-driven refinement ⏳ Not started

### Requirements
- When results are weak (no High fit, or too few companies), diagnose why: criteria too strict, the wrong segment, or a poor search.
- Refine once within the remaining budget, and say what changed.

### Acceptance criteria
- Refines at most once per turn.
- Never exceeds the turn or daily caps.
- The reply explains the refinement.

---

## Phase 6: "Why contact" explanations ⏳ Not started

### Requirements
- For each High or Medium company, give one evidence-backed reason to contact it now, plus the offering it would buy. The reason combines fit, intent and the seller's matching capability.

### Acceptance criteria
- Every claim in the explanation traces to a quote or is marked "likely".
