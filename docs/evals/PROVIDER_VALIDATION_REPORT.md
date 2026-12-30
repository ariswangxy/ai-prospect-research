# Provider validation before Phase 2.6 (2026-12-29)

The owner approved up to 5 Tavily and 5 TheirStack credits, and no OpenAI spending. These count toward the Phase 2.6 allowance, not on top of it.

It ran on development companies only. None of them is in the 32-company held-out set, and the script checks that before any call.

- **Script:** `backend/evals/provider_validation.py`.
  - It goes through the production clients and their caps.
  - The ceilings are enforced in code: 5 TheirStack credits (client and ledger) and 5 Tavily credits.
- **Stored:** field names, dates, counts, credits and seconds, in `backend/evals/data/phase_2/provider_validation.json`. Raw responses stayed out of the repository.
- **Spent:** 5 TheirStack and 5 Tavily credits, $0. Left for 2.6: $1 OpenAI, 25 Tavily, 25 TheirStack.
- **Skipped:**
  - `/v2/jobs/analytics`: its price isn't documented, so its maximum cost can't be bounded;
  - `/v1/jobs/search/count`: not needed.

## Authentication and credits

| Provider | Auth | Calls | Credits: header or usage | Credits: balance | Seconds |
|---|---|---|---|---|---|
| TheirStack | OK | `companies/search` limit 1; `jobs/search` limit 2; 2 balance reads | 3 + 2 (`x-credits-charged`) | 293 → 288 left | 0.29, 0.51; balance 0.2–0.4 |
| Tavily | OK | 5 basic news searches | 1 each (`usage.credits`) | — | 0.59–1.15 |

- **Agreement:** the reserved worst case, the provider's own charge and the balance change agree exactly.
- **Balance reads:** TheirStack's balance read costs nothing.

## Response shapes (what the code expects)

- **TheirStack company:**
  - `funding_stage`, `last_funding_round_date`, `total_funding_usd`, `last_funding_round_amount_readable`, `investors`.
  - `technologies_found[]` with `first_date_found`, `last_date_found`, `confidence`, `jobs`, `jobs_last_7_days`, `jobs_last_30_days`, `jobs_last_180_days`.
  - `num_jobs`, `num_jobs_last_30_days`.
  - Nothing came back blurred (`has_blurred_data: false`). The amount and investor fields were empty for this company.
- **TheirStack posting:**
  - Dates: `date_posted`, `discovered_at`, `reposted`, `date_reposted`, `closed_at`. There is no `is_closed` field: the code reads `closed_at`, which is right.
  - Source: `source_url` (here LinkedIn); `final_url` is empty.
  - `metadata.total_results` is empty unless asked for, so a recent-postings note reads "2 of ?".
- **Tavily:**
  - Response: `results`, `usage`, `response_time`, `request_id`, `answer`, `images`, `follow_up_questions`.
  - Each result: `url`, `title`, `content`, `published_date`, `score`, `raw_content`.

## What the dates mean (the findings)

1. **A TheirStack posting date is when its copy was listed, not when the company first published the role.** The company's own board was read once (free) to compare:

   | Role | TheirStack `date_posted` (a LinkedIn listing) | First published on the company's own board |
   |---|---|---|
   | Paid media and growth role | 2026-12-24 | 2026-12-23 |
   | Transformation role | 2026-12-20 | 2026-11-06 (44 days earlier), with `reposted: false` |

   - Under the 2.3 rule (same title within 7 days) the second would have become a second hiring event.
   - **Fixed:** a TheirStack copy of a role the board published earlier, by any number of days, corroborates the board's event. If the board published it before the window, it isn't new. TheirStack's date reads "first listed on … (the company may have published it earlier)".
2. **TheirStack's funding lags.**
   - The record says Series A, last round dated 2025-03-17.
   - Two news reports from June 2026 say the company raised a $65M Series C.
   - This confirms D-031's rule that an older provider round never makes funding "no signals found". A provider's funding stage is shown only with its date.
3. **Tavily's `published_date` matched the page's own date** for all 6 pages read and judged. It is still never the event's date (D-030).
   - The format is RFC 1123, often at midnight (a date with no time).
   - 1 of 25 results had no date.
4. **The year range returns mostly old items:**
   - 15 of 25 results were older than the 90-day window;
   - 9 were inside it;
   - 1 was undated.

   Tavily's time ranges are day, week, month or year. Narrowing to the window needs a documented parameter. That is a candidate for 2.6, not changed here.

## Results by company

| Company (search) | Results | Pages read | Typed | Verified | In the window |
|---|---|---|---|---|---|
| A labelled appointment: the company named a board member on 2026-12-18 (leadership) | 5 | 3 | 1 | 0 | 0 |
| The TheirStack company (funding) | 5 | 3 | 2 | 0 | 0 (June) |
| A company with no newsroom (funding, launch, leadership) | 15 | 9 | 4 | 3 | 0 (August) |

- **Rejected correctly:** another company's appointment of a former executive of the searched company. Its subject was the other organisation.
- **Missed:** the labelled board appointment. The leadership query had no board wording. **Fixed:** the query now includes "board of directors" (D-030 counts board appointments as leadership).
- **Not corroborated, wrongly:** two reports of the same $65M round, because "$65 Million" and "$ 65 m" didn't match. **Fixed:** amounts are compared as currency and value, in web results and the newsroom alike. Both reports are from June, so the event is still outside the window.
- **Outside the window:** three reports of the no-newsroom company's $125M Series C (August) were verified. They are observations, not events.
- **Additional verified events in the window: 0** from 5 Tavily credits.

  The sample is far too small to estimate a cost per event. Phase 2.6 measures it on the held-out set.

## What changed in code (tests in `test_technology_providers.py`)

- `signals/provider.py`: board-first deduplication, and the counter `listed_after_the_board`.
- `signals/web_news.py`:
  - `_amount`, used by `_detail` (the newsroom's `_detail` now uses it too);
  - the leadership query.
