"""Offline qualification scoring measurement, before and after, no paid calls.

Each segment's prospects are researched once with the real pipeline (scraper, pages chosen for
the criteria, page cache, quote checks, follow-up); only the model is replaced by the offline
extractor of evals/qualification_eval.py, which answers from the fixtures' evidence sentences
when a page holding one was read. The same researched companies are then scored twice:

  before: the scoring on main before this change (e6f5239), frozen below as score_v1:
          points are the weights of confirmed criteria; "Needs review" when unknowns could
          change the tier.
  after:  prospect.scoring.score_company, with the segment's required criteria and need/fit
          basis on its ICP, and the evidence strength the extractor gives.

So any difference comes from scoring (and the criteria the segment uses), never from evidence.

Groups:
  tuning:  StepFun → agent startups, StepFun → robotics (Artly AI), Artly AI → casino resorts,
           Wealth.com → RIAs with the production run's criteria, and with criteria under the
           new rules (evals/qualification_fixtures.py, evals/scoring_fixtures.py)
  holdout: two invented sellers and segments, written and committed before the new scoring
           existed, and never used to adjust it (evals/scoring_fixtures.py: HOLDOUT)

    cd backend && .venv/bin/python -m evals.scoring_eval [--json out.json]
"""

import argparse
import json
import tempfile
from collections import Counter
from pathlib import Path

from evals.qualification_eval import run_segment
from evals.qualification_fixtures import SEGMENTS, criterion_ids
from evals.scoring_fixtures import HOLDOUT, WEALTH
from prospect import config
from prospect.icp import Criterion
from prospect.scoring import score_company

GROUPS = {"tuning": SEGMENTS + WEALTH, "holdout": HOLDOUT}


# ---------------------------------------------------------------------------
# The scoring on main before this change, frozen for the comparison
# ---------------------------------------------------------------------------

def _tier_v1(score, icp):
    return "High" if score >= icp.high_threshold else "Medium" if score >= icp.medium_threshold else "Low"


def score_v1(company, icp):
    answers = company.get("answers") or {}
    statuses = [(c.weight, (answers.get(c.id) or {}).get("status", "unknown")) for c in icp.criteria]
    score = sum(w for w, s in statuses if s == "confirmed")
    total = sum(w for w, _ in statuses) or 1
    unknown = sum(w for w, s in statuses if s == "unknown")
    settled = _tier_v1(score, icp)
    fit = "Needs review" if _tier_v1(score + unknown, icp) != settled else settled
    return {"score": score, "coverage": round(100 * (total - unknown) / total), "fit": fit}


# ---------------------------------------------------------------------------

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
        "coverage_mean": round(sum(x["coverage"] for x in res) / n, 1),
        "scores": sorted((x["score"] for x in res), reverse=True),
        "distinct_scores": len({x["score"] for x in res}),
        "tied_pct": round(100 * ties / n),
        "at_100": sum(top.values()),
        "needs_review_pct": round(100 * sum(x["fit"] == "Needs review" for x in res) / n),
        "agreement_pct": round(100 * sum(x["fit"] == r["expected"] for x, r in zip(res, rows)) / n),
        "fits": dict(Counter(x["fit"] for x in res)),
    }


def evaluate():
    out = {}
    with tempfile.TemporaryDirectory() as tmp:
        for group, segments in GROUPS.items():
            rows = []
            for i, segment in enumerate(segments):
                icp = annotate(segment)
                for r in run_segment(segment, "after", Path(tmp) / f"{group}{i}", keep_companies=True):
                    company = r.pop("company")
                    after = score_company(company, icp)
                    r["before"] = score_v1(company, segment["icp"])
                    r["after"] = {k: after[k] for k in ("score", "coverage", "fit")} | {"explanation": after["explanation"]}
                    rows.append(r)
            out[group] = {"rows": rows,
                          "overall": {v: metrics(rows, v) for v in ("before", "after")},
                          "by_segment": {s["name"]: {v: metrics([r for r in rows if r["segment"] == s["name"]], v)
                                                     for v in ("before", "after")} for s in segments}}
    return out


def _print(result):
    keys = ["coverage_mean", "distinct_scores", "tied_pct", "at_100", "needs_review_pct", "agreement_pct"]
    for group, data in result.items():
        print(f"\n=== {group} ({data['overall']['before']['companies']} companies)")
        print(f"{'metric':<18}{'before':>9}{'after':>9}")
        for k in keys:
            print(f"{k:<18}{data['overall']['before'][k]:>9}{data['overall']['after'][k]:>9}")
        for seg, m in data["by_segment"].items():
            print(f"\n  {seg}")
            print(f"    before {m['before']['scores']}  tied {m['before']['tied_pct']}%  NR {m['before']['needs_review_pct']}%"
                  f"  agree {m['before']['agreement_pct']}%")
            print(f"    after  {m['after']['scores']}  tied {m['after']['tied_pct']}%  NR {m['after']['needs_review_pct']}%"
                  f"  agree {m['after']['agreement_pct']}%")
            for r in (r for r in data["rows"] if r["segment"] == seg):
                b, a = r["before"], r["after"]
                print(f"    {r['domain']:<24} expected {r['expected']:<12} before {b['fit']:<12} {b['score']:>5}"
                      f"   after {a['fit']:<12} {a['score']:>5}   ({a['coverage']}%)")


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
