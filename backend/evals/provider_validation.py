"""Provider validation before Phase 2.6 (owner-approved 2026-12-29): at most 5 Tavily and 5 TheirStack credits,
on development companies only, through the production clients. Counts toward the Phase 2.6 allowance.

  .venv/bin/python -m evals.provider_validation run      # paid: at most 5 + 5 credits, held in code
  .venv/bin/python -m evals.provider_validation          # print the stored summary

What it checks: that each key authenticates, the response shapes the code expects, what each date field
means (TheirStack's posting dates against the company's own board, its funding date against the
announcement; Tavily's date hint against the page), and the credits each call really costs (TheirStack's
X-Credits-Charged header and its balance before and after; Tavily's usage field).

Skipped: TheirStack's /v2/jobs/analytics, whose price isn't documented (its maximum cost can't be bounded),
and /v1/jobs/search/count (not needed: jobs_recent returns the total).

Keys are read from backend/.env and never printed. Raw provider responses stay out of the repository
(PHASE2_PLAN §10): they go to the scratch directory given by --raw; the repository keeps field names, dates,
counts, credits and seconds (evals/data/phase_2/provider_validation.json).
"""

import argparse
import json
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

OUT = Path(__file__).parent / "data" / "phase_2" / "provider_validation.json"
HOLDOUT = Path(__file__).parent / "data" / "phase_2" / "holdout_2_6.json"
THEIRSTACK_CREDITS, TAVILY_CREDITS = 5, 5

# Development companies only (none is in the Phase 2.6 held-out set; checked before any call).
THEIRSTACK_COMPANY = ("gradial.com", "Gradial", "https://job-boards.greenhouse.io/gradial")
TAVILY_PLAN = [  # (domain, name, signal types to search): one basic search (1 credit) per group
    ("okta.com", "Okta", ["leadership"]),                       # a labelled board appointment, 2026-12-18
    ("gradial.com", "Gradial", ["funding"]),                    # TheirStack's funding date, checked against the news
    ("zenity.com", "Zenity", ["funding", "product_launch", "leadership"]),  # no newsroom found: insufficient everywhere
]


def _keys():
    from dotenv import dotenv_values
    env = dotenv_values(Path(__file__).parents[1] / ".env")
    return (env.get("THEIRSTACK_API_KEY") or "").strip(), (env.get("TAVILY_API_KEY") or "").strip()


def _holdout():
    return {d["domain"] for d in json.loads(HOLDOUT.read_text())["companies"]["domains"]}


def _shape(obj, depth=0):
    """Field names and types, no values."""
    if isinstance(obj, dict):
        return {k: _shape(v, depth + 1) if depth < 2 else type(v).__name__ for k, v in obj.items()}
    if isinstance(obj, list):
        return [_shape(obj[0], depth + 1)] if obj else []
    return type(obj).__name__


def run(raw_dir):
    from prospect import config
    from prospect.evidence import Fetchers
    from prospect.scraper import PoliteFetcher
    from prospect.signals import news, web_news
    from prospect.sources import job_boards, tavily, theirstack
    from prospect.store import Store
    from prospect.technology import categories

    held = _holdout()
    planned = [THEIRSTACK_COMPANY[0]] + [d for d, _, _ in TAVILY_PLAN]
    assert not set(planned) & held, "a held-out company is in the plan"
    assert sum(len(t) for _, _, t in TAVILY_PLAN) <= TAVILY_CREDITS
    ts_key, tv_key = _keys()
    assert ts_key and tv_key, "a key is missing from backend/.env"
    config.THEIRSTACK_MONTHLY_CREDITS = config.THEIRSTACK_CREDITS_PER_COMPANY = THEIRSTACK_CREDITS
    config.TAVILY_MONTHLY_CREDITS, config.TAVILY_CREDITS_PER_COMPANY = TAVILY_CREDITS, 3
    store = Store(Path(tempfile.mkdtemp()) / "validation.db")
    raw = {"theirstack": [], "tavily": []}
    now = time.time()
    out = {"about": __doc__.strip().splitlines()[0], "ran_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "caps": {"theirstack_credits": THEIRSTACK_CREDITS, "tavily_credits": TAVILY_CREDITS}}

    # --- TheirStack ------------------------------------------------------------------------------------
    def opener(method, url, body, key):
        t = time.time()
        status, headers, data = theirstack._urlopen(method, url, body, key)
        raw["theirstack"].append({"method": method, "path": url.replace(theirstack.BASE, ""), "body": body,
                                  "status": status, "seconds": round(time.time() - t, 2),
                                  "credit_headers": {k: v for k, v in headers.items() if "credit" in k.lower()},
                                  "data": data})
        return status, headers, data

    client = theirstack.TheirStack(ceiling=THEIRSTACK_CREDITS, api_key=ts_key, opener=opener, store=store)
    domain, name, board_url = THEIRSTACK_COMPANY
    before = client.call("/v1/billing/credit-balance", method="GET", purpose="balance before")
    got = theirstack.TheirStackProvider(client).lookup(
        domain, ("firmographic", "headcount", "funding", "hiring", "technology"),
        {"store": store, "purposes": {"company": sorted(categories()), "jobs_recent": 90}})
    after = client.call("/v1/billing/credit-balance", method="GET", purpose="balance after")
    calls = [r for r in raw["theirstack"]]
    company = next((r["data"] for r in calls if r["path"] == "/v1/companies/search" and r["status"] == 200), {}) or {}
    jobs = next((r["data"] for r in calls if r["path"] == "/v1/jobs/search" and r["status"] == 200), {}) or {}
    rec = (company.get("data") or [None])[0] or {}
    # The company's own board, read once (free, first-party), to compare posting dates.
    fetchers = Fetchers(PoliteFetcher)
    get_json, post_json, _ = job_boards.json_fetch(fetchers)
    board = job_boards.BOARDS[0]
    own, _ = board.fetch(board.locators_in(board_url)[0], get_json, post_json)
    own_by_title = {theirstack._norm_title(p["title"]): p for p in own}
    job_rows = []
    for j in jobs.get("data") or []:
        mine = own_by_title.get(theirstack._norm_title(j.get("job_title") or ""))
        job_rows.append({k: j.get(k) for k in ("job_title", "date_posted", "discovered_at", "reposted", "date_reposted",
                                                "is_closed", "remote", "hybrid")} |
                        {"url_host": (j.get("url") or j.get("final_url") or "").split("/")[2:3],
                         "own_board_first_published": (mine or {}).get("posted"),
                         "same_day_as_own_board": bool(mine) and (mine.get("posted") == (j.get("date_posted") or "")[:10])})
    out["theirstack"] = {
        "company": domain, "auth": before is not None,
        "balance_before": {k: v for k, v in (before or {}).items() if "credit" in k.lower() or k in ("used", "total")},
        "balance_after": {k: v for k, v in (after or {}).items() if "credit" in k.lower() or k in ("used", "total")},
        "calls": [{"path": c["path"], "status": c["status"], "seconds": c["seconds"], "credit_headers": c["credit_headers"],
                   "body_keys": sorted((c["body"] or {}).keys())} for c in calls],
        "ledger": [{"endpoint": c["endpoint"], "reserved": c["reserved"], "charged": c["charged"], "outcome": c["outcome"]}
                   for c in __import__("prospect.sources.budget", fromlist=["calls"]).calls(store, "theirstack")],
        "notes": got.notes, "observations": len(got.observations), "credits_settled": got.credits,
        "company_shape": _shape(rec), "jobs_shape": _shape((jobs.get("data") or [{}])[0]),
        "jobs_metadata": {k: v for k, v in (jobs.get("metadata") or {}).items() if k in ("total_results", "truncated_results")},
        "funding": {k: rec.get(k) for k in ("funding_stage", "total_funding_usd", "last_funding_round_date",
                                            "last_funding_round_amount_readable", "num_jobs", "num_jobs_last_30_days")},
        "technologies": [{k: t.get(k) for k in ("technology", "first_date_found", "last_date_found", "confidence",
                                                 "jobs", "jobs_last_180_days")}
                         | {"name": (t.get("technology") or {}).get("name") if isinstance(t.get("technology"), dict) else None}
                         for t in (rec.get("technologies_found") or rec.get("technologies") or [])][:12],
        "jobs": job_rows, "own_board_postings": len(own),
    }

    # --- Tavily ------------------------------------------------------------------------------------------
    def post(url, request, key):
        t = time.time()
        status, data = tavily.http_post(url, request, key)
        raw["tavily"].append({"request": request, "status": status, "seconds": round(time.time() - t, 2), "data": data})
        return status, data

    tv = tavily.Tavily(store=store, api_key=tv_key, post=post)
    out["tavily"] = []
    for domain, name, types in TAVILY_PLAN:
        start = len(raw["tavily"])
        open_types = [k for g, kinds, _ in web_news.GROUPS if g in types for k in kinds]
        meta = web_news.search(store, domain, news.names(store, domain, [name]), name, open_types, fetchers, tv,
                               now=now, cap=len(types))
        items = [o for o in __import__("prospect.observations", fromlist=["current"]).current(store, domain)
                 if (o.get("value") or {}).get("found_by") == "tavily"]
        searches = raw["tavily"][start:]
        out["tavily"].append({
            "company": domain, "types": types, "groups_searched": meta["groups"], "notes": meta["notes"],
            "searches": [{"query": s["request"]["query"], "status": s["status"], "seconds": s["seconds"],
                          "credits": ((s["data"] or {}).get("usage") or {}).get("credits"),
                          "results": len((s["data"] or {}).get("results") or []),
                          "response_keys": sorted((s["data"] or {}).keys()),
                          "result_keys": sorted(((s["data"] or {}).get("results") or [{}])[0].keys()),
                          "hints": [{"host": (r.get("url") or "").split("/")[2:3], "published_date": r.get("published_date")}
                                    for r in ((s["data"] or {}).get("results") or [])]} for s in searches],
            "items": [{"type": (o.get("value") or {}).get("type"), "status": (o.get("value") or {}).get("status"),
                       "credibility": (o.get("value") or {}).get("credibility"),
                       "host": (o.get("source_url") or "").split("/")[2:3],
                       "page_date": (o.get("value") or {}).get("published"),
                       "tavily_hint": (o.get("value") or {}).get("date_hint"),
                       "headline": ((o.get("value") or {}).get("headline") or "")[:140],
                       "reason": (o.get("value") or {}).get("reason")} for o in items],
            "verified": meta["verified"], "page_requests": meta["requests"],
        })
    out["tavily_ledger"] = [{"company": c["company_id"], "reserved": c["reserved"], "charged": c["charged"],
                             "outcome": c["outcome"], "seconds": c["seconds"]}
                            for c in __import__("prospect.sources.budget", fromlist=["calls"]).calls(store, "tavily")]
    out["credits"] = {"theirstack": sum(c["charged"] for c in out["theirstack"]["ledger"]),
                      "tavily": sum(c["charged"] for c in out["tavily_ledger"])}
    Path(raw_dir).mkdir(parents=True, exist_ok=True)
    (Path(raw_dir) / "provider_validation_raw.json").write_text(json.dumps(raw, indent=1, default=str))
    OUT.write_text(json.dumps(out, indent=1, default=str) + "\n")
    print(json.dumps(out["credits"]))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", nargs="?", default="show")
    ap.add_argument("--raw", default=tempfile.gettempdir())
    a = ap.parse_args()
    if a.cmd == "run":
        run(a.raw)
    else:
        print(OUT.read_text())
