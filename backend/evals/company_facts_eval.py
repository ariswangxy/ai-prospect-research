"""Phase 1a evaluation: do stored company facts settle criteria the reading left open, without
letting non-buyers through? No model calls.

    cd backend && .venv/bin/python -m evals.company_facts_eval collect   # reads public websites (free)
    cd backend && .venv/bin/python -m evals.company_facts_eval score     # offline, from the snapshot

collect: for each company in the iteration E records, read its homepage, then let the company
intelligence layer (prospect/intelligence.py) read its fact pages and store observations, in a
scratch database. A second refresh, as a second seller would ask, measures reuse. The observations,
identity records and per-company requests and seconds are saved to data/phase_1a/facts_snapshot.json,
so scoring is reproducible offline.

score: the recorded answers of each record (evals/qualification_replay.py, both bounds, the live
check's generated seller inputs) scored without and with the company's observations. Reports, for
dev and held-out apart, by seller, and for the diagnostic set (the 22 buyers Q2 kept from
High/Medium): required criteria resolved by facts, buyers recovered into High/Medium, non-buyers
introduced, Needs review, precision and recall; the requests, latency and reuse of collection; and
every change with the observations behind it.
"""

import argparse
import json
import sys
import tempfile
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from evals import qualification_replay as replay
from prospect import intelligence, observations
from prospect import scoring as q2_scoring
from prospect.evidence import Fetchers, site_record
from prospect.scraper import PoliteFetcher, scrape_company
from prospect.store import Store

OUT = Path(__file__).parent / "data" / "phase_1a"
SNAPSHOT = OUT / "facts_snapshot.json"
QUALIFIED = ("High", "Medium")
MODES = ("q2_upper", "q2_lower")


# --- collect (network, free) ----------------------------------------------------------------------
def _collect_one(store, domain, name):
    t0 = time.time()
    url = f"https://{domain}"
    try:
        result = scrape_company(url, pick=lambda links: [])
    except Exception as exc:
        return {"domain": domain, "error": f"homepage: {type(exc).__name__}"}
    if not result.ok:
        return {"domain": domain, "error": result.error or "homepage unreadable", "seconds": round(time.time() - t0, 1)}
    site = site_record(result)
    store.put_scrape(domain, site)
    home_s = time.time() - t0
    t1 = time.time()
    first = intelligence.refresh(store, url, name=name, site=site, pages=result.pages,
                                 fetchers=Fetchers(PoliteFetcher))
    facts_s = time.time() - t1
    t2 = time.time()
    second = intelligence.refresh(store, url, name=name, site=site, pages=result.pages,
                                  fetchers=Fetchers(PoliteFetcher))  # a second seller asking for the same company
    return {"domain": domain, "company_id": first["company_id"], "observation_ids": first["observation_ids"],
            "fact_requests": first["requests"], "fact_pages_read": first["pages_read"][1:],
            "homepage_seconds": round(home_s, 2), "fact_seconds": round(facts_s, 2),
            "second": {"reused": second["reused"], "requests": second["requests"], "seconds": round(time.time() - t2, 3),
                       "same_ids": sorted(second["observation_ids"]) == sorted(first["observation_ids"])},
            "as_of": first["as_of"]}


def collect(workers=8, limit=None):
    records, _ = replay.load()
    names = {}
    for r in records:
        if r["source"] == "E":
            names.setdefault(r["domain"], r.get("name"))
    domains = sorted(names)[:limit] if limit else sorted(names)
    tmp = Path(tempfile.mkdtemp()) / "facts.db"
    store = Store(tmp)
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        per = list(pool.map(lambda d: _collect_one(store, d, names[d]), domains))
    for p in per:
        print(f"{p['domain']:34} {p.get('error') or len(p['observation_ids'])} facts, "
              f"{p.get('fact_requests', 0)} requests", file=sys.stderr)
    ids = {i for p in per for i in p.get("observation_ids") or []}
    snapshot = {
        "about": "Company facts read from each iteration E company's own website by prospect/intelligence.py "
                 "(no model), for evals/company_facts_eval.py score. Observations are company-level; no seller.",
        "collected_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "wall_seconds": round(time.time() - t0, 1),
        "companies": per,
        "observations": [o for o in store.rows("observations") if o["id"] in ids],
        "closed_observations": [o for o in store.rows("observations") if o["valid_until"] is not None],
        "identity": {"companies": store.rows("companies"), "aliases": store.rows("company_aliases"),
                     "matches": store.rows("identity_matches")},
        "coverage": store.rows("coverage_checks"),
    }
    OUT.mkdir(parents=True, exist_ok=True)
    SNAPSHOT.write_text(json.dumps(snapshot, indent=1, ensure_ascii=False) + "\n")
    print(f"saved {SNAPSHOT} ({len(snapshot['observations'])} observations, {len(per)} companies)", file=sys.stderr)


# --- score (offline) ------------------------------------------------------------------------------
def _f(a, b):
    return f"{a}/{b}"


def _metrics(rows, key):
    hm = [r for r in rows if r[key] in QUALIFIED]
    high = [r for r in rows if r[key] == "High"]
    buyers = [r for r in rows if r["class"] == "B"]
    q = sum(r["class"] == "B" for r in hm)
    return {"companies": len(rows), "precision_high": _f(sum(r["class"] == "B" for r in high), len(high)),
            "precision_qualified": _f(q, len(hm)), "recall": _f(q, len(buyers)),
            "competitors_at_hm": _f(sum(r["class"] == "C" for r in hm), len(hm)),
            "adjacent_at_hm": _f(sum(r["class"] == "A" for r in hm), len(hm)),
            "needs_review": _f(sum(r[key] == "Needs review" for r in rows), len(rows)), "qualified_buyers": q}


def score(which="generated", show=12):
    snap = json.loads(SNAPSHOT.read_text())
    records, inputs = replay.load()
    by_id = {o["id"]: o for o in snap["observations"]}
    per = {c["domain"]: c for c in snap["companies"]}
    texts, chosen = inputs["profile_text"], inputs.get(which) or {}

    def inputs_for(seller):
        from prospect import qualification
        from prospect.technology import known
        spec = chosen.get(seller) or {}
        kept, _ = qualification.ground_terms(spec.get("offering_terms"), texts.get(seller, ""))
        return kept, known(spec.get("workflow_technologies"))

    rows = []
    for rec in records:
        if rec["source"] != "E":
            continue
        c = per.get(rec["domain"]) or {}
        obs = [{**by_id[i], "stale": observations.stale(by_id[i], c.get("as_of"))} for i in c.get("observation_ids") or []
               if i in by_id]
        criteria, answers = replay.reconstruct(rec)
        row = {k: rec[k] for k in ("seller", "domain", "class", "split")}
        row["facts"] = len(obs)
        row["collected"] = not c.get("error") and bool(c)
        for mode in MODES:
            ic = replay.icp_for(rec, criteria, mode, inputs_for)
            base = replay.company(rec, answers, mode, inputs_for)
            before = q2_scoring.score_company(base, ic)
            after = q2_scoring.score_company({**base, "observations": obs}, ic)
            q2_scoring.REQUIRED_EVIDENCE = "strong"  # the what-if (D-023, not adopted)
            try:
                what_if = q2_scoring.score_company({**base, "observations": obs}, ic)
                what_if_no_facts = q2_scoring.score_company(base, ic)
            finally:
                q2_scoring.REQUIRED_EVIDENCE = "direct"
            row[f"{mode}_strong"], row[f"{mode}_strong_no_facts"] = what_if["fit"], what_if_no_facts["fit"]
            row[f"{mode}_before"], row[f"{mode}_after"] = before["fit"], after["fit"]
            row[f"{mode}_resolved"] = [
                {"label": a["label"], "required": a["required"], "evidence": a["evidence"], "check": a["fact_check"],
                 "quote": a["quote"], "observation_ids": a["observation_ids"]}
                for a, b in zip(after["breakdown"], before["breakdown"]) if a.get("from_facts")
                and b["evidence"] in ("missing", "indirect") and a["evidence"] != b["evidence"]]
            row[f"{mode}_open_required"] = [f"{a['label']} ({a['evidence']})" for a in after["breakdown"]
                                            if a["required"] and a["evidence"] != "direct"]
            row[f"{mode}_workflow"] = (before["qualification"]["workflow"]["level"],
                                       after["qualification"]["workflow"]["level"])
            if mode == "q2_lower":
                row["explanation_before"], row["explanation_after"] = before["explanation"], after["explanation"]
        rows.append(row)

    lost = [r for r in rows if r["class"] == "B" and r["q2_lower_before"] not in QUALIFIED]
    out = {"snapshot": {"collected_at": snap["collected_at"], "companies": len(snap["companies"]),
                        "read": sum(1 for c in snap["companies"] if not c.get("error")),
                        "observations": len(snap["observations"])}}
    out["collection"] = _collection(snap)
    for split in ("dev", "heldout", "all"):
        part = [r for r in rows if split == "all" or r["split"] == split]
        out[split] = {}
        for mode in MODES:
            out[split][mode] = {"before": _metrics(part, f"{mode}_before"), "after": _metrics(part, f"{mode}_after"),
                                **_changes(part, mode),
                                "what_if_strong_required": {
                                    "without_facts": _metrics(part, f"{mode}_strong_no_facts"),
                                    "with_facts": _metrics(part, f"{mode}_strong"),
                                    "buyers_recovered": sorted(r["domain"] for r in part if r["class"] == "B"
                                                               and r[f"{mode}_before"] not in QUALIFIED
                                                               and r[f"{mode}_strong"] in QUALIFIED),
                                    "non_buyers_introduced": sorted(f"{r['domain']} ({r['class']})" for r in part
                                                                    if r["class"] != "B" and r[f"{mode}_before"] not in QUALIFIED
                                                                    and r[f"{mode}_strong"] in QUALIFIED)}}
    out["by_seller_q2_lower"] = {s: {"before": _metrics([r for r in rows if r["seller"] == s], "q2_lower_before"),
                                     "after": _metrics([r for r in rows if r["seller"] == s], "q2_lower_after")}
                                 for s in sorted({r["seller"] for r in rows})}
    out["diagnostic_22"] = _diagnostic(lost, rows)
    out["facts_by_category"] = dict(Counter(o["category"] + ":" + o["attribute"] for o in snap["observations"]))
    out["examples"] = _examples([r for r in rows if r["q2_lower_resolved"] or r["q2_lower_before"] != r["q2_lower_after"]],
                                by_id, show)
    return out


def _changes(rows, mode):
    resolved = [(r, a) for r in rows for a in r[f"{mode}_resolved"]]
    moved = Counter(f"{r[f'{mode}_before']} -> {r[f'{mode}_after']} ({r['class']})" for r in rows
                    if r[f"{mode}_before"] != r[f"{mode}_after"])
    return {"criteria_resolved": len(resolved),
            "required_resolved": sum(a["required"] for _, a in resolved),
            "resolved_by_level": dict(Counter(a["evidence"] for _, a in resolved)),
            "companies_with_a_resolved_criterion": len({r["domain"] + r["seller"] for r, _ in resolved}),
            "buyers_recovered": sorted(r["domain"] for r in rows if r["class"] == "B"
                                       and r[f"{mode}_before"] not in QUALIFIED and r[f"{mode}_after"] in QUALIFIED),
            "non_buyers_introduced": sorted(f"{r['domain']} ({r['class']})" for r in rows if r["class"] != "B"
                                            and r[f"{mode}_before"] not in QUALIFIED and r[f"{mode}_after"] in QUALIFIED),
            "lost_from_qualified": sorted(f"{r['domain']} ({r['class']})" for r in rows
                                          if r[f"{mode}_before"] in QUALIFIED and r[f"{mode}_after"] not in QUALIFIED),
            "moved": dict(moved)}


def _diagnostic(lost, rows):
    out = []
    for r in lost:
        out.append({"seller": r["seller"], "domain": r["domain"], "split": r["split"], "facts": r["facts"],
                    "before": r["q2_lower_before"], "after": r["q2_lower_after"], "what_if_strong": r["q2_lower_strong"],
                    "resolved": [f"{a['label']} ({'required, ' if a['required'] else ''}{a['evidence']})"
                                 for a in r["q2_lower_resolved"]],
                    "workflow": r["q2_lower_workflow"], "still_open_required": r["q2_lower_open_required"]})
    return {"buyers": len(lost), "with_any_fact": sum(1 for x in out if x["facts"]),
            "with_a_resolved_criterion": sum(1 for x in out if x["resolved"]),
            "recovered": sum(1 for x in out if x["after"] in QUALIFIED), "rows": out}


def _collection(snap):
    ok = [c for c in snap["companies"] if not c.get("error")]
    req = [c["fact_requests"] for c in ok]
    secs = sorted(c["fact_seconds"] for c in ok)
    second = [c["second"] for c in ok]
    cov = Counter(f"{c['category']}:{c['state']}" for c in snap["coverage"])
    return {"companies_read": len(ok), "homepage_failed": len(snap["companies"]) - len(ok),
            "fact_requests_total": sum(req), "fact_requests_per_company": round(sum(req) / max(1, len(ok)), 2),
            "fact_seconds_median": secs[len(secs) // 2] if secs else None,
            "fact_seconds_p90": secs[int(len(secs) * 0.9)] if secs else None,
            "second_seller_reused": sum(s["reused"] for s in second), "second_seller_requests": sum(s["requests"] for s in second),
            "second_seller_same_facts": sum(s["same_ids"] for s in second), "coverage": dict(sorted(cov.items())),
            "identity": {"companies": len(snap["identity"]["companies"]), "aliases": len(snap["identity"]["aliases"]),
                         "pending_matches": Counter(m["kind"] for m in snap["identity"]["matches"])},
            "cost_usd": 0.0}


def _examples(rows, by_id, n):
    out = []
    for r in rows[:n]:
        ids = [i for a in r["q2_lower_resolved"] for i in a["observation_ids"] or []]
        out.append({"seller": r["seller"], "domain": r["domain"], "class": r["class"],
                    "fit": f"{r['q2_lower_before']} -> {r['q2_lower_after']}",
                    "resolved": r["q2_lower_resolved"],
                    "observations": [{k: by_id[i][k] for k in ("id", "category", "attribute", "value", "source_url",
                                                               "evidence", "verification", "method", "observed_at",
                                                               "last_checked_at", "refresh_policy")} for i in ids if i in by_id],
                    "explanation_before": r["explanation_before"], "explanation_after": r["explanation_after"]})
    return out


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("collect")
    c.add_argument("--workers", type=int, default=8)
    c.add_argument("--limit", type=int)
    s = sub.add_parser("score")
    s.add_argument("--inputs", default="generated", choices=["generated", "stand_in"])
    s.add_argument("--examples", type=int, default=12)
    args = ap.parse_args()
    if args.cmd == "collect":
        collect(args.workers, args.limit)
    else:
        print(json.dumps(score(args.inputs, args.examples), indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
