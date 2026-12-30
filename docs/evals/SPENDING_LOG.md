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
| 6 | 2026-12-27 | Credit check (1 call) | — | OpenAI gpt-4.1-mini | — | $0.0000 | $2.7632 | — | credits restored |
| 7 | 2026-12-27 | **E1** PR #28 buyer accuracy, production settings: Different.ai ×4, Artly ×2, Instawork ×2 | 29c5134 (main) | OpenAI gpt-4.1-mini | 8 | $0.6497 | $3.4129 | $0.80 (iteration $5) | results in the iteration E report |
| 8 | 2026-12-27 | **E2** models, Different.ai ×2 each: agent gpt-5.4-mini | 29c5134 | gpt-5.4-mini + gpt-4.1-mini | 2 | $0.1946 | $3.6075 | $0.80 | |
| 9 | 2026-12-27 | **E2** agent gpt-6.2-sol | 29c5134 | gpt-6.2-sol + gpt-4.1-mini | 2 | $0.3113 | $3.9188 | $0.80 | |
| 10 | 2026-12-27 | **E2** tools gpt-4.1 | 29c5134 | gpt-4.1-mini + gpt-4.1 | 2 | $0.6844 | $4.6032 | $0.80 | gpt-4.1 counted at full input price for cached tokens (slight overcount) |
| 11 | 2026-12-27 | **E3** discovery strategy S1 (hiring roles), Different.ai ×2 | 29c5134 | gpt-4.1-mini | 2 | $0.1615 | $4.7647 | $0.60 (E3) | |
| 12 | 2026-12-27 | **E3** S2 (lookalikes of confirmed customers) | 29c5134 | gpt-4.1-mini | 2 | $0.1495 | $4.9142 | $0.60 (E3) | |
| 13 | 2026-12-27 | **E3** S3 (recent events) | 29c5134 | gpt-4.1-mini | 2 | $0.1935 | $5.1077 | $0.60 (E3) | |
| 14 | 2026-12-27 | **E2v** validation of the agent gpt-5.4-mini: Artly ×2, Instawork ×2 | 29c5134 | gpt-5.4-mini + gpt-4.1-mini | 4 | $0.3886 | $5.4963 | $0.50 | overfitting check |
| 15 | 2026-12-27 | E4 paid data sources (TheirStack, PredictLeads, Tavily) | — | — | — | $0.0000 | $5.4963 | — | **not run: no keys in `backend/.env`** |
| 16 | 2026-12-27 | **Q2 live check**: Different.ai ×2, Artly ×2, Instawork ×2 | 0acd976 (`fix/q2-qualification`) | gpt-5.4-mini + gpt-4.1-mini | 6 | $0.4630 | $5.9593 | $1.00 (Q2) | results in [Q2_REPORT.md](Q2_REPORT.md) |
| 17 | 2026-12-27 | Offering-term wording experiment (D-021): 3 sellers × 2 wordings × 2 samples, one small call each | `exp/offering-terms` | gpt-5.4-mini | 12 calls | $0.0141 | $5.9734 | $0.05 | `evals/data/iteration_e/offering_terms_experiment.json` |
| 18 | 2026-12-28 | Phase 1a company facts: collection and offline replay (no model call) | `phase-1a/company-intelligence` | — (site fetches only) | — | $0.0000 | $5.9734 | — | [PHASE_1A_REPORT.md](PHASE_1A_REPORT.md) |
| 19 | 2026-12-28 | TheirStack first test: nooks.ai (balance, company, technographics, insights, 2 job searches) | no code (probe script) | TheirStack free plan | 6 calls | **17 credits** ($0: free monthly credits) | $5.9734 | 20 credits | [THEIRSTACK_NOOKS.md](THEIRSTACK_NOOKS.md); 333 of 350 free credits left; no purchase, no auto-recharge |
| 20 | 2026-12-28 | TheirStack six-venue experiment: 6 job counts, 2 hourly searches, 3 open-hourly counts, 2 balance reads | `phase-1a/company-intelligence` | TheirStack free plan | 13 calls | **10 credits** ($0: free monthly credits) | $5.9734 | 45 credits | [D024_JOB_BOARDS_REPORT.md](D024_JOB_BOARDS_REPORT.md); 323 of 350 free credits left; no purchase |
| 21 | 2026-12-28 | **Connectors in the workflow**: Nooks live, then 22 lost buyers + 10 controls (second look with routing), first collect | `phase-1c/connectors` | Tavily (free plan), TheirStack (free plan), OpenAI gpt-4.1-mini | 42 searches; 3 TheirStack calls charged; 30 model calls | **42 Tavily credits**, **9 TheirStack credits**, $0.0481 | $6.0215 | 50 Tavily, 50 TheirStack, $1 | 22 rows crashed after the model's reading (`KeyError: 'pages'`), fixed; $0.04 of reading lost |
| 22 | 2026-12-28 | Connectors: rerun of the 22 failed rows in the same database (stored searches reused) | `phase-1c/connectors` | TheirStack, OpenAI gpt-4.1-mini | 0 searches; 11 TheirStack calls; 16 model calls | **0 Tavily**, **21 TheirStack credits**, $0.0418 | $6.0633 | (same caps, cumulative) | [CONNECTORS_REPORT.md](CONNECTORS_REPORT.md). TheirStack 293 of 350 left; Tavily 42 of 1,500 plan credits; no purchase, no recharge |
| 23 | 2026-12-29 | **Attribution check (D-027)**: the model's `passage_is` on the labelled evidence cases, one call per company with production's prompt and schema | `phase-2/plan` (`evals/attribution_model_eval.py`) | OpenAI gpt-4.1-mini | 82 calls (82 of 88 companies, 208 of 224 cases; the ceiling stopped it) | **$0.0916** | $6.1549 | $0.10 (hard ceiling $0.095 in code) | [EVIDENCE_QUALITY_REPORT.md](EVIDENCE_QUALITY_REPORT.md#paid-check-2026-12-29). Heldout direct accuracy 61% → 71%; ≥90% not met |
| 24 | 2026-12-29 | **Provider validation** before Phase 2.6 (owner-approved: ≤5 Tavily, ≤5 TheirStack, no OpenAI; counted in the 2.6 allowance): TheirStack company record and 2 recent postings for one development company; 5 Tavily news searches for three | `phase-2/relevance` (`evals/provider_validation.py`) | TheirStack (free plan), Tavily (free plan) | 2 TheirStack calls charged (+2 free balance reads); 5 searches | **5 TheirStack credits**, **5 Tavily credits**, $0 | $6.1549 | 5 + 5 (held in code) | [PROVIDER_VALIDATION_REPORT.md](PROVIDER_VALIDATION_REPORT.md). TheirStack 288 of 350 monthly credits left. Phase 2.6 allowance now: $1 OpenAI, **25 Tavily**, **25 TheirStack** |

Remaining: **$13.85** of the $20 total ($6.1549 spent). Attribution check (row 23): **$0.0916 of its $0.10 cap**. Approved for the Phase 2.6 live check: $1 OpenAI, 30 Tavily and 30 TheirStack free credits, of which the provider validation (row 24) used 5 Tavily and 5 TheirStack: **$1 OpenAI, 25 Tavily and 25 TheirStack left**. Iteration E: **$2.7331 of $5** spent (E1 $0.65, E2 $1.19, E3 $0.50, E2v $0.39). Q2 live check: **$0.4630 of its $1 cap**. Offering-term experiment: **$0.0141 of $0.05**.
- Phase 1a cost nothing: its facts come from rules, and its evaluation is an offline replay.
- Connectors iteration (2026-12-28): **$0.0899 of its $1 OpenAI cap**, **30 of 50 TheirStack credits**, **42 of 50 Tavily credits**. All provider credits are free-plan; no cash beyond OpenAI.
- Evidence quality (D-027, 2026-12-28): **$0**, an offline replay of recorded answers. The TheirStack catalogue lookups for the tool slugs cost 0 credits (`/v0/catalog/keywords` is free; the balance read the same before and after).
- Provider credits are logged in their own unit. TheirStack: **17 of the approved 20 credits** (Nooks test), then **10 of the approved 45** (six venues), free plan, 2026-12-28. 27 of 350 monthly credits used.
- Compact runs and manual classes: `backend/evals/data/iteration_e/`; metrics: `backend/evals/live_metrics.py`; report: [ITERATION_E_REPORT.md](ITERATION_E_REPORT.md).
- Costs are each turn's own measured usage (the policy's count, which includes the tools' model calls).
