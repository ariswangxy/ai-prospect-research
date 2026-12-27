# Live evaluation spending log

Every paid API call made during development, cumulative. Updated after each run.
Budget (owner, 2026-12-26): **$20 total** for live evaluations; **up to $5 per iteration**.
No subscriptions. Production usage is not counted here.

| # | Date (UTC) | Experiment | Code | Provider / model | Turns | Cost | Cumulative | Approved cap | Notes |
|---|---|---|---|---|---|---|---|---|---|
| 1 | 2026-12-25 | #26 vs main: 5 sellers, 2 runs each per branch | d0c8b84 / 15380cf | OpenAI gpt-4.1-mini | 20 | $1.3893 | $1.3893 | $4.00 | `live_before.json`, `live_after.json` |
| 2 | 2026-12-25 | Extra runs, Different.ai and Artly, both branches | d0c8b84 / 15380cf | OpenAI gpt-4.1-mini | 8 | $0.5757 | $1.9650 | $4.00 (shared) | consistency (4 runs each) |
| 3 | 2026-12-25 | Diagnostic re-run of main (IPv6 inputs) | d0c8b84 | OpenAI gpt-4.1-mini | 10 | $0.7123 | $2.6773 | $4.00 (shared) | not in the comparison |
| 4 | 2026-12-26 | PR #28 buyer-accuracy check, 3 sellers × 2 | d6fa7dd (main) | OpenAI gpt-4.1-mini | 6 planned, 1 partial | $0.0859 | $2.7632 | $0.60 | **stopped: account out of credits** (HTTP 429) 83 s into turn 1; no valid sample |
| 5 | 2026-12-26 | Credit check (1 call) | — | OpenAI gpt-4.1-mini | — | $0.0000 | $2.7632 | — | still 429 |

Remaining: **$17.24** of the $20 total.
- The current iteration's $5 cap is unspent; it starts when credits are replenished.
- Costs are each turn's own measured usage (the policy's count, which includes the tools' model calls).
