"""Six-venue TheirStack experiment (approved: 45 free credits, hard ceiling). Compares, for the six
diagnostic venues whose required "Hourly workforce" criterion the free sources leave open:
  website              Phase 1a website facts;
  + first-party boards the job-board provider (none of the six links or confirms one);
  + TheirStack         postings TheirStack has for the venue's domain, deduplicated, open vs historical.

    cd backend && (set -a; . ./.env; set +a; .venv/bin/python -m evals.theirstack_venues run)   # spends credits
    cd backend && .venv/bin/python -m evals.theirstack_venues score                             # offline

run writes raw responses to $SCRATCH (not committed: provider terms) and a compact summary (counts,
dates, sources; no descriptions) to data/phase_1a/theirstack_venues.json.
"""

import argparse
import json
import os
import sys
import time
from pathlib import Path

from evals import company_facts_eval as cfe
from evals import job_boards_eval as jbe
from evals import qualification_replay as replay
from prospect import observations
from prospect import scoring as q2_scoring
from prospect.sources import theirstack

VENUES = ["iowaeventscenter.com", "nashvillestadium.com", "raymondjamesstadium.com", "sofistadium.com",
          "statefarmstadium.com", "vikings.com"]
CEILING = 45
SINCE = "2024-01-01"
HOURLY = [r"per hour", r"hourly", r"part[- ]time", r"seasonal", r"temporary", r"event staff", r"/\s?hr\b"]
OUT = cfe.OUT / "theirstack_venues.json"


def run():
    scratch = Path(os.environ.get("SCRATCH", "/tmp")) / "theirstack_venues_raw"
    scratch.mkdir(parents=True, exist_ok=True)
    ts = theirstack.TheirStack(ceiling=CEILING)
    ok, why = ts.available()
    if not ok:
        sys.exit(why)
    balance0 = ts.call("/v1/billing/credit-balance", method="GET")
    out = {"ceiling": CEILING, "since": SINCE, "balance_before": balance0, "venues": {}}
    for d in VENUES:
        v = {"domain": d}
        t = time.time()
        try:
            base = {"company_domain_or": [d], "posted_at_gte": SINCE}
            count = ts.call("/v1/jobs/search/count", base)
            v["count_all"] = count
            total = (count or {}).get("total_jobs") or (count or {}).get("total_results") or 0
            if total:
                hourly = {**base, "job_description_pattern_or": HOURLY, "job_description_pattern_is_case_insensitive": True}
                found = ts.call("/v1/jobs/search", {**hourly, "limit": 5, "page": 0}, limit=5)
                (scratch / f"{d}.json").write_text(json.dumps(found, indent=1))
                jobs = found.get("data") or []
                v["hourly_sample"] = len(jobs)
                v["roles"] = theirstack.dedupe(jobs)
                v["work_types"] = sorted({k for j in jobs for k in theirstack.work_types(j)})
                v["observations"] = theirstack.observe(d, jobs)
                v["count_open_hourly"] = ts.call("/v1/jobs/search/count", {**hourly, "is_closed": False})
        except theirstack.CreditCeiling as exc:
            v["stopped"] = str(exc)
        except Exception as exc:
            v["error"] = f"{type(exc).__name__}: {exc}"
        v["seconds"] = round(time.time() - t, 2)
        out["venues"][d] = v
        print(d, {k: v.get(k) for k in ("count_all", "hourly_sample", "count_open_hourly", "error", "stopped")},
              f"spent {ts.spent}", file=sys.stderr)
    out["calls"] = ts.calls
    out["credits_spent"] = ts.spent
    out["balance_after"] = ts.call("/v1/billing/credit-balance", method="GET")
    for v in out["venues"].values():  # descriptions never leave the scratch copy
        for r in v.get("roles") or []:
            r.pop("urls", None)
    OUT.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n")
    print(f"saved {OUT}; spent {ts.spent} of {CEILING}", file=sys.stderr)


def score():
    exp = json.loads(OUT.read_text())
    snap = json.loads(jbe.SNAPSHOT.read_text())
    by_id = {o["id"]: o for o in snap["observations"]}
    per = {c["domain"]: c for c in snap["companies"]}
    records, inputs = replay.load()
    rows = []
    for rec in records:
        if rec["source"] != "E" or rec["domain"] not in VENUES:
            continue
        c = per.get(rec["domain"]) or {}
        obs = [{**by_id[i], "stale": False} for i in c.get("observation_ids") or [] if i in by_id]
        ts_obs = [{**o, "id": f"ts{i}", "stale": False, "valid_until": None, "company_id": rec["domain"]}
                  for i, o in enumerate((exp["venues"].get(rec["domain"]) or {}).get("observations") or [])]
        conds = {"website": [o for o in obs if jbe._website(o)], "boards": obs, "theirstack": obs + ts_obs}
        criteria, answers = replay.reconstruct(rec)
        ic = replay.icp_for(rec, criteria, "q2_lower", lambda s: ([], []))
        base = replay.company(rec, answers, "q2_lower", lambda s: ([], []))
        row = {"domain": rec["domain"], "class": rec["class"], "split": rec["split"],
               "board_postings": c.get("board_postings", 0), "website_requests": c.get("fact_requests"),
               "board_requests": c.get("board_requests")}
        for cond, facts in conds.items():
            r = q2_scoring.score_company({**base, "observations": facts}, ic)
            hourly = next((a for a in r["breakdown"] if "hourly" in a["label"].lower()), None)
            row[cond] = {"fit": r["fit"], "hourly": hourly and hourly["evidence"],
                         "hourly_note": hourly and (hourly.get("note") or "")[:160],
                         "open_required": [a["label"] for a in r["breakdown"] if a["required"] and a["evidence"] != "direct"]}
        v = exp["venues"].get(rec["domain"]) or {}
        raw = Path(os.environ.get("SCRATCH", "/tmp")) / "theirstack_venues_raw" / f"{rec['domain']}.json"
        if raw.exists():  # re-derive roles with the current dedupe rules from the raw copy, when present
            v = {**v, "roles": theirstack.dedupe(json.loads(raw.read_text()).get("data") or [])}
        row["theirstack"].update({"postings_since_2024": (v.get("count_all") or {}).get("total_jobs"),
                                  "hourly_sample": v.get("hourly_sample"),
                                  "open_hourly": (v.get("count_open_hourly") or {}).get("total_jobs"),
                                  "roles": [{k: r[k] for k in ("title", "first_posted", "last_posted", "open", "postings",
                                                               "sources", "syndicated")} for r in v.get("roles") or []],
                                  "seconds": v.get("seconds")})
        rows.append(row)
    return {"credits_spent": exp["credits_spent"], "ceiling": exp["ceiling"], "calls": exp["calls"],
            "balance_before": exp["balance_before"], "balance_after": exp["balance_after"], "venues": rows}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["run", "score"])
    args = ap.parse_args()
    if args.cmd == "run":
        run()
    else:
        print(json.dumps(score(), indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
