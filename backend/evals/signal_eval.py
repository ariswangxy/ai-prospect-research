"""PR 2.1 evaluation: the 90-day hiring look-back on the three evaluation sellers (Different.ai,
Instawork, Artly AI), replayed offline from the Phase 1a job-board snapshot (no model, no requests).

  .venv/bin/python -m evals.signal_eval            # replay, write evals/data/phase_2/signals_2_1.json
  .venv/bin/python -m evals.signal_eval --lever    # also re-read the snapshot's Lever boards (free public
                                                   # API, one request a board) to measure the date fix

Each company's facts from the snapshot go into a fresh store as fit research left them, "now" is the
snapshot's time, and prospect/signals/lookback.snapshot runs for the companies whose fit after
attribution (evals/evidence_quality_eval.fit_rows) is High, Medium or Needs review. Low is excluded.
Events are company facts, computed once per company and reused by every seller.
"""

import argparse
import json
import statistics
import tempfile
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from prospect import observations
from prospect.signals import events, lookback, view
from prospect.sources import job_boards
from prospect.store import Store

DATA = Path(__file__).parent / "data"
SNAPSHOT = DATA / "phase_1a" / "job_boards_snapshot.json"
OUT = DATA / "phase_2" / "signals_2_1.json"
LEVER = DATA / "phase_2" / "lever_reread.json"  # the last --lever re-read, kept so offline runs show it
SELLERS = {"Different": "Different.ai", "Instawork": "Instawork", "Artly AI": "Artly AI"}
BATCH = 10


def load():
    snap = json.loads(SNAPSHOT.read_text())
    now = datetime.fromisoformat(snap["collected_at"].replace("Z", "+00:00")).timestamp()
    return snap, now


def replay(store, snap, company):
    """Put one company's snapshot facts into the store as fit research recorded them."""
    cid = company["company_id"]
    rows = [o for o in snap["observations"] if o["company_id"] == cid]
    for o in rows:
        store.put_row("observations", {k: o[k] for k in o})
    pages = company.get("board_pages") or []
    if pages or company.get("board_requests"):
        # The snapshot predates per-board counts and the newest-first cut: a board at the cap is taken as
        # cut, its order unknown, so the dropped postings could be in the window (counted as undated).
        boards = {}
        for url in pages:
            kept = [o for o in rows if o["attribute"] == "job_posting" and o["source_url"] == url]
            undated = sum(1 for o in kept if not o["value"].get("posted"))
            cut = len(kept) >= job_boards.MAX_POSTINGS
            boards[url] = {"board": kept[0]["value"].get("board") if kept else None,
                           "postings": None if cut else len(kept), "recorded": len(kept),
                           "undated": undated + int(cut), "undated_recorded": undated}
        observations.touch_source(store, cid, "job_boards", cid, meta={"pages_read": pages, "boards": boards},
                                  now=company.get("as_of"))
    return rows


def run(lever_live=False):
    from evals.evidence_quality_eval import fit_rows
    snap, now = load()
    per = {c["domain"]: c for c in snap["companies"] if c.get("company_id")}
    rows = fit_rows()["records_122"]
    store = Store(Path(tempfile.mkdtemp()) / "signals.db")
    done, seconds = {}, {}
    for c in per.values():
        replay(store, snap, c)
    eligible = {r["domain"] for r in rows if lookback.eligible(r["after"]) and r["domain"] in per}
    for domain in sorted(eligible):
        cid = per[domain]["company_id"]
        out = lookback.snapshot(store, cid, now=now)
        done[domain], seconds[domain] = out, out["seconds"]
    rerun = sum(lookback.snapshot(store, per[d]["company_id"], now=now)["hiring"]["counts"]["new_events"] for d in eligible)

    sellers = {}
    for seller, label in SELLERS.items():
        mine = [r for r in rows if r["seller"] == seller]
        ok = [r for r in mine if r["domain"] in done]
        states = {t: Counter(done[r["domain"]][t]["state"] for r in ok) for t in ("hiring", "hiring_change")}
        evs = [e for r in ok for e in events.for_company(store, per[r["domain"]]["company_id"])]
        fits = {r["domain"]: r["after"] for r in mine}
        started = time.perf_counter()
        shown = view.for_companies(store, [{"domain": r["domain"], "facts": {"company_id": per.get(r["domain"], {}).get("company_id")}}
                                           for r in mine], fits, now=now)
        view_seconds = time.perf_counter() - started
        counts = [done[r["domain"]]["hiring"]["counts"] for r in ok]
        sellers[label] = {
            "companies": len(mine), "fits": dict(Counter(r["after"] for r in mine)),
            "looked_back": len(ok), "excluded_low": sum(r["after"] == "Low" for r in mine),
            "needs_review_no_outreach": sum(1 for v in shown.values() if not v["outreach_allowed"]),
            "states": {t: dict(c) for t, c in states.items()},
            "with_events": sum(1 for r in ok if done[r["domain"]]["hiring"]["state"] == "signals_found"),
            "events": len(evs), "events_by_subtype": dict(Counter(e["subtype"] for e in evs)),
            "open_postings": sum(c["open"] for c in counts), "dated": sum(c["dated"] for c in counts),
            "undated": sum(c["undated"] for c in counts),
            "undated_by_board": dict(sum((Counter(c["undated_by_board"]) for c in counts), Counter())),
            "listed_on_site_undated": sum(c["listed_on_site"] for c in counts),
            "reposts": sum(c["reposts"] for c in counts), "future_dated": sum(c["future"] for c in counts),
            "view_seconds": round(view_seconds, 4),
            "examples": [{"domain": r["domain"], "fit": r["after"], "event": e["title"], "posted": e["facts"].get("posted"),
                          "date_field": e["facts"].get("date_field"), "boards": e["facts"].get("boards")}
                         for r in ok for e in events.for_company(store, per[r["domain"]]["company_id"])[:1]][:5],
            "insufficient_reasons": dict(Counter(_reason(done[r["domain"]]["hiring"]["reason"]) for r in ok
                                                 if done[r["domain"]]["hiring"]["state"] == "insufficient_coverage")),
        }
    secs = sorted(seconds.values())
    batches = [sum(secs[i:i + BATCH]) for i in range(0, len(secs), BATCH)]
    shared = Counter(r["domain"] for r in rows if r["domain"] in done)
    result = {
        "about": __doc__.strip().splitlines()[0], "snapshot_collected_at": snap["collected_at"],
        "window_days": 90, "companies_looked_back": len(done),
        "boards_at_the_cap": sorted(d for d, o in done.items() if o["hiring"]["counts"].get("cut")),
        "companies_in_more_than_one_seller": sum(1 for n in shared.values() if n > 1),
        "events_total": len(store.rows("events")), "event_evidence_total": len(store.rows("event_evidence")),
        "second_run_new_events": rerun,
        "latency": {"per_company_median_ms": round(statistics.median(secs) * 1000, 2) if secs else None,
                    "per_company_max_ms": round(max(secs) * 1000, 2) if secs else None,
                    "per_batch_of_10_max_seconds": round(max(batches), 4) if batches else None,
                    "target_seconds_per_batch_of_10": 20},
        "sellers": sellers,
    }
    if lever_live:
        LEVER.parent.mkdir(parents=True, exist_ok=True)
        LEVER.write_text(json.dumps(lever_reread(snap, store, done), indent=1) + "\n")
    if LEVER.exists():
        result["lever_reread"] = json.loads(LEVER.read_text())
    return result


def _reason(text):
    text = text or ""
    if "no job board" in text:
        return "no job board found" + (" (roles listed on the careers page, undated)" if "careers page" in text else "")
    if "no posting date" in text:
        return "open postings without a posting date"
    return text


def lever_reread(snap, store, done):
    """Re-read the snapshot's Lever boards (free public API) with the createdAt fix: how many postings now
    have a date, how many fall in the 90-day window, and the company's hiring state before and after the
    re-read is recorded as fit research would record it. One request a board."""
    from prospect.evidence import Fetchers
    from prospect.scraper import PoliteFetcher
    get_json, post_json, _ = job_boards.json_fetch(Fetchers(PoliteFetcher))
    out = []
    for c in snap["companies"]:
        for url in c.get("board_pages") or []:
            if "jobs.lever.co/" not in url:
                continue
            token = url.rstrip("/").rsplit("/", 1)[-1]
            before = sum(1 for o in snap["observations"] if o["company_id"] == c.get("company_id")
                         and o["attribute"] == "job_posting" and o["value"].get("board") == "lever")
            try:
                posts, requests = job_boards.Lever().fetch(token, get_json, post_json)
            except Exception as exc:  # noqa: BLE001 - reported, not raised
                out.append({"domain": c["domain"], "error": type(exc).__name__})
                continue
            at = time.time()
            dated = [p for p in posts if p["posted"]]
            recent = [p for p in dated if datetime.fromisoformat(p["posted"]).replace(tzinfo=timezone.utc).timestamp()
                      >= at - 90 * 86400]
            cid = c["company_id"]
            found = [o for o in job_boards.observe(job_boards.Lever(), token, "linked", posts) if o["category"] == "hiring"]
            sid = observations.touch_source(store, cid, "job_boards", cid, meta={"pages_read": [url]}, now=at)
            observations.record(store, cid, found, source_id=sid, pages_read=[url], categories_checked=["hiring"], now=at)
            after = lookback.snapshot(store, cid, now=at)
            was = (done.get(c["domain"]) or {}).get("hiring") or {}
            out.append({"domain": c["domain"], "snapshot_postings": before, "snapshot_dated": 0,
                        "reread_postings": len(posts), "reread_dated": len(dated), "reread_in_90_days": len(recent),
                        "recorded_postings": sum(o["attribute"] == "job_posting" for o in found),
                        "state_before": was.get("state"), "reason_before": was.get("reason"),
                        "state_after": after["hiring"]["state"], "events_after": after["hiring"]["counts"]["events"],
                        "requests": requests, "read_at": datetime.fromtimestamp(at, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--lever", action="store_true", help="re-read the snapshot's Lever boards (free public API)")
    args = ap.parse_args()
    result = run(lever_live=args.lever)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(result, indent=1) + "\n")
    print(json.dumps(result, indent=1))


if __name__ == "__main__":
    main()
