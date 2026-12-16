"""Build data/demo_research.json, the cached demo recruiters can explore for free.

    python scripts/build_demo.py           # from data/demo_seed.json (offline)
    python scripts/build_demo.py --live    # re-research data/sample_companies.csv with the real pipeline

Either way, every quote must appear on the cited page of the saved page
snapshot (data/demo_pages_snapshot.json), or the build fails.
"""

import argparse
import csv
import json
import sys
import tempfile
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from prospect import config  # noqa: E402
from prospect.enrichment import Evidence, quote_is_supported  # noqa: E402
from prospect.icp import DEFAULT_ICP  # noqa: E402
from prospect.research import DEMO_FILE, DEMO_PAGES_FILE, Researcher, new_company  # noqa: E402
from prospect.scraper import Page  # noqa: E402
from prospect.store import Store  # noqa: E402

SEED = ROOT / "data" / "demo_seed.json"
SAMPLE = ROOT / "data" / "sample_companies.csv"


def verify(companies, snapshot):
    """Fail loudly if any quote isn't on its cited page."""
    problems = []
    for c in companies:
        pages = [Page(**p) for p in snapshot.get(c["domain"], {}).get("pages", [])]
        evidence = [a for a in (c.get("answers") or {}).values() if a.get("quote")]
        emp = (c.get("profile") or {}).get("employee_evidence")
        for e in evidence + ([emp] if emp else []):
            if not quote_is_supported(Evidence(quote=e["quote"], source_url=e["source_url"]), pages):
                problems.append(f"{c['domain']}: {e['quote']!r}")
    if problems:
        sys.exit("Unverified quotes:\n  " + "\n  ".join(problems))


def from_seed():
    seed = json.loads(SEED.read_text())
    snapshot = json.loads(DEMO_PAGES_FILE.read_text())
    companies = []
    for domain, data in seed["companies"].items():
        c = new_company(domain)
        site = snapshot.get(domain, {})
        if "error" in data:
            c.update(status="failed", error=data["error"])
        else:
            for answer in data["answers"].values():
                answer.setdefault("quote", None)
                answer.setdefault("source_url", None)
                answer.setdefault("note", None)
            c.update(status="done", name=data["profile"]["company_name"], profile=data["profile"],
                     answers=data["answers"], favicon=site.get("favicon") or f"https://{domain}/favicon.ico",
                     pages=[{"kind": p["kind"], "url": p["url"]} for p in site.get("pages", [])])
        companies.append(c)
    return seed["prompt"], seed["researched_on"], seed["extracted_by"], companies, snapshot


def live():
    if not config.openai_enabled():
        sys.exit("OPENAI_API_KEY is not set.")
    from prospect.research import prepare_companies
    urls = [row["website"] for row in csv.DictReader(SAMPLE.open())]
    store = Store(Path(tempfile.mkdtemp()) / "build.db")
    researcher = Researcher(store)
    prompt = json.loads(SEED.read_text())["prompt"]
    run = store.get_run(researcher.start(prompt, DEFAULT_ICP, prepare_companies(urls), background=False))
    snapshot = {c["domain"]: store.get_scrape(c["domain"]) or {"error": c["error"]} for c in run["companies"]}
    DEMO_PAGES_FILE.write_text(json.dumps(snapshot, indent=1))
    print(f"API cost for this build: ${run['usage']['cost_usd']:.4f}")
    return prompt, date.today().isoformat(), f"Researched by the pipeline with {config.OPENAI_MODEL}", run["companies"], snapshot


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args()

    prompt, researched_on, extracted_by, companies, snapshot = live() if args.live else from_seed()
    verify(companies, snapshot)
    DEMO_FILE.write_text(json.dumps({
        "prompt": prompt, "researched_on": researched_on, "extracted_by": extracted_by,
        "icp": DEFAULT_ICP.model_dump(), "companies": companies,
    }, indent=1, ensure_ascii=False))
    print(f"Wrote {len(companies)} companies to {DEMO_FILE.relative_to(ROOT)}; all quotes verified.")
