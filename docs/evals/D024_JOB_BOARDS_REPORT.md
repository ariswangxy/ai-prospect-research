# D-024 evaluation: first-party job boards, posting text, and TheirStack for six venues

Branch `phase-1a/company-intelligence` (PR #35), 2026-12-28. Offline scoring on the 122 Q2 records, dev and held-out kept apart.

**Cost:**
- no model calls;
- TheirStack: 10 free credits of the approved 45 (323 of the monthly 350 left);
- no purchases.

**Decisions:** [D-024](../DECISIONS.md#d-024) (evaluated, not adopted) and [D-025](../DECISIONS.md#d-025) (first-party boards first).

## Summary
- **First-party job boards are now a free provider** (`prospect/sources/job_boards.py`):
  - the company's own Greenhouse, Lever, Ashby or Workday board;
  - linked from its pages, or guessed from its name and confirmed in two ways: its postings name the company, and the board's own page links the company's domain.
- **Coverage:** 23 of 119 companies have one, with 846 postings. Only **4 of the 27 buyers** have one with enough description text to test D-024.
- **D-024 statements:** posting sentences are now sorted into five kinds (`prospect/job_text.py`):
  - existing practice;
  - adopted technology;
  - planned capability;
  - candidate skill requirement;
  - product capability.

  Only existing practice and adopted technology, from a first-party board, can count as direct.
- **D-024 result:** it answers 4 more criteria directly (3 required), all for non-buyers. It recovers 0 buyers and introduces 0 false positives. 3 of the 4 answers are plausible; 1 is weak.
- **TheirStack for the six venues:**
  - postings for 3 of 6;
  - hourly evidence for 2: SoFi Stadium (real part-time event roles), and Iowa Events Center (only an internship);
  - every posting came through LinkedIn, so it counts as indirect (D-023), and no fit changes.
- **Recommendation:** Phase 1b next. See the end of this report.

## Conditions compared
| Condition | Facts used |
|---|---|
| none | Q2 as recorded, no company facts |
| website | Phase 1a website facts |
| boards | website + first-party job boards: postings, functions, work types (D-023 rules) |
| d024 | boards + D-024: existing practices and adopted technology stated in first-party postings |
| + TheirStack (venues only) | boards + TheirStack postings, deduplicated, as provider records (at most indirect) |

## Collection (free)

| Measure | Value |
|---|---|
| Companies read | 119 of 121 |
| With a first-party board | 23: 15 linked from their pages, 8 guessed and confirmed |
| Guessed boards rejected | maxima.com: the Ashby board "maxima" names "Maxima" in every posting, but its page links maxima.ai, an accounting-software company. maxima.com sells catering equipment. Without the domain check it would have been accepted |
| Boards by system | Greenhouse 10, Ashby 7, Workday 5, Lever 1 |
| Postings read | 846 (at most 80 per board) |
| Companies with sufficient posting text (3 or more first-party postings with descriptions) | 22: 12 dev, 10 held-out |
| Board requests | 439 in all, 3.7 per company. Guesses cost up to 6 requests plus 1 page check; a linked board costs 1 (Workday: 1 + up to 8 descriptions) |
| Board seconds, median / p90 | 4.3 / 9.4, in the background facts thread alongside the research model call (25 s cap) |

**Statement classes in postings.** These are the sentences that name a channel or a tool, 2,859 in all:

| Class | Sentences | Evidence? |
|---|---|---|
| unclear (mostly duties: "You'll own…", "Drive…") | 1,907 | never |
| skill_requirement | 778 | never |
| planned_capability | 124 | never |
| existing_practice | 47 | **direct, with D-024 on** |
| product_capability | 3 | never; never used in the competitor check |

**Technology named in postings:**
- **Adopted** only when a sentence about existing work puts the company's own team on the tool: "Administer our HubSpot instance".
- **Mentioned** otherwise, which is most mentions.

  A mention is never adoption. It is left out of every technology check and of the workflow's technology.

## Results on the 122 records

**q2_lower:**

| Split | Measure | none | website | boards | d024 |
|---|---|---|---|---|---|
| dev (85) | Precision at High / High-Medium | 2/4 / 4/7 | 2/4 / 4/7 | 2/4 / 4/7 | 2/4 / 4/7 |
| | Recall | 4/23 | 4/23 | 4/23 | 4/23 |
| | Needs review | 74/85 | 74/85 | 74/85 | 74/85 |
| held-out (37) | Precision at High / High-Medium | 1/1 / 1/1 | 1/1 / 1/1 | 1/1 / 1/1 | 1/1 / 1/1 |
| | Recall | 1/4 | 1/4 | 1/4 | 1/4 |
| | Needs review | 36/37 | 36/37 | 36/37 | 36/37 |
| all (122) | Competitors / adjacent at High-Medium | 2/8 / 1/8 | same | same | same |

**q2_upper:** identical across conditions. Needs review is 42/85 dev, 16/37 held-out, 58/122 overall.

**What each step adds:**

| Step | Split | Criteria answered | Required | To direct | Buyers recovered | Non-buyers introduced |
|---|---|---|---|---|---|---|
| boards over website | dev | 2 | 2 | 2 | 0 | 0 |
| | held-out | 4 | 4 | 2 | 0 | 0 |
| d024 over boards | dev | 1 | 0 | 1 | 0 | 0 |
| | held-out | 3 | 3 | 3 | 0 | 0 |

**Answers from first-party boards (D-023 rules):**
- **cloudflare (W):** "B2B marketing team", direct ("Analyst Relations Director").
- **zscaler (W):** the same criterion, direct ("Marketing Manager, Marketing Programs & Experience").
- **figma (W):**
  - "In-house marketing team", direct;
  - two campaign criteria, indirect (from site channels).
- **legendsglobal (B):** "Hourly workforce", direct. The source is a part-time posting on ASM Global's Workday board, which Legends' own site links.

**Answers from D-024, each checked against its quote:**

| Company | Criterion | Quote (first-party posting) | Review |
|---|---|---|---|
| figma (W, held-out) | ABM or account targeting (required) | "Grow key accounts: lead account-based and field programmes that engage executives and practitioners in our largest customers" | Plausible: an existing programme the role leads |
| figma (W, held-out) | Multi-channel campaigns (required) | the same sentence: account-based and field | Plausible, but only 2 channels |
| nectarsocial (C, dev) | Multi-channel campaign management | "Lead paid search, social, and sponsorships and reach our champions and buyers where they already are: LinkedIn, Instagram, TikTok, …" | Correct |
| sugarai (C, held-out) | Owned campaign execution (required) | "Optimize YouTube content for buyer questions and use insights from forums and software review sites…" | **Weak**: content optimisation, not campaign execution |

**Two errors caught in review and fixed with tests:**
- A sales outreach duty ("email, cold calling, social selling") counted as marketing campaigns. Campaign answers now need a marketing posting.
- A "paid demand gen" criterion was answered without any paid channel. Paid criteria now need a paid channel stated.

**Is the D-024 sample valid?** For false positives it is reasonable: 18 non-buyers with sufficient job data, 0 introduced. For buyer recovery it is **not**.

**Companies with sufficient recorded job data:**

| Split | Buyers (B) | Non-buyers |
|---|---|---|
| dev (12) | arcticwolf, beamery, nasuni | cloudflare (W), coframe (C), joinhomebase (A), memoryblue (A), mongodb (W), mutinyhq (C), nectarsocial (C), okta (W), zscaler (W) |
| held-out (10) | legendsglobal | crowdstrike (W), databricks (W), figma (W), gradial (C), monaco (C), otter.ai (W), palantir (W), sedgwick (W), sugarai (C) |

The 23 other buyers, the venues, hospitality operators and smaller companies, have no public first-party board.

**The four buyers with boards:**
- **arcticwolf and beamery:** their boards carry no marketing postings now. Every required marketing criterion stays missing.
- **nasuni:** 21 postings. None says its team runs a marketing tool. "B2B marketing software user" stays indirect (HubSpot on its site).
- **legendsglobal:** "Hourly workforce" is direct. "Event operations" (required) is still missing.

## Six venues: website, + first-party boards, + TheirStack
All six are class B and Instawork prospects. "Hourly workforce" is required and was missing for each.

| Venue | Split | Website | + boards | + TheirStack: postings since 2024 | Hourly postings (sample of up to 5) | Open now | "Hourly workforce" | Fit |
|---|---|---|---|---|---|---|---|---|
| sofistadium | dev | missing | missing (no board) | 66 | 5 roles, e.g. "Event Operations Crew Member (Part-Time) - SoFi Stadium", "Broadcast Coordinator - Part Time", "Team Member Support Representative (Part-Time)" | 3 hourly open (TheirStack count) | **indirect** | Needs review |
| iowaeventscenter | dev | missing | missing | 1 | 1: "Graphic Design Intern" (2025, historical) | 0 | indirect (weak: an internship) | Needs review |
| vikings | dev | missing | missing | 2 | 0 | 0 | missing | Needs review |
| nashvillestadium | dev | missing | missing | 0 | — | — | missing | Needs review |
| raymondjamesstadium | dev | missing | missing | 0 | — | — | missing | Needs review |
| statefarmstadium | held-out | missing | missing | 0 | — | — | missing | Needs review |

**Totals:**

| Measure | Website | + first-party boards | + TheirStack |
|---|---|---|---|
| "Hourly workforce" evidence | 0/6 | 0/6 | 2/6 indirect (1 real) |
| Required criteria resolved (direct) | 0 | 0 | 0 |
| Buyers recovered | 0 | 0 | 0 |
| False positives | 0 | 0 | 0 |
| Requests | 42 page requests | + 24 board requests (guesses, all unconfirmed) | + 13 calls (2 free balance checks, 9 counts, 2 searches) |
| Latency | facts thread | + about 3 s per venue (guesses) | 0.3–1.9 s per venue (median 0.8 s) |
| Credits | 0 | 0 | **10** of 45 |

**Notes on the TheirStack data:**
- **Deduplication:** listings are grouped by normalized title and location within 45 days. Here every sampled posting was a single LinkedIn copy, so nothing was syndicated. The unit tests cover syndication.
- **Open versus historical:** a role is open when no copy has a close date and it was posted within TheirStack's 200-day window. The 2025 internship is historical. TheirStack's own count of open hourly postings for SoFi is 3.
- **Why it stays indirect:** no sampled posting links the venue's own site or a first-party board, so none can be read and verified as the venue's own statement.
- **Who employs the staff:** for the three venues with no postings, the hourly staff are probably employed by an operator or concessionaire, not the venue. That is not verified. It is a buyer-identity question, not a data gap.

## Engineering
- **Code:**
  - `prospect/job_text.py`: the five classes;
  - `prospect/sources/job_boards.py`: four boards, discovery, guessing with domain confirmation, polite JSON GET and POST;
  - `prospect/sources/theirstack.py`: client with a hard credit ceiling settled from `X-Credits-Charged`, deduplication, open versus historical, mapping as `structured_record`.
- **D-024 switch:** `JOB_TEXT_EVIDENCE`, default off.
- **D-023 enforcement:** every fact check now caps a provider record at indirect, so a provider record never contradicts or settles a required criterion.
- **Tests:**
  - 12 new (`tests/test_job_boards.py`, fixtures only);
  - tests never reach real ATS APIs (`JOB_BOARDS=0` in `conftest`);
  - SQLite 901 passed and 64 skipped; PostgreSQL 965 passed.
- **Data:** `evals/data/phase_1a/job_boards_snapshot.json` (company-level facts) and `theirstack_venues.json` (counts, titles, dates and sources; no descriptions). Raw provider responses are kept out of the repository.

## Recommendation: Phase 1b next, not the Phase 1c hiring connectors
1. **The data doesn't support bringing hiring connectors forward.**
   - First-party boards reach 23 of 119 companies, but only 4 of 27 buyers.
   - TheirStack reaches 3 of 6 venues, gives real hourly evidence for 1, and that evidence is indirect by our rules.
   - More connectors add coverage mostly for software companies, which are mostly non-buyers here. They cannot settle a required criterion for the buyers we lose, short of relaxing the evidence rule, which Phase 1a measured and rejected.
2. **What blocks the remaining buyers is mostly the shape of the question.** Criteria such as "Event operations", "Multi-channel campaign management" and "On-site bar program" are interpretive.
   - Phase 1b is "Why this company?" from stored facts and quotes.
   - It can show, for each Needs review company, the indirect evidence that exists:
     - "TheirStack lists 3 open part-time event roles (LinkedIn)";
     - "its site loads HubSpot";
     - "its postings state paid search and social".

     It can also show what would settle the question.
   - A person can then confirm the fit in seconds. That is where the value is for the 73% Needs review rate, and it needs no new data or spend.
3. **Keep what was built, at no cost:** the first-party board provider, on by default and free. Keep TheirStack behind the contract, on demand for a person reviewing a Needs review company, within the credit cap.
4. **D-024: keep it off for now.**
   - It's safe: 0 false positives, and planned work, skills and product claims are excluded.
   - It's small: 4 answers, 1 of them weak.
   - Revisit it when the ICP step phrases criteria as observable practices. D-024 answers those directly.
