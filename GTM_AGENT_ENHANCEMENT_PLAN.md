# GTM agent enhancement plan

How the single research agent gets from "a list of look-alike companies" to "prospects worth contacting, and why". Each phase keeps the architecture as it is: one agent, the seven tools (`read_website`, `save_seller`, `set_target`, `discover_companies`, `research_companies`, `find_contacts`, `query_results`), the policy layer, the budget limits and the current UI. Each phase changes instructions, schemas and code only where it must.

**Status:** Phase 0 done · Phase 1 done (offline, review findings fixed; live check pending) · Phase 2 done (offline) · Phases 3–6 not started

| Phase | Goal | Status |
|---|---|---|
| 0 | Audit agent quality, from the StepFun test | ✅ Completed |
| 1 | Comprehensive seller research | ✅ Implemented and tested offline, review findings fixed; live check pending |
| 2 | Distinct customer segments (multiple ICPs) | ✅ Implemented and tested offline |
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
- Within one message, only the turn's caps limit how many segments are searched. Usually the first is searched and the others are offered.
- With gpt-6.2-sol, a research turn is estimated at $0.08–0.25 against the $0.20 turn budget (`docs/PRODUCTION_READINESS.md`), so a second segment will rarely be searched in the same message. The user can ask for it in the next one.

---

## Phase 3: Fit vs. intent scoring, with evidence-backed signals ⏳ Not started

### Requirements
- Two kinds of criteria:
  - **fit:** what the organisation is; required criteria act as gates;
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
