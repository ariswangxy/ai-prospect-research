# Evidence quality: attribution of verified quotes (D-027)

Branch `phase-1c/evidence-quality` (on `phase-1c/connectors`), 2026-12-28. Offline replay of recorded evidence: **$0, no paid calls.**

## The problem

The connectors run ([CONNECTORS_REPORT.md](CONNECTORS_REPORT.md)) gave 18 new direct answers. Six of them were wrong. Each quote was verified on the page, but it didn't show what the criterion asks: what the company itself does.

| Company | Criterion | What the quote was |
|---|---|---|
| TendedBar | High-traffic venue | Where its unit is installed: a placement, not its own operations |
| Beamery | Use of AI in marketing | Its AI-powered product |
| Coframe | Multi-channel campaign management | Work it does for its clients |
| HubSpot | B2B marketing focus | A glossary definition |
| TrackStreet | Use of AI or automation in marketing | Its product's automation |
| Yokai Express | Hospitality or venue operation | Its machines' placements, in Japanese |

A verified quote proves only that the words are on the page. It doesn't prove who does the activity, whether it exists today or whether the passage is about the company at all.

## What changed

1. **Attribution in code** ([backend/prospect/attribution.py](../../backend/prospect/attribution.py)). It uses rules and no model.
   - **What kind of statement the quote is:**
     - its own operations;
     - technology it uses;
     - its own figures (firmographic);
     - what kind of organisation it is (identity);
     - what it offers;
     - what it sells (product or vendor pitch);
     - its customers;
     - a testimonial;
     - general or educational content;
     - a plan;
     - a hiring requirement;
     - unclear.

     The rules use who is speaking and who the object is, not topics:
     - "our platform… your team" is a vendor pitch;
     - "trusted by N companies" is about its customers;
     - "X refers to…", or a /glossary/ page, is general content;
     - "we will launch" is a plan.
   - **What the criterion is about:**
     - what it sells or to whom;
     - technology;
     - size;
     - location;
     - type of organisation;
     - hiring;
     - its own operations.

     This comes from the criterion's own words.
   - **Then deterministic validation**, which only ever lowers an answer:
     - A passage that can't show the criterion becomes unknown, kept as "set aside" with the reason and never counted against the company. This covers:
       - a product statement for an operations criterion;
       - a testimonial;
       - general content;
       - a plan;
       - a hiring requirement outside hiring, operations or location.
     - A passage that only suggests it becomes implied. This covers:
       - customers;
       - a title or tagline;
       - "what it offers" for a technology criterion;
       - a market criterion whose market the quote doesn't name;
       - size without the company's own figures.
     - Missing evidence stays unknown. Qualification standards are unchanged: a required criterion still needs a direct statement.
2. **The model says what the passage is.**
   - It gets a new `passage_is` field, asked before the verdict, and one instruction bullet.
   - Code uses it only to lower an answer, and only when the rules found no clearer statement kind (operations, offering, identity or unclear).
   - The prompt inventory is regenerated.
3. **The panel** shows each criterion's attribution:
   - "About its own operations" (or "about what it sells", and so on) under a quote;
   - the reason for a set-aside or implied answer;
   - when the website was last read.
4. **Labelled cases** ([backend/evals/data/evidence_quality/labelled_cases.json](../../backend/evals/data/evidence_quality/labelled_cases.json)):
   - 224 verified confirmed answers from three sellers' recorded runs, the connectors' second look and the Nooks run;
   - each is labelled with what the statement is and whether it establishes the criterion (direct, implied or no);
   - labels were written before the rules, with the dev and heldout split by company.

## Results (offline replay, `python -m evals.evidence_quality_eval`)

**Direct evidence accuracy**: the share of answers graded direct that the labels call direct.

| Split | Answers | Before: direct accuracy | After: direct accuracy | Direct answers kept (recall) | Answers kept but labelled "doesn't establish" |
|---|---|---|---|---|---|
| Dev | 169 | 35.6% (42/118) | **69.5%** (41/59) | 97.6% (41/42) | 76 → 25 |
| Heldout | 55 | 35.3% (12/34) | **61.1%** (11/18) | 91.7% (11/12) | 28 → 14 |
| Connectors run (current prompt) | 27 | 47.4% (9/19) | **81.8%** (9/11) | 100% | 11 → 5 |
| All | 224 | 35.5% (54/152) | **67.5%** (52/77) | 96.3% (52/54) | 104 → 39 |

**The six misreads:**
- Four are set aside by the rules: TendedBar, Beamery, HubSpot's glossary and TrackStreet.
- Coframe and Yokai Express need the model's `passage_is` field:
  - The rules see "unclear" (client work without a vendor cue; Japanese text).
  - A test checks that `product_or_service` sets them aside.
  - The model's answer on those two is not yet measured.

**Valid evidence kept:**
- Disney World and Tao Group keep all six direct answers: bar program, venue type and multiple outlets.
- **Nooks: a correction.** The connectors report called Nooks "4 of 4 direct". Labelled carefully, none of the four is a direct statement:

  | Criterion | Quote | Now |
  |---|---|---|
  | B2B marketing focus | "built for revenue teams": the market implied | implied |
  | Mid-market or enterprise size | Its customers' number, not its own size | implied |
  | Multi-channel campaign management | Its product's capability | set aside |
  | Use of AI or automation in marketing | A customer's testimonial | set aside |

  Its earlier fit overstated the evidence.

**Buyer-level fits (recorded answers plus facts, same scorer):**

| Population | Measure | Before | After |
|---|---|---|---|
| Three sellers' records (122 companies, 27 buyers) | Precision at High or Medium | 5/8 | **5/5** |
| | Buyer recall | 5/27 | 5/27 |
| | Competitors at High or Medium | 2 | **0** |
| | Adjacent at High or Medium | 1 | **0** |
| | Needs review | 110 | 113 |
| | Criteria with evidence | 255 | 206 |
| | Of them direct | 150 | 88 |
| Connectors second look (32 companies) | Precision | 2/2 | 2/2 |
| | Recall | 2/22 | 2/22 |
| | Needs review | 29 | 29 |
| | Criteria with evidence | 110 | 100 |
| | Of them direct | 71 | 54 |

- Fits that changed: Zoho (competitor) High → Needs review; SnapChef (competitor) High → Needs review; MemoryBlue (adjacent) Medium → Needs review; Sodexo Live (buyer) High → Medium.
- No buyer was lost. Buyers recovered: 0. This change removes false evidence; it doesn't find new evidence.
- The Needs review rate rises by 3 of 122, all of them non-buyers.

**Cost and latency:**
- Replay cost: $0.
- In production, attribution is regex code: 0.08 ms per answer.
- The model's extra field adds about 5 to 10 output tokens per answer. That is under $0.0001 per company with gpt-4.1-mini, and not separately measured.

## The ≥90% target: not met

The rules alone reach 69.5% (dev) and 61.1% (heldout). The direct answers still wrong are mostly semantic. A wording rule can't separate these without over-firing; such rules were tried and rejected:
- an implied fact read as stated ("serves enterprise brands" for a size criterion);
- a vendor line with no grammatical cue;
- a title that reads like a sentence;
- text in another language.

A lexical "does the quote mention the criterion's words" check was also measured and rejected: it lost 31 of 41 valid direct answers on dev.

**Next step (needs the owner's approval, a paid check):**
- Re-read the 224 labelled cases with the current prompt (gpt-4.1-mini), so `passage_is` is measured with the rules. The estimate is under $0.10.
- If rules plus the model's attribution reach 90% on the heldout split, keep the field. If not, the remaining errors go to the agent's review with `set_aside_evidence`, with no further prompt iteration.

## Paid check (2026-12-29)

The owner approved one bounded check of the model's `passage_is` ($0.10 OpenAI).

- **How it was measured:** `evals/attribution_model_eval.py`, one gpt-4.1-mini call per company with production's own instructions, prompt builder and schema. Code then applied attribution exactly as `verify_research` does.
- **Coverage:** the ceiling ($0.095 in code) stopped the run after **82 of 88 companies (208 of 224 cases)**, heldout first.
- **Cost:** **$0.0916**, about 6 s per call. Results are stored in `evals/data/evidence_quality/model_check.json`.
- **Limitation:** the recorded cases keep only their quotes, so each company's "page" was its labelled passages. The model had less context than on a live page.

| Grader (same 208 cases) | Heldout direct accuracy | Dev | All | Valid direct answers kept (all) | Kept but labelled "doesn't establish" |
|---|---|---|---|---|---|
| Before D-027 (recorded grades) | 35.3% (12/34) | 34.9% | 35.0% | 100% | 97 |
| Rules only (D-027 as first shipped) | 61.1% (11/18) | 67.9% | 66.2% | 96% | 37 |
| Recorded grade + rules + the model's `passage_is` | **71.4%** (10/14) | 77.8% | 76.3% | 92% | 22 |
| Production as shipped: the model's new grade + rules + `passage_is` | **71.4%** (10/14) | 77.5% | 75.9% | 84% | 10 |

- **The model's label adds about 10 points.** Its stricter grading of strength costs recall: 8 valid direct answers lost, among them Disney's cocktail quote, which it called its product.
- **The ≥90% target is not met.** Of the 13 wrong direct answers left, 12 were labelled `own_operations` by the model, though the labels call them:
  - a title or tagline (4);
  - a claim about customers (2);
  - a product statement (2);
  - general marketing copy (3);
  - a plan (1).

  Yokai Express, one of the six regression cases, stays wrong: the model labels its placement text own operations.
- **What follows** (no further prompt iteration):
  - The shipped setup stays. It is the most precise grader measured, and lowers only.
  - Required criteria still need a direct statement, so the remaining errors can only raise a fit that a reviewer then sees with its quote.
  - Phase 2 doesn't reuse criterion attribution as-is. An event's quote must also name the company, or "we", as the subject, and carry a date. Event attribution is measured on its own labelled set in PR 2.2 (target ≥ 90%).

## Limitations

- **One annotator.** I labelled every case (with a consistency pass) before writing the rules. Labels are open for the owner's review in the JSON file.
- **Small samples.** Heldout has 18 graded-direct answers after the change; the connectors run has 11.
- **Recorded answers came from earlier prompts.** Only 27 come from the prompt in production. With the new field the model may grade differently.
- **Product companies as buyers.** A criterion worded as an activity ("Deploys in several languages") is about the company's own operations. So "ships X with multilingual deployments for <market>", which describes what it sells, doesn't establish it. Worded about the product ("Its product is deployed in several languages"), it does. No generic rule separates this from Nooks' case (a product capability read as the company's own campaigns), so criteria for product-company segments must say when they mean the product. The StepFun fixture was reworded that way.
- **Rules are English.** Another language falls to "unclear", and then to the model's field.

## Tests

- `backend/tests/test_attribution.py` (40 tests):
  - the six misreads;
  - Disney and Tao kept;
  - the Nooks grading;
  - accuracy floors on both splits;
  - the offline sellers' 174 fixture answers unchanged;
  - each statement kind;
  - criterion subjects;
  - attribution never raising an answer, and the model's field only lowering one;
  - the research path end to end;
  - no company, industry or seller words in the rules.
- Full suite: SQLite 972 passed (72 skipped), Postgres 1044 passed.
- Browser suites against the mock, all passing: agent 30/30, mobile 3/3, assistant 4/4, conversation 10/10, hunter 8/8.
  - The mock's fake model used to quote a page's title ("Harbor Lane Wealth"). Attribution counts a bare title as implied only, so the mock now quotes the cited page's first sentence.
  - A new check confirms the panel shows when the website was read.
- Two generic fixes found by the suites:
  - "offering estate planning to…" was read as a plan, so plan words now need a verb after them;
  - the job-posting plan rules ("establish", "set up") apply only to job pages.
- The browser suites run against the mock.
