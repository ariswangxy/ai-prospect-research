"""D-024 evaluation: first-party job boards, then what their postings say, on the 122 records. No model.

    cd backend && .venv/bin/python -m evals.job_boards_eval collect   # websites and public ATS APIs (free)
    cd backend && .venv/bin/python -m evals.job_boards_eval score     # offline, from the snapshot

collect: as company_facts_eval, with the job-board provider on (prospect/sources/job_boards.py):
each company's own Greenhouse, Lever, Ashby or Workday board, linked from its pages or guessed from
its name and confirmed by its postings. Saves data/phase_1a/job_boards_snapshot.json with, per
company, the boards found and how, postings, postings with text, statement classes, requests and
seconds for the boards alone.

score: the recorded answers of each record scored under four conditions:
  none       no company facts (Q2 as recorded);
  website    Phase 1a website facts only;
  boards     website + first-party boards (postings, work types; D-023 rules, D-024 off);
  d024       the same with D-024 on (existing practices and adopted technology stated in postings).
For dev, held-out and all; both bounds; with the companies whose recorded job data is sufficient
for a valid D-024 evaluation listed, and every D-024 answer with its quote for review.
"""

import argparse
import json
import sys
import tempfile
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from evals import company_facts_eval as cfe
from evals import qualification_replay as replay
from prospect import config, observations
from prospect import scoring as q2_scoring
from prospect.sources import job_boards
from prospect.store import Store

SNAPSHOT = cfe.OUT / "job_boards_snapshot.json"
CONDITIONS = ("none", "website", "boards", "d024")
SUFFICIENT_TEXT = 3  # postings with description text on a first-party board, for a valid D-024 reading


def collect(workers=8, limit=None):
    records, _ = replay.load()
    names = {}
    for r in records:
        if r["source"] == "E":
            names.setdefault(r["domain"], r.get("name"))
    domains = sorted(names)[:limit] if limit else sorted(names)
    store = Store(Path(tempfile.mkdtemp()) / "boards.db")
    timing = {}
    original = job_boards.JobBoardProvider.lookup

    def timed(self, company_id, categories, context):
        t = time.time()
        try:
            return original(self, company_id, categories, context)
        finally:
            timing[company_id] = round(time.time() - t, 2)
    job_boards.JobBoardProvider.lookup = timed
    t0 = time.time()
    try:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            per = list(pool.map(lambda d: cfe._collect_one(store, d, names[d]), domains))
    finally:
        job_boards.JobBoardProvider.lookup = original
    for p in per:
        if p.get("error"):
            continue
        src = {s["kind"]: s for s in store.rows("sources", company_id=p["company_id"])}
        board = src.get("job_boards") or {}
        p["board_requests"] = (board.get("meta") or {}).get("requests", 0)
        p["board_pages"] = (board.get("meta") or {}).get("pages_read", [])
        p["board_seconds"] = timing.get(p["company_id"])
        obs = observations.by_ids(store, p["observation_ids"])
        posts = [o for o in obs if o["attribute"] == "job_posting" and o["value"].get("first_party")]
        p["board_postings"] = len(posts)
        p["boards_how"] = sorted({(o["value"].get("found_on") or "").startswith("guess confirmed")
                                  and "guessed" or "linked" for o in posts})
        texts = [o for o in obs if o["attribute"] == "posting_text_classes"]
        p["statement_classes"] = dict(sum((Counter(o["value"]["classes"]) for o in texts), Counter()))
        print(f"{p['domain']:34} boards {p['board_pages']} postings {len(posts)} requests {p['board_requests']}",
              file=sys.stderr)
    ids = {i for p in per for i in p.get("observation_ids") or []}
    rows = store.rows("observations")
    snap = {"about": "Company facts from each iteration E company's website and its first-party job boards "
                     "(prospect/intelligence.py with prospect/sources/job_boards.py; no model). Company-level; no seller.",
            "collected_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "wall_seconds": round(time.time() - t0, 1),
            "companies": per, "observations": [o for o in rows if o["id"] in ids],
            "identity": {"companies": store.rows("companies"), "aliases": store.rows("company_aliases"),
                         "matches": store.rows("identity_matches")},
            "coverage": store.rows("coverage_checks")}
    for p in per:
        if not p.get("error"):
            p["postings_with_text"] = sum(o["value"].get("with_text", 0) for o in snap["observations"]
                                          if o["company_id"] == p["company_id"] and o["attribute"] == "posting_text_classes")
    SNAPSHOT.write_text(json.dumps(snap, indent=1, ensure_ascii=False) + "\n")
    print(f"saved {SNAPSHOT} ({len(snap['observations'])} observations, {len(per)} companies)", file=sys.stderr)


def _website(o):
    return (o.get("method") or "").startswith("rule:site_facts")


def score(which="generated", show=40):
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
        facts = {"none": None, "website": [o for o in obs if _website(o)], "boards": obs, "d024": obs}
        criteria, answers = replay.reconstruct(rec)
        row = {k: rec[k] for k in ("seller", "domain", "class", "split")}
        row["board_postings"] = c.get("board_postings", 0)
        row["postings_with_text"] = c.get("postings_with_text", 0)
        row["sufficient"] = bool(row["postings_with_text"] >= SUFFICIENT_TEXT)
        for mode in cfe.MODES:
            ic = replay.icp_for(rec, criteria, mode, inputs_for)
            base = replay.company(rec, answers, mode, inputs_for)
            results = {}
            for cond in CONDITIONS:
                config.JOB_TEXT_EVIDENCE = cond == "d024"
                try:
                    company = base if facts[cond] is None else {**base, "observations": facts[cond]}
                    results[cond] = q2_scoring.score_company(company, ic)
                finally:
                    config.JOB_TEXT_EVIDENCE = False
                row[f"{mode}_{cond}"] = results[cond]["fit"]
            for cond, prev in (("boards", "website"), ("d024", "boards"), ("d024", "website")):
                row[f"{mode}_resolved_{cond}_vs_{prev}"] = [
                    {"label": a["label"], "required": a["required"], "before": b["evidence"], "after": a["evidence"],
                     "check": a.get("fact_check"), "quote": a.get("quote"), "observation_ids": a.get("observation_ids")}
                    for a, b in zip(results[cond]["breakdown"], results[prev]["breakdown"])
                    if a.get("from_facts") and _rank(a["evidence"]) > _rank(b["evidence"])]
            row[f"{mode}_open_required"] = {
                cond: [f"{a['label']} ({a['evidence']})" for a in results[cond]["breakdown"]
                       if a["required"] and a["evidence"] != "direct"] for cond in CONDITIONS}
            row[f"{mode}_workflow"] = {cond: results[cond]["qualification"]["workflow"]["level"] for cond in CONDITIONS}
            if mode == "q2_lower":
                row["explanations"] = {cond: results[cond]["explanation"] for cond in ("website", "d024")}
        rows.append(row)

    out = {"snapshot": {"collected_at": snap["collected_at"], "companies": len(snap["companies"]),
                        "observations": len(snap["observations"])},
           "collection": _collection(snap)}
    for split in ("dev", "heldout", "all"):
        part = [r for r in rows if split == "all" or r["split"] == split]
        out[split] = {}
        for mode in cfe.MODES:
            m = {cond: cfe._metrics(part, f"{mode}_{cond}") for cond in CONDITIONS}
            for cond, prev in (("boards", "website"), ("d024", "boards"), ("d024", "website")):
                res = [(r, a) for r in part for a in r[f"{mode}_resolved_{cond}_vs_{prev}"]]
                m[f"{cond}_vs_{prev}"] = {
                    "criteria_resolved": len(res), "required_resolved": sum(a["required"] for _, a in res),
                    "to_direct": sum(a["after"] == "direct" for _, a in res),
                    "companies": len({r["domain"] + r["seller"] for r, _ in res}),
                    "buyers_recovered": sorted(r["domain"] for r in part if r["class"] == "B"
                                               and r[f"{mode}_{prev}"] not in cfe.QUALIFIED
                                               and r[f"{mode}_{cond}"] in cfe.QUALIFIED),
                    "non_buyers_introduced": sorted(f"{r['domain']} ({r['class']})" for r in part if r["class"] != "B"
                                                    and r[f"{mode}_{prev}"] not in cfe.QUALIFIED
                                                    and r[f"{mode}_{cond}"] in cfe.QUALIFIED),
                    "lost": sorted(f"{r['domain']} ({r['class']})" for r in part
                                   if r[f"{mode}_{prev}"] in cfe.QUALIFIED and r[f"{mode}_{cond}"] not in cfe.QUALIFIED),
                    "moved": dict(Counter(f"{r[f'{mode}_{prev}']} -> {r[f'{mode}_{cond}']} ({r['class']})" for r in part
                                          if r[f"{mode}_{prev}"] != r[f"{mode}_{cond}"]))}
            out[split][mode] = m
        out[split]["sufficient_job_data"] = sorted(f"{r['domain']} ({r['seller'][:9]}, {r['class']})" for r in part
                                                   if r["sufficient"])
        out[split]["with_board"] = sorted(f"{r['domain']} ({r['class']})" for r in part if r["board_postings"])
    suff = [r for r in rows if r["sufficient"]]
    out["sufficient_only"] = {mode: {cond: cfe._metrics(suff, f"{mode}_{cond}") for cond in CONDITIONS}
                              for mode in cfe.MODES}
    out["d024_answers"] = [{"seller": r["seller"], "domain": r["domain"], "class": r["class"], "split": r["split"], **a,
                            "quote": (a["quote"] or "")[:240]}
                           for r in rows for a in r["q2_lower_resolved_d024_vs_boards"]]
    out["boards_answers"] = [{"seller": r["seller"], "domain": r["domain"], "class": r["class"], "split": r["split"], **a,
                              "quote": (a["quote"] or "")[:160]}
                             for r in rows for a in r["q2_lower_resolved_boards_vs_website"]]
    lost = [r for r in rows if r["class"] == "B" and r["q2_lower_none"] not in cfe.QUALIFIED]
    out["diagnostic_22"] = [{"seller": r["seller"], "domain": r["domain"], "split": r["split"],
                             "board_postings": r["board_postings"], "sufficient": r["sufficient"],
                             "fits": {c: r[f"q2_lower_{c}"] for c in CONDITIONS},
                             "workflow": r["q2_lower_workflow"], "open_required": r["q2_lower_open_required"]["d024"]}
                            for r in lost]
    out["examples"] = [{"seller": r["seller"], "domain": r["domain"], "class": r["class"],
                        "resolved": r["q2_lower_resolved_d024_vs_website"], "explanations": r["explanations"]}
                       for r in rows if r["q2_lower_resolved_d024_vs_website"]][:show]
    return out


def _rank(e):
    return {"direct": 3, "indirect": 1}.get(e, 0)


def _collection(snap):
    ok = [c for c in snap["companies"] if not c.get("error")]
    with_board = [c for c in ok if c.get("board_postings")]
    secs = sorted(c.get("board_seconds") or 0 for c in ok)
    classes = sum((Counter(c.get("statement_classes") or {}) for c in ok), Counter())
    return {"companies_read": len(ok), "with_first_party_board": len(with_board),
            "boards_by_how": dict(Counter(h for c in with_board for h in c.get("boards_how") or [])),
            "boards_by_kind": dict(Counter(u.split("/")[2] for c in with_board for u in c.get("board_pages") or [])),
            "postings": sum(c.get("board_postings") or 0 for c in ok),
            "with_sufficient_text": sum((c.get("postings_with_text") or 0) >= SUFFICIENT_TEXT for c in ok),
            "board_requests_total": sum(c.get("board_requests") or 0 for c in ok),
            "board_requests_per_company": round(sum(c.get("board_requests") or 0 for c in ok) / max(1, len(ok)), 2),
            "board_seconds_median": secs[len(secs) // 2] if secs else None,
            "board_seconds_p90": secs[int(len(secs) * 0.9)] if secs else None,
            "statement_classes": dict(classes), "cost_usd": 0.0}


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("collect")
    c.add_argument("--workers", type=int, default=8)
    c.add_argument("--limit", type=int)
    s = sub.add_parser("score")
    s.add_argument("--inputs", default="generated", choices=["generated", "stand_in"])
    s.add_argument("--examples", type=int, default=40)
    args = ap.parse_args()
    if args.cmd == "collect":
        collect(args.workers, args.limit)
    else:
        print(json.dumps(score(args.inputs, args.examples), indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
