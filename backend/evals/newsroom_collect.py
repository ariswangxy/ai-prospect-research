"""Collect the PR 2.2 evaluation snapshot: one polite read of each Phase 2.1 cohort company's own
newsroom and news feeds (free, first-party, robots.txt respected), as the look-back would read them.

  .venv/bin/python -m evals.newsroom_collect      # writes evals/data/phase_2/newsroom_snapshot.json

The cohort is the companies whose fit after attribution is High, Medium or Needs review for
Different.ai, Instawork and Artly AI (evals/signal_eval.py). For each one: the homepage once (fit
research has it already in production, so it is timed apart), then prospect/sources/newsroom.read with
the production caps. Only what the rules need is stored: each item's headline, link, date and the
field it came from, a short summary and, for the items whose page was read, its opening sentences.
No model, no paid call.
"""

import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from prospect import config
from prospect.evidence import Fetchers
from prospect.scraper import Page, PoliteFetcher, page_assets, page_links
from prospect.signals import announcements, lookback
from prospect.sources import newsroom

OUT = Path(__file__).parent / "data" / "phase_2" / "newsroom_snapshot.json"
WORKERS = 10  # as config.PARALLEL_RESEARCH: ten companies at a time


def cohort():
    from evals import qualification_replay as replay
    from evals.evidence_quality_eval import fit_rows
    records, _ = replay.load()
    name = {r["domain"]: r.get("name") for r in records if r.get("source") == "E"}
    rows = fit_rows()["records_122"]
    return sorted({r["domain"]: name.get(r["domain"]) for r in rows if lookback.eligible(r["after"])}.items())


def collect_one(domain, name, now):
    fetchers = Fetchers(PoliteFetcher)
    site_url = f"https://{domain}"
    started = time.monotonic()
    try:
        html, final = fetchers.get(site_url)
    except Exception as exc:  # noqa: BLE001
        return {"domain": domain, "name": name, "error": f"homepage: {type(exc).__name__}"}
    home_seconds = round(time.monotonic() - started, 2)
    home = Page(final, "homepage", "", "", assets=page_assets(html, final))
    links = [list(x) for x in page_links(html, final)]
    known = announcements.names_of(name, domain)
    got = newsroom.read(domain, final, links, [home], fetchers,
                        pick=lambda items: announcements.worth_reading(items, known, now))
    return {"domain": domain, "name": name, "homepage": final, "homepage_seconds": home_seconds,
            "candidates": newsroom.candidates(domain, links, [home]), **got}


def main():
    now = time.time()
    companies = cohort()
    started = time.monotonic()
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        results = list(pool.map(lambda c: collect_one(c[0], c[1], now), companies))
    out = {"about": __doc__.strip().splitlines()[0],
           "collected_at": datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "caps": {"requests": config.NEWSROOM_REQUESTS, "seconds": config.NEWSROOM_SECONDS, "articles": newsroom.ARTICLES},
           "wall_seconds": round(time.monotonic() - started, 1), "companies": results}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, indent=1) + "\n")
    ok = [r for r in results if "error" not in r]
    print(f"{len(results)} companies, {len(ok)} read, {sum(1 for r in ok if r['items'])} with items, "
          f"{sum(r['requests'] for r in ok)} requests, {out['wall_seconds']} s")


if __name__ == "__main__":
    main()
