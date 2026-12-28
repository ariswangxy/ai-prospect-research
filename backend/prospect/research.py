"""The research pipeline, orchestrated in plain Python.

For each company:  cache check -> evidence.collect (homepage + pages chosen for the criteria)
-> enrich_company -> [follow-up for a "Needs review" company] -> (score on read)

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

from prospect import config, fact_checks, intelligence, observations, technology
from prospect.enrichment import enrich_company
from prospect.enrichment import follow_up as follow_up_answers
from prospect.evidence import SPARES, Fetchers, _page, collect, fetch_pages, follow_up_links, remember
from prospect.icp import ICP, criteria_hash
from prospect.safety import UnsafeURLError, check_public_url, domain_of, normalize_url
from prospect.scoring import score_company
from prospect.scraper import PoliteFetcher, scrape_company

# Part of the research cache key: research cached by an earlier extraction (which matched words
# rather than judging meaning) isn't reused for new runs. Runs that already hold it keep it.
# ":strength": research cached before strength was required, whose unclassified answers were
# stored as direct, isn't reused either.
# ":segment": the extraction also judges whether the company is the segment's kind, so the key
# names the segment too (the same criteria for another segment is another question).
EXTRACTION_VERSION = ":meaning:strength:segment:buyer"
DEMO_FILE = config.BACKEND_DIR / "data" / "demo_research.json"
DEMO_PAGES_FILE = config.BACKEND_DIR / "data" / "demo_pages_snapshot.json"


def research_key(icp):
    """The research cache key: the criteria asked, the segment they are asked for, the extraction."""
    import hashlib
    asked = " | ".join(" ".join((x or "").lower().split()) for x in (icp.summary, icp.workflow, icp.seller_offering))
    segment = hashlib.sha256((asked if icp.workflow or icp.seller_offering else asked.split(" | ")[0]).encode()
                             ).hexdigest()[:8]
    return f"{criteria_hash(icp)}:{segment}{EXTRACTION_VERSION}"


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
    def __init__(self, store, client_factory=OpenAI, scrape=scrape_company, fetcher_factory=PoliteFetcher):
        self.store = store
        self.client_factory = client_factory
        self.scrape = scrape
        self.fetcher_factory = fetcher_factory  # for pages a cached site still needs, and follow-ups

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
        with ThreadPoolExecutor(max_workers=max(1, min(config.PARALLEL_RESEARCH, len(todo)))) as pool:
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

    def _research_one(self, run_id, company, icp, client, fresh=False, follow_up=None, on_stage=None):
        """Read the pages the criteria call for, extract and check the answers, and, when the
        company's unknown criteria could change its fit and follow_up() grants the budget, take a
        second look at them (see _follow_up). follow_up: None for no follow-up. While that second
        look runs, the first answers are shown, scored, with refining=True: a preliminary score.
        on_stage(domain, stage): told as the company is scraping, extracting, scored (first
        score shown), refining and final."""
        domain = company["domain"]
        stage = (lambda name: on_stage(domain, name)) if on_stage else (lambda name: None)

        def update(**fields):
            self.store.update_company(run_id, domain, **fields)
            if fields.get("status") == "done":
                stage("scored")
                if not fields.get("refining"):
                    stage("final")

        key = research_key(icp)
        try:
            cached = None if fresh else self.store.get_research(domain, key)
            if cached:
                update(**cached, status="done", cached=True, refining=False)
                site = self.store.get_scrape(domain, allow_stale=True)
                facts = self._facts(company, site, [_page(p) for p in (site or {}).get("pages") or []])()
                if facts:
                    update(facts=facts)
                return

            update(status="scraping")
            stage("scraping")
            fetchers = Fetchers(self.fetcher_factory)
            site, pages = collect(company["url"], icp.criteria, self.store, self.scrape, fetchers, fresh=fresh)
            if site is None:
                update(status="failed", error=pages)
                return

            update(status="extracting", favicon=site["favicon"], pages=_sources(pages))
            stage("extracting")
            if client is None:
                raise RuntimeError("live research isn't set up")
            facts_ready = self._facts(company, site, pages, fresh)  # company facts, read while the call runs
            profile, answers, usage = enrich_company(pages, icp, client=client)
            self.store.add_usage(run_id, usage)
            looked = None
            name = profile.get("company_name") or domain
            facts = facts_ready()
            if facts and facts.get("company_id"):
                intelligence.note_reading(self.store, facts["company_id"], profile, profile.get("membership"), pages)
            if follow_up is not None:
                def preliminary():  # the first answers, scored, while the second look runs
                    update(name=name, favicon=site["favicon"], profile=profile, answers=answers,
                           pages=_sources(pages), status="done", refining=True,
                           membership=profile.get("membership"))
                    stage("refining")
                answers, pages, looked = self._follow_up(run_id, domain, site, pages, answers, icp, client,
                                                         follow_up, fetchers, preliminary,
                                                         intelligence.for_assessment(self.store, facts))
            # Technology observed on the pages read (code, no model): company facts, whatever the seller.
            research = {"name": name, "favicon": site["favicon"],
                        "profile": profile, "answers": answers, "pages": _sources(pages), "follow_up": looked,
                        "membership": profile.pop("membership", None),
                        "technology": technology.observe(pages), "technology_checked": technology.checked(pages)}
            self.store.put_research(domain, key, research)  # seller-specific; company facts are stored apart
            update(**research, **({"facts": facts} if facts else {}), status="done", refining=False)
        except Exception as exc:
            from prospect.access import describe_error
            update(status="failed", error=f"Research failed: {describe_error(exc)}", refining=False)
            stage("final")

    def _facts(self, company, site, pages, fresh=False):
        """Refresh the company's facts in the background (prospect/intelligence.py): a function that
        waits up to FACT_SECONDS and returns them ({"observation_ids", "as_of", ...}), or None (off, still
        running, or failed: research goes on without them)."""
        if not config.COMPANY_FACTS:
            return lambda: None
        box = {}

        def work():
            try:
                box["facts"] = intelligence.refresh(self.store, company["url"], name=company.get("name"), site=site,
                                                    pages=pages, fetchers=Fetchers(self.fetcher_factory), force=fresh)
            except Exception as exc:  # facts never sink research
                import logging
                logging.warning("company facts failed for %s: %s", company.get("domain"), exc)
        thread = threading.Thread(target=work, daemon=True)
        thread.start()

        def ready():
            thread.join(config.FACT_SECONDS)
            return box.get("facts")
        return ready

    def _follow_up(self, run_id, domain, site, pages, answers, icp, client, allowed, fetchers, started=None,
                   facts=()):
        """A second look for a company whose unknown criteria could change its fit: up to
        FOLLOW_UP_PAGES unread pages chosen for those criteria, and one small call on them only.
        Criteria the company's stored facts settle (facts) aren't looked for again.
        started(): called once the second look is granted, before its pages are read.
        Returns (answers, pages, what was done); answers already given are never changed."""
        scored = score_company({"status": "done", "answers": answers, "observations": list(facts)}, icp)
        if (config.FOLLOW_UP_PAGES <= 0
                or (scored["review_status"] != "needs_review" and not scored["missing_could_change"])):
            return answers, pages, None
        settled, _ = fact_checks.support(icp.criteria, answers, list(facts), icp)
        unknown = [c for c in icp.criteria if (settled.get(c.id) or {}).get("status", "unknown") == "unknown"]
        info = {"criteria": [c.id for c in unknown], "pages": [], "resolved": []}
        wanted = follow_up_links(site, unknown, read=[p.url for p in pages], n=config.FOLLOW_UP_PAGES + SPARES)
        if not wanted:
            return answers, pages, {**info, "skipped": "No unread page on the site matches the missing criteria"}
        if not allowed():
            return answers, pages, {**info, "skipped": "Not enough budget or time left this turn"}
        if started:
            started()
        more, _ = fetch_pages(wanted, self.store, fetchers, limit=config.FOLLOW_UP_PAGES)
        if not more:
            return answers, pages, {**info, "skipped": "The pages chosen couldn't be read"}
        answers, resolved, usage = follow_up_answers(more, icp, unknown, answers, client)
        self.store.add_usage(run_id, usage)
        remember(self.store, domain, site, more)
        return answers, pages + more, {**info, "pages": [p.url for p in more], "resolved": resolved}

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


def _sources(pages):
    return [{"kind": p.kind, "url": p.url} for p in pages]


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
        if c.get("refining") and stale_run:  # its second look was cut off: the first answers stand
            store.update_company(run["id"], c["domain"], refining=False)
            c["refining"] = False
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
    cited = company_facts(store, run["companies"])
    companies = [{**c, **score_company({**c, "observations": cited.get(c["domain"], [])}, icp),
                  "contacts_found": found.get(c["domain"])} for c in run["companies"]]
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


def company_facts(store, companies):
    """{domain: the observations each company's assessment cites}, as they were when it was made
    (stale as of then). One query for the run. Research from before company facts has none."""
    ids = [i for c in companies for i in ((c.get("facts") or {}).get("observation_ids") or [])]
    if not store or not ids:
        return {}
    loaded = {o["id"]: o for o in observations.by_ids(store, ids)}
    out = {}
    for c in companies:
        facts = c.get("facts") or {}
        out[c["domain"]] = [{**loaded[i], "stale": observations.stale(loaded[i], facts.get("as_of"))}
                            for i in facts.get("observation_ids") or [] if i in loaded]
    return out


def _discovery(store, run):
    meta = store.get_meta(f"run:{run['id']}") if store else None
    if not meta:
        return None
    return {k: meta[k] for k in ("plan", "steps", "candidates", "sources", "error")}
