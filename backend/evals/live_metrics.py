"""Buyer-accuracy metrics for live evaluation runs, from manual classes. No model calls.

    cd backend && .venv/bin/python -m evals.live_metrics [--seller Different] [--by exp|label]

Reads evals/data/iteration_e/runs.json (compacted runs) and classes.json (one class per seller and
company, with the reason). Metrics, per group of runs:
  - buyer precision: buyers among High, and among High/Medium;
  - competitor and adjacent-vendor leakage into High/Medium;
  - buyer recall within evaluated candidates: buyers at High/Medium of all buyers returned;
  - qualified buyer yield per search, and per turn;
  - Needs review rate; evidence: quotes verified, High/Medium with a workflow quote;
  - cost per genuinely qualified buyer (High/Medium and class B), and latency.
A company not yet classified is reported, never guessed.
"""

import argparse
import json
import statistics
from collections import defaultdict
from pathlib import Path

DATA = Path(__file__).parent / "data" / "iteration_e"
QUALIFIED = ("High", "Medium")


def load(data=DATA):
    runs = json.loads((data / "runs.json").read_text())["runs"]
    classes = json.loads((data / "classes.json").read_text())["classes"]
    return runs, classes


def metrics(runs, classes):
    def cls(seller, domain):
        return (classes.get(seller, {}).get(domain) or {}).get("class")

    cs = [(r["seller"], c) for r in runs for c in r["companies"]]
    high = [(s, c) for s, c in cs if c["fit"] == "High"]
    hm = [(s, c) for s, c in cs if c["fit"] in QUALIFIED]
    scored = [(s, c) for s, c in cs if c["fit"] not in (None, "Failed")]
    buyers = [(s, c) for s, c in cs if cls(s, c["domain"]) == "B"]
    qualified = sum(cls(s, c["domain"]) == "B" for s, c in hm)
    cost = sum(r["cost_usd"] for r in runs)
    searches = sum(r.get("searches") or 0 for r in runs)
    verified = sum((r.get("verification") or {}).get("answers_verified", 0) for r in runs)
    discarded = sum((r.get("verification") or {}).get("answers_discarded", 0) for r in runs)
    ratio = lambda a, b: {"n": a, "of": b, "rate": round(a / b, 3) if b else None}
    return {
        "turns": len(runs), "prospects": len(cs), "buyers_returned": len(buyers), "qualified_buyers": qualified,
        "precision_high": ratio(sum(cls(s, c["domain"]) == "B" for s, c in high), len(high)),
        "precision_qualified": ratio(qualified, len(hm)),
        "competitor_leakage": ratio(sum(cls(s, c["domain"]) == "C" for s, c in hm), len(hm)),
        "adjacent_leakage": ratio(sum(cls(s, c["domain"]) == "A" for s, c in hm), len(hm)),
        "recall_within_candidates": ratio(qualified, len(buyers)),
        "lost_buyers": sorted({f"{c['domain']} ({c['fit']})" for s, c in buyers if c["fit"] not in QUALIFIED}),
        "needs_review_rate": ratio(sum(c["fit"] == "Needs review" for s, c in scored), len(scored)),
        "quotes_verified": ratio(verified, verified + discarded),
        "qualified_with_workflow_quote": ratio(sum(bool(c.get("workflow_quote")) for s, c in hm), len(hm)),
        "searches": searches, "qualified_buyers_per_search": round(qualified / searches, 3) if searches else None,
        "cost_usd": round(cost, 4), "cost_per_qualified_buyer": round(cost / qualified, 4) if qualified else None,
        "latency_median_s": statistics.median([r["seconds"] for r in runs]) if runs else None,
        "unclassified": sorted({f"{s}: {c['domain']}" for s, c in cs if cls(s, c["domain"]) is None}),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seller")
    ap.add_argument("--by", default="label", choices=["exp", "label"])
    args = ap.parse_args()
    runs, classes = load()
    groups = defaultdict(list)
    for r in runs:
        if not args.seller or r["seller"] == args.seller:
            groups[(r["exp"], r[args.by] if args.by == "label" else r["exp"], r["seller"])].append(r)
    for (exp, label, seller), rs in groups.items():
        print(f"== {exp} / {label} / {seller}")
        for k, v in metrics(rs, classes).items():
            print(f"  {k:30} {v}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
