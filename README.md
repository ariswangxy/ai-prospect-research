# AI Prospect Research

**Describe your ideal customer, paste a list of company websites, and let an AI research agent qualify and rank them, with evidence for every claim.**

A small GTM engineering project: a conversational interface on top of an interactive research spreadsheet. The agent reads each company's public website, extracts structured facts with quotes, scores the company against criteria you approve, and lets you ask follow-up questions about the results.

## Demo flow

The screen is split: the research conversation on the left, the prospect table on the right (tabs on mobile).

1. **Describe your ideal customer** in the composer, in plain English.
2. **Add companies.** Paste websites, import a CSV, or use the pre-researched sample list (up to 20 per run).
3. **Review criteria.** The agent turns your description into weighted criteria, only for what you asked for (no headcount or location unless you mention it). Edit labels, descriptions and weights (they must total 100), or refine by sending another message.
4. **Run research.** A one-line indicator follows real progress as each website is read, extracted and scored.
5. **Work the table.** Search, filter by fit, sort, resize columns and export to CSV. Click a company for a side panel with its overview, score, coverage and each criterion, which expands to the quote and source link. Sites that couldn't be read are listed separately with *Retry*.
6. **Ask follow-ups** in the conversation. *"Which companies mention estate planning?"* · *"Why did you rank Plancorp highly?"* · *"Change the minimum fit score to 80."* · *"Export the top 10 prospects."* Answers come from stored research, with no re-scraping.

**No API key needed to explore.** The sample dataset holds real research on 8 real companies (scraped Dec 16, 2026), including one site that blocks bots, to show failure handling. It's labelled *Sample data* in the UI, and changing its weights re-scores it instantly.

## Business use case

A sales team selling **estate planning software** wants **independent US financial advisory firms serving high-net-worth individuals and families**. For each account they need to know: is this really an advisory firm? Is it independent? Does it serve wealthy families? Is it in the US? That's 5–10 minutes of clicking through websites per account. This tool does it in seconds, shows the quote behind every answer so reps can trust it, and flags what still needs a human.

## Quick start

```bash
# Backend (Python 3.10+)
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # add OPENAI_API_KEY for live research (optional)
uvicorn api:app --reload --port 8010

# Frontend (Node 20+), in a second terminal
cd frontend
npm install
npm run dev                   # http://localhost:3010
```

Tests: `cd backend && pytest` (68 tests, about 1 second, no network or API key needed).

## How the agent works

```
 "Who are you looking for?"  +  company URLs
            │
            ▼
   generate_icp ──► editable criteria (weights total 100) ──► user approves
            │
            ▼            ┌────────── per company, 4 in parallel ──────────┐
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
| `scrape_company` | Homepage + best About / Services / Team pages; robots.txt, rate limits, public-only URLs | `prospect/scraper.py` |
| `enrich_company` | One structured-output call per company: profile + confirmed / rejected / unknown per criterion, each with a quote and URL | `prospect/enrichment.py` |
| `score_company` | Points = weights of confirmed criteria; tiers High ≥ 80, Medium ≥ 50 | `prospect/scoring.py` |
| `filter_prospects` | Filter / sort stored results (score, fit, criterion, phrase on the website, headcount) | `prospect/tools.py` |
| `explain_score` | The evidence behind one company's score | `prospect/tools.py` |
| `export_csv` | CSV of selected companies, ranked | `prospect/tools.py` |

The **chat agent** (`prospect/agent.py`) is one model with function calling and no framework. It can only call the three read-only tools, so follow-up questions never re-scrape or pay for re-extraction. Tool calls become UI actions: filter the table, open a company, download a CSV. Without an API key, a small keyword router calls the same tools for common questions.

## Data quality

- **Never fabricated.** The model may answer "unknown" for anything the website doesn't say. Confirmed and rejected answers need a verbatim quote and the URL it came from.
- **Quotes are verified in code.** Each quote must appear on the page it cites. If it doesn't, the answer is downgraded to unknown, earns no points, and the UI notes it was discarded.
- **Confirmed vs. rejected vs. unknown.** Unknown is never treated as "no".
- **Fit is separate from coverage.** *Score* is verified fit points (the weights of confirmed criteria). *Coverage* is how much of the ICP, by weight, the website answered either way. Fit is High/Medium/Low only when the unknowns can't change the tier; otherwise it is *Needs review*, so missing information never reads as low fit.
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
    safety.py             public-URL checks (SSRF protection)
    enrichment.py         structured extraction + quote verification
    scoring.py            deterministic scoring + explanations
    research.py           pipeline orchestration, progress, summary
    tools.py              filter_prospects, explain_score, export_csv
    agent.py              chat agent (function calling) + offline router
    store.py              SQLite: runs, messages, caches
  data/                   sample CSV, cached demo, page snapshot
  scripts/build_demo.py   rebuilds the demo; fails if any quote is unverified
  tests/                  69 tests (fake HTTP + fake OpenAI client)
frontend/
  src/components/research/
    research-app.tsx      split layout: conversation (criteria, progress, follow-ups,
                          composer) and the prospects pane (toolbar, table, failed sites)
    prospect-grid.tsx     TanStack Table v9: sortable, resizable, one column per criterion
    company-panel.tsx     side panel: overview, score, coverage, evidence, retry
    parts.tsx             buttons, criterion and fit marks, favicons
```

**Stack:** Next.js 16, TypeScript, Tailwind CSS 4, TanStack Table, Lucide · FastAPI, Pydantic, OpenAI API (structured outputs + function calling), Requests + BeautifulSoup, SQLite.

## About the demo data

The cached sample was **extracted by hand during development**, because no API key was available then. It covers the same fields the pipeline produces, and every quote is checked against a saved snapshot of the scraped pages (`data/demo_pages_snapshot.json`) by `scripts/build_demo.py` and the test suite. To have it produced by the pipeline itself:

```bash
cd backend && python scripts/build_demo.py --live   # needs OPENAI_API_KEY; costs a few cents
```

## Limitations and next steps

- JavaScript-rendered sites and bot walls can't be read with Requests; a headless browser would help.
- Headcount is rarely stated exactly on websites. A firmographic API would fill the gap; until then the size criterion is usually *unknown*.
- Natural extensions: push High-fit accounts to a CRM, re-research on a schedule, and stream progress over SSE instead of polling.
