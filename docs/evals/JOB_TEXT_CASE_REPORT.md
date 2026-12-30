# Tool names in job postings: ordinary words aren't tool names (2026-12-29)

Found while building Phase 2.3 (D-031) and fixed here on its own, as the owner asked, with a before and after.

- **The bug:** `job_text.tools` matched every catalogue tool name in any case. So "qualified meetings" named the tool Qualified, "minimize drift" named Drift, "the Enterprise segment" named Segment, and "drive account engagement" named Pardot (its other name is Account Engagement).
- **The fix** (`prospect/job_text.py`, `prospect/data/technology_signatures.json`):
  - The catalogue now lists the tool names that are also ordinary words (`ordinary_word_names`: Drift, Qualified, Segment, Deputy and others).
  - Such a name counts only when it is written as the name:
    - capitalised;
    - not the first word of a sentence or clause;
    - not inside a run of capitalised words ("Segment Routing", "Deputy Manager", "the Manufacturing Segment").
  - An acronym next to it ("Greenhouse ATS") still counts.
  - "Account Engagement" is too common a phrase in postings to name a tool at all (`not_named_in_text`), so Pardot is still named only by "Pardot".
  - Distinctive names (HubSpot, Marketo, ZoomInfo) and category labels match as before.
  - The lists are data. The rule names no company, industry or tool.
- **Measured by:** `backend/evals/job_text_case_eval.py`. It needs no model and no paid call.

## Data

- **Free re-read:** the 23 job boards the Phase 1a snapshot found, read once more through the production reader (first-party, robots.txt respected).
  - 31 requests.
  - 4 Workday boards refused (HTTP error).
  - 19 boards returned 2,937 postings, 2,925 of them with text.
- **Stored:** every sentence that names a catalogue tool under the old rule, with its section and class (`evals/data/job_text_case.json`, quotes of at most 300 characters).
- **Labels:** `evals/data/job_text_case_labels.json`.
  - There are 510 pairs of a sentence and a tool. Each is labelled `product` (the sentence names the tool or its company) or `word` (the name is an ordinary word there).
  - Claude wrote the labels after reading every pair, before writing the new rule. They haven't been reviewed by a person.
  - The labels judge names, not adoption: the company's own product, or a customer that happens to be the tool's maker, still counts as `product`.

## Results

| Tool mentions (sentence and tool) | Before | After |
|---|---|---|
| Mentions | 510 | 221 |
| The tool, by the labels | 256 | 220 |
| An ordinary word | 254 | 1 |
| **Precision** | **50.2%** | **99.5%** |
| Product mentions kept (recall) | 100% | 85.9% (220 of 256) |
| Mentions at the "adopted" level | 8 (3 wrong) | 5 (0 wrong) |

- **The 254 removed words:**

  | Name | Removed | Examples |
  |---|---|---|
  | Qualified | 110 | "qualified pipeline", "Qualified candidates will …" |
  | Segment | 106 | "the Enterprise segment", "Segment Routing" |
  | Drift | 13 | "drift detection" |
  | Account Engagement | 10 | |
  | Lever | 7 | "a key lever" |
  | Workday | 3 | "the US workday" |
  | Deputy | 2 | "Deputy Manager" |
  | Workable | 1 | |
  | Greenhouse | 1 | "greenhouse gas" |
- **The one word still read as a tool:** "As Deputy FSO, you'll partner …". An acronym follows, as in "Greenhouse ATS", so the rule can't tell them apart.
- **The 36 product mentions lost:**

  | Lost | Why | Effect |
  |---|---|---|
  | 30 Workday | Mostly compound names ("Workday Studio", "Workday Integration Specialist") | Workday is an applicant-tracking tool, which board observations never store as technology. No effect |
  | 4 Mutiny | The company's own product named first in its own postings | Its own product is never a tool it uses. No effect |
  | 2 Segment | The tool named as the sentence's first word ("Segment for event collection") | The real loss |

| Technology observations | Before | After |
|---|---|---|
| From the re-read (company, tool, level) | 74 | 42 |
| Removed and wrong | | 31 |
| Removed and right | | 1 (Segment at one company, from the sentence above) |
| Adopted (`adopted_stated`, the level fit uses) | 2 | 0 |

Both adopted observations were wrong: "to improve account engagement and pipeline" and "Lead our Strategic Segment for North America".

## Effect on fit (iteration E, 122 records)

The Phase 1a snapshot, which fit replays, loses 29 posting-technology observations under the new rule. 28 are wrong, and one is the Segment observation above.

On the job-board evaluation's D-024 condition, both bounds, fit is **identical** before and after:
- 5 qualified buyers;
- High precision 3 of 5;
- recall 5 of 27;
- 0 criteria answered from a removed observation.

Fit only reads adopted tools from postings, and job-text evidence is still off (`JOB_TEXT_EVIDENCE`, D-024). The fix changes what the company panel shows as "named in a job posting", and the technology evidence Phase 2 reads.

## Limitations

- One reader's labels, on 19 boards from one cohort.
- The rule misses a tool named first in a sentence. Missing evidence is never negative evidence, so a miss costs a supporting mention, not a wrong answer.
- Compound product names after an ordinary-word name ("Workday Studio") are missed.
