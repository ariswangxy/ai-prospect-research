"""The research pipeline, orchestrated in plain Python.

For each company:  cache check -> scrape_company -> enrich_company -> (score on read)

The LLM is only called inside enrich_company. Everything else is
deterministic code, so progress shown to the user is real progress: each
step in the checklist is computed from the actual state of each company.
"""

import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from openai import OpenAI

from prospect import config
from prospect.enrichment import enrich_company
from prospect.icp import ICP, criteria_hash
from prospect.safety import UnsafeURLError, check_public_url, domain_of, normalize_url
from prospect.scoring import score_company
from prospect.scraper import Page, scrape_company

DEMO_FILE = config.BACKEND_DIR / "data" / "demo_research.json"
DEMO_PAGES_FILE = config.BACKEND_DIR / "data" / "demo_pages_snapshot.json"


class TooManyCompanies(ValueError):
    pass


def new_company(url):
    return {"domain": domain_of(url), "url": normalize_url(url), "name": None, "favicon": None,
            "status": "queued", "error": None, "profile": None, "answers": None, "pages": [], "cached": False}


def prepare_companies(urls, url_check=check_public_url):
    """Normalize, dedupe and safety-check the input list."""
    companies, seen = [], set()
    for raw in urls:
        url = normalize_url(raw)
        domain = domain_of(url)
        if not domain or domain in seen:
            continue
        seen.add(domain)
        company = new_company(url)
        try:
            url_check(url)
        except UnsafeURLError as exc:
            company.update(status="failed", error=str(exc))
        companies.append(company)
    if len(companies) > config.MAX_COMPANIES_PER_RUN:
        raise TooManyCompanies(f"Up to {config.MAX_COMPANIES_PER_RUN} companies per run (got {len(companies)})")
    if not companies:
        raise ValueError("Add at least one company website")
    return companies


class Researcher:
    def __init__(self, store, client_factory=OpenAI, scrape=scrape_company):
        self.store = store
        self.client_factory = client_factory
        self.scrape = scrape

    # --- live runs --------------------------------------------------------
    def create(self, prompt, icp, companies):
        """Record a new run. Research it with run(); the API streams progress meanwhile."""
        return self.store.create_run(prompt, icp, companies, source="live")

    def run(self, run_id, icp, companies):
        self._run(run_id, icp, companies)

    def start(self, prompt, icp, companies, background=True):
        run_id = self.create(prompt, icp, companies)
        if background:
            threading.Thread(target=self._run, args=(run_id, icp, companies), daemon=True).start()
        else:
            self._run(run_id, icp, companies)
        return run_id

    def _run(self, run_id, icp, companies):
        client = None
        try:
            client = self.client_factory()
        except Exception:
            pass  # each company will fail with a clear message below
        todo = [c for c in companies if c["status"] == "queued"]
        with ThreadPoolExecutor(max_workers=config.PARALLEL_COMPANIES) as pool:
            list(pool.map(lambda c: self._research_one(run_id, c, icp, client), todo))
        self.store.set_run_state(run_id, "done")

    def retry(self, run_id, domain, icp, background=True):
        """Research one company of a run again, skipping both caches."""
        company = next(c for c in self.store.get_run(run_id)["companies"] if c["domain"] == domain)
        self.store.update_company(run_id, domain, status="queued", error=None, retry_at=time.time())

        def work():
            try:
                client = self.client_factory()
            except Exception:
                client = None
            self._research_one(run_id, company, icp, client, fresh=True)

        if background:
            threading.Thread(target=work, daemon=True).start()
        else:
            work()

    def _research_one(self, run_id, company, icp, client, fresh=False):
        domain, update = company["domain"], lambda **f: self.store.update_company(run_id, company["domain"], **f)
        key = criteria_hash(icp)
        try:
            cached = None if fresh else self.store.get_research(domain, key)
            if cached:
                update(**cached, status="done", cached=True)
                return

            update(status="scraping")
            scraped = None if fresh else self.store.get_scrape(domain)
            if scraped is None:
                result = self.scrape(company["url"])
                if not result.ok:
                    update(status="failed", error=result.error)
                    return
                scraped = {"favicon": result.favicon,
                           "pages": [{"url": p.url, "kind": p.kind, "title": p.title, "text": p.text} for p in result.pages]}
                self.store.put_scrape(domain, scraped)
            pages = [Page(**p) for p in scraped["pages"]]

            update(status="extracting", favicon=scraped["favicon"], pages=[{"kind": p.kind, "url": p.url} for p in pages])
            if client is None:
                raise RuntimeError("live research isn't set up")
            profile, answers, usage = enrich_company(pages, icp, client=client)
            self.store.add_usage(run_id, usage)
            research = {"name": profile.get("company_name") or domain, "favicon": scraped["favicon"],
                        "profile": profile, "answers": answers, "pages": [{"kind": p.kind, "url": p.url} for p in pages]}
            self.store.put_research(domain, key, research)
            update(**research, status="done")
        except Exception as exc:
            from prospect.access import describe_error
            update(status="failed", error=f"Research failed: {describe_error(exc)}")

    # --- cached demo ------------------------------------------------------
    def start_demo(self, prompt, icp):
        """Load real, previously researched companies. Weights may differ from the
        demo's (re-scored on read); the criteria themselves must match."""
        demo = load_demo()
        demo_icp = ICP.model_validate(demo["icp"])
        if criteria_hash(icp) != criteria_hash(demo_icp):
            raise ValueError("The sample only covers its original criteria. You can change the weights.")
        snapshot = json.loads(DEMO_PAGES_FILE.read_text())
        for company in demo["companies"]:
            pages = snapshot.get(company["domain"], {}).get("pages", [])
            if pages:
                self.store.put_scrape(company["domain"], {"favicon": company.get("favicon"), "pages": pages}, fetched_at=1)
        run_id = self.store.create_run(prompt, icp, demo["companies"], source="cached_demo",
                                       researched_on=demo["researched_on"])
        self.store.set_run_state(run_id, "done")
        return run_id


def load_demo():
    return json.loads(Path(DEMO_FILE).read_text())


# ---------------------------------------------------------------------------
# Reading a run: scores, progress steps and summary
# ---------------------------------------------------------------------------

FINISHED = ("done", "failed")


def progress_steps(run, companies):
    """The checklist, derived from the real state of every company."""
    total = len(companies)
    statuses = [c["status"] for c in companies]
    finished = sum(s in FINISHED for s in statuses)
    run_done = run["state"] == "done"

    def state(done, active):
        return "done" if done else "active" if active else "pending"

    return [
        {"label": "Analyzing ideal customer profile", "state": "done"},
        {"label": "Discovering relevant website pages",
         "state": state(all(s not in ("queued", "scraping") for s in statuses), "scraping" in statuses)},
        {"label": f"Researching companies ({finished}/{total})", "state": state(finished == total, finished < total)},
        {"label": "Extracting business information",
         "state": state(finished == total, "extracting" in statuses)},
        {"label": "Evaluating customer fit", "state": state(finished == total, 0 < finished < total)},
        {"label": "Ranking prospects", "state": state(run_done, finished == total and not run_done)},
    ]


def summarize(companies):
    """The one-paragraph summary above the table. Built from counts, not the LLM,
    so it can never overstate what was found."""
    ok = [c for c in companies if c["fit"] not in ("Failed", None)]
    high = sum(c["fit"] == "High" for c in ok)
    review = sum(c["review_status"] == "needs_review" for c in ok)
    failed = sum(c["fit"] == "Failed" for c in companies)
    s = lambda n, one, many: one if n == 1 else many  # noqa: E731
    text = f"I researched {len(ok)} {s(len(ok), 'company', 'companies')} and identified {high} high-fit {s(high, 'prospect', 'prospects')}."
    if review:
        text += f" {review} {s(review, 'company requires', 'companies require')} additional research."
    if failed:
        text += f" {failed} {s(failed, 'website', 'websites')} couldn’t be accessed."
    return text


INTERRUPTED = "Research stopped before it finished (time limit reached or the page was closed). Retry it."


def expire_unfinished(run, store, now=None):
    """Work runs inside the request that started it. If that request ended early (tab
    closed, time limit), nothing will finish the work: mark it as interrupted."""
    now = now or time.time()
    limit = config.MAX_RUN_SECONDS + 5
    meta = store.get_meta(f"run:{run['id']}")
    since = (meta or {}).get("active_since") or run["created_at"]  # agent runs grow over several turns
    stale_run = run["state"] != "done" and now - since > limit
    for c in run["companies"]:
        started = c.get("retry_at") or since
        if c["status"] not in FINISHED and (stale_run or (c.get("retry_at") and now - started > limit)):
            store.update_company(run["id"], c["domain"], status="failed", error=INTERRUPTED)
            c.update(status="failed", error=INTERRUPTED)
    if stale_run:
        store.set_run_state(run["id"], "done")
        run["state"] = "done"
        if meta and not meta.get("finished_at"):
            for step in meta["steps"]:
                if step["state"] == "active":
                    step["state"] = "failed"
                    step.pop("_t", None)
            meta.update(error=meta.get("error") or INTERRUPTED.replace(" Retry it.", ""), finished_at=now)
            store.put_meta(f"run:{run['id']}", meta)
    job = store.get_contact_job(run["id"])
    if job and job["state"] == "running" and now - job.get("started_at", now) > limit:
        for c in job["companies"].values():
            if c["status"] not in ("done", "no_people", "failed"):
                c.update(status="failed", error="Stopped before it finished.")
        job.update(state="done", summary="Finding contacts stopped before it finished. Try again for the rest.")
        store.put_contact_job(run["id"], job)
    return run


def run_view(run, store=None):
    """Everything the frontend needs for one run."""
    from prospect.contacts import contacts_view
    from prospect.discovery import cost_report

    if store:
        run = expire_unfinished(run, store)

    icp = ICP.model_validate_json(run["icp"])
    job, contacts = contacts_view(store, run["id"]) if store else (None, [])
    found = {}
    for c in contacts:
        found[c["domain"]] = found.get(c["domain"], 0) + 1
    companies = [{**c, **score_company(c, icp), "contacts_found": found.get(c["domain"])} for c in run["companies"]]
    done = run["state"] == "done"
    return {
        "id": run["id"], "prompt": run["prompt"], "icp": icp.model_dump(), "source": run["source"],
        "researched_on": run["researched_on"], "state": run["state"],
        "steps": progress_steps(run, run["companies"]),
        "companies": companies,
        "summary": summarize(companies) if done else None,
        "messages": store.messages(run["id"]) if store else [],
        "contacts": contacts,
        "contacts_job": job,
        "discovery": _discovery(store, run),
        "costs": cost_report(run, store.get_meta(f"run:{run['id']}") if store else None, job,
                             store.get_meta(f"chat:{run['id']}") if store else None),
    }


def _discovery(store, run):
    meta = store.get_meta(f"run:{run['id']}") if store else None
    if not meta:
        return None
    return {k: meta[k] for k in ("plan", "steps", "candidates", "sources", "error")}
