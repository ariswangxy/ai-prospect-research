"""PR 2.3 evaluation: technology signals and provider records on the Phase 2.1 cohort (117 companies), offline.

  .venv/bin/python -m evals.provider_signal_eval            # writes evals/data/phase_2/providers_2_3.json
  .venv/bin/python -m evals.provider_signal_eval --events   # the new events, for labelling

On top of the PR 2.2 replay (job boards and newsrooms; evals/announcement_eval.build), in stages:
  1. free, job postings: each technology statement on the cohort's job boards, read once more for this
     evaluation through the production reader (evals/data/phase_2/board_tech.json), dated by its posting;
  2. free, the site over time: the Phase 1a read of each company's pages (2026-12-28) and a second read
     of the pages that showed a tool (evals/data/phase_2/tech_reread.json, a day or two later);
  3. TheirStack, recorded: the provider records the Phase 1c run paid for (2026-12-28) for the cohort's
     companies (31 of 117): postings, funding fields, posting counts. No new paid call.
Tavily has no recorded news search for the cohort, so its increment isn't measured offline: Phase 2.6
measures it within the approved budget.

Reported: company coverage per stage (rows and companies insufficient on every signal type; companies
with a verified event), new events by type and source, accuracy against labels
(evals/data/phase_2/provider_labels.json: attribution, date, precision, false positives), recall of the
business events against the PR 2.2 labels, tag stability between the two site reads, cost per additional
event and latency.
"""

import argparse
import json
import re
import statistics
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from prospect import job_text, observations
from prospect.signals import events, lookback, news, tech

DATA = Path(__file__).parent / "data" / "phase_2"
REREAD = DATA / "tech_reread.json"
BOARD_TEXT = DATA / "board_tech.json"
CONNECTORS = Path(__file__).parent / "data" / "phase_1c" / "connectors_eval.json"
LABELS = DATA / "provider_labels.json"
OUT = DATA / "providers_2_3.json"
TYPES_2_2 = ("hiring", "hiring_change", *news.TYPES)
NEW_TYPES = ("technology", "technology_change")


def _norm_url(u):
    return re.sub(r"^https?://(www\.)?", "", (u or "").lower()).rstrip("/")


def _answered(states, types):
    return any((states.get(t) or {}).get("state") in ("signals_found", "no_signals_found") for t in types)


def _found(states, types):
    return any((states.get(t) or {}).get("state") == "signals_found" for t in types)


def _board_text(store, cid, reads):
    """Stage 1: the boards' technology statements as production reads them (evals/data/phase_2/board_tech.json):
    each with its class (from the posting's section) and its posting's date. They replace the snapshot's
    one-quote-per-tool rows, which can't show a statement's class."""
    if not reads:
        return 0
    at = max(g["fetched_at"] for g in reads)
    for r in store.rows("observations", company_id=cid, category="technology", valid_until=None):
        if r["method"] == "rule:job_boards:1":
            store.update_rows("observations", {"id": r["id"]}, valid_until=at)
    sid = observations.source_id(cid, "job_boards", cid)
    n = 0
    for g in reads:
        observations.record(store, cid, g["observations"], source_id=sid, now=g["fetched_at"])
        n += sum(len((o["value"] or {}).get("statements") or []) for o in g["observations"] if o["category"] == "technology")
    return n


def _statements(store, cid):
    """(Not used: kept to show why.) Dating each snapshot technology row by the posting its one quote came
    from loses the posting's section, so the class is a guess: its first measurement gave 6 events, all wrong."""
    posted = {}
    for r in store.rows("observations", company_id=cid, category="hiring", attribute="job_posting"):
        v = r["value"] or {}
        if v.get("url"):
            posted[v["url"]] = (v.get("posted"), v.get("title"))
    n = 0
    for r in store.rows("observations", company_id=cid, category="technology"):
        v = r["value"] if isinstance(r["value"], dict) else {}
        if r["method"] != "rule:job_boards:1" or v.get("statements"):
            continue
        ev = r["evidence"] or {}
        when, title = posted.get(ev.get("posting_url"), (None, ev.get("posting_title")))
        cls = "existing_practice" if v.get("level") == "adopted_stated" else job_text.classify(None, ev.get("quote") or "")
        store.update_rows("observations", {"id": r["id"]}, value={**v, "statements": [
            {"posted": when, "class": cls, "quote": ev.get("quote"), "posting_url": ev.get("posting_url"),
             "posting_title": title or ev.get("posting_title"), "derived": "the snapshot's quote and its posting"}]})
        n += 1
    return n


def _site_reads(store, cid, company, reread):
    """Stage 2: log the 1a read of the pages, then record and log the second read."""
    site = [o for o in store.rows("observations", company_id=cid, category="technology")
            if o["verification"] == "observed_on_site"]
    first_pages = sorted({o["source_url"] for o in site} | set(company.get("fact_pages_read") or []))
    if first_pages:
        tech.note_read(store, cid, [{"url": u, "assets": []} for u in first_pages], company["as_of"],
                       fetched_at=lambda url: company["as_of"])
    if not reread:
        return {"pages": 0}
    known = {_norm_url(o["source_url"]): o["source_url"] for o in site}
    source_id = next((o["source_id"] for o in site), None) or observations.source_id(cid, "website")
    pages, found, at = [], {}, None
    for p in reread["pages"]:
        if "error" in p:
            continue
        url = known.get(_norm_url(p["final"])) or known.get(_norm_url(p["url"])) or p["url"]
        pages.append(url)
        at = max(at or 0, p["fetched_at"])
        for cat, tool in p["tools"]:
            found.setdefault((cat, tool), url)
    if not pages:
        return {"pages": 0}
    obs = [{"category": "technology", "attribute": cat, "key": tool.lower(), "value": {"tool": tool, "level": "adopted"},
            "source_url": url, "evidence": {"asset": "second read"}, "verification": "observed_on_site",
            "method": "rule:site_facts:1"} for (cat, tool), url in sorted(found.items())]
    before = {(o["attribute"], (o["value"] or {}).get("tool")): _norm_url(o["source_url"]) for o in site
              if o["valid_until"] is None}
    observations.record(store, cid, obs, source_id=source_id, pages_read=pages, categories_checked=["technology"], now=at)
    tech.note_read(store, cid, [{"url": u, "assets": []} for u in pages], at, fetched_at=lambda url: at)
    read = {_norm_url(u) for u in pages}
    first_on_read = {k: u for k, u in before.items() if u in read}
    return {"pages": len(pages), "tools_before_on_reread_pages": len(first_on_read),
            "missing_on_second_read": sorted(f"{k[1]}" for k in first_on_read if k not in found),
            "new_on_second_read": sorted(f"{k[1]}" for k in found if k not in before), "at": at,
            "first_at": company["as_of"]}


def _theirstack(store, cohort):
    """Stage 3: the Phase 1c TheirStack records of the cohort's companies, as that run stored them."""
    d = json.loads(CONNECTORS.read_text())
    rows = [o for o in d["observations"].values() if o["company_id"] in cohort
            and (o.get("evidence") or {}).get("provider") == "theirstack"]
    for o in rows:
        store.put_row("observations", dict(o))
    calls = [c for c in d["ledger"]["calls"] if c["provider"] == "theirstack" and c["company_id"] in cohort]
    return rows, calls


def build():
    from evals import announcement_eval
    store, snap, now22, rows, split, before, after22, reads = announcement_eval.build()
    boards, _ = __import__("evals.signal_eval", fromlist=["load"]).load()
    per_board = {c["domain"]: c for c in boards["companies"] if c.get("company_id")}
    reread = {c["domain"]: c for c in json.loads(REREAD.read_text())["results"]} if REREAD.exists() else {}
    board_text = {}
    for g in json.loads(BOARD_TEXT.read_text())["results"] if BOARD_TEXT.exists() else []:
        if "error" not in g:
            board_text.setdefault(g["domain"], []).append(g)
    cohort = sorted({r["domain"] for r in rows if lookback.eligible(r["after"]) and r["domain"] in after22})
    stage = {"2.2": {d: after22[d] for d in cohort}}
    timings, stats = [], {}
    # Stage 1 and 2 (free); the look-back time is after the second read.
    reread_at = max([p.get("fetched_at") or 0 for c in reread.values() for p in c["pages"]] +
                    [g["fetched_at"] for gs in board_text.values() for g in gs] + [0])
    now = max(now22, reread_at) + 60
    for d in cohort:
        stats[d] = {"board_statements": _board_text(store, d, board_text.get(d))}
        if d in per_board:
            stats[d]["site"] = _site_reads(store, d, per_board[d], reread.get(d))
        t = time.perf_counter()
        stage.setdefault("free", {})[d] = lookback.snapshot(store, d, now=now)
        timings.append(time.perf_counter() - t)
    ts_rows, ts_calls = _theirstack(store, set(cohort))
    for d in cohort:
        stage.setdefault("theirstack_recorded", {})[d] = lookback.snapshot(store, d, now=now)
    return store, now, rows, split, cohort, stage, stats, timings, ts_rows, ts_calls


def _events_by_stage(store, cohort):
    out = {}
    for d in cohort:
        for e in events.for_company(store, d):
            if e["type"] in NEW_TYPES or e["credibility"] in ("structured_record", "company_release", "third_party") \
                    or e["method"] in ("rule:signals.tech:1", "rule:signals.provider:1"):
                out.setdefault(d, []).append(e)
    return out


def new_events(store, cohort, now, window_days=90):
    since = now - window_days * 86400
    rows = []
    for d, evs in _events_by_stage(store, cohort).items():
        for e in evs:
            if events.when(e) < since:
                continue
            ev = (events.evidence_of(store, [e["id"]]).get(e["id"]) or [{}])[0]
            rows.append({"domain": d, "event_id": e["id"], "type": e["type"], "subtype": e["subtype"], "title": e["title"],
                         "credibility": e["credibility"], "when": datetime.fromtimestamp(events.when(e), timezone.utc).strftime("%Y-%m-%d"),
                         "quote": ev.get("quote"), "source_url": ev.get("source_url"), "facts": e["facts"]})
    return sorted(rows, key=lambda r: (r["domain"], r["type"], r["when"]))


def accuracy(rows, labels):
    lab = {(l["domain"], l["event_id"]): l for l in labels}
    got = [(r, lab.get((r["domain"], r["event_id"]))) for r in rows]
    judged = [(r, l) for r, l in got if l]
    n = len(judged)
    own = sum(1 for _, l in judged if l["own"])
    dated = [(r, l) for r, l in judged if l.get("date_ok") is not None]
    right = sum(1 for _, l in judged if l["is_signal"] and l["own"] and l.get("date_ok") is not False)
    return {"events": len(rows), "labelled": n, "unlabelled": [f"{r['domain']}: {r['title']}" for r, l in got if not l],
            "attribution_accuracy": round(own / n, 3) if n else None,
            "date_accuracy": round(sum(1 for _, l in dated if l["date_ok"]) / len(dated), 3) if dated else None,
            "precision": round(right / n, 3) if n else None,
            "false_positives": [f"{r['domain']}: {r['title']} ({l.get('note')})" for r, l in judged
                                if not (l["is_signal"] and l["own"] and l.get("date_ok") is not False)]}


def recall_2_2(store, cohort, now):
    """Business events: the own events the PR 2.2 labels hold, against what is now verified as an event."""
    from evals import announcement_eval
    labels = json.loads(announcement_eval.LABELS.read_text())["labels"]
    items = {(i["domain"], i["url"]): i for i in announcement_eval.items_in_window(store, now)}
    own = [l for l in labels if l["is_event"] and l["own"]]
    hit = [l for l in own if (items.get((l["domain"], l["url"])) or {}).get("status") == "verified"]
    unverified = [l for l in own if (l["domain"], l["url"]) in items and l not in hit]
    return {"own_events_labelled": len(own), "verified": len(hit), "recall": round(len(hit) / len(own), 3) if own else None,
            "left_unverified": len(unverified), "not_typed": len(own) - len(hit) - len(unverified)}


# Measured once before the rule changes they led to (on the same cohort, so the current numbers are tuned):
FIRST = {
    "technology_from_snapshot_quotes": {
        "what": "each Phase 1a snapshot technology row dated by its one quote's posting, the class guessed without the "
                "posting's section", "events": 6, "correct": 0,
        "why_wrong": "common words read as tool names ('minimize drift', 'qualified meetings') and categories with no "
                     "named tool (HR duties read as payroll software)"},
    "technology_strict_on_production_reads": {
        "what": "the production reader's statements, events only for existing-practice or planned classes with the tool "
                "named as written", "events": 0, "in_use_statements_found": 0, "in_use_statements": 4,
        "why": "the posting classifier leaves duties done in a tool ('keep ... up to date in <Tool>') unclear"},
    "after": "the duty-in-a-named-tool rule and the own-product guard (signals/tech.py), then labelled",
}


def _tech_recall(rows, statements):
    hit = [s for s in statements if any(r["type"] == "technology" and r["domain"] == s["domain"]
                                         and (r["facts"] or {}).get("tool") == s["tool"] for r in rows)]
    return {"in_use_statements_labelled": len(statements), "found": len(hit),
            "recall": round(len(hit) / len(statements), 3) if statements else None,
            "missed": [f"{s['domain']}: {s['tool']} ({s.get('note') or s['quote'][:60]})" for s in statements if s not in hit]}


def run():
    store, now, rows, split, cohort, stage, stats, timings, ts_rows, ts_calls = build()
    by_row = [r for r in rows if lookback.eligible(r["after"]) and r["domain"] in stage["2.2"]]
    coverage = {}
    for name, types in (("2.2", TYPES_2_2), ("free", lookback.SIGNAL_TYPES), ("theirstack_recorded", lookback.SIGNAL_TYPES)):
        st = stage[name]
        coverage[name] = {
            "rows_insufficient_everywhere": sum(1 for r in by_row if not _answered(st[r["domain"]], types)),
            "companies_insufficient_everywhere": sum(1 for d in cohort if not _answered(st[d], types)),
            "companies_with_a_verified_event": sum(1 for d in cohort if _found(st[d], types)),
        }
    newly = {"free": sorted(d for d in cohort if _answered(stage["free"][d], lookback.SIGNAL_TYPES)
                            and not _answered(stage["2.2"][d], TYPES_2_2)),
             "theirstack_recorded": sorted(d for d in cohort if _answered(stage["theirstack_recorded"][d], lookback.SIGNAL_TYPES)
                                           and not _answered(stage["free"][d], lookback.SIGNAL_TYPES))}
    found_new = {"free": sorted(d for d in cohort if _found(stage["free"][d], lookback.SIGNAL_TYPES)
                                and not _found(stage["2.2"][d], TYPES_2_2)),
                 "theirstack_recorded": sorted(d for d in cohort if _found(stage["theirstack_recorded"][d], lookback.SIGNAL_TYPES)
                                               and not _found(stage["free"][d], lookback.SIGNAL_TYPES))}
    rows_new = new_events(store, cohort, now)
    labels = json.loads(LABELS.read_text())["labels"] if LABELS.exists() else []
    site = [s["site"] for s in stats.values() if s.get("site", {}).get("pages")]
    seen = sum(s["tools_before_on_reread_pages"] for s in site)
    missing = sum(len(s["missing_on_second_read"]) for s in site)
    ts_events = [r for r in rows_new if r["credibility"] == "structured_record"]
    ts_credits = sum(c["charged"] for c in ts_calls)
    states = {t: dict(Counter((stage["theirstack_recorded"][d].get(t) or {}).get("state", "not_researched") for d in cohort))
              for t in NEW_TYPES + ("hiring", "hiring_change", "funding")}
    why = {t: dict(Counter(re.sub(r"\d[\d.,-]*", "N", (stage["theirstack_recorded"][d].get(t) or {}).get("reason") or "")[:70]
                           for d in cohort if (stage["theirstack_recorded"][d].get(t) or {}).get("state") == "insufficient_coverage")
                   .most_common(4)) for t in NEW_TYPES}
    provider_hiring = Counter()
    for d in cohort:
        for k, v in ((stage["theirstack_recorded"][d].get("hiring") or {}).get("counts") or {}).get("provider_postings", {}).items():
            provider_hiring[k] += v
    return {
        "about": __doc__.strip().splitlines()[0], "companies": len(cohort), "rows": len(by_row),
        "coverage": coverage,
        "companies_newly_answered": {k: len(v) for k, v in newly.items()},
        "companies_with_a_first_verified_event": {k: len(v) for k, v in found_new.items()},
        "new_events_by_type_and_source": dict(Counter(f"{r['type']}/{r['subtype']} ({r['credibility']})" for r in rows_new)),
        "states_after": states, "insufficient_why": why,
        "theirstack_postings": dict(provider_hiring),
        "accuracy": {"free_technology": accuracy([r for r in rows_new if r["type"] in NEW_TYPES], labels),
                     "theirstack_recorded": accuracy(ts_events, labels)},
        "business_events_recall_2_2_labels": recall_2_2(store, cohort, now),
        "technology_recall": _tech_recall(rows_new, json.loads(LABELS.read_text()).get("in_use_statements") or []
                                          if LABELS.exists() else []),
        "first_measurements": FIRST,
        "site_tag_stability": {"companies_reread": len(site), "tools_seen_first_read_on_reread_pages": seen,
                               "missing_on_second_read": missing,
                               "missing_rate": round(missing / seen, 3) if seen else None,
                               "new_on_second_read": sum(len(s["new_on_second_read"]) for s in site),
                               "days_between_reads": round(statistics.median(
                                   [(s["at"] - s["first_at"]) / 86400 for s in site]), 2) if site else None},
        "cost": {"free_usd": 0.0, "theirstack_recorded_credits": ts_credits,
                 "theirstack_recorded_companies": len({c["company_id"] for c in ts_calls}),
                 "theirstack_additional_events": len(ts_events),
                 "credits_per_additional_event": round(ts_credits / len(ts_events), 2) if ts_events else None,
                 "tavily": "not measured offline: no recorded news search for the cohort (Phase 2.6)"},
        "latency": {"lookback_per_company_median_ms": round(statistics.median(timings) * 1000, 2),
                    "lookback_per_company_max_ms": round(max(timings) * 1000, 2),
                    "theirstack_seconds_per_call_median": statistics.median([c["seconds"] for c in ts_calls]) if ts_calls else None,
                    "reread_seconds_per_page_median": statistics.median(
                        [p["seconds"] for c in json.loads(REREAD.read_text())["results"] for p in c["pages"] if "seconds" in p])
                    if REREAD.exists() else None},
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--events", action="store_true", help="print the new events, for labelling")
    args = ap.parse_args()
    if args.events:
        store, now, rows, split, cohort, *_ = build()
        print(json.dumps(new_events(store, cohort, now), indent=1, default=str))
        return
    result = run()
    OUT.write_text(json.dumps(result, indent=1) + "\n")
    print(json.dumps(result, indent=1))


if __name__ == "__main__":
    main()
