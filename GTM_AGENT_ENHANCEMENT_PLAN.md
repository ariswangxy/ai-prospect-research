# GTM agent enhancement plan

How the single research agent gets from "a list of look-alike companies" to "prospects worth contacting, and why". Each phase keeps the architecture as it is: one agent, the seven tools (`read_website`, `save_seller`, `set_target`, `discover_companies`, `research_companies`, `find_contacts`, `query_results`), the policy layer, the budget limits and the current UI. Each phase changes instructions, schemas and code only where it must.

**Status:** Phase 0 done · Phase 1 done (offline; live check pending) · Phases 2–7 not started

| Phase | Goal | Status |
|---|---|---|
| 0 | Audit agent quality, from the StepFun test | ✅ Completed |
| 1 | Comprehensive seller research | ✅ Implemented and tested offline; live check pending |
| 2 | Distinct customer segments (multiple ICPs) | ⏳ Not started |
| 3 | Fit vs. intent scoring, with evidence-backed signals | ⏳ Not started |
| 4 | Commercial relevance: exclude existing customers, partners and unreachable giants | ⏳ Not started |
| 5 | Diagnosis-driven refinement within budget | ⏳ Not started |
| 6 | "Why contact" explanations | ⏳ Not started |
| 7 | Live evaluation, then legacy removal | ⏳ Not started (needs approval for paid calls) |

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
| 1.5 | The profile records facts in 8 categories, each with a source; a fact is verified only if its quote is on a page that was read | ✅ `test_facts_from_pages_are_verified_and_search_results_are_not`, `test_a_quote_not_on_the_page_or_a_source_never_seen_is_not_evidence` |
| 1.6 | Opportunities are labelled as inferred and must build on saved facts | ✅ `test_opportunities_are_inferences_built_on_saved_facts` |
| 1.7 | A repeat save for the same seller adds to the profile without duplicates; a different seller starts a new profile | ✅ `test_saving_the_seller_again_adds_to_the_profile`, `test_a_different_seller_starts_a_new_profile` |
| 1.8 | Missing categories are reported, so the agent can fill them from pages and never from memory | ✅ `test_gaps_are_reported_so_the_agent_can_fill_them` |
| 1.9 | **StepFun offline case:** the profile can capture its model API, speech, multimodal, coding and embedded (vehicle and IoT) applications, all verified from its own pages | ✅ `test_the_profile_covers_every_offering_the_pages_show` |
| 1.10 | Later turns see the profile grouped by category, with opportunities marked as inferred | ✅ `test_the_briefing_groups_facts_and_marks_opportunities_as_inferred` |
| 1.11 | No company or industry is hardcoded in `prospect/` | ✅ `test_no_company_or_industry_is_hardcoded` |
| 1.12 | Live: a real model, given "I work at StepFun…", builds a broad profile | ⏳ Checks added to `evals/agent_evals.py` (`seller_checks`). Not run: needs approval for paid calls (about $0.05–0.20) |

### Implementation
- **`backend/prospect/website.py`:**
  - When a site has less than 400 characters of text, `read_website` tries up to 3 same-name hosts that exist in DNS: `platform.`, `developers.`, `developer.`, `docs.`, `open.` and `app.` subdomains, then the same name with `.ai`, `.com`, `.io` or `.co`.
  - It returns the first readable one, with a note, plus `related_sites` for the others.
  - Redirected sites (e.g. `x.ai` → `platform.x.ai`) are cached under both names, so quotes verify either way.
  - `other_pages` are ranked: offering pages first; blog, legal and sign-in pages last.
- **`backend/prospect/toolkit.py`:**
  - `save_seller` takes:
    - categorised `facts`: `category`, `text`, `offering`, `source_url` and `quote`;
    - separate `opportunities`: `application`, `rationale` and `based_on`.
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
- Same-name guessing covers common patterns only. A product site under a different brand name (e.g. `acme.com` → `acmecloud.io`) is found only through web search or a link.
- The agent still decides how many pages to read (`AGENT_MAX_SITE_READS` = 5 per turn). A large catalogue may be only partly covered, and the reported gaps say so.
- Customers and partners usually come from news or case studies, so they are often unverified search-result facts. They are labelled that way.
- Whether a real model fills every category is unmeasured until the live evaluation (1.12).

---

## Phase 2: Distinct customer segments (multiple ICPs) ⏳ Not started

### Requirements
- From the seller profile, propose 2–3 distinct segments, each tied to a specific offering and need. Don't merge industries into one segment.
- Each segment has its own criteria and its own results table. The user can switch between them in the existing UI.

### Acceptance criteria
- For a multi-product seller (StepFun fixture), the segments differ in kind of organisation and in the offering they would buy.
- No criterion merely restates the segment.
- Budget: discovery for extra segments stays within the turn and daily caps.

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
- The table shows intent without changing its layout (decision pending: an Intent column or a Signals panel).

---

## Phase 4: Commercial relevance ⏳ Not started

### Requirements
- Exclude the seller's known customers and partners (from the Phase 1 profile) and its competitors.
- Weigh how reachable a company is: down-rank or exclude very large brands, depending on the user's answer to the open question.

### Acceptance criteria
- A partner named in the seller profile never appears as a prospect.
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

---

## Phase 7: Live evaluation, then legacy removal ⏳ Not started

### Requirements
- With the user's approval and a fixed budget, run `evals/agent_evals.py` (scenarios such as stepfun, augmentus, stripe and voice) on Phases 1–6.
- Then remove the legacy endpoints and the strategist code path.

### Acceptance criteria
- All eval checks pass.
- Cost per scenario stays within the documented budget (see `docs/PRODUCTION_READINESS.md`).
