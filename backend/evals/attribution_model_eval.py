"""The model's passage_is on the labelled evidence cases: the bounded paid check of D-027 (owner-approved
2026-12-29, $0.10 OpenAI). One call per company, with production's own instructions, prompt builder and
schema (prospect/enrichment.py); code then applies attribution exactly as verify_research does.

    cd backend && .venv/bin/python -m evals.attribution_model_eval --run      # paid, hard ceiling $0.095
    cd backend && .venv/bin/python -m evals.attribution_model_eval            # offline: score the stored run

The recorded cases keep only their quotes, not the page around them, so each company's "page" is its
labelled passages, one page per source. The model is measured on exactly the labelled passages, with less
context than a live page (a limitation the report states). Order: heldout companies first, then the
connectors run's (current prompt), then the rest of dev, until the ceiling.
"""

import argparse
import json
import sys
import time
from collections import defaultdict
from pathlib import Path
from types import SimpleNamespace

from evals import evidence_quality_eval as eq
from prospect import attribution, config
from prospect.enrichment import INSTRUCTIONS, CompanyResearch, build_prompt, quote_is_supported
from prospect.icp import ICP, Criterion
from prospect.pricing import usage_of
from prospect.scraper import Page

OUT = Path(__file__).parent / "data" / "evidence_quality" / "model_check.json"
CEILING = 0.095   # USD; the approval is $0.10
WORST_CALL = 0.004  # USD reserved before each call (a long answer at gpt-4.1-mini prices)
MODEL = config.OPENAI_MODEL


def groups(cases):
    by = defaultdict(list)
    for c in cases:
        by[(c["seller"], c["domain"])].append(c)
    order = lambda k: (by[k][0]["split"] != "heldout", by[k][0]["origin"] == "q2_record", k)
    return [(k, by[k]) for k in sorted(by, key=order)]


def inputs(cases):
    """The ICP and pages one call reads: the company's labelled criteria and its quoted passages."""
    crits, seen = [], {}
    for c in cases:
        if c["criterion"] not in seen:
            seen[c["criterion"]] = f"c{len(seen)}"
            crits.append(Criterion(id=seen[c["criterion"]], label=c["criterion"], description=c["description"] or "",
                                   weight=10, required=bool(c["required"])))
    pages = defaultdict(list)
    for c in cases:
        url = c["source_url"] or f"https://{c['domain']}/"
        if c["quote"] not in pages[url]:
            pages[url].append(c["quote"])
    icp = ICP.model_construct(summary=f"Companies that may buy from {cases[0]['seller']}", criteria=crits,
                              seller_offering=None, workflow=None)
    return icp, seen, [Page(url, "homepage", cases[0].get("name") or cases[0]["domain"], "\n".join(q))
                       for url, q in pages.items()]


def run(client):
    cases = eq.load()
    done = json.loads(OUT.read_text()) if OUT.exists() else {"model": MODEL, "spent_usd": 0.0, "companies": {}}
    for (seller, domain), group in groups(cases):
        key = f"{seller}|{domain}"
        if key in done["companies"]:
            continue
        if done["spent_usd"] + WORST_CALL > CEILING:
            print(f"ceiling: stopping before {key} (spent ${done['spent_usd']:.4f})")
            break
        icp, ids, pages = inputs(group)
        t = time.time()
        response = client.responses.parse(model=MODEL, instructions=INSTRUCTIONS, input=build_prompt(pages, icp),
                                          text_format=CompanyResearch, temperature=0)
        cost = usage_of(response, MODEL)["cost_usd"]
        done["spent_usd"] = round(done["spent_usd"] + cost, 6)
        research = response.output_parsed
        answers = {a.criterion_id: {"status": a.status, "strength": a.strength, "passage_is": a.passage_is,
                                    "quote": a.evidence.quote if a.evidence else None,
                                    "source_url": a.evidence.source_url if a.evidence else None,
                                    "verified": bool(a.evidence and quote_is_supported(a.evidence, pages)),
                                    "reading": a.reading}
                   for a in (research.answers if research else [])}
        done["companies"][key] = {"ids": ids, "answers": answers, "seconds": round(time.time() - t, 2),
                                  "cost_usd": cost}
        OUT.write_text(json.dumps(done, indent=1, ensure_ascii=False))
        print(f"{key}: ${cost:.5f} (total ${done['spent_usd']:.4f})", flush=True)
    return done


def score(done=None):
    """Labelled accuracy of three graders on the cases the paid run covered:
    before (the recorded grade), rules (D-027 rules on the recorded grade), and model (the new run's
    answer: its strength and passage_is, through the same code as production)."""
    done = done or json.loads(OUT.read_text())
    rows = []
    for c in eq.load():
        got = done["companies"].get(f"{c['seller']}|{c['domain']}")
        if not got:
            continue
        a = got["answers"].get(got["ids"][c["criterion"]]) or {}
        crit = SimpleNamespace(label=c["criterion"], description=c["description"] or "")
        if a.get("status") == "confirmed" and a.get("verified") and a.get("strength") in ("direct", "indirect"):
            new, _, _ = attribution.judge({"quote": a["quote"], "source_url": a["source_url"] or "",
                                           "strength": a["strength"]}, crit, c.get("name") or "", c["domain"],
                                          a.get("passage_is"))
        else:
            new = None
        rows.append({"split": c["split"], "origin": c["origin"], "label": c["label"]["establishes"],
                     "before": c["graded"], "rules": eq.after(c)[0], "model": new, "passage_is": a.get("passage_is"),
                     "statement": c["label"]["statement"]})

    def acc(rs, key):
        graded = [r for r in rs if r[key] == "direct"]
        right = sum(r["label"] == "direct" for r in graded)
        labelled = [r for r in rs if r["label"] == "direct"]
        kept = sum(r[key] == "direct" for r in labelled)
        return {"graded_direct": len(graded), "correct": right,
                "direct_accuracy": round(right / len(graded), 3) if graded else None,
                "direct_recall": round(kept / len(labelled), 3) if labelled else None,
                "kept_but_labelled_no": sum(r[key] in ("direct", "indirect") and r["label"] == "no" for r in rs)}

    out = {"model": done["model"], "spent_usd": done["spent_usd"], "companies": len(done["companies"]),
           "seconds_median": sorted(v["seconds"] for v in done["companies"].values())[len(done["companies"]) // 2]
           if done["companies"] else None}
    for name, sel in (("heldout", lambda r: r["split"] == "heldout"), ("dev", lambda r: r["split"] == "dev"),
                      ("current_prompt", lambda r: r["origin"] != "q2_record"), ("all", lambda r: True)):
        rs = [r for r in rows if sel(r)]
        out[name] = {"cases": len(rs), **{k: acc(rs, k) for k in ("before", "rules", "model")}}
    agree = defaultdict(lambda: defaultdict(int))
    for r in rows:
        agree[r["statement"]][r["passage_is"] or "none"] += 1
    out["passage_is_by_label"] = {k: dict(v) for k, v in agree.items()}
    return out


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--run", action="store_true", help="paid: call the model (hard ceiling $%.3f)" % CEILING)
    args = p.parse_args(argv)
    if args.run:
        from dotenv import dotenv_values
        from openai import OpenAI
        key = dotenv_values(Path(__file__).parents[1] / ".env").get("OPENAI_API_KEY")
        if not key:
            sys.exit("OPENAI_API_KEY isn't in backend/.env")
        run(OpenAI(api_key=key))
    print(json.dumps(score(), indent=1))


if __name__ == "__main__":
    main()
