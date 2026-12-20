# Production readiness

Branch `refactor/single-agent` after phase 4 (`5604f20`). Nothing here has been run
against real OpenAI since credits ran out. Everything was tested offline: 269 backend
tests, 19 browser scenarios against the mock backend, and mobile checks at three sizes.

## 1. Spending-control fix: review

**Branch `fix/web-search-cap`** (`6d77133`, based on `main`; the same change is `8db0c5f` here).

**What it does.** One Responses API call that offers `web_search` can run many searches,
each billed. Before the fix, one call reached 20 searches (about $0.24). The fix sets
`max_tool_calls` on every call that offers web search:

| Call | Where | Cap per call | Calls per request | Worst case per request |
|---|---|---|---|---|
| Find companies | `discovery._search_once` | 3 | 1-2 per discovery | 6 searches |
| People on the web | `discovery.find_people_on_web` | 2 | 1 per company without a matching person | 2 × companies |
| Strategist (legacy `/api/icp`) | `strategist.next_turn` | 2 | up to 4 tool steps | 8 searches |
| Research agent (this branch) | `research_agent.run_turn` | searches left this turn | | 3 searches per turn |

**Verdict.** Correct, and covered by a test (`test_each_web_search_call_is_capped`).
`max_tool_calls` limits built-in tool calls per response, so the true limit per request is
cap × calls, as in the last column. These totals are bounded, where before they were not.

**SDK compatibility (fixed).** `requirements.txt` asked for `openai>=1.68`, with no lock file.
An SDK without `max_tool_calls` would reject every search call. It now asks for
`openai>=3.71,<4` (the tested version). `test_the_openai_sdk_supports_the_per_call_search_cap`
fails if an installed SDK lacks the parameter.

**Recommendation.** Deploy the fix branch to `main` first, on its own, once the floor is
raised. It protects the site as it runs today.

## 2. Remaining cost-control vulnerabilities

Ordered by risk. **#1-3 are fixed** (see "Fixed" below); the rest are open. Amounts are estimates
from the measured live costs (research turns $0.02-0.045) and the caps above.

| # | Risk | What can happen | Suggested fix |
|---|---|---|---|
| 1 | **High** | **Message-only agent turns can spend real money.** A turn is charged as a *message* unless it uses a paid tool. Without one, it can still run up to 3 web searches, 5 site reads and 12 model calls with a growing context, limited only by the $0.20 turn budget (checked between steps, so one step can go over). 10 free messages × ~$0.20 lets one visitor use the whole $2 daily budget. | A lower budget for turns not yet charged a search (e.g. $0.05), or charge a search once the agent uses web search. |
| 2 | **High** | **A tool can overshoot the turn budget.** The $0.20 budget is checked *before* each tool, not during it. Worst cases: two discoveries (up to 12 searches) or `find_contacts` on 6 companies (up to ~30 model calls and 12 searches). One turn could reach about $0.40-0.50. | Check the turn budget inside long tools (between companies), or reserve each tool's worst case before it starts. |
| 3 | **High** | **The Find contacts button covers up to 20 companies, with web search.** Phase 4 turned web search on for the button in agent mode, matching the agent. The agent is limited to 6 companies; the button only to `MAX_COMPANIES_PER_RUN` (20) and 40 AI calls per run. One search allowance could cost roughly $0.50+. | Apply the same 6-company limit to the button, or keep its web search off. |
| 4 | Medium | **Unknown models are priced as gpt-4.1-mini.** *Fixed:* live research is off while `AGENT_MODEL` or `OPENAI_MODEL` has no price (`prospect/pricing.py`). A response from an unexpected model is priced at the highest known rates and logged. | — |
| 5 | Medium | **Concurrent requests can pass the daily cap together.** The cap is checked when work starts. Running research reserves $0.10, but agent turns reserve nothing, so many simultaneous turns (from many IPs) can all pass the check. Overshoot ≈ concurrent turns × turn worst case. | Reserve an amount per agent turn too, and set an **OpenAI project budget** as the real backstop. |
| 6 | Medium | **The cap counts estimates, not the bill.** Token prices and `WEB_SEARCH_PRICE_PER_CALL` ($0.01) are config values. They couldn't be checked against OpenAI's current price list offline. | Check the prices before launch; compare the estimate with the OpenAI usage page after the live evaluation. |
| 7 | Low-medium | **The role-suggestion endpoint is unmetered.** `GET /api/runs/{id}/persona` makes one AI call per request without taking an allowance. It is counted toward the daily cap, so repeated calls (~$0.0003 each) can slowly use up the demo budget. Agent mode no longer calls it. | Take a message allowance, or cache per run. Removing it in phase 5 also works. |
| 8 | Low | **The legacy strategist (`/api/icp`)** can run up to 8 searches for one *message*, bounded by the fix. | Goes away in phase 5. |
| 9 | Low | **Visitors are counted by IP** (IPv6 by /64). Rotating addresses gets more allowances; only the daily cap stops it. Access-code holders skip allowances but not the cap. | Accepted for a demo; the OpenAI project budget is the backstop. |
| 10 | Low | **A function stopped mid-turn** (Vercel freezes it when the response ends) can lose the record of the last call's cost. | Small; the OpenAI project budget covers it. |

**gpt-6.2-sol as `AGENT_MODEL` (2026-12-17).** Priced at $2 input / $0.10 cached / $10 output per 1M tokens, 2× input and 1.5× output past 272K input tokens. Reasoning tokens count as output. Web search is $10 per 1,000 calls plus its content tokens at the model's input rate. The limits were not changed. Estimated from the measured gpt-4.1-mini turns (agent calls about 80K input tokens per research turn, most of it cached on later steps):
- A research turn: agent calls ≈ $0.06-0.17 (vs ≈ $0.03), plus tools on gpt-4.1-mini and searches ≈ $0.01-0.05. Turns will often reach the **$0.20 turn budget** and end with fewer companies researched.
- A free message (seller research before a paid tool): the **$0.05 message budget** covers about 2-4 Sol steps, so reading the seller's pages may be cut short before the paid tool lifts the ceiling.
- **`RESERVE_FOR_REPLY_USD` ($0.01)** is below one Sol reply call (≈ $0.01-0.03), so a turn can end about $0.02 over its budget.
- **The $2 daily cap** covers roughly 8-20 research turns instead of 45-100.
- Decisions pending (none applied): raise the turn and message budgets and the reply reserve, set a lower reasoning effort for the agent, or keep the limits and accept shorter turns.

**Fixed (before the first production deploy of the agent):**
- **#1, free message turns:** a turn charged only a message may spend `AGENT_MAX_MESSAGE_TURN_USD` ($0.05). The agent's own web searches are limited by the money left as well as by count. Past that, the agent gets at most 3 steps that can only save the seller, set the target or start a paid tool, then must reply. A paid tool charges one search and lifts the ceiling to $0.20. Worst case for a free message is now about $0.10, down from $0.20+.
- **#2, tools overshooting:** each paid tool reserves its worst case before it starts. Discovery needs $0.045 per search call, and a second call only runs if the budget covers both. Research is $0.006 per company and contacts $0.03 per company. Tools shrink to the companies the remaining budget covers, or are refused, keeping $0.01 for the reply.
- **#3, the button:** the Find contacts button covers at most 6 companies (best score first), like the agent.

The controls that hold:
- live access (key, allowance or code, daily cap);
- one request = one search;
- per-call and per-turn search caps;
- per-turn step, read, discovery, research and time caps;
- every paid tool checked against the daily cap;
- cached pages and answers (new weights cost nothing);
- the cached sample never calls OpenAI;
- spend recorded per model call.

## 3. Mobile

`e2e/mobile_ui.py` runs the full flow (research → edit criteria → Prospects → tick → Find
contacts → People → contact panel → follow-up) with touch at three sizes, against the mock
backend.

| Size | Result |
|---|---|
| 390×844 phone | Works. Research and Prospects are separate tabs in the header, nothing scrolls sideways, and the dialog and contact panel fit. |
| 768×1024 tablet | Works (the two-pane layout starts at 768). |
| 320×640 small phone | Flow completes, but: **Find contacts dialog is cut off** (x 91-379 in 320; its button is clipped), opening it makes the **Prospects pane scroll sideways** (header and table cut off on the left), and the **contact panel is 21 px too wide** (341 px). |

**Tap targets under 24 px** (the WCAG 2.2 minimum; 44 px is the usual mobile target):
- the criteria "Edit" link (22×20);
- the "N steps" toggles (20 px tall);
- the header title;
- on tablet, the table column headers and links (20 px tall).

**Also:**
- Results tables are wider than a phone. They scroll inside their pane (intended), so most columns need a sideways swipe.
- The round "N" button over the composer in screenshots is Next.js's development indicator. It isn't in production builds.

## 4. Production readiness checklist

**Blockers**
- [ ] OpenAI credits added, and an **OpenAI project budget** set (check whether it blocks requests or only sends alerts).
- [x] Raise `openai` in `requirements.txt` to the tested version.
- [ ] Live evaluation (section 5) passed, and estimated cost compared with the OpenAI usage page.
- [x] Fix vulnerabilities 1-3.
- [ ] Fix the 320 px dialog/panel overflow (or accept that small phones aren't supported).

**Configuration (Vercel project settings, never in the repo)**
- [ ] `OPENAI_API_KEY` and `DATABASE_URL` (Neon) present for Production and Preview.
- [ ] `VISITOR_SALT` set. Without it, visitor hashes are derived from the API key and change when the key rotates.
- [ ] `MAX_DAILY_SPEND_USD`, `PUBLIC_DAILY_*` reviewed for launch, and the turn budgets for `AGENT_MODEL` (see the gpt-6.2-sol note above).
- [ ] `LIVE_ACCESS_CODE` decided (public demo or private).
- [ ] Hunter: `HUNTER_API_KEY` set only if wanted (needs `LIVE_ACCESS_CODE` and `DATABASE_URL`), `HUNTER_MONTHLY_REQUESTS`, `HUNTER_AUTO_ENRICH` and `HUNTER_AUTO_MAX_PER_SEARCH` reviewed. See `docs/HUNTER.md`.
- [ ] `maxDuration` 300 s (set in `vercel.json`) matches `AGENT_TURN_SECONDS` 270.

**Code and data**
- [ ] Secret scan of the full diff against `main` (keys, `.env`, `.db`, database URLs).
- [ ] New tables (`sessions`, `hunter_cache`, `hunter_usage`, `hunter_auto`) are created automatically (`CREATE TABLE IF NOT EXISTS`); confirm on a Neon branch or preview database first.
- [ ] Legacy endpoints stay until the agent is verified live (phase 5).
- [ ] README and `docs/` up to date.

**Release**
- [ ] Deploy `fix/web-search-cap` to `main` first, alone.
- [ ] Merge `refactor/single-agent` and deploy a **preview** first; run the deployed smoke test (section 5, tier E) there.
- [ ] Note the current production deployment for rollback (Vercel's instant rollback). Tag `main` before merging.
- [ ] Promote to production; repeat the smoke test; watch spend for the first day.

**Known limits to state publicly**
- Emails are at best *Published*: no verification service is configured.
- Contacts come only from what companies publish; JavaScript-heavy sites often give none.
- Two tabs on one conversation aren't locked against each other. A cut-off turn keeps its search charge.

## 5. Live evaluation plan

All with gpt-4.1-mini, run locally with the access code. The daily cap still applies, so
set `MAX_DAILY_SPEND_USD` locally to the tier's budget. Harness:
`python -m evals.agent_evals [scenario ...] --out results.json` (already written; checks
properties that must hold whatever the model decides).

| Tier | What | Runs | Estimated cost |
|---|---|---|---|
| A. Smoke | Each scenario once: stepfun, augmentus, stripe, shelters, voice, two-turn, change-industry, websites | ~10 turns | $0.35-0.45 |
| B. Repeatability | StepFun primary ×5; two-turn, change-industry, websites ×2 each | ~13 turns | $0.45-0.60 |
| C. Contacts | 3 sessions: research, then "Find their CTOs" / recommended roles / ticked companies via the button; check every email against its source page by hand | 3 research + 4 contact searches | $0.25-0.40 |
| D. Limits and failures | Small daily cap ($0.10) to see the cap stop a turn; visitor limits with no code; a JavaScript-only site; a site that blocks robots; a cut-off turn | ~6 turns | $0.15-0.25 |
| E. Deployed smoke | On the Vercel preview: one research turn, one follow-up, one contact search, one reload | 3-4 turns | $0.15-0.20 |
| F. Optional | gpt-4.1 comparison on 4 scenarios | 4 turns | $0.30 |
| | **Total** | | **≈ $1.35-1.90 core; ≈ $2.20 with F** |

**Budget to approve:** a $5 OpenAI project budget covers the plan twice over (for re-runs
after fixes). Stop and review if any single turn costs more than $0.15, or a tier goes
50% over its estimate.

**Pass criteria**
- **Grounding:** every company named in a reply is in the table, with the same fit and score. No email appears that the contact search didn't return.
- **Sources:** every Published email is on its source page. Every person is on their source page with that title.
- **StepFun primary:** the seller is researched, a sensible target is set with no question first, and at least 2 confirmed companies are researched, in ≥4 of 5 runs.
- **Cost:** research turn ≤ $0.06, contact search ≤ $0.10, and no turn over the $0.20 budget by more than one step.
- **Speed:** first event < 2 s; research turn < 90 s; contact search < 60 s. Measured both locally and on Vercel.
- **Limits:** the daily cap and visitor limits stop work with the right message, and partial results stay.
- **Estimates:** our estimated total within ±20% of the OpenAI usage page for the same period.
