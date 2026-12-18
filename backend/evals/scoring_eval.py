"""Offline qualification scoring measurement, before and after, no paid calls.

Each segment's prospects are researched with the real pipeline (scraper, pages chosen for the
criteria, page cache, quote checks, follow-up); only the model is replaced by the offline
extractor of evals/qualification_eval.py, which answers from the fixtures' evidence sentences
when a page holding one was read. It reads in one of two ways:

  naive:    as the production runs of 2026-12-18 did: whatever shares the criterion's words is
            a direct confirmation (in the Wealth.com run every score equalled its coverage: no
            evidence was ever marked indirect or contradicting; in the StepFun run Teloz and
            ConnectTo were confirmed on passages that didn't show the criterion);
  careful:  as the new extraction instructions ask: indirect marked indirect, and a passage that
            only shares the words set aside (unknown, kept for review).

Three versions are compared:

  before:        main's scoring (PR #9, frozen in evals/scoring_main.py) on naive research
  scoring_only:  prospect.scoring.score_company on the same naive research
  after:         prospect.scoring.score_company on careful research

"careful" assumes the model follows the new instructions; only a live run can show how often
it does. scoring_only isolates what the scoring rules alone change.

Groups:
  tuning:  StepFun → agent startups, StepFun → robotics (Artly AI), Artly AI → casino resorts,
           Wealth.com → RIAs (production criteria, and criteria under the set_target rules)
  holdout: Rotawise → restaurant groups, Sentrylab → credit unions (committed before PR #9)
  unseen:  StepFun → voice AI platforms (Teloz and ConnectTo patterns), Wealth.com → other RIAs,
           Artly AI → campus dining, Coldtrace → food distributors, Ledgerly → manufacturers
           (evals/unseen_fixtures.py, committed before this round's changes, never tuned on)

    cd backend && .venv/bin/python -m evals.scoring_eval [--json out.json] [--explain]
"""

import argparse
import json
import tempfile
from collections import Counter
from pathlib import Path

from evals.qualification_eval import run_segment
from evals.qualification_fixtures import SEGMENTS, criterion_ids
from evals.scoring_fixtures import HOLDOUT, WEALTH
from evals.scoring_main import score_company as score_main
from evals.unseen_fixtures import UNSEEN
from prospect import config
from prospect.icp import Criterion
from prospect.scoring import score_company

GROUPS = {"tuning": SEGMENTS + WEALTH, "holdout": HOLDOUT, "unseen": UNSEEN}
VERSIONS = ("before", "scoring_only", "after")


def _tier_v1(score, icp):
    return "High" if score >= icp.high_threshold else "Medium" if score >= icp.medium_threshold else "Low"


def score_v1(company, icp):
    """Scoring before PR #9 (e6f5239), kept to check research made then still scores as it did."""
    answers = company.get("answers") or {}
    statuses = [(c.weight, (answers.get(c.id) or {}).get("status", "unknown")) for c in icp.criteria]
    score = sum(w for w, s in statuses if s == "confirmed")
    total = sum(w for w, _ in statuses) or 1
    unknown = sum(w for w, s in statuses if s == "unknown")
    settled = _tier_v1(score, icp)
    fit = "Needs review" if _tier_v1(score + unknown, icp) != settled else settled
    return {"score": score, "coverage": round(100 * (total - unknown) / total), "fit": fit}


def annotate(segment):
    """The segment's ICP with its required criteria and need/fit basis, where the ICP model has them."""
    icp = segment["icp"]
    if "required" not in Criterion.model_fields:
        return icp
    ids = {v: k for k, v in criterion_ids(segment).items()}
    return icp.model_copy(update={"criteria": [
        c.model_copy(update={"required": ids[c.id] in segment.get("required", ()),
                             "basis": segment.get("basis", {}).get(ids[c.id])}) for c in icp.criteria]})


def metrics(rows, version):
    """Evidence coverage, score distribution, ties, Needs review rate and agreement with expected tiers."""
    n = len(rows) or 1
    res = [r[version] for r in rows]
    ties = 0
    for seg in {r["segment"] for r in rows}:
        counts = Counter(r[version]["score"] for r in rows if r["segment"] == seg)
        ties += sum(c for c in counts.values() if c > 1)
    top = Counter(r[version]["score"] for r in rows if r[version]["score"] == 100)
    return {
        "companies": len(rows),
        "score_is_coverage_pct": round(100 * sum(x["score"] == x["coverage"] for x in res) / n),
        "coverage_mean": round(sum(x["coverage"] for x in res) / n, 1),
        "scores": sorted((x["score"] for x in res), reverse=True),
        "distinct_scores": len({x["score"] for x in res}),
        "tied_pct": round(100 * ties / n),
        "at_100": sum(top.values()),
        "needs_review_pct": round(100 * sum(x["fit"] == "Needs review" for x in res) / n),
        "agreement_pct": round(100 * sum(x["fit"] == r["expected"] for x, r in zip(res, rows)) / n),
        "fits": dict(Counter(x["fit"] for x in res)),
        "est_cost_usd": round(sum(x["cost_usd"] for x in res), 4),
    }


def _scored(company, icp, scorer, cost):
    r = scorer(company, icp)
    return {"score": r["score"], "coverage": r["coverage"], "fit": r["fit"], "explanation": r["explanation"],
            "cost_usd": cost}


def evaluate():
    out = {}
    with tempfile.TemporaryDirectory() as tmp:
        for group, segments in GROUPS.items():
            rows = []
            for i, segment in enumerate(segments):
                icp = annotate(segment)
                naive = run_segment(segment, "after", Path(tmp) / f"{group}{i}n", keep_companies=True, mode="naive")
                careful = run_segment(segment, "after", Path(tmp) / f"{group}{i}c", keep_companies=True, mode="careful")
                for n, c in zip(naive, careful):
                    rows.append({"segment": n["segment"], "domain": n["domain"], "expected": n["expected"],
                                 "before": _scored(n["company"], segment["icp"], score_main, n["cost_usd"]),
                                 "scoring_only": _scored(n["company"], icp, score_company, n["cost_usd"]),
                                 "after": _scored(c["company"], icp, score_company, c["cost_usd"])})
            out[group] = {"rows": rows,
                          "overall": {v: metrics(rows, v) for v in VERSIONS},
                          "by_segment": {s["name"]: {v: metrics([r for r in rows if r["segment"] == s["name"]], v)
                                                     for v in VERSIONS} for s in segments}}
    return out


def _print(result):
    keys = ["coverage_mean", "score_is_coverage_pct", "distinct_scores", "tied_pct", "at_100", "needs_review_pct",
            "agreement_pct", "est_cost_usd"]
    for group, data in result.items():
        o = data["overall"]
        print(f"\n=== {group} ({o['before']['companies']} companies)")
        print(f"{'metric':<22}" + "".join(f"{v:>14}" for v in VERSIONS))
        for k in keys:
            print(f"{k:<22}" + "".join(f"{o[v][k]:>14}" for v in VERSIONS))
        print(f"{'fits':<22}" + "  ".join(str(o[v]["fits"]) for v in VERSIONS))
        for seg, m in data["by_segment"].items():
            print(f"\n  {seg}   agreement " + " / ".join(f"{m[v]['agreement_pct']}%" for v in VERSIONS))
            for r in (r for r in data["rows"] if r["segment"] == seg):
                print(f"    {r['domain']:<26} expected {r['expected']:<13}"
                      + "".join(f"{r[v]['fit']:<13}{r[v]['score']:>4}   " for v in VERSIONS))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--json", help="write the full result here")
    parser.add_argument("--explain", action="store_true", help="print each company's explanation after")
    args = parser.parse_args()
    config.DELAY_BETWEEN_REQUESTS = 0
    result = evaluate()
    _print(result)
    if args.explain:
        for group in result.values():
            for r in group["rows"]:
                print(f"\n{r['domain']}: {r['after']['explanation']}")
    if args.json:
        Path(args.json).write_text(json.dumps(result, indent=1))
