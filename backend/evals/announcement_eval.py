"""PR 2.2 evaluation: newsroom and feed announcements on the Phase 2.1 cohort (Different.ai, Instawork,
Artly AI), replayed offline from the collected snapshots (no model, no requests).

  .venv/bin/python -m evals.announcement_eval          # writes evals/data/phase_2/announcements_2_2.json
  .venv/bin/python -m evals.announcement_eval --items  # the in-window items, for labelling

Each company's 2.1 board facts (evals/signal_eval.replay) and its newsroom read
(evals/data/phase_2/newsroom_snapshot.json) go into a fresh store; the look-back runs at the newsroom
snapshot's time. Reported per seller, on the same company and seller rows as 2.1:
- company coverage: rows where at least one signal type is answered (signals found or no signals
  found) rather than insufficient, before (2.1, hiring only) and after;
- rows with at least one verified event; verified events by type; states per type;
- against the labels (evals/data/phase_2/announcement_labels.json, split by company as in D-027):
  attribution accuracy (a verified event is the company's own), date accuracy (its publication date
  is right), false-positive rate (a verified event the labels reject: not an event, not the
  company's, or the wrong type), and the own events the rules left unverified or missed;
- latency (the newsroom read per company and per batch of ten) and cost ($0).
"""

import argparse
import json
import statistics
import tempfile
from collections import Counter
from datetime import datetime
from pathlib import Path

from prospect.signals import announcements, events, lookback, news
from prospect.sources import newsroom
from prospect.store import Store

DATA = Path(__file__).parent / "data" / "phase_2"
SNAPSHOT = DATA / "newsroom_snapshot.json"
LABELS = DATA / "announcement_labels.json"
OUT = DATA / "announcements_2_2.json"
# The first rules (v1), measured once against the labels before any fix; kept because the current rules
# were then tuned on the same labels, so their accuracy here is optimistic.
V1 = DATA / "announcements_2_2_v1.json"
SELLERS = {"Different": "Different.ai", "Instawork": "Instawork", "Artly AI": "Artly AI"}
NEWS_TYPES = news.TYPES


def _load():
    from evals import qualification_replay as replay
    from evals import signal_eval
    from evals.evidence_quality_eval import fit_rows
    snap = json.loads(SNAPSHOT.read_text())
    now = datetime.fromisoformat(snap["collected_at"].replace("Z", "+00:00")).timestamp()
    records, _ = replay.load()
    split = {r["domain"]: r["split"] for r in records if r.get("source") == "E"}
    return snap, now, fit_rows()["records_122"], split, signal_eval


def build():
    """A store with every cohort company's board facts and newsroom read, looked back at the snapshot's time."""
    snap, now, rows, split, signal_eval = _load()
    boards, _ = signal_eval.load()
    per_board = {c["domain"]: c for c in boards["companies"] if c.get("company_id")}
    store = Store(Path(tempfile.mkdtemp()) / "announcements.db")
    before, after, reads = {}, {}, {}
    for c in snap["companies"]:
        d = c["domain"]
        if d in per_board:
            signal_eval.replay(store, boards, per_board[d])
        before[d] = lookback.snapshot(store, d, now=now)  # 2.1: boards only
        if "error" not in c:
            known = announcements.names_of(c.get("name"), d)
            for i in c["items"]:
                newsroom.settle(i)  # as read() does after an item's page (the snapshot may predate it)
            news.record(store, d, c, known, now)
            reads[d] = c
        after[d] = lookback.snapshot(store, d, now=now)
    return store, snap, now, rows, split, before, after, reads


def _answered(states, types):
    return any((states.get(t) or {}).get("state") in ("signals_found", "no_signals_found") for t in types)


def run():
    store, snap, now, rows, split, before, after, reads = build()
    labels = {(l["domain"], l["url"]): l for l in (json.loads(LABELS.read_text())["labels"] if LABELS.exists() else [])}
    by_type = {d: Counter(e["type"] for e in events.for_company(store, d) if e["type"] in NEWS_TYPES or
                          e["subtype"] == "hiring_plan") for d in after}
    sellers = {}
    for seller, label in SELLERS.items():
        mine = [r for r in rows if r["seller"] == seller and lookback.eligible(r["after"]) and r["domain"] in after]
        b_ans = sum(1 for r in mine if _answered(before[r["domain"]], ("hiring",)))
        a_ans = sum(1 for r in mine if _answered(after[r["domain"]], lookback.SIGNAL_TYPES))
        b_ev = sum(1 for r in mine if before[r["domain"]]["hiring"]["state"] == "signals_found")
        a_ev = sum(1 for r in mine if any((after[r["domain"]].get(t) or {}).get("state") == "signals_found"
                                          for t in lookback.SIGNAL_TYPES))
        news_ev = sum(1 for r in mine if sum(by_type[r["domain"]].values()))
        sellers[label] = {
            "rows": len(mine),
            "coverage_before": {"answered": b_ans, "insufficient_everywhere": len(mine) - b_ans},
            "coverage_after": {"answered": a_ans, "insufficient_everywhere": len(mine) - a_ans},
            "rows_with_a_verified_event": {"before": b_ev, "after": a_ev, "from_the_newsroom": news_ev},
            "verified_events_by_type": dict(sum((by_type[r["domain"]] for r in mine), Counter())),
            "states": {t: dict(Counter((after[r["domain"]].get(t) or {}).get("state", "not_researched") for r in mine))
                       for t in NEWS_TYPES},
            "newsroom_found": sum(1 for r in mine if (reads.get(r["domain"]) or {}).get("feeds")
                                  or (reads.get(r["domain"]) or {}).get("newsrooms")),
        }
    every = [r for r in rows if lookback.eligible(r["after"]) and r["domain"] in after]
    companies = sorted({r["domain"] for r in every})
    b_cos = {d for d in companies if _answered(before[d], ("hiring",))}
    a_cos = {d for d in companies if _answered(after[d], lookback.SIGNAL_TYPES)}
    totals = {
        "rows": len(every), "companies": len(companies),
        "rows_insufficient_everywhere": {"before": sum(v["coverage_before"]["insufficient_everywhere"] for v in sellers.values()),
                                         "after": sum(v["coverage_after"]["insufficient_everywhere"] for v in sellers.values())},
        "companies_insufficient_everywhere": {"before": len(companies) - len(b_cos), "after": len(companies) - len(a_cos)},
        "companies_newly_covered": len(a_cos - b_cos),
        "companies_with_a_verified_event": {
            "before": sum(1 for d in companies if before[d]["hiring"]["state"] == "signals_found"),
            "after": sum(1 for d in companies if any((after[d].get(t) or {}).get("state") == "signals_found"
                                                     for t in lookback.SIGNAL_TYPES)),
            "from_the_newsroom": sum(1 for d in companies if sum(by_type[d].values()))},
        "verified_events_by_type": dict(sum((by_type[d] for d in companies), Counter()).most_common()),
    }
    ok = [c for c in snap["companies"] if "error" not in c]
    secs = sorted(c["seconds"] for c in ok)
    batches = [max(secs[i:i + 10]) for i in range(0, len(secs), 10)]  # ten companies read in parallel
    result = {
        "about": __doc__.strip().splitlines()[0], "snapshot_collected_at": snap["collected_at"], "window_days": 90,
        "companies": len(snap["companies"]), "read": len(ok),
        "homepage_errors": sum(1 for c in snap["companies"] if "error" in c),
        "with_feed": sum(1 for c in ok if c["feeds"]), "with_newsroom_listing": sum(1 for c in ok if c["newsrooms"]),
        "with_items": sum(1 for c in ok if c["items"]), "items": sum(len(c["items"]) for c in ok),
        "dated_items": sum(c["dated"] for c in ok), "timed_out": sum(1 for c in ok if c["timed_out"]),
        "requests": sum(c["requests"] for c in ok),
        "latency": {"per_company_median_s": statistics.median(secs) if secs else None,
                    "per_company_max_s": max(secs) if secs else None,
                    "per_batch_of_10_max_s": max(batches) if batches else None, "target_s_per_batch_of_10": 20},
        "cost_usd": 0.0,
        "verified_events": len([e for e in store.rows("events") if e["type"] in NEWS_TYPES or e["subtype"] == "hiring_plan"]),
        "unverified_candidates_in_window": _unverified(store, now),
        "totals": totals,
        "sellers": sellers,
        "accuracy": accuracy(store, labels, split, now) if labels else None,
        "first_measurement": json.loads(V1.read_text()) if V1.exists() else None,
    }
    return result


def _unverified(store, now):
    since = now - 90 * 86400
    out = Counter()
    for o in store.rows("observations", attribute="announcement"):
        v = o["value"]
        ts = news._ts(v.get("published"))
        if v.get("status") != "verified" and ts and ts >= since:
            out[v.get("reason", "")[:60]] += 1
    return dict(out.most_common())


def items_in_window(store, now):
    """Every announcement observation in the window (verified or not), for labelling."""
    since = now - 90 * 86400
    out = []
    for o in store.rows("observations", attribute="announcement"):
        v = o["value"]
        ts = news._ts(v.get("published"))
        if ts is None or ts >= since:
            out.append({"domain": o["company_id"], "url": (o["evidence"] or {}).get("page_url") or o["source_url"],
                        "headline": v.get("headline"), "type": v.get("type"), "subtype": v.get("subtype"),
                        "status": v.get("status"), "owner": v.get("owner"), "reason": v.get("reason"),
                        "published": v.get("published"), "published_field": v.get("published_field"),
                        "event_date": v.get("event_date")})
    return sorted(out, key=lambda x: (x["domain"], x["published"] or ""))


def accuracy(store, labels, split, now):
    """Against the labels: per split, for the verified events and for the unverified candidates."""
    items = {(i["domain"], i["url"]): i for i in items_in_window(store, now)}
    out = {}
    for part in ("dev", "heldout", "all"):
        ver = [(k, i, labels[k]) for k, i in items.items() if k in labels and i["status"] == "verified"
               and (part == "all" or split.get(k[0]) == part) and i["published"]]
        unv = [(k, i, labels[k]) for k, i in items.items() if k in labels and i["status"] != "verified"
               and (part == "all" or split.get(k[0]) == part)]
        missed = [l for k, l in labels.items() if k not in items and l.get("own") and l.get("is_event")
                  and (part == "all" or split.get(k[0]) == part)]
        n = len(ver)
        own = sum(1 for *_, l in ver if l["own"])
        with_date = [(i, l) for _, i, l in ver if l.get("true_published")]  # a non-event has no date to judge
        dated = sum(1 for i, l in with_date if i["published"] == l["true_published"])
        right = sum(1 for _, i, l in ver if l["is_event"] and l["own"] and l["type"] == i["type"])
        out[part] = {
            "verified_events_labelled": n,
            "attribution_accuracy": round(own / n, 3) if n else None,
            "date_accuracy": round(dated / len(with_date), 3) if with_date else None,
            "false_positive_rate": round(1 - right / n, 3) if n else None,
            "wrong": [f"{k[0]}: {i['headline'][:90]} ({i['type']}, {i['published']}; {l.get('note', '')})" for k, i, l in ver
                      if not (l["is_event"] and l["own"] and l["type"] == i["type"]
                              and i["published"] == l.get("true_published"))],
            "unverified_labelled": len(unv),
            "unverified_that_were_own_events": sum(1 for *_, l in unv if l["is_event"] and l["own"]),
            "own_events_missed_by_the_rules": len(missed),
            "verified_unlabelled": [f"{k[0]}: {i['headline'][:90]}" for k, i in items.items() if k not in labels
                                    and i["status"] == "verified" and (part == "all" or split.get(k[0]) == part)],
        }
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--items", action="store_true", help="print the in-window items for labelling")
    args = ap.parse_args()
    if args.items:
        store, snap, now, *_ = build()
        print(json.dumps(items_in_window(store, now), indent=1))
        return
    result = run()
    OUT.write_text(json.dumps(result, indent=1) + "\n")
    print(json.dumps(result, indent=1))


if __name__ == "__main__":
    main()
