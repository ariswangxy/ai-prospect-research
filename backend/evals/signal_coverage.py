"""Phase 0: free public-source coverage for buying signals on historical qualified prospects.

For each company in evals/data/phase0_prospects.json (scored High or Medium in the live runs of
December 2026), this runs Buying Signal Tracker's own source discovery (tracker/discovery.py) and
then a look-back over what those sources already hold, as a snapshot for a newly found prospect
would (no history, so no diff):
  - hiring: public job boards (Greenhouse, Lever, Ashby) linked from the site, or guessed and
    waiting for a person to confirm; other job systems seen but without an adapter; postings
    first published in the last 30 and 90 days, by function;
  - launches and news: company RSS/Atom feeds; entries in the last 30 and 90 days, and those that
    the tracker's launch rule would flag;
  - sitemaps: section pages (blog, news, changelog), which carry no usable dates;
  - funding: not measured. SEC EDGAR asks automated clients for a contact email, and the project
    has none; news search is paid. Both are reported as not measured.

No model calls and no paid services: every request is a polite public GET (robots.txt honoured,
one request per host at a time, a declared User-Agent with no personal data).

Usage (the tracker is imported from its checkout; it is not changed):
  backend/.venv/bin/python -m evals.signal_coverage --tracker ~/buying-signal-tracker \
      --out /tmp/coverage.json
  backend/.venv/bin/python -m evals.signal_coverage --report /tmp/coverage.json   # markdown tables
"""

import argparse
import json
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

PROSPECTS = Path(__file__).parent / "data" / "phase0_prospects.json"
WINDOWS = (30, 90)
# Evaluation settings, not product code: the functions whose hiring would bear on each seller's
# segment (who does the workflow), to count relevant postings. "Other" catches hourly titles
# (server, barista, picker) that the tracker's function rules don't name.
RELEVANT_FUNCTIONS = {"Different": {"Marketing"}, "Instawork": {"Operations", "Other"},
                      "Artly AI": {"Operations", "Other"}}


def _tracker(path):
    sys.path.insert(0, str(Path(path).expanduser() / "backend"))
    from tracker import discovery, hiring, launch, timeutil  # noqa: F401
    from tracker.fetcher import Fetcher
    from tracker.sources import REGISTRY
    from tracker.sources.feeds import parse_feed
    return discovery, hiring, launch, timeutil, Fetcher, REGISTRY, parse_feed


def _age(timeutil, value, now):
    when = timeutil.parse(value) if value else None
    return None if when is None else (now - when).days


def measure(company, mods, now):
    discovery, hiring, launch, timeutil, Fetcher, REGISTRY, parse_feed = mods
    fetcher = Fetcher()
    started = time.monotonic()
    out = {**company, "reach": None, "boards": [], "unsupported_ats": [], "feeds": [], "sitemaps": 0}
    try:
        found = discovery.discover(fetcher, company["domain"], company.get("name"))
    except Exception as exc:  # a crash is a measurement result too
        out.update(reach="error", reach_reason=f"{type(exc).__name__}: {exc}"[:200])
        return out
    out.update(reach=found.reach, reach_reason=found.reach_reason, unsupported_ats=found.unsupported_ats,
               careers_pages=len(found.careers_pages), sitemaps=len(found.sitemaps))
    relevant = RELEVANT_FUNCTIONS.get(company["seller"], set())
    for b in found.boards:
        adapter = REGISTRY[b["kind"]]
        row = {"kind": b["kind"], "status": b["status"], "open": b["meta"].get("open_count"),
               "name_match": b["meta"].get("name_match"), "dated": 0, "functions_90d": {}}
        try:
            items = adapter.parse(fetcher.get(adapter.fetch_url(b["locator"])), b["locator"], {})
        except Exception as exc:
            row["error"] = type(exc).__name__
            items = []
        ages = [(_age(timeutil, i.published_at, now), i) for i in items]
        row["dated"] = sum(a is not None for a, _ in ages)
        for w in WINDOWS:
            recent = [i for a, i in ages if a is not None and a <= w]
            row[f"new_{w}d"] = len(recent)
            row[f"relevant_{w}d"] = sum(hiring.classify(i.title)[0] in relevant for i in recent)
            row[f"leadership_{w}d"] = sum(hiring.classify(i.title)[1] in hiring.LEADERSHIP
                                          and hiring.classify(i.title)[0] in relevant for i in recent)
        row["functions_90d"] = dict(Counter(hiring.classify(i.title)[0] for a, i in ages if a is not None and a <= 90))
        out["boards"].append(row)
    for f in found.feeds:
        row = {"kind": f["meta"].get("feed_kind"), "status": f["status"], "entries": f["meta"].get("entries"),
               "newest_days": _age(timeutil, f["meta"].get("newest"), now)}
        try:
            _, entries = parse_feed(fetcher.get(f["url"]).text)
        except Exception as exc:
            row["error"] = type(exc).__name__
            entries = []
        for w in WINDOWS:
            recent = [e for e in entries if (_age(timeutil, e.get("published"), now) or 10 ** 6) <= w]
            row[f"new_{w}d"] = len(recent)
            row[f"launch_{w}d"] = sum(launch.is_launch(e.get("title"), row["kind"]) for e in recent)
        out["feeds"].append(row)
    out["requests"], out["seconds"] = fetcher.requests, round(time.monotonic() - started, 1)
    return out


def hiring_state(r):
    """The tracker's coverage state for hiring, plus whether a look-back finds anything."""
    if r["reach"] in ("unreachable", "error", "retry"):
        return "unreachable"
    active = [b for b in r["boards"] if b["status"] == "active"]
    if active:
        return "covered"
    if any(b["status"] == "needs_confirmation" for b in r["boards"]):
        return "needs_confirmation"
    if r["unsupported_ats"]:
        return "not_supported"
    return "none"


def news_state(r):
    if r["reach"] in ("unreachable", "error", "retry"):
        return "unreachable"
    if any(f["status"] == "active" for f in r["feeds"]):
        return "covered"
    if r["feeds"]:
        return "stale"
    return "sitemap_only" if r["sitemaps"] else "none"


def type_state(r, kind, window=90):
    """One signal type's state from a look-back snapshot: 'events' (candidate events found, relevance
    not graded yet), 'none_found' (a live source covered the window and showed none) or
    'insufficient' (no live source: missing evidence, never negative evidence)."""
    if kind == "hiring":
        live = [b for b in r["boards"] if b["status"] == "active"]
        found = sum(b[f"relevant_{window}d"] for b in live)
    else:
        live = [f for f in r["feeds"] if f["status"] == "active"]
        found = sum(f[f"launch_{window}d"] for f in live)
    return "insufficient" if not live else "events" if found else "none_found"


def signal_state(r, window=90):
    """What a look-back snapshot would report for this company: one of the four states."""
    h, n = hiring_state(r), news_state(r)
    found = (sum(b[f"relevant_{window}d"] for b in r["boards"] if b["status"] == "active")
             + sum(f[f"launch_{window}d"] for f in r["feeds"] if f["status"] == "active"))
    if found:
        return "signals_found"
    if h == "covered" and n == "covered":
        return "no_signals_found"
    return "insufficient_coverage"


def report(results):
    lines = []
    sellers = sorted({r["seller"] for r in results})
    lines += ["| Seller | Companies | Reachable | Hiring: board linked | Hiring: guessed | Hiring: unsupported system | "
              "Hiring: none | Feed active | Feed stale | Sitemap only | No news source |",
              "|---|---|---|---|---|---|---|---|---|---|---|"]
    for s in sellers + ["All"]:
        rs = [r for r in results if s == "All" or r["seller"] == s]
        h, n = Counter(map(hiring_state, rs)), Counter(map(news_state, rs))
        lines.append(f"| {s} | {len(rs)} | {len(rs) - h['unreachable']} | {h['covered']} | {h['needs_confirmation']} | "
                     f"{h['not_supported']} | {h['none']} | {n['covered']} | {n['stale']} | {n['sitemap_only']} | "
                     f"{n['none']} |")
    lines += ["", "| Seller | Signals found (90 d) | No signals found | Insufficient coverage | Buyers (manual) with signals |",
              "|---|---|---|---|---|"]
    for s in sellers + ["All"]:
        rs = [r for r in results if s == "All" or r["seller"] == s]
        st = Counter(map(signal_state, rs))
        buyers = [r for r in rs if r.get("manual_class") == "B"]
        lines.append(f"| {s} | {st['signals_found']} | {st['no_signals_found']} | {st['insufficient_coverage']} | "
                     f"{sum(signal_state(r) == 'signals_found' for r in buyers)}/{len(buyers)} |")
    lines += ["", "| Seller | Hiring: events | Hiring: none found | Hiring: insufficient | Launch/news: events | "
              "Launch/news: none found | Launch/news: insufficient |", "|---|---|---|---|---|---|---|"]
    for s in sellers + ["All"]:
        rs = [r for r in results if s == "All" or r["seller"] == s]
        h, n = Counter(type_state(r, "hiring") for r in rs), Counter(type_state(r, "launch") for r in rs)
        lines.append(f"| {s} | {h['events']} | {h['none_found']} | {h['insufficient']} | {n['events']} | "
                     f"{n['none_found']} | {n['insufficient']} |")
    lines += ["", "| Seller | Company | Class | Fit | Hiring | Open roles | New 30 d / 90 d (relevant) | News | "
              "Feed items 30 d / 90 d (launch) | State (90 d) | Requests | Seconds |",
              "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in sorted(results, key=lambda r: (r["seller"], r["domain"])):
        active = [b for b in r["boards"] if b["status"] == "active"]
        feeds = [f for f in r["feeds"] if f["status"] == "active"]
        roles = sum(b["open"] or 0 for b in active)
        hire = "/".join(f"{sum(b[f'new_{w}d'] for b in active)} ({sum(b[f'relevant_{w}d'] for b in active)})"
                        for w in WINDOWS) if active else "–"
        news = "/".join(f"{sum(f[f'new_{w}d'] for f in feeds)} ({sum(f[f'launch_{w}d'] for f in feeds)})"
                        for w in WINDOWS) if feeds else "–"
        hstate = hiring_state(r) + (f" ({', '.join(r['unsupported_ats'])})" if r["unsupported_ats"] else "")
        lines.append(f"| {r['seller']} | {r['domain']} | {r.get('manual_class')} | {r['best_fit']} | {hstate} | "
                     f"{roles if active else '–'} | {hire} | {news_state(r)} | {news} | {signal_state(r)} | "
                     f"{r.get('requests', '–')} | {r.get('seconds', '–')} |")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--tracker", help="path to the buying-signal-tracker checkout")
    parser.add_argument("--out", help="write the results here (JSON)")
    parser.add_argument("--report", help="print markdown tables for a results file")
    parser.add_argument("--workers", type=int, default=8)
    args = parser.parse_args()
    if args.report:
        print(report(json.loads(Path(args.report).read_text())["results"]))
        return
    mods = _tracker(args.tracker)
    companies = json.loads(PROSPECTS.read_text())["companies"]
    seen, unique = set(), []
    for c in companies:  # one fetch per domain, even when two sellers share a prospect
        if c["domain"] not in seen:
            seen.add(c["domain"])
            unique.append(c)
    now = datetime.now(timezone.utc)
    started = time.monotonic()
    with ThreadPoolExecutor(args.workers) as pool:
        measured = {r["domain"]: r for r in pool.map(lambda c: measure(c, mods, now), unique)}
    results = [{**measured[c["domain"]], **c} for c in companies]
    payload = {"measured_at": now.isoformat(timespec="seconds"), "seconds": round(time.monotonic() - started, 1),
               "results": results}
    if args.out:
        Path(args.out).write_text(json.dumps(payload, indent=1))
    print(report(results))


if __name__ == "__main__":
    main()
