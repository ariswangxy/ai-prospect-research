"""Before and after for tool names in job postings (job_text.tools): ordinary words aren't tool names.

  .venv/bin/python -m evals.job_text_case_eval collect   # free re-read of the recorded boards
  .venv/bin/python -m evals.job_text_case_eval           # report, offline
  .venv/bin/python -m evals.job_text_case_eval fit       # fit on the iteration E records, before and after

Before the fix, every catalogue tool name was matched regardless of case, so "qualified meetings",
"minimize drift" or "segment the audience" named a tool. `collect` reads the job boards the Phase 1a
snapshot found once more through the production reader (free, first-party, robots.txt respected;
every posting the board returns, not only the 80 production keeps, to test the rule on more text)
and keeps every sentence that names a catalogue tool under the old rule, with its section and class
(evals/data/job_text_case.json, quotes of at most 300 characters). The report runs the old rule (kept
below, as it was) and the current rule on those sentences, and scores the difference against
evals/data/job_text_case_labels.json: for each sentence and tool, whether the sentence names the
product.
"""

import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from prospect import job_text, technology

DATA = Path(__file__).parent / "data"
SNAPSHOT = DATA / "phase_1a" / "job_boards_snapshot.json"
OUT = DATA / "job_text_case.json"
LABELS = DATA / "job_text_case_labels.json"
WORKERS = 6


# --- the rule before the fix, unchanged ---------------------------------------------------------------
def _old_patterns():
    out = []
    for key, cat in technology.categories_full().items():
        label = cat["label"].split(" and ")[0]
        out.append((key, None, re.compile(rf"\b{re.escape(label)}\b", re.I)))
        for tool in cat["tools"]:
            for name in tool.split(" / "):
                out.append((key, tool, re.compile(rf"(?<![\w-]){re.escape(name)}(?![\w-])", re.I)))
    return out


_OLD = _old_patterns()


def old_tools(sentence, cls):
    out, seen = [], set()
    for key, tool, pattern in _OLD:
        m = pattern.search(sentence)
        if not m or (key, tool) in seen:
            continue
        seen.add((key, tool))
        adopted = cls == "existing_practice" and (job_text._OWN_TOOL.search(sentence[:m.start()]) or
                                                  re.search(r"\bour\b", sentence[:m.start()], re.I))
        out.append((key, tool, "adopted" if adopted else "mentioned"))
    return out


# --- collection (network, free) ------------------------------------------------------------------------
def collect():
    from prospect.evidence import Fetchers
    from prospect.scraper import PoliteFetcher
    from prospect.sources import job_boards

    snap = json.loads(SNAPSHOT.read_text())
    wanted = [(c["domain"], url) for c in snap["companies"] for url in c.get("board_pages") or []]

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
            rows = []
            for p in posts:
                for section, s in job_text.sentences(p.get("text") or ""):
                    cls = job_text.classify(section, s)
                    if any(t for _, t, _ in old_tools(s, cls)):
                        rows.append({"posting": str(p["id"]), "posting_url": p.get("url"), "posted": p.get("posted"),
                                     "section": section, "class": cls, "quote": s[:300]})
            return {"domain": domain, "url": url, "board": board.kind, "requests": requests,
                    "seconds": round(time.monotonic() - started, 2), "postings": len(posts),
                    "with_text": sum(bool(p.get("text")) for p in posts), "sentences": rows}
        return {"domain": domain, "url": url, "error": "no board matched"}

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


# --- report (offline) ----------------------------------------------------------------------------------
def _key(quote, tool):
    return f"{tool}|{quote}"


def _observations(rows, rule):
    """What job_boards.observe would store per company: (company, tool, level), adopted over mentioned
    per posting, as in production (the applicant-tracking category is skipped there too)."""
    out = set()
    for r in rows:
        for cat, tool, level in rule(r["quote"], r["class"]):
            if tool and cat != "applicant_tracking":
                out.add((r["domain"], tool, "adopted_stated" if level == "adopted" else "mentioned_in_posting"))
    return out


def _snapshot_kept(snap, rows):
    """The Phase 1a snapshot's posting-technology observations the current rule still makes: its quote still
    names the tool, or a re-read sentence of the company's names it at the same level (for a board the re-read
    couldn't reach, the quote alone decides)."""
    name = lambda cat, tool: tool or cat.replace("_", " ")  # noqa: E731  (a category with no tool, as stored)
    found = {(r["domain"], name(c, t), "adopted_stated" if lv == "adopted" else "mentioned_in_posting")
             for r in rows for c, t, lv in job_text.tools(r["quote"], r["class"])}
    keep, dropped = [], []
    for o in snap["observations"]:
        v = o.get("value") or {}
        if o["category"] != "technology" or o.get("method") != "rule:job_boards:1" or not v.get("tool"):
            keep.append(o)
            continue
        cls = job_text.classify(None, (o.get("evidence") or {}).get("quote") or "")
        still = any(name(c, t) == v["tool"]
                    for c, t, _ in job_text.tools((o.get("evidence") or {}).get("quote") or "", cls))
        if still or (o["company_id"], v["tool"], v.get("level")) in found:
            keep.append(o)
        else:
            dropped.append(o)
    return keep, dropped


def fit_impact():
    """Fit on the iteration E records (job_boards_eval's d024 condition), with the snapshot as recorded and with
    the posting-technology observations the current rule no longer makes removed."""
    import tempfile

    from evals import job_boards_eval as jbe
    data = json.loads(OUT.read_text())
    rows = [{**s, "domain": g["domain"]} for g in data["results"] for s in g.get("sentences") or []]
    snap = json.loads(jbe.SNAPSHOT.read_text())
    keep, dropped = _snapshot_kept(snap, rows)
    before = jbe.score()
    original = jbe.SNAPSHOT
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "snapshot.json"
        path.write_text(json.dumps({**snap, "observations": keep}))
        jbe.SNAPSHOT = path
        try:
            after = jbe.score()
        finally:
            jbe.SNAPSHOT = original
    pick = lambda out: {m: out["all"][m]["d024"] for m in out["all"] if isinstance(out["all"][m], dict) and "d024" in out["all"][m]}  # noqa: E731
    tech = lambda out: sorted(f"{a['seller'][:9]} {a['domain']}: {a['label']} {a['before']}->{a['after']}"  # noqa: E731
                              for a in out["d024_answers"] if "techn" in (a.get("check") or "") or
                              any(i in {o["id"] for o in dropped} for i in a.get("observation_ids") or []))
    return {"snapshot_observations_dropped": [[o["company_id"], o["value"]["tool"], o["value"].get("level")] for o in dropped],
            "fit_before": pick(before), "fit_after": pick(after), "same_fit": pick(before) == pick(after),
            "answers_from_dropped_observations": tech(before), "answers_after": tech(after)}


def report():
    data = json.loads(OUT.read_text())
    labels = json.loads(LABELS.read_text())["labels"] if LABELS.exists() else {}
    rows = [{**s, "domain": g["domain"]} for g in data["results"] for s in g.get("sentences") or []]
    pairs_old, pairs_new = set(), set()
    for r in rows:
        for cat, tool, level in old_tools(r["quote"], r["class"]):
            if tool:
                pairs_old.add((r["domain"], r["quote"], tool, level))
        for cat, tool, level in job_text.tools(r["quote"], r["class"]):
            if tool:
                pairs_new.add((r["domain"], r["quote"], tool, level))

    def score(pairs):
        judged = [(p, labels.get(_key(p[1], p[2]))) for p in pairs]
        known = [(p, lab) for p, lab in judged if lab is not None]
        right = sum(lab == "product" for _, lab in known)
        return {"tool_mentions": len(pairs), "labelled": len(known), "product": right,
                "not_product": len(known) - right,
                "precision": round(right / len(known), 3) if known else None,
                "adopted": sum(p[3] == "adopted" for p in pairs),
                "adopted_not_product": sum(p[3] == "adopted" and lab == "word" for p, lab in judged)}

    all_product = {(p[1], p[2]) for p in pairs_old if labels.get(_key(p[1], p[2])) == "product"}
    new_product = {(p[1], p[2]) for p in pairs_new if labels.get(_key(p[1], p[2])) == "product"}
    obs_old, obs_new = _observations(rows, old_tools), _observations(rows, job_text.tools)
    removed = sorted(pairs_old - pairs_new)
    out = {
        "boards": data["boards"], "requests": data["requests"], "collected_at": data["collected_at"],
        "postings": sum(g.get("postings") or 0 for g in data["results"]),
        "postings_with_text": sum(g.get("with_text") or 0 for g in data["results"]),
        "sentences_naming_a_tool_before": len(rows),
        "before": score(pairs_old), "after": score(pairs_new),
        "recall_of_product_mentions": round(len(new_product) / len(all_product), 3) if all_product else None,
        "observations": {"before": len(obs_old), "after": len(obs_new),
                         "removed": sorted([list(o) for o in obs_old - obs_new]),
                         "added": sorted([list(o) for o in obs_new - obs_old]),
                         "adopted_before": sum(o[2] == "adopted_stated" for o in obs_old),
                         "adopted_after": sum(o[2] == "adopted_stated" for o in obs_new)},
        "removed_mentions": [{"domain": d, "tool": t, "level": lv, "quote": q[:160],
                              "label": labels.get(_key(q, t))} for d, q, t, lv in removed],
        "unlabelled": sorted({_key(p[1], p[2]) for p in pairs_old if _key(p[1], p[2]) not in labels}),
    }
    return out


if __name__ == "__main__":
    if sys.argv[1:] == ["collect"]:
        collect()
    elif sys.argv[1:] == ["fit"]:
        print(json.dumps(fit_impact(), indent=1))
    else:
        print(json.dumps(report(), indent=1))
