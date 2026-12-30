# Current implementation: components and data flow

The detailed, as-built description of Prospect Research (`main` with #27 and #28 merged, December 2026).
- The target architecture, and how these modules map onto it, is in [ARCHITECTURE.md](ARCHITECTURE.md).
- Every model prompt is in [PROMPT_INVENTORY.md](PROMPT_INVENTORY.md).

How it works today:
- One research agent handles each conversation end to end. It reads about the seller, sets the segments and criteria, discovers companies, researches and scores them, and finds contacts when asked.
- Policy code that does not use an LLM decides what each tool call may do and what it costs.
- The older flow (`/api/icp`, `/api/runs`, the strategist and the results chat) still serves the cached sample.

## Components

```
 Browser (Next.js, port 3010 locally / Vercel "frontend" service)
 ┌──────────────────────────────────────────────────────────────────────────┐
 │ research-app.tsx: conversation pane            │ results pane            │
 │  composer, live steps, replies + cost receipts │  Companies | People     │
 │  "Who to contact", criteria · Edit             │  tick rows, Find        │
 │                                                │  contacts, Export       │
 │ lib/api.ts: agentChat (NDJSON, 45 s silence timeout), getSession,       │
 │             applyCriteria, findContacts, persona, exports               │
 └───────────────┬──────────────────────────────────────────────────────────┘
                 │ /api/*  (Next rewrite locally; Vercel routes /api to the backend service)
 ┌───────────────▼──────────────────────────────────────────────────────────┐
 │ FastAPI api.py (port 8010 / Vercel "backend" service, maxDuration 300 s) │
 │                                                                          │
 │  POST /api/chat ────────► research_agent.run_turn ◄── state.py (session) │
 │   message, session_id,       │  loop: model call → tool calls → …       │
 │   selected domains           │  briefing = seller, target, criteria,    │
 │   streams: session,          │  results, contacts, ticked rows          │
 │   progress, run, ping,       ▼                                          │
 │   message, state, done   policy.Policy (no LLM) ── checks every call,   │
 │                              │  charges allowances, caps the turn,      │
 │                              │  daily cap, ground_emails(reply)         │
 │                              ▼                                          │
 │                          toolkit.py tools:                              │
 │                           read_website ─► website.py ─► scraper         │
 │                           save_seller     (facts must cite pages seen)  │
 │                           set_target  ─► icp.build_icp (+ buyer_roles)  │
 │                           discover_companies ─► discovery.search +      │
 │                                                 confirm_candidates      │
 │                           research_companies ─► research.Researcher     │
 │                                                 scrape → enrich → score │
 │                           find_contacts ─► contacts.ContactResearcher   │
 │                           query_results ─► tools.filter / explain       │
 │                           set_aside_evidence  (only lowers certainty)   │
 │                                                                          │
 │  POST /api/sessions/{id}/criteria   rescore (free) or re-research       │
 │  GET  /api/sessions/{id}            resume after reload                 │
 │  POST /api/runs/{id}/contacts       Find contacts button (streams run)  │
 │  GET  /api/runs/{id}/persona        role suggestion (legacy UI)         │
 │  GET  /api/runs/{id}, *.csv         polling, exports                    │
 │  legacy: /api/icp, /api/runs, /api/runs/{id}/chat, /retry, /smalltalk   │
 └──────┬──────────────────────────────┬───────────────────────────────────┘
        │                              │
 ┌──────▼──────────┐   ┌───────────────▼──────────────┐   ┌───────────────────┐
 │ OpenAI          │   │ Public websites               │   │ Store             │
 │ Responses API   │   │ PoliteFetcher: robots.txt,    │   │ SQLite locally,   │
 │ gpt-4.1-mini    │   │ public IPs only, crawl delay, │   │ Neon Postgres on  │
 │ + web_search    │   │ 10 s timeout, no logins,      │   │ Vercel            │
 │ (max_tool_calls │   │ LinkedIn never fetched        │   │ sessions, runs,   │
 │ on every call)  │   └───────────────────────────────┘   │ caches, contacts, │
 └─────────────────┘                                       │ allowances, spend,│
                                                           │ companies, facts  │
                                                           └───────────────────┘
```

Who decides what:

| Layer | Decides | LLM? |
|---|---|---|
| `research_agent.py` | which tool next, what to say | yes (agent model) |
| `policy.py` | whether a call may run, what it costs, when the turn stops, which emails a reply may contain | no |
| `toolkit.py` + pipeline modules | how the work is done; each fact is checked against its source | only inside specific tools (search, extraction, people classification) |
| `api.py` | access, streaming, sessions, endpoints | no |

## Data flow: one message to a qualified table

Example: *"I work at Northwind. Find me potential customers."*

1. **Browser → `/api/chat`.** The browser sends `{message, session_id, selected}`, where `selected` is the domains ticked in the table. Greetings and noise are answered without the agent, charged as small talk. A first message that is only a company's name or website (`standalone_company` in `intent.py`) gets a note telling the agent that company is the seller and to research it, set the target and search without asking. Everything else needs live access (`require_live`: API key, public allowance or access code, today's spend under the cap).
2. **Charge the turn.** `Policy.begin()` takes one *message* from the visitor's allowance (429 if none are left). The session loads from the `sessions` table, or a new one starts, and the user message is saved at once (a checkpoint).
3. **Agent loop** (`run_turn`). Each model call gets the instructions, the briefing (what earlier turns established) and the tool specs. While no seller or target is known, it also gets OpenAI `web_search`, capped by `max_tool_calls`. The loop runs for at most 12 steps, the turn's time limit, and $0.20.
4. **Seller.** `read_website` may read only sites whose name the user wrote (or the saved seller's site), through the polite scraper. Other pages are listed product, pricing, docs and customer pages first. When a homepage has almost no text (a JavaScript shell), it tries same-name sites that exist in DNS (looked up together, 3 seconds at most): `platform.`, `developers.`, `docs.`… subdomains, which belong to the same owner, then other endings such as `.ai`, which count only when a site already shown to be the owner's links or redirects to them. It lists the rest in `related_sites`. A hosting service's customer (`acme.github.io`) or a subdomain gets no same-name sites, and a redirect to a site with another name (an acquirer, a parking page) is refused. **Customer evidence** (`prospect/customers.py`, no AI): each page read also keeps the organisations its markup names, which the page text loses or buries: logos (alt text, title or label, with their own wording such as "Logo of X, an Acme partner" and the heading above them), testimonial attributions ("Head of Marketing at X"; a past role such as "Previously VP at X" is not one) and links to case studies or to posts about a company the page names. `read_website` shows them as `customer_evidence`, ahead of the pages so a long page can't push them out. The main read takes in the site's best customers or case-study page when the pages read include none (one more polite request), and other pages are listed customers' stories first (a blog post about a company the site names included), then product, pricing and docs pages. `save_seller` records a profile: facts by category (offering, capability, use case, business model, value proposition, kind of customer, partner, market), each with its source, and **customers**: every organisation the sources name, as `customer`, `partner` or `mentioned` (a logo or name with no stated relationship), with its evidence, page and, when the source says, its industry, use and problem. The code keeps `customer` only when the seller's own site shows it: a quoted passage naming the organisation and the seller (or saying it uses or chose something), a testimonial by its staff, or a story about it. A logo alone is recorded as `mentioned`, or `partner` when its wording or heading says so; a name not on the page cited is rejected; one from a search result is kept unverified. Logos and testimonials the agent didn't record are added as `mentioned`. Verified customers go into the seller cache and, grouped by relationship, into the briefing. A fact is kept only if its source URL was read or appeared in a search this session, and is *verified* when its quote is on a page of the seller's own site: its website, or a same-name site one of its sites links or redirects to. A quote from any other site is kept as unverified. Inferred `opportunities` are kept apart and must build on saved facts. Saving the same seller again adds to the profile, and the tool reports categories still missing.
5. **Target.** As soon as the seller is saved and the segments and criteria are set, the stream sends them (a mid-turn `state` event), so the segment tabs and the criteria show while discovery runs. `set_target` is refused until a seller the user named is saved. It produces 1-3 customer segments, as many as the evidence supports. Each is one kind of organisation (an industry, or, for a horizontal product, the model, size or function its customers share), with the seller's offering it would buy and the need that offering meets, 3-5 weighted criteria (normalised to 100), look-alikes to exclude, **buyer_roles** (2-4 titles to contact), the saved customers and facts it rests on (`customer_evidence`, `fact_evidence`) and its accessibility; assumptions are shared. Each segment also names its `workflow`: the work these organisations do themselves that the offering supports. The code ranks the segments (`rank_segments`, no AI): confirmed customers of that kind 3 points each (up to 3), cited facts 1 each (up to 3), a saved offering 1, and a need as a required criterion 1. Logos earn nothing. Accessibility (the model's inference) only breaks ties, then the agent's order. The first is the one searched, and `priority_reason` says why in one sentence (built from that evidence), for the reply. It is refused when a criterion only restates its segment, names the seller or restates its offering (circular), or asks what another criterion asks (redundant); when an offering isn't in the seller profile; when two segments are the same kind; when it rests only on logo-only names or cites no saved fact or confirmed customer, when it has no workflow or buyer roles, or when the seller confirms at least two customers and no segment cites any. Several segments may buy the same offering. Each segment has its own results table (a *run*); new criteria start a new one. The session keeps every segment (`segments`) and which is in use (`segment`); `target`, `icp`, `run_id` and `buyer_roles` mirror the one in use. `discover_companies` and `research_companies` take a segment name to work on another. They share the turn's caps, and a company found for one segment isn't found again for another. The user switches segments above the table (`POST /api/sessions/{id}/segment`, free).
6. **Discovery** (first paid tool). The policy turns the message into one *search*; the message is refunded. `search_companies` runs one or two web-search calls (≤3 searches each) returning candidates. `confirm_candidates` fetches each candidate's homepage. It rejects directories and social sites, pages that don't show the organisation's name, look-alikes, the seller itself, companies already found and the seller's **confirmed customers** (by name, by the other script of a two-script name, or by the domain its logo links to; listed as "Already a customer of the seller", and the search is told to leave them out). Partners and names shown on the seller's site are researched like any other company and labelled (`seller_relation`): the explanation says how the seller's site names them. A wave of checks waits `CONFIRM_WAVE_SECONDS` (6) at most per site: a site that hasn't answered by then gives its place in the wave to the next candidate and is decided when it answers, or listed as not needed. Confirmed companies go into the run and appear in the table straight away (the stream polls the run every second); the homepage each check read is kept (`verified:<domain>`) for research to start from. When fewer than the requested number check out, the result says why (`short_reason`, also in the run's funnel, a progress line and the fallback reply): a limit lowered the count, a second search wasn't allowed (and which limit refused it: searches used, spending cap, turn budget or time), or the searches found no more.
7. **Research.** Every company of the batch at once (`PARALLEL_RESEARCH`, 10 by default, at most 16): each is its own website, so a slow site holds only its own row, and companies a second search confirms start straight away instead of waiting for the first batch. Each site still gets one request at a time, its delay apart: fetchers of one site share its robots.txt (re-read after 15 minutes) and the time of its last request (`_Host` in `scraper.py`), across verification, research and follow-ups. Cache check → `scrape_company` (the verified homepage, then up to 3 pages chosen for the criteria) → `enrich_company` (one model call, structured output). Every *confirmed* or *rejected* answer needs a quote, and Python checks the quote is on the cited page, else it becomes *unknown*. The model writes what the passage says (`reading`) before judging it; a passage that shares the criterion's words but not its meaning is kept as *set aside* (shown, never scored), and each answer keeps the line around its quote (`context`). Research cached by the earlier extraction isn't reused (`EXTRACTION_VERSION` in the cache key). → `score_company`:
   - **attribution** (D-027, `prospect/attribution.py`): a verified confirmed quote must also establish its criterion. Code classifies the statement (its own operations, technology it uses, its own figures, identity, offering, what it sells, its customers, a testimonial, general content, a plan, a hiring requirement) and what the criterion is about. It lowers only: a passage that can't show the criterion is set aside as unknown (`set_aside.by = "attribution"`, never negative), and one that only suggests it becomes indirect (`attribution_note`). The model's `passage_is` can lower an answer the rules found unclear, never raise one;
   - deterministic: each criterion's evidence is *direct* (full points), *indirect* (half, none if required), *contradicts* or *missing* (no points). The extraction schema requires a strength for every answer (`direct`, `indirect` or `none`, never null); a confirmed answer without one is stored as indirect and flagged (`strength_note`, shown in the panel), never counted as direct. Only answers stored before strength existed (no `strength` key at all) count as direct; the score, the coverage (weight with evidence either way) and the ceiling (score if every missing criterion were confirmed) are separate numbers;
   - a contradicted *required* criterion means *Low*; a required one not confirmed directly means *Needs review*;
   - *High* also needs a *need* criterion confirmed directly (fit alone makes *Medium*);
   - with every required criterion confirmed, the fit is the score's tier, and missing evidence only means *Needs review* when it would otherwise be *Low*; criteria without required ones keep the earlier rule (*Needs review* whenever missing evidence could change the tier);
   - **segment membership**: the same extraction call says whether the company is itself the segment's kind (`in_segment`, `outside` or `unclear`, with a quote checked on the page, else unclear). One its website shows to be another kind (a vendor or agency serving that kind, another business) is *Low* whatever its points; one whose kind isn't shown can't be *High* (*Needs review*). Research from before membership was judged scores as it did. The research cache key names the segment too;
   - a follow-up looks for the missing evidence whenever it could change the tier, and a hiring or staffing criterion may read jobs pages; while it runs, the first answers are shown scored with `refining: true` (a *preliminary* score, marked in the table and the company panel), and only the final answers are cached; a follow-up cut off by the turn's end keeps the preliminary answers;
   - the explanation says why, with need and fit points, what is contradicted or set aside, and what is missing and could add.

   Each criterion is required or a signal, and a customer need or a product fit; weights are capped at 40%. Scrapes are cached 7 days per domain; answers per domain and criteria (so new weights rescore for free).
   **Company facts** (Phase 1a, `prospect/intelligence.py`; `COMPANY_FACTS`, on by default). These are company-level, reused by every seller, and never written into the research cache.
   - **Identity first:** `companies.resolve` gives the company its canonical record. A redirect becomes an alias domain, and an uncertain match becomes a pending identity match.
   - **Reading in the background:** when the website source was checked within 7 days, its stored facts are reused with no request. Otherwise a background thread runs, during the research model call, `sources.gather`, which runs the available providers (today only `WebsiteProvider`). It reads up to `FACT_PAGES` (5) fact pages linked from the pages already fetched (careers, a job board, about, locations, events, resources, news) and extracts facts with rules, no model (`site_facts.py`): headcount, locations, hiring, activities, a parent company and technology.
   - **First-party job boards** (`JOB_BOARDS`, on): next, `JobBoardProvider` reads the company's own Greenhouse, Lever, Ashby or Workday board.
     - **Finding it:** a board linked from the pages read, or a guess confirmed by its postings naming the company and its page linking the domain.
     - **What it records:** postings with the board's own posting date and the field it came from (Greenhouse `first_published`, Lever `createdAt`, Ashby `publishedAt`, Workday `startDate` for detailed postings; no fallback to an edit date), work types, and posting statements by class (`job_text.py`). The newest 80 postings per board are kept, and each board's full and kept counts go on the source row (`sources.meta.boards`).
     - **D-024:** stated practices count as direct only with `JOB_TEXT_EVIDENCE` on (off).
   - **Recording:** `observations.record` writes, confirms, supersedes or closes facts, and `coverage_checks` notes what was checked.
   - **Time limit:** research waits for the thread at most `FACT_SECONDS` (25), then goes on without the facts.
   - **The second look, with routing** (`retrieval.py`, D-026): when a company's open criteria could change its fit, `Researcher._follow_up` plans, per open criterion, the sources that could answer it.
     - **Order:** unread pages of its site first (free). Then, for the owner with `PAID_LOOKUPS=auto`, search on its own domain (Tavily) and provider records (TheirStack), within the caps (`sources/budget.py`).
     - **What it keeps:** facts found are stored as observations and added to the assessment's fact ids. Up to `FOLLOW_UP_PAGES` + `DEEPER_PAGES` pages are read in one small call.
     - **Evidence levels:** answers from another site's page count at most as implied (`_cap_third_party`). A required criterion only implied can be upgraded only by a direct statement on its own pages.
     - **The record:** the plan, with each step's outcome, is stored as `evidence_plan`.
   - **Research deeper:** `POST /api/runs/{id}/companies/{domain}/deeper` runs the same second look for the open criteria the owner asks about (`Researcher.deeper`), with supporting evidence gathered too. Paid sources run only for the owner; others get the free sources.
   - **The company panel** (`company_view.py`, in `run_view`) gets:
     - **`why`:** assembled from verified quotes;
     - **`intelligence`:** the facts cited, with source, verification, observed and checked dates, and refresh policy;
     - **`missing_info`:** open criteria, what was checked, and what could still answer them;
     - **`signals`** (Phase 2, PR 2.1), only for High, Medium and Needs review: the 90-day window, each signal type's state and reason, and up to 10 events with their date meaning, source, quote and checks. `outreach_allowed` is false for Needs review.
   - **Buying signals** (Phase 2, PR 2.1, `prospect/signals/`): after the final qualification update, `Researcher._signals` scores the fit. When it isn't Low, `lookback.snapshot` runs on what fit research stored: no requests, no model, about 2 ms a company, and a failure is only logged.
     - **Events:** `hiring.detect` turns each first-party posting dated in the last 90 days into an event (`role_posted`, or `leadership_role` for C-level, VP, Head or Director). The date is the posting date, labelled as such.
     - **Storage:** `events.record` fingerprints the company, type and key (normalized title, location and date), so the same role on two boards is one event with corroborating evidence, and a second look-back adds nothing.
     - **Excluded:** undated postings, future dates and reposts (the same title within 30 days after one closed).
     - **Baseline:** postings present at a board's first read are marked `is_baseline` (`observed_via` lookback).
     - **Hiring surges:** `hiring.detect_surges` needs 28 days of repeated reads of the same board.
     - **States:** `signal_coverage` keeps one of four per signal type and window. "Not researched" is the absence of a row. Insufficient coverage covers no board, undated postings, too little history, or a cut read that could hide a posting in the window.
     - **Announcements** (PR 2.2, `NEWSROOM`, on): before the look-back, `signals/news.read` reads the company's own newsroom and feeds (`sources/newsroom.py`), starting from links fit research found, within `NEWSROOM_REQUESTS` (6) requests and `NEWSROOM_SECONDS` (10), reused for 7 days. `signals/announcements.classify` types each headline by rules (leadership, funding, geographic expansion, new location, product launch, business expansion, hiring plan) and checks whose event it is. Every typed item is an `announcement` observation; `news.detect` makes events only from verified ones (the company's own, dated, specific). `published_at` is the announcement or posting date; `occurred_at` only an event date the text states (D-030).
     - **Technology** (PR 2.3, `signals/tech.py`): `technology` from statements in the company's own postings that its team works in or plans a named tool (dated by the posting) and TheirStack's first-found dates; `technology_change` from a tool newly detected on a page an earlier read didn't show, confirmed by a later read. Fact research logs each read of pages with assets by fetch time (`technology_reads`). Removal is only an indicator, shown in the view's `technology_history` (D-031).
     - **Provider records and web news** (PR 2.3, paid, owner only, on demand: `POST /api/runs/{id}/companies/{domain}/signals/check`, `signals/paid.py`): TheirStack postings, monthly series and funding become supporting events or corroborate first-party ones (`signals/provider.py`); Tavily searches the announcement types still insufficient and the pages found are judged by the newsroom rules with their credibility (`signals/web_news.py`). Neither ever makes a type "no signals found".
     - **Relevance and prioritization** (PR 2.4, D-032): `run_view` builds the run's segment lens (`signals/relevance.lens`: offering, segment, workflow, buyer roles kept in the run meta) and `signals/assess.company` grades each event in the window by rules (direct, indirect, irrelevant; five stored answers; current, historical, planned or technology indicator; the reasoning, labelled inferred). Grades are stored in `signal_assessments`, never in `events`. `signals/prioritize` scores timing without fit points, folds correlated events into one cluster per function, round, person, tool, place or product, and orders the run: fit tier, signal state, timing, fit score; Needs review capped at Watch, Low never ranked. The run view returns `priority` and each event's `assessment`.
     - **Seller independence:** events are company facts, reused by every seller. Relevance, why now and the angle come in PRs 2.4–2.5.
   - **Scoring:** the facts are passed to scoring as `company["observations"]`. `fact_checks.support` fills unknown answers at the level of each fact kind (D-023), and answers cite `observation_ids`. The follow-up skips criteria that facts settle.
   - **Runs** keep the fact ids (`facts`). `run_view` loads them, marking the stale ones.
   - **Older research:** research cached before 1a scores exactly as before when it has no facts.
8. **Reply.** The agent writes the reply from tool results: each company's fit, score and `why` as scored. When it judges a scored quote doesn't show its criterion, it calls `set_aside_evidence` (free, no AI), which turns that answer into *unknown* with the quote kept and rescores, so the reply and the table agree; it can't confirm anything. `policy.review` sends it back to work at most twice: for a permission question, a workflow stopped half-way, or a discovery that found nothing. Control characters are stripped, and any email address the tools didn't return is replaced by `[no published email]`. **When the reply can't be written** after the turn did work (the agent's model call fails, the step limit ends the turn without a reply, or less than `REPLY_MIN_SECONDS` is left before the request's limit), the reply is built from the stored results instead (`prospect/recovery.py`: seller, segment, each company's fit, score and coverage as scored, what wasn't researched; no model call). Its first line says the research finished but the summary failed, and why; the failure goes to the turn log (`outcome`), the session's `turn_logs`, the server log and the stream's `done` event (`recovered`). A model failure before any work is still an error, and its reason is kept with the session (`last_error`, internal). A turn that never replied (an error or a cut-off) is noticed on the next message: "continue" then gets the results from the table for free if research is settled, and anything else reaches the agent with a note not to repeat finished work.
9. **Stream end.** The final `state` (session view, including `buyer_roles`) and `done` (usage, seconds, what was charged, latency milestones) events. Milestones count seconds from when the server received the message: first progress line, seller saved, criteria ready, search started, candidates found, first company visible, research started, first scored (a preliminary score counts), all scored, first final, all done, reply, plus each company's stages. They are also in the turn log (`prospect.turns`) and the session's `turn_logs`. The session is saved after every tool, so a cut-off turn keeps its work.

## Data flow: contacts (optional)

Started either by a message (*"Find their CTOs."* → `find_contacts`) or by the **Find contacts** button (`POST /api/runs/{id}/contacts`). Both cost one *search*.

1. **Which companies.** In the agent: the ones the user named, else those ticked in the table, else High fit (Medium if there is no High), at most 6. With the button: High fit, all, or the selection.
2. **Which roles.** The ones the user asked for, else the target's `buyer_roles` (the button is pre-filled with them).
3. **People** (`ContactResearcher`, per company, 4 in parallel):
   - **Team pages:** the pages the homepage links to; if they name nobody, the pages the site's sitemap lists (robots.txt names the sitemaps, else `/sitemap.xml`; at most 4 files, article and product lists skipped, never a page in another language); then common paths (only those the sitemap lists, when it lists pages). At most 3 pages and 6 attempts. A listing's further pages (`rel=next`, *Next*, `?page=N`, `/page/N`) are followed, at most 4, stopping when a page repeats. People come from JSON-LD and name/title pairs (a title broken across lines is joined); quotes and testimonial blocks are removed first, and a page that mostly names people at other companies (customer quotes, a partner directory) is skipped. A model reads the page only if that finds nobody. Reads are cached 7 days (`TEAM_VERSION`: reads by an earlier version are redone); a read cut off by a timeout or a server error isn't cached.
   - **Current staff only:** a title naming another employer (*CEO at Box*, *CEO, Engaging.io*; not *VP, Engineering* or the company's own name), a former, retired or emeritus role, or a partner-program entry (*Gold Partner*) is left out.
   - **Web fallback**, when the site names no one in the target role: one web-search call (≤2 searches). A person is kept only if the source page loads and shows both their name and title. LinkedIn and other restricted sites are never fetched.
   - **Ranking:** by title rules, then one classification call (Decision-maker / Influencer / Other); *Other* is dropped. The top 3 per company are kept. In the rules, board, advisory-board and investor roles are *Other*, and so is an executive in people, marketing or client service unless the roles asked for include that function.
   - **Profiles:** up to 6 bio pages per company, 3 at a time (each its own fetcher; the site's robots.txt and pacing are shared, so it still gets one request per delay), give the bio, published emails and LinkedIn links. A profile the listing doesn't link is found in the sitemap by the person's name.
   - **Time:** each company has `CONTACT_COMPANY_SECONDS` (40); after that nothing more is fetched and what was read is used.
4. **Emails** (`email_waterfall.find_work_email`): first an address published on the team page, then one on the profile page. No address is ever constructed or guessed.
   - **Published:** shown on a public page, with its source.
   - **Verified:** only from a verification service. The waterfall has none; the owner-only Hunter check below can verify, outside the run.
   - **Unavailable:** nothing published.
5. **Progress and results.** Each status change goes to the agent's progress stream ("Reading X's team pages", "2 contacts at X"). Contacts are stored per run (`run_contacts`), so each segment has its own, and appear in the People tab; the agent's briefing includes them for follow-ups. A search that can't read a site (an error, or no team page found this time) keeps the contacts an earlier search found there. The summary (chat), the agent's `found` / `in_people_table`, the People tab and its CSV all count the same stored rows: the summary names the segment, says which contacts were kept, and gives the table's total when earlier searches add to it.

Each contact row: name, title, company, persona fit and reason (labelled inferred), work email + status + source, LinkedIn + where it was linked from, source page, research date. It can be exported as CSV from the people shown: contacts with emails (default), verified emails only, or all, with each company's fit score and the segment. Companies shows each company's contact and work-email counts, which open People filtered to it.

## Data flow: Hunter lookup (optional, owner only)

`prospect/hunter.py`, `frontend/src/components/research/use-hunter.ts`; setup and rules in [HUNTER.md](HUNTER.md). On only when `HUNTER_API_KEY` and `LIVE_ACCESS_CODE` are set, the request carries the code, and (on Vercel) the store is Postgres. `GET /api/config` reports it as `hunter_enabled`.

1. **Click.** In a live run's contact panel the owner clicks *Verify with Hunter* (a published company-domain address) or *Find email with Hunter* (none published). The browser sends only the run and contact ids (`POST /api/runs/{id}/hunter/{contact_id}`); the server reads the contact from the run.
2. **Claim.** One transaction inserts a 60-second lease in `hunter_cache` (keyed by a hash of domain, name and published address) and adds one to this month's `hunter_usage` row, both conditionally, so parallel requests and servers can't exceed `HUNTER_MONTHLY_REQUESTS` or look the same person up twice. A cached answer (7 days) returns at once; a live lease returns 409; the cap returns 429. Either refusal rolls the transaction back.
3. **Request.** One HTTPS GET to `api.hunter.io` (key in the `X-API-KEY` header, no redirects or retries): Email Verifier with the address, or Email Finder (Found) with name and domain. A found address must be at the domain, `provenance: found`, sourced and for the same person; Hunter's status maps to Verified, Catch-all, Invalid or Unverified. Provider errors become plain messages; their text is never passed on.
4. **Automatic pass.** After an owner's contact search finishes (chat or button) and the reply is in, the browser calls `POST /api/runs/{id}/hunter/auto` once. `hunter.auto_enrich` claims the search in `hunter_auto` (one pass per search), picks its contacts with no published address and no cached answer (decision-makers first, by relevance, at most `HUNTER_AUTO_MAX_PER_SEARCH`), runs steps 2-3 for each and streams each result (NDJSON). It stops at the monthly cap (those contacts are skipped, not failed) or the first provider failure; nothing retries on its own. The owner's *Retry skipped* (`POST /api/runs/{id}/hunter/retry`, `hunter.retry_skipped`) runs the same pass over every contact with no cached answer, so successful lookups and "not found" answers are never repeated. Progress and the summary are owner-only, in the browser (a local note, never sent to the agent or saved).
5. **Store and show.** The result is written over the lease for 7 days and returned. The browser lays it over the run's contacts for the People table and panel only (`use-hunter.ts`); on reload `GET /api/runs/{id}/hunter` restores it with no Hunter call. Runs, sessions, the agent's briefing and the public `contacts.csv` never contain it; the owner's export uses `GET /api/runs/{id}/hunter.csv`.

## Conversation layer: next question, quick replies, chat actions

`prospect/conversation.py` decides, without a model call, the one question the app asks after a reply and up to three quick replies (chips). It reads only stored state: companies and their fit, contacts and their emails, the segments and which are searched, running jobs and an interrupted turn.

1. **Next step.** `options()` lists every step worth offering for the state, best first, and `suggest()` takes the first one the user hasn't declined or already done.
   - After research, it names the strongest prospects and offers their decision-makers: "Helply fits best. Find their CTO or Head of AI?".
   - When nothing qualifies: refine the criteria or try the next unsearched segment ("Most websites don't state the required criteria plainly…"). If no site could be read: search again.
   - After contacts: search the qualified companies not searched yet, else export the contacts. After that export, the next unsearched segment ("Search language-learning apps next?"), else more companies.
   - Nothing is suggested while a job runs, or when the agent itself just asked something.
   - A "no" is kept per segment's results (`declines`, keyed by `results_key`), so it holds across segment switches until those results change; the next option is offered at once.
   - Finished exports are kept as `completed` fingerprints (run, contact count, emails); new contacts make exporting worth offering again.
   - A search for companies whose contacts are already in the table is answered "already searched", for free.
   - The question, its `pending` action and the chips are kept in the session (`next`) and sent in every `state` view. The question is also kept with the assistant message it follows (`ask`), so a reload shows it.
2. **Replies.** `resolve()` turns a chip (`action`) or a message into a step, read against the open question.
   - Affirmations ("yes", "sure", "continue") run the pending action; negations decline it.
   - "more" means contacts at the remaining companies when that was asked, else more companies. "next" means the offered step, else the next unsearched segment. "all of them" and "both" mean every company.
   - "only high fit", "export", "find the CEOs", "show people", a segment's name, "set X to 10", "remove X" and "find more" are understood directly.
   - A question, or anything else, goes to the agent.
   - A "yes" to a question with two ways on asks which one, for free.
   - A chip that no longer matches the state is checked against it (already done, nothing left) or read as its words.
3. **Steps.**
   - Free steps (filter, view, export, segment switch, rescore by new weights, decline) answer at once with a short app reply. They also send `ui` events the browser applies: filter the table, switch Companies/People, download the CSV, open the criteria editor, start the owner's Hunter lookups.
   - Paid steps (contacts, research again with new criteria) need live access and take one *search*, refunded on failure. They use the same functions as the toolbar buttons (`_contact_search`, `_apply_criteria`, `_switch_segment`).
   - With no search left, a paid step is answered in the conversation (`limit`), nothing is charged, and only free steps are offered after it. The same applies after an agent turn that found today's searches used up.
   - Anything else is an agent turn; when it accepts an offer, the agent gets the request as a developer note (`ACCEPTED`).
   - Changing criteria that need new research asks first ("Go ahead?": *Research again* / *Keep criteria*).
4. **What the agent is told.** The briefing has a `conversation` part:
   - the app's open question and what a "yes" to it means;
   - the offers the user declined;
   - per segment, what was done (companies searched, contacts found with email coverage, exports).

   Its replies are 2-4 sentences. They don't repeat counts, scores or lists the table and summary show, and never end with a question: the app asks the next one.
5. **One summary per turn.** Assistant messages carry `kind` (`research` or `contacts`, from the tools the turn ran or the paid step), so the browser shows the same summary live and after a reload.
   - A research turn shows the counts, the agent's short take (a paragraph of at most 600 characters with no list; longer replies stay under *Research details*), the top matches, then the question.
   - The latest contact search shows one summary built from the People table: people and companies, work-email coverage, companies with no one matching. For the owner, it updates in place as the automatic Hunter pass runs ("Looking up missing work emails · 1 of 2", then "1 found by Hunter"), and the question waits until the pass ends. There is no separate Hunter note.
   - Steps and usage of any turn sit in one collapsed disclosure.
6. **Toolbar searches join the conversation.** The Find contacts button sends the conversation's `session_id`. The search holds the conversation's lock while it runs (a chat "yes" meanwhile gets 409). Its summary is added as the app's reply (`kind: contacts`), and the next step follows it.
7. **One request at a time.** Each chat, criteria, segment and button contact search claims the session's row in `turn_locks` (an atomic upsert, held until the work ends or `MAX_RUN_SECONDS + 30`). A second request meanwhile gets 409, so a double click or two tabs can't charge twice. The browser also disables a chip once picked.
8. **Hunter** stays owner-only and browser-side. The chip "Find N missing emails" and Hunter's counts in the summary are worked out in the owner's browser and never reach the server, the session or the agent.

## Other flows

- **Edit criteria** (`POST /api/sessions/{id}/criteria`): the same criteria with new weights rescore in place, for free. Changed criteria research the same companies again in a new run, costing one search (cached pages are reused).
- **Reload**: `?session=` → `GET /api/sessions/{id}` restores the conversation, the criteria and the table.
- **Sample**: the cached demo through the legacy `/api/icp` + `/api/runs`. It never calls OpenAI.

## Where cost is controlled

| Control | Where | Value (env-overridable) |
|---|---|---|
| Live access (key, public allowance or code, daily cap) | `access.live_status` | `MAX_DAILY_SPEND_USD` 2.00 |
| Visitor allowances per IP per UTC day | `limits.py` | searches 3, messages 10, small talk 20 |
| One end-to-end request = one search | `Policy._charge_search` | |
| User text sent to the model | `api.py` request models, `icp.validate_icp` | messages and prompts 4,000 characters, persona 500; criteria at most 10, labels 200, descriptions 1,000 |
| Turn: model calls, own searches, reads, discoveries, researched, contact companies, seconds, USD | `Policy` + `config` | 12, 3, 5, 2, 6, 6, 270 s, $0.20 |
| Free message turns (no search charged yet) | `Policy.budget`, `paid_only` | $0.05, then ≤3 steps toward paid work |
| Paid tools reserve their worst case and shrink to fit | `Policy.room_usd`, `toolkit._affordable` | $0.045 per discovery call, $0.006 per company researched, $0.03 per contact company |
| Find contacts button | `api.find_contacts` | 6 best-scored companies |
| Searches inside one model call | `max_tool_calls` | discovery 3, people 2, strategist 2, agent = turn's remaining |
| Contact job AI calls | `contacts.py` | 40 per run |
| Hunter requests (owner only: automatic after a contact search, or per click) | `hunter.enrich`, `hunter.auto_enrich` | `HUNTER_MONTHLY_REQUESTS` 10 per UTC month; `HUNTER_AUTO_MAX_PER_SEARCH` 5; 7-day cache per person; one automatic pass per search |
| Running work reserves budget | `access.spent_today` | $0.10 per running search |
| Spend ledger | runs (research, contacts) + daily keys (agent, planning, small talk, persona) | estimates from token counts |

See `docs/PRODUCTION_READINESS.md` for the review of these controls and their remaining gaps.
