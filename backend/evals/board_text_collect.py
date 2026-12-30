"""Collect the cohort's job-board technology statements for PR 2.3 (free, first-party, robots.txt respected).

  .venv/bin/python -m evals.board_text_collect   # writes evals/data/phase_2/board_tech.json

The Phase 1a board snapshot kept one quote per tool, without the posting section it came from, so it
can't show how production classifies a statement. This reads each board the snapshot found for a
cohort company once more, through prospect/sources/job_boards (the production reader and its caps), and
keeps only what the technology rules use: the technology observations (tool, statement class, the
posting's date and a quote of at most 300 characters) and the posting-text counts.
"""

import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from prospect.evidence import Fetchers
from prospect.scraper import PoliteFetcher
from prospect.sources import job_boards

OUT = Path(__file__).parent / "data" / "phase_2" / "board_tech.json"
WORKERS = 6


def boards_to_read():
    from evals import signal_eval
    from evals.newsroom_collect import cohort
    snap, _ = signal_eval.load()
    names = dict(cohort())
    return [(c["domain"], url) for c in snap["companies"] if c["domain"] in names for url in c.get("board_pages") or []]


def read_one(domain, url):
    fetchers = Fetchers(PoliteFetcher)
    get_json, post_json, _ = job_boards.json_fetch(fetchers)
    started = time.monotonic()
    for board in job_boards.BOARDS:
        locs = board.locators_in(url)
        if not locs:
            continue
        try:
            posts, requests = board.fetch(locs[0], get_json, post_json)
        except Exception as exc:  # noqa: BLE001
            return {"domain": domain, "url": url, "error": type(exc).__name__}
        obs = job_boards.observe(board, locs[0], url, posts)
        keep = [o for o in obs if o["category"] == "technology" or o["attribute"] == "posting_text_classes"]
        return {"domain": domain, "url": url, "board": board.kind, "fetched_at": time.time(), "requests": requests,
                "seconds": round(time.monotonic() - started, 2), "postings": len(posts),
                "counts": job_boards.read_counts(posts), "observations": keep}
    return {"domain": domain, "url": url, "error": "no board matched"}


def main():
    wanted = boards_to_read()
    started = time.monotonic()
    with ThreadPoolExecutor(WORKERS) as pool:
        got = list(pool.map(lambda x: read_one(*x), wanted))
    OUT.write_text(json.dumps({
        "about": __doc__.strip().splitlines()[0],
        "collected_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "boards": len(got), "requests": sum(g.get("requests") or 1 for g in got),
        "wall_seconds": round(time.monotonic() - started, 1), "results": got}, indent=1) + "\n")
    print(json.dumps({"boards": len(got), "requests": sum(g.get("requests") or 1 for g in got),
                      "errors": [g["url"] for g in got if "error" in g]}))


if __name__ == "__main__":
    main()
