"""Collect a second read of the cohort's site technology for PR 2.3 (free, first-party, robots.txt respected).

  .venv/bin/python -m evals.tech_reread_collect   # writes evals/data/phase_2/tech_reread.json

For each Phase 2.1 cohort company: its homepage and the pages where the Phase 1a snapshot (2026-12-28)
detected a tool, read once with the polite fetcher, and matched against the technology catalogue as fact
research does (prospect/technology.py). Only the tools found per page are stored, no page content.
It measures how often a tag seen on one read is missing on the next one a day or two later: why a
missing tag is never taken as removal.
"""

import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from prospect import technology
from prospect.evidence import Fetchers
from prospect.scraper import Page, PoliteFetcher, page_assets

OUT = Path(__file__).parent / "data" / "phase_2" / "tech_reread.json"
WORKERS = 10
PAGES = 4


def pages_to_read():
    from evals import signal_eval
    from evals.newsroom_collect import cohort
    snap, _ = signal_eval.load()
    names = dict(cohort())
    out = {}
    for domain in names:
        seen = sorted({o["source_url"] for o in snap["observations"] if o["company_id"] == domain
                       and o["category"] == "technology" and o["verification"] == "observed_on_site"})
        out[domain] = list(dict.fromkeys([f"https://{domain}", *seen]))[:PAGES]
    return out


def read_one(domain, urls):
    fetchers = Fetchers(PoliteFetcher)
    out = []
    for url in urls:
        started = time.monotonic()
        try:
            html, final = fetchers.get(url)
        except Exception as exc:  # noqa: BLE001
            out.append({"url": url, "error": type(exc).__name__})
            continue
        assets = page_assets(html, final)
        tools = sorted({(t["attribute"], t["value"]) for t in technology.observe([Page(url, "page", "", "", assets=assets)])})
        out.append({"url": url, "final": final, "fetched_at": time.time(), "seconds": round(time.monotonic() - started, 2),
                    "assets": len(assets), "tools": [list(t) for t in tools]})
    return {"domain": domain, "pages": out}


def main():
    wanted = pages_to_read()
    started = time.monotonic()
    with ThreadPoolExecutor(WORKERS) as pool:
        got = list(pool.map(lambda kv: read_one(*kv), sorted(wanted.items())))
    OUT.write_text(json.dumps({
        "about": __doc__.strip().splitlines()[0],
        "collected_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "companies": len(got), "requests": sum(len(c["pages"]) for c in got),
        "wall_seconds": round(time.monotonic() - started, 1), "results": got}, indent=1) + "\n")
    print(json.dumps({"companies": len(got), "requests": sum(len(c["pages"]) for c in got),
                      "errors": sum(1 for c in got for p in c["pages"] if "error" in p)}))


if __name__ == "__main__":
    main()
