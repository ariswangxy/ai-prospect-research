"""Offline qualification measurement: evidence collection before and after, no paid calls.

Runs the real research pipeline (scraper, page choice, page cache, quote checks, follow-up,
deterministic scoring) over the fixture websites in evals/qualification_fixtures.py. Only the
model is replaced: OfflineExtractor answers a criterion when, and only when, a page sent to it
contains that prospect's evidence sentence, the way a perfect reader would. So the numbers say
what each version's choice of pages lets qualification find; they say nothing about a model.

  before: the homepage plus the fixed "about / services / team" pages, no follow-up
  after:  the homepage plus pages chosen for the criteria, then a follow-up for
          "Needs review" companies (budget gate open: see Policy.take_follow_up for the limits)

    cd backend && .venv/bin/python -m evals.qualification_eval [--json out.json]
"""

import argparse
import json
import re
import tempfile
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

from evals.qualification_fixtures import SEGMENTS, criterion_ids
from prospect import config
from prospect.enrichment import CompanyResearch, CriterionAnswer, Evidence, FollowUpResearch
from prospect.pricing import estimate_cost
from prospect.research import Researcher, new_company
from prospect.scoring import score_company
from prospect.scraper import PoliteFetcher, scrape_company
from prospect.store import Store
from tests.fakes import FakeSession

_SOURCE = re.compile(r"^### SOURCE: (\S+) \([^)]*\)\n", re.M)
_CRITERION = re.compile(r"^- ([a-z0-9_]+): ", re.M)


class OfflineExtractor:
    """Stands in for the OpenAI client in research: responses.parse answers from the evidence
    sentences of the fixtures, found in the pages of the prompt (quotes copied from the page).

    mode "careful" reads as the extraction instructions ask: indirect evidence is marked
    indirect, and a passage that only shares the criterion's words ("unrelated" in the fixtures)
    is answered unknown with its quote and reading kept. mode "naive" reads as the production
    runs of 2026-12-18 did: everything found counts as direct confirmation, including passages
    that only share the words (rejections are kept)."""

    def __init__(self, evidence, mode="careful"):
        self.evidence = evidence  # {criterion id: [(status, sentence[, strength])]}
        self.mode = mode
        self.calls = []
        self.responses = SimpleNamespace(parse=self._parse)

    def _parse(self, model, instructions, input, text_format, **_):
        criteria_part, _, data = input.partition("Website content")
        ids = _CRITERION.findall(criteria_part)
        pages = self._pages(data)
        answers = [self._answer(cid, pages) for cid in ids]
        tokens_in = (len(instructions) + len(input)) // 4
        tokens_out = 40 + (45 if self.mode == "naive" else 65) * len(ids)  # a reading is about 20 tokens
        self.calls.append({"format": text_format.__name__, "criteria": ids, "pages": [u for u, _ in pages],
                           "cost_usd": estimate_cost(tokens_in, tokens_out, model)})
        if text_format is FollowUpResearch:
            parsed = FollowUpResearch(answers=answers)
        else:
            parsed = CompanyResearch(company_name=None, industry=None, overview=None, products_and_services=[],
                                     target_customers=None, employee_count=None, employee_count_text=None,
                                     employee_evidence=None, answers=answers)
        return SimpleNamespace(output_parsed=parsed, model=model,
                               usage=SimpleNamespace(input_tokens=tokens_in, output_tokens=tokens_out))

    @staticmethod
    def _pages(data):
        parts = _SOURCE.split(data)
        return [(parts[i], parts[i + 1]) for i in range(1, len(parts) - 1, 2)]

    def _answer(self, cid, pages):
        for status, sentence, *strength in self.evidence.get(cid, []):
            for url, text in pages:
                at = text.lower().find(sentence.lower())
                if at >= 0:
                    evidence = Evidence(quote=text[at:at + len(sentence)], source_url=url)
                    if self.mode == "naive":
                        status, strength = ("rejected", []) if status == "rejected" else ("confirmed", ["direct"])
                    if status == "unrelated":
                        return CriterionAnswer(criterion_id=cid, status="unknown", evidence=evidence,
                                               reading="a passage that shares the words, not the meaning")
                    # A fixture's rejection is a plain statement against the criterion: graded direct.
                    extra = {"strength": (strength or ["direct"])[0] if status == "confirmed"
                             else "direct" if status == "rejected" else None} \
                        if "strength" in CriterionAnswer.model_fields else {}
                    return CriterionAnswer(criterion_id=cid, status=status, **extra, evidence=evidence)
        return CriterionAnswer(criterion_id=cid, status="unknown", evidence=None)


def _evidence(segment):
    ids = criterion_ids(segment)
    out = {}
    for p in segment["prospects"]:
        for key, answer in p["evidence"].items():
            if key in ids:  # a segment may be cut down to some of its criteria (or have other ones)
                out.setdefault(ids[key], []).append(tuple(answer))
    return out


def run_segment(segment, version, store_dir, keep_companies=False, mode="careful"):
    """Research every prospect of a segment with one version. Returns per-company rows
    (with the researched company itself under "company" if keep_companies)."""
    pages = {}
    for p in segment["prospects"]:
        pages.update(p["site"])
    session = FakeSession(pages)
    no_check = lambda url: None  # noqa: E731  (fixture sites aren't on the internet)
    if version == "before":
        scrape = lambda url, pick=None, **kw: scrape_company(url, session=session, url_check=no_check)  # noqa: E731
    else:
        scrape = lambda url, **kw: scrape_company(url, session=session, url_check=no_check, **kw)  # noqa: E731
    Path(store_dir).mkdir(parents=True, exist_ok=True)
    store = Store(Path(store_dir) / f"{version}.db")
    extractor = OfflineExtractor(_evidence(segment), mode)
    researcher = Researcher(store, scrape=scrape,
                            fetcher_factory=lambda origin: PoliteFetcher(origin, session=session, url_check=no_check))
    icp = segment["icp"]
    companies = [new_company(p.get("url") or f"https://{p['domain']}") for p in segment["prospects"]]
    run_id = store.create_run(segment["name"], icp, companies, source="live")
    for company in companies:
        researcher._research_one(run_id, company, icp, extractor,
                                 follow_up=None if version == "before" else (lambda: True))
    run = store.get_run(run_id)
    rows = []
    for p, c in zip(segment["prospects"], run["companies"]):
        s = score_company(c, icp)
        calls = [k for k in extractor.calls if any(u.split("/")[2].removeprefix("www.").endswith(p["domain"])
                                                   for u in k["pages"])]
        rows.append({"segment": segment["name"], "domain": c["domain"], "expected": p["expected"], "fit": s["fit"],
                     "score": s["score"], "coverage": s["coverage"], "pages": [x["url"] for x in c.get("pages") or []],
                     "follow_up": c.get("follow_up"), "calls": len(calls),
                     "cost_usd": round(sum(k["cost_usd"] for k in calls), 6),
                     "statuses": {b["criterion_id"]: b["status"] for b in s["breakdown"]},
                     **({"company": c} if keep_companies else {})})
    return rows


def metrics(rows):
    """Coverage, score spread, ties, Needs review rate and agreement with the expected tiers."""
    n = len(rows) or 1
    ties = 0
    for seg in {r["segment"] for r in rows}:
        counts = Counter(r["score"] for r in rows if r["segment"] == seg)
        ties += sum(c for c in counts.values() if c > 1)
    return {
        "companies": len(rows),
        "coverage_mean": round(sum(r["coverage"] for r in rows) / n, 1),
        "scores": sorted((r["score"] for r in rows), reverse=True),
        "distinct_scores": len({r["score"] for r in rows}),
        "tied_pct": round(100 * ties / n),
        "needs_review_pct": round(100 * sum(r["fit"] == "Needs review" for r in rows) / n),
        "agreement_pct": round(100 * sum(r["fit"] == r["expected"] for r in rows) / n),
        "fits": dict(Counter(r["fit"] for r in rows)),
        "pages_per_company": round(sum(len(r["pages"]) for r in rows) / n, 1),
        "follow_ups": sum(bool(r["follow_up"] and r["follow_up"].get("pages")) for r in rows),
        "ai_calls": sum(r["calls"] for r in rows),
        "est_cost_usd": round(sum(r["cost_usd"] for r in rows), 4),
    }


def evaluate():
    out = {}
    with tempfile.TemporaryDirectory() as tmp:
        for version in ("before", "after"):
            rows = []
            for i, segment in enumerate(SEGMENTS):
                rows += run_segment(segment, version, Path(tmp) / f"{version}{i}")
            out[version] = {"rows": rows, "overall": metrics(rows),
                            "by_segment": {s["name"]: metrics([r for r in rows if r["segment"] == s["name"]])
                                           for s in SEGMENTS}}
    return out


def _print(result):
    keys = ["coverage_mean", "distinct_scores", "tied_pct", "needs_review_pct", "agreement_pct",
            "pages_per_company", "follow_ups", "ai_calls", "est_cost_usd"]
    print(f"{'metric':<20}{'before':>10}{'after':>10}")
    for k in keys:
        print(f"{k:<20}{result['before']['overall'][k]:>10}{result['after']['overall'][k]:>10}")
    print(f"{'scores':<20} before {result['before']['overall']['scores']}")
    print(f"{'':<20} after  {result['after']['overall']['scores']}")
    print()
    for b, a in zip(result["before"]["rows"], result["after"]["rows"]):
        fu = a["follow_up"] or {}
        note = (f"follow-up read {len(fu['pages'])}, resolved {len(fu['resolved'])}" if fu.get("pages")
                else fu.get("skipped", ""))
        print(f"{a['domain']:<22} expected {a['expected']:<7} before {b['fit']:<13} {b['score']:>3} ({b['coverage']:>3}%)"
              f"  after {a['fit']:<13} {a['score']:>3} ({a['coverage']:>3}%)  {note}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--json", help="write the full result here")
    args = parser.parse_args()
    config.DELAY_BETWEEN_REQUESTS = 0
    result = evaluate()
    _print(result)
    if args.json:
        Path(args.json).write_text(json.dumps(result, indent=1))
