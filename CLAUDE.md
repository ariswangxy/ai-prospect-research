# CLAUDE.md

This repository is growing into a **GTM Intelligence platform**. It answers five questions about prospects:
- Who should I target?
- Can they be my customer?
- Why this company?
- Why now?
- Who should I contact?

Read these before planning or changing anything, and keep them true:

| Document | What it holds |
|---|---|
| [docs/PRODUCT_BLUEPRINT.md](docs/PRODUCT_BLUEPRINT.md) | Product direction, the principles that are not negotiable, what each prospect shows |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | The ten engines, the company intelligence data model, scoring, the look-back, reuse from Buying Signal Tracker |
| [docs/ARCHITECTURE_CURRENT.md](docs/ARCHITECTURE_CURRENT.md) | How today's code works, flow by flow |
| [docs/ROADMAP.md](docs/ROADMAP.md) | Phases, acceptance criteria, status |
| [docs/DECISIONS.md](docs/DECISIONS.md) | The decision log: add an entry for any choice that constrains later work |
| [docs/PROMPT_INVENTORY.md](docs/PROMPT_INVENTORY.md) | Every model prompt, schema and tool description, generated from code |

## Architecture rules
- **Modular monolith on the existing stack:** Next.js, FastAPI, PostgreSQL (SQLite locally through `backend/prospect/store.py`). No new services or frameworks. Reuse working modules; don't rewrite them for their own sake.
- **Engines communicate through functions, never through another engine's tables.**
- **Company facts are kept apart from seller assessments.** Facts are company-level and reusable. Fit, relevance, why now and angle are seller-specific and cite facts.
- **The model reads; code decides.**
  - Every fact a model claims needs a quote verified in code on the fetched page.
  - Scores, routing and prioritization are deterministic Python.
- **Scoring dimensions stay independent:** ICP fit, signal timing and evidence coverage are never added together.
  - Fit is a gate. Signals only reorder companies within High, then Medium.
  - Low fit never ranks.
- **Four signal states:** not researched, insufficient coverage, no signals found, signals found.
  - Missing evidence is never negative evidence.
  - Inferred intent is never presented as a fact.
- **Industry-agnostic:** no company names, industries or seller-specific exceptions in `backend/prospect/`. Tests enforce it.

## Development process
- Work on a branch per phase or fix. Never merge or deploy to production without the owner's explicit approval.
  - A push to GitHub starts a Vercel **preview** deployment; say so when pushing.
- **Each phase brings:**
  - acceptance criteria;
  - an implementation;
  - regression tests;
  - a before/after evaluation;
  - its cost and latency impact;
  - known limitations.

  See [docs/ROADMAP.md](docs/ROADMAP.md).
- **Offline first:**
  - `backend/evals/seller_eval.py` (offline seller evaluation, `--compare` for before/after tables);
  - `backend/evals/signal_coverage.py` (free-source coverage);
  - `backend/evals/signal_methods.py` (coverage added by each source method, on the verified buyers in `backend/evals/data/verified_buyers.json`);
  - `backend/evals/signal_eval.py`, `backend/evals/announcement_eval.py` and `backend/evals/provider_signal_eval.py` (Phase 2 look-back replays: job boards, newsroom announcements, then technology and recorded provider records, against the labels in `backend/evals/data/phase_2/`), and `backend/evals/relevance_eval.py` (Phase 2.4: each event graded for the three sellers, against `relevance_labels.json`, with account prioritization). Never read the Phase 2.6 held-out companies in `holdout_2_6.json` before 2.6;
  - `cd backend && .venv/bin/python -m pytest`;
  - the browser suites in `e2e/` against `e2e/mock_backend.py`. Start it with `OPENAI_API_KEY=offline-dummy` so no real key loads.
- **Paid API calls (live evaluations) need the owner's approval and a stated budget.**
  - The owner's budget (2026-12-26): $20 total, up to $5 per iteration; accuracy first, then cost per genuinely qualified prospect.
  - Run them with `backend/evals/live_eval.py` (hard budget ceilings, a shared ledger) and score them with `backend/evals/live_metrics.py` against the manual classes in `backend/evals/data/`.
  - Log every paid run in [docs/evals/SPENDING_LOG.md](docs/evals/SPENDING_LOG.md). Never buy a subscription. Keys live only in the process environment or `backend/.env` (gitignored). Never print or commit them.
- **After changing a prompt, a tool description or a structured-output schema,** run `backend/.venv/bin/python scripts/prompt_inventory.py --tracker ~/buying-signal-tracker`. `tests/test_prompt_inventory.py` fails while the inventory is stale.
- **Commit messages** end with the co-author line the session provides. PR descriptions say who they are for and what was verified.
- **Buying Signal Tracker** (a separate repository) stays intact until its monitoring has moved in (roadmap Phase 4). Copy from it; don't change it unless a task says so.
