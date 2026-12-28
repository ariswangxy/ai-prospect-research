# Q2 fix: qualification accuracy, results (2026-12-27)

Branch `fix/q2-qualification`, stacked on `eval/iteration-e` (#32). Plan and acceptance criteria: [ROADMAP.md](../ROADMAP.md#q2-fix-qualification-accuracy). Decisions: D-014, D-015 and D-016 (approved with refinements), D-019, D-020 and D-021 in [DECISIONS.md](../DECISIONS.md).

## Summary
- **Targets: none met.** Different.ai's smoke test failed: 0 qualified buyers in 2 turns.
- **What improved:**
  - **No research fact counts against a company without a contradiction.** Unnamed "outside" answers are set aside, and so is an "outside" whose named kind is the segment's own kind. A rejection must be stated in plain words.
  - **One competitor fewer reaches High** with good offering terms (Zoho; offline).
  - **Instawork leaked no competitor live** (E2v leaked 1 of 2).
  - **Every qualification has seven separate answers** in the Phase 1a observation shape.
- **What didn't:**
  - **The live agent's offering terms are its own product phrasing** ("ai marketing system", "robotic barista"), not the words competitors use. Offline they catch **1 of 28** known competitors; hand-written category terms catch 13.
  - **Most lost buyers lack data, not judgment.** 18 of the 22 buyers the stricter rules keep from High/Medium have a required criterion that homepages don't state: hourly workforce, company size, marketing activity, an on-site bar. More prompt work won't find those facts. Company data will (Phase 1a and 1c).
  - **Needs review rose.** It was 47 of 122 offline (live 16 of 22). A company is no longer called Low on evidence that doesn't contradict it.
- **Recommendation:**
  - Proceed to Phase 1a with technology, size and locations as criterion evidence, then Phase 1c with hiring.
  - Fix the offering-term description once, measured offline.
  - Don't run more prompt iterations on qualification.

## What changed
| Change | Where |
|---|---|
| A rejection stands only when graded direct; otherwise unknown and set aside | `enrichment.verify_research` |
| "Outside" needs the other kind named, and that kind's head noun must differ from the segment's ("B2B software vendor" isn't outside "B2B software companies"); otherwise unclear | `enrichment.verify_segment`, `qualification.shared_kind` |
| Seven answers with levels (direct, strong, weak, contradictory, unknown) | `prospect/qualification.py` |
| Competitor check on seller-derived offering terms, grounded in code in the seller's saved profile | `toolkit.set_target`, `qualification.role` |
| Technology observed on fetched pages (14 categories, no extra fetch): supporting evidence only; with a need confirmed directly it allows Medium, and only for a company judged a buyer | `prospect/technology.py`, `data/technology_signatures.json`, `scoring._buyer_check` |
| Placeholder names dropped in discovery, and Low in scoring | `discovery.placeholder_name` |
| `AGENT_MODEL` defaults to gpt-5.4-mini; `AGENT_MODEL` in the environment still overrides it | `config.py` |

Production settings were not changed. If Vercel sets `AGENT_MODEL`, that value still wins; I didn't read or change it.

## Offline regression: the 212 labelled records
**Method:**
- `backend/evals/qualification_replay.py` rescores recorded answers with this branch's scorer and with main's before Q2 (read with git from the merge of #32, `a5d9f76`; `origin/main` has moved on since #33 merged). There are no model calls.
- Data: `backend/evals/data/iteration_e/records.json`.
- **Records:** 213 were labelled; 212 have a recorded output (venuworks.com for Artly has none).
  - 122 records are from iteration E: dev 85, held-out 37.
  - 90 older records are from #26 and main before #26.
- **The split** is by company, deduplicated across splits. Dev holds the root-cause companies plus a hash-based third. Held-out was not looked at while writing the rules.
- **Fidelity:** main's scorer reproduces 120 of 122 recorded fits. The 2 mismatches (botbarcoffee, noir.coffee) are Artly records whose workflow quote wasn't recorded.
- **Two bounds, because old answers carry no grades** (D-020):
  - **q2_upper:** every recorded negative is treated as graded direct.
  - **q2_lower:** "outside" without a named kind becomes unclear, and rejections are set aside.

### Iteration E records (122), with the offering terms the live agent generated
| | Split | n | Precision at High | Precision at High/Medium | Recall in candidates | Competitors at H/M | Adjacent at H/M | Needs review |
|---|---|---|---|---|---|---|---|---|
| main | dev | 85 | 2/4 | 4/7 | 4/23 | 2/7 | 1/7 | 32/85 |
| Q2 upper | dev | 85 | 2/4 | 4/7 | 4/23 | 2/7 | 1/7 | 42/85 |
| Q2 lower | dev | 85 | 2/4 | 4/7 | 4/23 | 2/7 | 1/7 | 74/85 |
| main | held-out | 37 | 1/1 | 1/1 | 1/4 | 0/1 | 0/1 | 15/37 |
| Q2 upper | held-out | 37 | 1/1 | 1/1 | 1/4 | 0/1 | 0/1 | 16/37 |
| Q2 lower | held-out | 37 | 1/1 | 1/1 | 1/4 | 0/1 | 0/1 | 36/37 |
| main | all | 122 | 3/5 | 5/8 | 5/27 | 2/8 | 1/8 | 47/122 |
| Q2 upper | all | 122 | 3/5 | 5/8 | 5/27 | 2/8 | 1/8 | 58/122 |
| Q2 lower | all | 122 | 3/5 | 5/8 | 5/27 | 2/8 | 1/8 | 110/122 |

With the hand-written stand-in terms (written after seeing the companies, so optimistic), the whole set gives 3/4 at High and 5/7 at High/Medium, with competitors at 1/7. Zoho moves from High to Needs review.

**Seller level (all 122, Q2 lower, generated terms):**

| Seller | n | Precision at H/M | Recall | Needs review |
|---|---|---|---|---|
| Artly AI | 18 | 4/4 | 4/10 | 14/18 |
| Different | 75 | 0/2 | 0/7 | 70/75 |
| Instawork | 29 | 1/2 | 1/10 | 26/29 |

**Older records (90; membership rules only, since they predate the workflow fields):** 8/20 at High/Medium before, 8/19 after. Competitors went from 6/20 to 5/19.

A regression found and fixed during the replay: Seismic (an adjacent vendor) reached Medium on a VWO tag plus a need confirmed directly. Now technology can lift only a company judged a buyer (D-021). There is a regression test.

### Competitor detection: false negatives and false positives, measured separately
Competitors (class C) in the 122 records: 28 (dev 19, held-out 9).

| Terms | Split | Caught | Sent to review as possible | Missed (false negatives) | Non-competitors flagged (false positives) |
|---|---|---|---|---|---|
| Generated (live agent) | dev | 1 | 3 | 18 | 3: iowaeventscenter (B), santabarbaracatering (B), nowsta (A) |
| Generated (live agent) | held-out | 0 | 0 | 9 | 0 |
| Stand-in (hand-written) | dev | 7 | 3 | 12 | 7: iowaeventscenter (B), santabarbaracatering (B), demanddrive (A), nowsta (A), tcpsoftware (A), salesforce (W), evonovagroup (X) |
| Stand-in (hand-written) | held-out | 6 | 0 | 3 | 0 |

**The two flagged buyers do event staffing themselves:**
- **santabarbaracatering:** a workflow quote sends it to Needs review, as the refinement asked.
- **iowaeventscenter:** no such quote, so it goes to Low. This is the one buyer the competitor check pushes down. "Do not automatically exclude adjacent vendors that also perform the workflow" holds only when the workflow is quoted.

**Why the generated terms miss:**
- They are the seller's self-description ("ai marketing system", "demand generation platform", "robotic coffee system").
- Competitors describe themselves in category words ("marketing automation", "coffee kiosk", "staffing agency").
- The fix is one sentence in the `offering_terms` description: category words a competitor would use for itself, grounded as now. It can be measured offline by generating terms only, which costs a few cents. It isn't in this branch.

## Live check: six turns, with a $1 cap
Different.ai, Artly AI and Instawork, 2 turns each. Agent gpt-5.4-mini, tools gpt-4.1-mini. Code 0acd976.

**The live run used 0acd976.** Two rules were added afterwards, verification-time only:
- the own-kind "outside" rule;
- the rule that technology can't lift an adjacent vendor.

Applied to the stored results, they change two Different.ai rows: RingCentral (turn 1) and Jaggaer become "unclear" instead of "outside". No High/Medium verdict changes.

**Cost:** $0.4630, with 22 prospects classed by hand from each company's own site (`classes.json`, Q2 entries). The runs are in `runs.json`, exp "Q2".

| Seller | Turns | Prospects | Buyers returned | Qualified buyers | Precision at High | Precision at H/M | Competitors at H/M | Adjacent at H/M | Recall | Needs review | Cost | Median latency |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Different | 2 | 8 | 4 | **0** | — | — | — | — | 0/4 | 4/8 | $0.1625 | 66 s |
| Artly AI | 2 | 6 | 1 | 1 | 1/1 | 1/1 | 0/1 | 0/1 | 1/1 | 5/6 | $0.1385 | 66 s |
| Instawork | 2 | 8 | 3 | 0 | — | — | — | — | 0/3 | 7/8 | $0.1620 | 115 s |
| **All** | 6 | 22 | 8 | **1** | 1/1 | 1/1 | 0/1 | 0/1 | 1/8 | 16/22 (73%) | $0.4630 | 78 s |

- **Qualified buyers per run:** 1 in 6 turns. Ritz Charles (Artly, High, 92) has a quoted workflow.
- **Cost per qualified buyer:** $0.463.
- **Turn latencies:** 58, 49, 118, 74, 83 and 112 s.
- **Before, same models (E2 gpt-5.4-mini, E2v):**
  - Different: 0 qualified of 3 buyers returned.
  - Artly: 3 qualified, 3/3 precise.
  - Instawork: 1 qualified, 1/2 precise, 1 competitor at High.
- **With one qualified company, no precision figure here means anything.** Discovery returned different companies in each run, so the before and after rows are not the same sample.

### Against the targets
| Target | Result | Met |
|---|---|---|
| Buyer precision at High/Medium ≥ 80% | Live 1/1 (n = 1). Offline all-E 5/8 (63%) with generated terms, 5/7 (71%) with stand-in terms | No |
| Competitors < 10% of High/Medium | Live 0/1. Offline 2/8 (generated), 1/7 (stand-in) | No |
| Different.ai ≥ 1 qualified buyer (smoke test only) | 0 | No |
| Recall within candidates above iteration E's 5/43 (12%) | Live 1/8 (13%); offline unchanged (5/27) | Not measurably |
| Cost per qualified buyer < $0.30 | $0.463 | No |
| Median turn < 75 s | 78 s | No |

## Which failures need data, and which need judgment
**Offline:** 22 buyers are kept from High/Medium by the stricter rules (q2_lower).

| Cause | Buyers | Examples | What would answer it |
|---|---|---|---|
| A required staffing criterion ("Hourly workforce") not stated on the pages fetched | 7 | stadiums, legendsglobal, vikings, iowaeventscenter | **Hiring data:** careers pages and job boards (Phase 1c; the tracker's job-board code) |
| Size and marketing-activity criteria unknown (Different) | 7 | arcticwolf, beamery, e2open, keepit, nasuni, signifyd, trackstreet | **Firmographics** (employee count, Phase 1a website facts, then providers in 1c). **Technology as criterion evidence** (Phase 1a): marketing tags were seen on 3 of the 7. **Marketing job posts** (1c) |
| The bar program or workflow not on the pages fetched | 4 | carnival, disney, taogroup, ncl | Deeper pages: menus, venue and bar pages (Phase 1a website facts) |
| Overlap judgment: "same" for a company that does the work, or a term match on a buyer | 4 | cityexperiences, noir.coffee, chipotle, santabarbaracatering | Judgment. All 4 go to Needs review, not Low. Better offering terms reduce this |

**Live:** 7 buyer rows were not qualified.
- **Different (4 rows):** "in-house demand generation" and "multi-channel campaigns" were unknown on the homepages. Before the own-kind rule, the model also called RingCentral and Jaggaer "outside" as "software vendors". Needs data: marketing job posts and technology as criterion evidence.
- **compass-usa and aramark:** the required hourly-staffing criterion was unknown. Aramark's research returned no usable passage. Needs hiring data.
- **walters:** the model judged it "same" (a venue as a staffing provider). No term matched, so it went to Needs review rather than Low. This is judgment.

**Conclusion:**
- About four in five lost buyers (18 of 22 offline, 6 of 7 live) need facts the current pages don't state.
- Company facts stored as observations and cited by criteria are the next step. This is Phase 1a, then hiring in 1c.
- A stronger model or a longer prompt wouldn't fix these. E2 tested a stronger agent model and it didn't help.

## Known limitations
- **Small live sample.** The 6 turns give 1 qualified company, so precision and leakage can't be estimated live.
- **One person's judgement.** Classes are judged from each company's own site by one reviewer. They aren't confirmed purchases.
- **The offline bounds are wide.** Old answers carry no grades. Needs review moves between 58 and 110 of 122; the live rate (73%) sits between the bounds.
- **The competitor check depends on the agent's terms,** which are weak today (see above).
- **Technology signatures are a 14-category starter catalogue.** They are read only from the pages already fetched (a homepage plus a few subpages), so a tag loaded later by a tag manager isn't seen.
- **Needs review is high.** That is the honest outcome without company data, and it makes Phase 1a urgent rather than optional.

## Cost and latency impact
- **Agent model:** gpt-5.4-mini cost about the same per turn as gpt-4.1-mini in iteration E (E2: $0.097 against $0.081 a turn).
- **No model call was added.** Grounding, technology detection, the seven answers and the competitor check are code.
- **Latency:** the median of 78 s is set by discovery and research fetches, not by the new checks.
- **Spend:** $0.4630 of the $1 cap. The cumulative total is $5.9593 of $20 ([SPENDING_LOG.md](SPENDING_LOG.md), row 16).

## Reproduce
```
cd backend
.venv/bin/python -m evals.qualification_replay --inputs generated   # or stand_in; --json, --rows
.venv/bin/python -m evals.live_metrics --by label                   # live runs, from runs.json and classes.json
.venv/bin/python -m pytest
```
