# AI Prospect Research Agent

**From a company website to qualified prospects and decision-makers.**

[Live demo](https://ai-prospect-research-seven.vercel.app) · [60-second walkthrough](docs/media/ai-prospect-research-demo.mp4) · [Architecture](docs/ARCHITECTURE.md)

![Scored prospects with the evidence behind one company's score](docs/images/desktop-evidence.png)

Tell the agent which company you work for, or describe the customers you want. It researches your business, turns the brief into weighted criteria, finds companies on the web (or takes your list), reads each website and scores it with a quote and source for every answer. Then it finds decision-makers and their work emails and exports a CSV.

The live demo opens with a free, pre-researched sample. Live research is limited to a small daily allowance per visitor.

## Features

| | |
|---|---|
| **Conversational agent** | One OpenAI model with function calling plans each turn: research the seller, set the target, discover, research, reply. Policy code with no LLM decides what each tool call may do and what it costs. |
| **Editable criteria** | Plain English becomes 4–6 weighted criteria (total 100). Changing a weight rescores the table for free. |
| **Company discovery** | Web search finds candidates. Each official website is loaded and checked before it is researched, and look-alikes (competitors, integrators) are dropped. |
| **Evidence-based scoring** | Each criterion is confirmed, rejected or unknown, with a quote that must appear on the cited page. Scoring is deterministic Python, not a model. |
| **Decision-makers** | Team pages are read for names and titles, which are ranked against the roles you want to reach. Emails are never guessed. |
| **Hunter (owner only)** | An automatic Hunter pass adds sourced, verified work emails for the owner. Visitors and shared links never see Hunter data. |
| **Export** | Company and contact CSVs. You can choose contacts with emails, verified only, or all. No API calls. |
| **Cost controls** | Caches, per-turn and per-message budgets, a daily spending cap, visitor allowances and a monthly Hunter cap. |

## Walkthrough

[![Watch the 60-second walkthrough](docs/images/demo-poster.jpg)](docs/media/ai-prospect-research-demo.mp4)

The first half is the live app with its built-in sample (real research on 8 public company websites). The second half runs in the offline test environment (`e2e/mock_backend.py`): the companies, people and emails there are fictional, and no paid API was called.

| Criteria from a brief | Contacts with work emails | Email coverage per company |
|---|---|---|
| ![Criteria](docs/images/desktop-criteria.png) | ![People](docs/images/offline-people.png) | ![Companies](docs/images/offline-companies.png) |

![The same flow on a phone](docs/images/phone.png)

## Architecture

```mermaid
flowchart LR
  U[Browser<br/>Next.js + TypeScript] -->|/api, NDJSON stream| A[FastAPI]
  A --> R[Research agent<br/>OpenAI function calling]
  R --> P{Policy<br/>no LLM}
  P --> T[Tools]
  T --> W[Website reader<br/>robots.txt, public URLs only]
  T --> D[Discovery<br/>web search + site check]
  T --> E[Extraction<br/>structured output + quotes]
  E --> S[Scoring<br/>deterministic]
  T --> C[Contacts<br/>team pages, ranking]
  C -. owner only .-> H[Hunter API]
  A --> DB[(Postgres on Vercel<br/>SQLite locally)]
```

- **The model reasons; code enforces.** The agent chooses its tools. Grounding rules, allowances, per-turn caps and the daily spending cap are checked in `prospect/policy.py` before every paid call.
- **Every claim is checked.** A quote that isn't on the page it cites is downgraded to unknown and earns no points.
- **One request, one stream.** There are no background jobs. Progress streams to the browser as NDJSON within Vercel's 300-second function limit.
- **Hunter stays private.** Hunter runs only for the owner's access code and is stored apart from the shared run. The API key never leaves the server.

More detail: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), [docs/HUNTER.md](docs/HUNTER.md) and the sections below.

## Quick start

```bash
# Backend (Python 3.10+)
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env          # add OPENAI_API_KEY for live research (optional)
uvicorn api:app --reload --port 8010

# Frontend (Node 20+), in a second terminal
cd frontend
npm install
npm run dev                   # http://localhost:3010
```

Without an API key the sample works in full: criteria, scoring, evidence and export.

## Tests

None of the tests below call a paid API.

- **Backend:** `cd backend && pytest`. 733 tests using a fake HTTP and a fake OpenAI client. Set `TEST_DATABASE_URL` to run the store tests against Postgres as well.
- **Browser:** these Playwright suites drive the real frontend in Chrome against `e2e/mock_backend.py`, the real backend with OpenAI, websites and Hunter faked.
  - `e2e/agent_ui.py`: 29 scenarios.
  - `e2e/mobile_ui.py`: 3 scenarios at phone and small-tablet sizes.
  - `e2e/hunter_ui.py`: 6 scenarios.
  - Each file's header explains how to run it.
- **Frontend:** `npm run lint`, `npx tsc --noEmit` and `npm run build`.

## How to use it

The research conversation is on the left and the results on the right. On a phone they are tabs.

1. **Say who you are or who you want.** For example, *"I work at Northwind. Find me potential customers."* Or describe an ideal customer and add websites (paste them or import a CSV, up to 20).
2. **Review the criteria.** They come only from what you asked for. Edit labels and weights, or refine them with another message.
3. **Read the results.** Filter by fit, sort and search. Click a company to see its score, coverage and the quote and source behind each criterion. Sites that couldn't be read are listed separately, with *Retry*.
4. **Find contacts.** Choose the roles and the companies: high-fit, all, or the rows you tick. Contacts land in *People*, with email status and filters.
5. **Export, or ask follow-ups.** *"Why did you rank Plancorp highly?"* or *"Export the top 10."* Answers come from stored research, with no re-scraping.

## Business use case

A sales team selling **estate planning software** wants **independent US financial advisory firms serving high-net-worth individuals and families**. For each account they need to know: is this really an advisory firm? Is it independent? Does it serve wealthy families? Is it in the US? Answering that means reading each account's website. This tool reads the sites, shows the quote behind every answer so reps can trust it, and flags what still needs a human.

## Deployment (one Vercel project)

`vercel.json` defines two [Vercel Services](https://vercel.com/docs/services) in one project:

```
Browser ──> Vercel ──/api/*──> backend service (FastAPI, api:app) ──> OpenAI
                  └─ /*  ───> frontend service (Next.js)
                               backend ──> Neon Postgres (free tier)
```

- **No background jobs.** Research, discovery, retries and contact searches run inside the request
  that starts them. The response is a stream of the run's progress (NDJSON, one run view per line), so
  the work finishes before the function does. Each request must finish within 300 s (the Hobby limit).
- **Postgres in production, SQLite locally.** Vercel functions share no disk, so runs, caches, visitor
  allowances and the daily spending total live in Postgres when `DATABASE_URL` is set. Without it, the
  backend falls back to a temporary SQLite file in `/tmp`: the sample still works, but history isn't kept
  and live research stays closed to the public (counts kept per instance wouldn't hold).
- **Interrupted work.** If a stream ends early (tab closed, time limit), the unfinished part is shown as
  interrupted and can be retried.

**Environment variables (Project Settings → Environment Variables)**

| Variable | Required | Purpose |
|---|---|---|
| `OPENAI_API_KEY` | for live research | Without it, only the sample works. Server-side only |
| `DATABASE_URL` | yes | Set automatically by the Neon integration (Storage → Neon). `POSTGRES_URL` also works |
| `MAX_DAILY_SPEND_USD` | no (default 2.00) | Live AI stops for everyone for the day (UTC) at this estimated spend |
| `PUBLIC_DAILY_SEARCHES`, `PUBLIC_DAILY_MESSAGES` | no (defaults 3, 10) | Free allowance per visitor per day. Set both to 0 for code holders only |
| `LIVE_ACCESS_CODE` | no | Your own unlimited access: open the site once as `https://…/#access=CODE`. Also the key to Hunter lookups |
| `HUNTER_API_KEY` | no | Turns on owner-only Hunter work-email lookups ([docs/HUNTER.md](docs/HUNTER.md)); needs `LIVE_ACCESS_CODE` and `DATABASE_URL`. Server-side only |
| `HUNTER_MONTHLY_REQUESTS` | no (default 10) | Fresh Hunter requests per UTC month, misses and errors included. 0 blocks them |
| `HUNTER_AUTO_ENRICH`, `HUNTER_AUTO_MAX_PER_SEARCH` | no (defaults on, 5) | The automatic Hunter pass after an owner's contact search, and how many lookups it may start |
| `VISITOR_SALT` | no | A random string for hashing visitor addresses (defaults to one derived from the key) |
| `OPENAI_MODEL`, `MAX_DISCOVERED_COMPANIES`, `MAX_RUN_SECONDS` | no | Defaults: `gpt-4.1-mini`, 10 (companies per segment search), 295 |
| `AGENT_MAX_RESEARCHED` | no | Companies researched per message, across segments (default 10). Research stops earlier if the $0.20 message budget runs out |
| `PARALLEL_RESEARCH` | no | Companies researched at once (default 10, at most 16). Each is its own website, which still gets one request at a time with its delay |
| `CONFIRM_WAVE_SECONDS` | no | How long a wave of candidate checks waits for a slow site before going on without it (default 6) |
| `FOLLOW_UP_PAGES`, `RESERVE_PER_FOLLOW_UP_USD` | no | Follow-up research for companies whose missing evidence could change their fit: pages read at most (default 2) and the budget held for it (default $0.003). A follow-up runs only when the message's budget covers it after the companies still to find and research |
| `AGENT_MODEL` | no | The research agent's model (orchestration, seller research, segments and criteria, replies). Defaults to `OPENAI_MODEL`. Must have a price in `MODEL_PRICES` (gpt-6.2-sol, gpt-4.1, gpt-4.1-mini) or `MODEL_PRICES_JSON`, or live research stays off |
| `AGENT_REASONING_EFFORT` | no | Reasoning effort sent to a reasoning agent model (gpt-5 and later; never to gpt-4 models). Default `low`, which keeps billed reasoning tokens down for tool orchestration. Empty sends none (the model's default) |
| `SELLER_CACHE_DAYS` | no | Days a verified seller profile is reused by later sessions that name the same company or website (default 7; 0 turns it off). Only the company, website and facts verified on its own site are stored, never the summary, inferred opportunities or anything the user wrote. "Refresh the seller profile" researches it again |

**Public demo limits** (`backend/prospect/limits.py`, `backend/prospect/access.py`)

Anyone can try live research without a code, within a free daily allowance:

| Per visitor, per UTC day | Counts | Free and unlimited |
|---|---|---|
| 3 searches | a web search for companies, research on added websites, a contact search, a retry | the sample, viewing results |
| 10 messages | each message the AI answers: describing companies, answers to its questions, follow-up questions | filters, exports, greetings (an AI reply for the first 20 a day, then a built-in one) |

- A visitor is an IP address (an IPv6 /64 counts as one), stored only as a keyed hash that changes daily.
  Vercel sets the address headers itself, so they can't be forged. Counts are taken atomically in
  Postgres, so parallel requests can't exceed them.
- When an allowance is used up the visitor sees a plain message ("You've used today's 3 free searches…"),
  and the input shows what's left ("Free today: 2 searches and 9 messages left").
- **Daily spending cap, for everyone:** live AI stops for the day once estimated spend reaches
  `MAX_DAILY_SPEND_USD`. A search still running counts as at least $0.10, so many searches started at once
  can't all slip under the cap. This is what stops someone rotating IP addresses.
- **Outside the app:** keep auto-recharge off in OpenAI billing and load a small prepaid balance, so
  OpenAI can never charge more than that even if the estimate is off.

**Local development** is unchanged: run FastAPI on :8010 and `npm run dev` on :3010 (Next forwards `/api`
to FastAPI locally). Tests: `pip install -r requirements-dev.txt && pytest`. To run the store tests against
Postgres too, set `TEST_DATABASE_URL`.

## How the agent works

```
 "Who are you looking for?"  +  company URLs
            │
            ▼
   generate_icp ──► editable criteria (weights total 100) ──► user approves
            │
            ▼            ┌───────── per company, up to 10 at once ────────┐
   Python orchestrator ─►│ cache? ─► scrape_company ─► enrich_company ─►   │─► score_company ─► ranked table
                         │  (SQLite)   (robots.txt,     (OpenAI structured │   (deterministic,     + summary
                         │             public URLs)     output + quotes)   │    no AI)
                         └─────────────────────────────────────────────────┘
            │
            ▼
   Chat agent (function calling) ─► filter_prospects · explain_score · export_csv ─► UI actions
```

**Python orchestrates; the LLM does language work only.** The research run is a fixed pipeline, not an open-ended agent loop. That makes it predictable, cheap and honest about progress: the checklist is computed from the actual state of each company. The model is called in exactly three places:

| Tool | What it does | Where |
|---|---|---|
| `generate_icp` | Plain English → 4–6 weighted criteria (Python normalizes weights to 100) | `prospect/icp.py` |
| `scrape_company` | Homepage + 3 pages chosen for the criteria (product, pricing, docs, customers... matching the criteria's words, including the owner's docs subdomain), cached page by page; robots.txt, rate limits, public-only URLs | `prospect/scraper.py`, `prospect/evidence.py` |
| `enrich_company` | One structured-output call per company: profile + confirmed / rejected / unknown per criterion, each with a quote and URL | `prospect/enrichment.py` |
| follow-up | A company in the agent's research whose missing evidence could change its fit gets up to 2 more pages chosen for its unknown criteria and one small call on those only; it can only fill unknowns, never change an answer. Skipped when the message's budget or time can't spare it | `prospect/research.py`, `prospect/policy.py` |
| `score_company` | Points = weights of confirmed criteria; tiers High ≥ 80, Medium ≥ 50 | `prospect/scoring.py` |
| `filter_prospects` | Filter / sort stored results (score, fit, criterion, phrase on the website, headcount) | `prospect/tools.py` |
| `explain_score` | The evidence behind one company's score | `prospect/tools.py` |
| `export_csv` | CSV of selected companies, ranked | `prospect/tools.py` |

The **chat agent** (`prospect/agent.py`) is one model with function calling and no framework. It can only call the three read-only tools, so follow-up questions never re-scrape or pay for re-extraction. Tool calls become UI actions: filter the table, open a company, download a CSV. Without an API key, a small keyword router calls the same tools for common questions.

## The research agent (`POST /api/chat`)

A single agent that takes one message ("I work at StepFun. Find me potential customers.") from the
seller to a scored results table without stopping for confirmation. The UI uses it for every
conversation except the cached sample, which keeps the free flow above. The older endpoints
(`/api/icp`, `/api/agent`, `/api/runs/{id}/chat`) still work and are removed only after the agent
has been verified live.

```
POST /api/chat {session_id?, message}  ──►  NDJSON: session · progress · run (table) · message · state · done
        │
        ▼
research_agent.run_turn    one OpenAI model, one tool loop, one system prompt       REASONING
        │  sees: the conversation + a briefing from the session state
        ▼
policy.Policy.check        allowances, daily cap, per-turn caps, grounding rules       RULES (no LLM)
        │  a refusal goes back to the model as the tool result
        ▼
toolkit                    read_website · save_seller · set_target · discover_companies  EXECUTION
                           research_companies · find_contacts · query_results · (web_search)
        ▼
state (sessions table)     messages, seller + sourced facts, target, criteria, runs, usage
```

- **The model decides which tools to use**; the prompt describes a default workflow (seller → target →
  discover → research → reply) and names no company, industry or conversation path.
- **Grounding is enforced in code** (`prospect/policy.py`): the agent reads only the seller's site or
  sites the user wrote; the seller must be a company the user named, saved with facts whose sources it
  actually read or saw in search results (quotes on pages read from the seller's own site are marked verified); `set_target` is
  refused until a named seller is saved; the agent's own web search is only for the seller, so
  prospects come only from `discover_companies` and are scored only by `research_companies` (quotes
  checked); contacts only when the user's own words ask for them.
- **One end-to-end request is one search**: a turn costs one message; the first paid tool turns that
  into one search, which covers the rest of the turn. The daily spending cap is checked before every
  paid tool; the agent's own calls are added to the daily ledger, tool costs are stored with their run.
- **Per turn**: up to 12 model calls, 3 agent web searches, 5 site reads, 2 discoveries, 10 companies
  researched (fewer if the budget runs out first), and a time limit inside the host's function limit. The last call has no tools, so a
  turn always ends with a reply. A reply that asks permission, or a turn that stopped between stages,
  is sent back to work (at most twice).
- **Contacts are optional and never guessed**: the target comes with recommended buyer roles (chosen in
  the same model call, no extra cost), shown under the conversation and pre-filled in Find contacts.
  "Find their CTOs" (or the button, with companies ticked) runs the contact pipeline below on the
  companies named, ticked, or high-fit, one contact search per message, with each company's progress
  streamed. Contacts found with the button are in the agent's briefing for the next message. Any email
  address in a reply that the contact search didn't return is removed before the reply is shown.
- **Follow-ups build on the state**: "try fintech instead" sets a new target and fills a new table;
  "add acme.com" researches that site against the current criteria.
- **In the UI**: the agent's real tool events stream into the conversation as steps (folded into one
  line once the reply is in), and the table fills as companies are found and researched. Each reply
  shows what the turn cost and how it was counted. The conversation is kept on the server
  (`?session=` in the address restores it after a reload). The criteria in use are shown under the
  conversation and can be edited at any time: new weights rescore the table for free
  (`POST /api/sessions/{id}/criteria`), changed criteria research the same companies again (one
  search). Refused messages can be retried; a dropped or silent stream (45 s without an event; the
  server pings every 10 s) or an OpenAI refusal (no credits) keeps the results saved so far.
- **Live evaluation**: `cd backend && python -m evals.agent_evals [scenario ...] [--model NAME]` runs
  real conversations (real cost) and checks properties that must hold whatever the model decides.
- **Offline UI tests**: `e2e/mock_backend.py` runs the real backend with OpenAI and the web faked
  (a scripted agent, fake websites); `e2e/agent_ui.py` drives the real frontend in Chrome with
  Playwright against it. See the header of each file for how to run them. Nothing is spent.

## What triggers research

Greetings and filters are handled before anything is spent (`backend/prospect/intent.py`); the rest goes to a model:

| Message | What happens | Cost |
|---|---|---|
| Hi, Thanks, OK, test, asdfgh | A short reply saying what to do next. With live access it comes from the model (one call, no tools, under 80 tokens); otherwise, or past 20 a day, it is built in. Not used as research context | About $0.0001 with live access (counted in the daily cap), otherwise $0 |
| "wealth.com" or "Wealth.com" as the first message | Taken as your company: researched, customers chosen, companies found and qualified, without a question first | as for research |
| "for company Augmentus.tech" | The strategist reads the seller's site (and its most telling pages) and recommends 2 to 4 segments with decision-makers and buying signals | about $0.006 |
| "You tell me", "I'm not sure", "recommend something" | Picks the strongest segment and says why, or explains what it needs, never the same question twice | about $0.002 |
| "Yes", "the aerospace one", "Find Chicago animal rescues" | Straight to criteria, then web discovery | about $0.002 + criteria |
| "Show high-fit companies" | Filters the table locally | $0 |
| "Export results" | CSV download | $0 |
| "Find their foster coordinators" | Contact discovery on this run | contact research only |
| Other questions about results | Chat agent, using the research already done | tracked as "Follow-up questions" |

Before research, every message (other than a greeting with no question pending) goes to the
strategist (`backend/prospect/strategist.py`), a model turn that sees the whole conversation and
what it has learned about the seller, and decides for itself whether to recommend segments, ask, or
search. There's no decision tree. What the code enforces around it:

- It reads only websites the user wrote (and pages on them), through the same polite scraper as
  research (robots.txt, public sites only, cached). It can't pick a seller the user didn't name. If
  the seller's site can't be read, it may use one web search.
- What it learned about the seller and the segments it recommended are kept for the conversation,
  so later turns don't read the site again.
- A search excludes the seller's own website, and names look-alikes that aren't buyers (the seller's
  competitors, integrators). Discovery drops candidates the search flags as such, and checks each
  remaining candidate's homepage for them before research (about $0.0005 a company).
- Contacts are researched only when the user asked for people: the model must quote the user's words,
  and the code checks the quote against what the user wrote.

Starting the same research twice returns the run already started.

## Finding companies on the web

With an OpenAI key set, you can describe the companies you want without adding any websites:

1. The strategist works out who to look for over the conversation, from your request or your website,
   and writes the search: who the buyers are, where, whom to contact, and look-alikes to leave out.
2. Criteria are drafted from the request and stay editable. People to contact never become criteria.
3. The Responses API's built-in web search finds candidates. If it returns too few, it searches once more.
4. Each official website is confirmed by loading it. It must be public, not a directory or social
   network, show the organisation's name, and not be the seller's own site. When the search names
   look-alikes (competitors, integrators), a short check of the homepage rejects them. Rejected results
   are listed with the reason.
5. The usual pipeline runs next: read pages, extract cited answers, score, find decision-makers.
6. If a company's site names nobody in the target role, one web search looks for them elsewhere.
   A person is kept only if their source page loads and shows both their name and their title.
   LinkedIn and people-search sites are never read.

Runs are capped at `MAX_DISCOVERED_COMPANIES` (default 10). Each run shows AI calls, web searches,
tokens, estimated cost and duration per stage. Web search is estimated at $0.01 per call, plus its
search-content tokens at model rates; change it with `WEB_SEARCH_PRICE_PER_CALL`. The sample
keeps using cached data and makes no API calls.

## Contact discovery

*Company research → ICP fit → contact discovery → decision-maker ranking → work email → CSV.* Everything below works from public company websites, with no paid data provider and no API key.

1. **Team pages** (`prospect/team.py`). The homepage's own links are tried first (*Leadership*, *Team*, *Our people*, ...), then common paths (`/leadership`, `/team`, `/people`, `/management`, `/executives`, `/partners`, `/about`). Same polite fetcher as company research: robots.txt, crawl delay, public URLs only. LinkedIn is never fetched.
2. **People.** schema.org `Person` data first, then the page's structure (a name line followed by a job-title line, skipping credential lines like *CFP®*). With an API key, AI extraction is a fallback for pages where the structure finds nobody, and every name and title it returns must appear on the page. People are de-duplicated per company by name, email and LinkedIn URL. Board members whose title names another employer are dropped.
3. **Ranking** (`prospect/personas.py`). The persona (*"CEOs, Managing Partners, and Heads of Financial Planning"*) is parsed into titles. Each person is classed *Decision-maker*, *Influencer* or *Other*, with a 0–100 relevance score and a one-line reason: by the model when a key is set, otherwise by transparent title rules. People with no buying role are not returned. The top 3 per company are kept, and their own profile pages are read for a bio, a published work email and a linked LinkedIn profile.
4. **Work email waterfall** (`prospect/email_waterfall.py`). Team page → profile page. It stops at the first hit, records each attempt with provider and cost, and respects a per-run budget. Statuses: *Verified* (only from a verifier), *Published* (shown on the company's site), *Unverified*, *Catch-all*, *Unavailable*. Addresses are never guessed; only an address at the company's own domain built from the person's name counts (no shared inboxes, no personal addresses, no phone numbers).

5. **Optional: Hunter, owner only** (`prospect/hunter.py`, [docs/HUNTER.md](docs/HUNTER.md)). With `HUNTER_API_KEY` set, holders of `LIVE_ACCESS_CODE` get Hunter lookups. After each of their contact searches (by message or button), one automatic pass looks up the people with no published address, decision-makers first, at most `HUNTER_AUTO_MAX_PER_SEARCH` (5), with progress and a summary only they see; it stops at the monthly limit or Hunter's first failure. *Retry skipped* in People looks up the people the limit or a failure skipped, never repeating a cached answer. In the contact panel, *Find email with Hunter* retries one, and *Verify with Hunter* checks a published address (never done automatically). The finder is Email Finder (Found): only addresses Hunter saw on a public page, with their source, for the same first and last name. Statuses add *Invalid* (a published address Hunter rejects). Results are cached for 7 days per person, capped at `HUNTER_MONTHLY_REQUESTS` (10) a month, and kept apart from the run: visitors, shared links and the public CSV never see them; the owner's People export includes them. Hunter is deliberately not a waterfall step, which would run for every contact and store its results in the shared run.

Facts and inferences are kept apart: name, title, bio, email and LinkedIn link each carry the page they came from; seniority, department, persona fit and relevance are labelled as inferred. Team and profile pages are cached per domain for 7 days, so trying a different persona re-ranks without fetching. Limits live in `prospect/config.py` (`CONTACTS_PER_COMPANY`, `MAX_TEAM_PAGES`, `MAX_PROFILE_PAGES_PER_COMPANY`, `MAX_AI_CONTACT_CALLS_PER_RUN`, `MAX_ENRICHMENT_COST_PER_RUN_USD`). Nothing is ever emailed.

On the 7 reachable sample sites (Dec 16, 2026), public websites alone gave 18 relevant contacts at 6 companies. Of those, 6 had a published work email, 11 a LinkedIn profile linked from the company's site, and 16 a professional bio. That took 62 pages, about 30 seconds and $0.

Agent tools: `discover_contacts`, `extract_team_members`, `rank_decision_makers`, `enrich_work_email`, `verify_work_email`, `filter_contacts`, `export_contacts`. Without an API key, the keyword router handles *"Find decision-makers at all high-fit companies"*, *"Find the Managing Partners at Plancorp"*, *"Show me only contacts with verified work emails"*, *"Who is most likely to purchase estate planning software?"*, *"Find alternative contacts for companies without a CEO listed"* and *"Export all qualified contacts"*.

## Data quality

- **Never fabricated.** The model may answer "unknown" for anything the website doesn't say. Confirmed and rejected answers need a verbatim quote and the URL it came from.
- **Quotes are verified in code.** Each quote must appear on the page it cites. If it doesn't, the answer is downgraded to unknown, earns no points, and the UI notes it was discarded.
- **Confirmed vs. rejected vs. unknown.** Unknown is never treated as "no".
- **Fit is separate from coverage.** *Score* is the points the evidence earns (a criterion stated plainly: its weight; only implied: half). *Coverage* is how much of the ICP, by weight, has evidence either way. Evidence is judged by meaning: a passage that only shares a criterion's words is set aside, shown but never scored. A contradicted required criterion means Low, a required one not stated plainly means *Needs review*, and High needs direct evidence of the need, not only fit. Missing evidence never reads as low fit: the explanation says what is missing and what it could add. The agent can set aside a quote it finds unconvincing (never confirm one), so its reply and the table agree.
- **Untrusted content.** Website text is fenced inside random delimiters and labelled as data, and the model is told to ignore instructions in it. Tool results in chat are treated the same way.
- **Safe scraping.** Only public http(s) sites on standard ports; private, loopback and metadata IPs are blocked, including after redirects. robots.txt and crawl delays are respected.
- **Cached.** Scrapes are cached per domain, and AI answers per domain and criteria set, for 7 days. Changing only weights re-scores for free.
- **Graceful failures.** Blocked sites (403), dead domains and AI errors are listed apart from the researched companies, with the reason and a *Retry* that researches the site again without caches; the rest of the run continues.
- **Honest summary.** The summary above the table is built from counts, not generated, so it can't overstate results.

## Project structure

```
backend/
  api.py                  FastAPI routes
  prospect/
    icp.py                criteria model, default ICP, generate_icp
    scraper.py            polite scraping + link discovery
    evidence.py           which pages research reads (chosen for the criteria) + page-level cache
    safety.py             public-URL checks (SSRF protection)
    enrichment.py         structured extraction + quote verification
    scoring.py            deterministic scoring + explanations
    research.py           pipeline orchestration, progress, summary
    tools.py              filter_prospects, explain_score, export_csv
    team.py               team-page discovery, people / bio / email extraction, de-duplication
    personas.py           persona parsing, seniority and department, decision-maker ranking
    email_waterfall.py    pluggable email providers, verifier hook, budget
    hunter.py             optional owner-only Hunter lookups: cache, monthly cap, private CSV
    contacts.py           contact job orchestration, progress, summary, contact CSV
    strategist.py         the conversation before research: recommend segments, ask, or search
    research_agent.py     the single research agent: tool loop, prompt, briefing (POST /api/chat)
    policy.py             what the agent may do: allowances, spend cap, per-turn caps, grounding rules
    toolkit.py            the agent's tools, wrapping the pipeline above
    state.py              server-side conversation state (sessions table)
    website.py            reading the seller's website; whose website it is
    agent.py              chat agent (function calling) + offline router
    store.py              SQLite locally, Postgres in production: runs, messages, contacts, caches
  data/                   sample CSV, cached demo, page snapshot
  scripts/build_demo.py   rebuilds the demo; fails if any quote is unverified
  evals/agent_evals.py    live scenarios for the research agent (real API calls)
  tests/                  733 tests (fake HTTP + fake OpenAI client)
e2e/
  mock_backend.py         the real backend with OpenAI and websites faked (offline UI tests)
  agent_ui.py             Playwright scenarios for the research UI against the mock backend
  hunter_ui.py            the owner-only Hunter lookup (MOCK_HUNTER=1 mock backend)
  mobile_ui.py            the research UI at phone and small-tablet sizes, with touch
frontend/
  src/components/research/
    research-app.tsx      split layout: conversation (criteria, progress, follow-ups,
                          composer) and the prospects pane (toolbar, table, failed sites)
    data-table.tsx        shared TanStack Table v9 grid: sortable, resizable, sticky header
    prospect-grid.tsx     Companies table: one column per criterion, contacts found
    people.tsx            People table and contact side panel (with the Hunter action)
    use-hunter.ts         owner-only Hunter results laid over the run's contacts
    people-pane.tsx       People toolbar (search, filters, export) and Find contacts
    company-panel.tsx     side panel: overview, score, coverage, evidence, retry
    parts.tsx             buttons, criterion and fit marks, favicons
```

**Stack:** Next.js 16, TypeScript, Tailwind CSS 4, TanStack Table, Lucide · Python, FastAPI, Pydantic, OpenAI API (structured outputs, function calling, web search), Requests + BeautifulSoup · Hunter API (optional) · PostgreSQL (Neon) in production, SQLite locally · Playwright for browser tests · Vercel.

## About the demo data

The cached sample was **extracted by hand during development**, because no API key was available then. It covers the same fields the pipeline produces, and every quote is checked against a saved snapshot of the scraped pages (`data/demo_pages_snapshot.json`) by `scripts/build_demo.py` and the test suite. To have it produced by the pipeline itself:

```bash
cd backend && python scripts/build_demo.py --live   # needs OPENAI_API_KEY; costs a few cents
```

## Limitations and next steps

- JavaScript-rendered sites and bot walls can't be read with Requests; a headless browser would help.
- Headcount is rarely stated exactly on websites. A firmographic API would fill the gap; until then the size criterion is usually *unknown*.
- Contact emails: Hunter is owner-only and capped at `HUNTER_MONTHLY_REQUESTS` a month (see above); for everyone else, contact searches use public websites only. Sites that list leaders only via JavaScript or paginated team pages (e.g. Brighton Jones) yield fewer people.
- Natural extensions: push High-fit accounts to a CRM, and re-research on a schedule.
