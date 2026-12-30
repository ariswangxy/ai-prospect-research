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

from prospect import company_view, config, fact_checks, intelligence, observations, retrieval, technology
from prospect.enrichment import enrich_company
from prospect.enrichment import follow_up as follow_up_answers
from prospect.evidence import SPARES, Fetchers, _page, collect, fetch_pages, follow_up_links, remember
from prospect.icp import ICP, criteria_hash
from prospect.safety import UnsafeURLError, check_public_url, domain_of, normalize_url
from prospect.scoring import score_company
from prospect.scraper import Page, PoliteFetcher, scrape_company
from prospect.signals import lookback as signal_lookback
from prospect.signals import news as signal_news
from prospect.signals import prioritize as signal_prioritize
from prospect.signals import relevance as signal_relevance
from prospect.signals import view as signal_view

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

    def _research_one(self, run_id, company, icp, client, fresh=False, follow_up=None, on_stage=None, paid=False):
        """Read the pages the criteria call for, extract and check the answers, and, when the
        company's unknown criteria could change its fit and follow_up() grants the budget, take a
        second look at them (see _follow_up). follow_up: None for no follow-up. While that second
        look runs, the first answers are shown, scored, with refining=True: a preliminary score.
        on_stage(domain, stage): told as the company is scraping, extracting, scored (first
        score shown), refining and final. paid: the follow-up may ask paid providers for the
        criteria still open (prospect/retrieval.py), within their credit caps: the owner's runs only."""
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
                self._signals(facts, cached.get("answers"), icp, site=site, name=cached.get("name"),
                              pages=[_page(p) for p in (site or {}).get("pages") or []])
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
                answers, pages, looked, more_ids = self._follow_up(
                    run_id, domain, site, pages, answers, icp, client, follow_up, fetchers, preliminary,
                    intelligence.for_assessment(self.store, facts), paid=paid,
                    company_id=(facts or {}).get("company_id"), name=name)
                facts = _with_facts(facts, more_ids)
            # Technology observed on the pages read (code, no model): company facts, whatever the seller.
            research = {"name": name, "favicon": site["favicon"],
                        "profile": profile, "answers": answers, "pages": _sources(pages), "follow_up": looked,
                        "read_at": time.time(),  # when the website was read: "last checked" for its quotes
                        "evidence_plan": (looked or {}).get("plan"),
                        "membership": profile.pop("membership", None),
                        "technology": technology.observe(pages), "technology_checked": technology.checked(pages)}
            self.store.put_research(domain, key, research)  # seller-specific; company facts are stored apart
            update(**research, **({"facts": facts} if facts else {}), status="done", refining=False)
            # After the fit is shown: the look-back (and its newsroom read) never delays it.
            self._signals(facts, answers, icp, site=site, pages=pages, name=name)
        except Exception as exc:
            from prospect.access import describe_error
            update(status="failed", error=f"Research failed: {describe_error(exc)}", refining=False)
            stage("final")

    def _signals(self, facts, answers, icp, site=None, pages=(), name=None):
        """The 90-day look-back for a company whose fit isn't Low (prospect/signals). First its newsroom
        and feeds are read (free, polite, at most NEWSROOM_REQUESTS and NEWSROOM_SECONDS; reused for 7
        days), then the rules run on what is stored. A failure is logged and never fails the research."""
        company_id = (facts or {}).get("company_id")
        if not self.store or not company_id:
            return None
        try:
            cited = observations.by_ids(self.store, facts.get("observation_ids") or [])
            fit = score_company({"status": "done", "answers": answers or {}, "observations": cited}, icp).get("fit")
            if not signal_lookback.eligible(fit):
                return None
            if signal_news.enabled() and site:
                try:
                    signal_news.read(self.store, company_id, (site.get("pages") or [{}])[0].get("url") or f"https://{company_id}",
                                     site.get("link_texts") or [], pages or [], Fetchers(self.fetcher_factory),
                                     extra_names=[name])
                except Exception as exc:  # noqa: BLE001 - the look-back still runs on what is stored
                    import logging
                    logging.getLogger(__name__).warning("newsroom read failed for %s: %s", company_id,
                                                        type(exc).__name__)
            return signal_lookback.snapshot(self.store, company_id)
        except Exception as exc:  # noqa: BLE001 - signals are additive; research stands without them
            import logging
            logging.getLogger(__name__).warning("signal look-back failed for %s: %s", company_id, type(exc).__name__)
            return None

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
                   facts=(), paid=False, company_id=None, name=None, deeper=None):
        """A second look for a company whose open criteria could change its fit (or, deeper: the
        criteria the owner asked about). The routing (prospect/retrieval.py) picks, per open criterion,
        the sources that could answer it: unread pages of its site first (free), then, when paid, its
        own pages found by search and provider records, within their caps. Facts found are stored; up
        to FOLLOW_UP_PAGES + DEEPER_PAGES pages are read in one small call on the unknown criteria only.
        Criteria the company's stored facts settle aren't looked for again.
        started(): called once the second look is granted, before its pages are read.
        Returns (answers, pages, what was done, new observation ids); answers already given are never
        changed, and an answer quoted from a third party's page counts at most as implied."""
        facts = list(facts)
        scored = score_company({"status": "done", "answers": answers, "observations": facts}, icp)
        if deeper is None and (config.FOLLOW_UP_PAGES <= 0
                               or (scored["review_status"] != "needs_review" and not scored["missing_could_change"])):
            return answers, pages, None, []
        before = [(c.id, state) for c, state in retrieval.open_criteria(icp, answers, facts)]
        rows = retrieval.plan(icp, answers, facts, paid=paid and bool(company_id), deeper=deeper)
        info, new_ids, found = {"criteria": [], "pages": [], "resolved": []}, [], None
        if company_id and any(st["status"] == "planned" and st["source"] in retrieval.PAID
                              for r in rows for st in r["steps"]):
            found = retrieval.run(self.store, company_id, icp, rows, name=name, fetchers=fetchers)
            new_ids = found["observation_ids"]
            facts += [o for o in observations.by_ids(self.store, new_ids) if o["id"] not in {f["id"] for f in facts}]
            info["retrieval"] = {k: found[k] for k in ("credits", "notes", "seconds")}
            info["retrieval"]["calls"] = len([c for c in found["calls"] if not c.get("cached")])
        settled, _ = fact_checks.support(icp.criteria, answers, facts, icp)
        unknown = [c for c in icp.criteria if (settled.get(c.id) or {}).get("status", "unknown") == "unknown"
                   and (deeper is None or c.id in deeper)]
        # A required criterion only implied may be upgraded by a direct statement on its own pages.
        needs = [c for c, state in retrieval.open_criteria(icp, answers, facts)
                 if state == "needs_direct" and (deeper is None or c.id in deeper)]
        targets = unknown + needs
        info["criteria"] = [c.id for c in targets]
        read = [p.url for p in pages]
        wanted = follow_up_links(site, targets, read=read, n=config.FOLLOW_UP_PAGES + SPARES) if targets else []
        searched = [p for p in (found or {}).get("pages") or [] if p.url.rstrip("/") not in {u.rstrip("/") for u in read}
                    and (getattr(p, "found_for", None) in {c.id for c in targets})][:config.DEEPER_PAGES]

        def done(extra, more=()):
            after = [(c.id, state) for c, state in retrieval.open_criteria(icp, answers, facts)]
            for r in rows:
                for st in r["steps"]:
                    if st["source"] == "site_pages" and st["status"] == "planned":
                        st["status"] = "done" if more else "nothing"
                        st["result"] = f"{len(more)} pages read" if more else extra.get("skipped", "no page")
            return {**info, **extra, "plan": retrieval.resolved(rows, before, after)}

        if not targets:
            return answers, pages, done({"skipped": "Its facts now answer the open criteria"}), new_ids
        if not wanted and not searched:
            return answers, pages, done({"skipped": "No unread page matches the missing criteria"}), new_ids
        if not allowed():
            return answers, pages, done({"skipped": "Not enough budget or time left this turn"}), new_ids
        if started:
            started()
        more, _ = fetch_pages(wanted, self.store, fetchers, limit=config.FOLLOW_UP_PAGES) if wanted else ([], 0)
        more = more + searched
        if not more:
            return answers, pages, done({"skipped": "The pages chosen couldn't be read"}), new_ids
        before_answers = dict(answers)
        trial = {**answers, **{c.id: {"status": "unknown", "quote": None, "source_url": None, "note": None}
                               for c in needs}}
        answers, resolved, usage = follow_up_answers(more, icp, targets, trial, client)
        self.store.add_usage(run_id, usage)
        own = [p for p in more if not getattr(p, "third_party", False)]
        if (site or {}).get("pages"):  # a site record read before (Research deeper may have none cached)
            remember(self.store, domain, site, [p for p in own if domain_of(p.url) == domain])
        answers, resolved = _cap_third_party(answers, before_answers, resolved, company_id or domain)
        for c in needs:  # kept only as a direct statement; otherwise the earlier answer stands
            new = answers.get(c.id) or {}
            if not (c.id in resolved and new.get("status") == "confirmed" and new.get("strength") == "direct"):
                answers[c.id] = before_answers[c.id]
                resolved = [r for r in resolved if r != c.id]
        return answers, pages + more, done({"pages": [p.url for p in more], "resolved": resolved,
                                            "search_pages": [p.url for p in searched]}, more), new_ids

    def deeper(self, run_id, domain, icp, criteria=None, owner=False):
        """Research deeper on one company ("Research deeper"): for its open criteria (or those given),
        every source the routing allows, paid providers too when the owner asks, then one small call on
        the pages found. Updates the company in the run and its cached research."""
        company = next(c for c in self.store.get_run(run_id)["companies"] if c["domain"] == domain)
        if company.get("status") != "done":
            raise ValueError("Research this company first")
        site = self.store.get_scrape(domain, allow_stale=True) or {}
        fetchers = Fetchers(self.fetcher_factory)
        facts = company.get("facts") or {}
        if not facts.get("company_id"):
            home = [_page(p) for p in (site.get("pages") or [])[:1]]
            facts = intelligence.refresh(self.store, company["url"], name=company.get("name"), site=site,
                                         pages=home, fetchers=fetchers) or {}
        cited = observations.by_ids(self.store, facts.get("observation_ids") or [])
        read = [Page(p["url"], p.get("kind") or "page", "", "") for p in company.get("pages") or []]
        open_ids = [c.id for c, _ in retrieval.open_criteria(icp, company.get("answers") or {}, cited)]
        wanted = set(criteria or open_ids) & set(open_ids)
        if not wanted:
            return {"skipped": "Nothing is open on this company"}
        self.store.update_company(run_id, domain, refining=True)
        try:
            client = self.client_factory()
            answers, pages, looked, more_ids = self._follow_up(
                run_id, domain, site, read, company.get("answers") or {}, icp, client, lambda: True, fetchers,
                facts=cited, paid=retrieval.allowed_paid(owner, "deeper"), company_id=facts.get("company_id"),
                name=company.get("name"), deeper=wanted)
        except Exception as exc:
            from prospect.access import describe_error
            self.store.update_company(run_id, domain, refining=False,
                                      deeper_error=f"Research deeper failed: {describe_error(exc)}")
            raise
        facts = _with_facts(facts, more_ids)
        fields = {"answers": answers, "pages": _sources(pages), "follow_up": looked, "facts": facts,
                  "evidence_plan": (looked or {}).get("plan"), "refining": False, "deeper_at": time.time(), "read_at": time.time(),
                  "deeper_error": None}
        self.store.update_company(run_id, domain, **fields)
        cached = self.store.get_research(domain, research_key(icp))
        if cached:
            self.store.put_research(domain, research_key(icp), {**cached, **{k: fields[k] for k in
                                                                            ("answers", "pages", "follow_up",
                                                                             "evidence_plan")}})
        return looked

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


def _with_facts(facts, more_ids):
    """The facts an assessment cites, plus those a follow-up found, as of now."""
    if not facts or not more_ids:
        return facts
    ids = list(dict.fromkeys(list(facts.get("observation_ids") or []) + list(more_ids)))
    return {**facts, "observation_ids": ids, "as_of": time.time()}


def _cap_third_party(answers, before, resolved, company_id):
    """An answer quoted from a page that isn't the company's own counts at most as implied, and never
    against it (D-026): a contradiction from a third party is dropped."""
    from prospect.sources.theirstack import first_party
    out, kept = dict(answers), []
    for cid in resolved:
        a = out.get(cid) or {}
        if a.get("source_url") and not first_party(a["source_url"], company_id):
            if a.get("status") != "confirmed":
                out[cid] = before.get(cid) or {"status": "unknown", "quote": None, "source_url": None, "note": None}
                continue
            out[cid] = {**a, "strength": "indirect", "third_party": True,
                        "note": "Found on another site, not the company's own: supporting evidence."}
        kept.append(cid)
    return out, kept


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
    coverage = company_view.coverage_for(store, run["companies"])
    companies, fits = [], {}
    for c in run["companies"]:
        scored = score_company({**c, "observations": cited.get(c["domain"], [])}, icp)
        fits[c["domain"]] = scored.get("fit") if c.get("status") == "done" else None
        companies.append({**c, **scored, "contacts_found": found.get(c["domain"]),
                          **company_view.panel(c, scored, cited.get(c["domain"], []),
                                               coverage.get((c.get("facts") or {}).get("company_id")))})
    # Buying signals (PR 2.1): company events and what was checked, for High, Medium and Needs review only;
    # each event's relevance to this run's seller segment and each company's timing (PR 2.4).
    meta = (store.get_meta(f"run:{run['id']}") if store else None) or {}
    lens = signal_relevance.lens(icp, plan=meta.get("plan"), buyer_roles=meta.get("buyer_roles"),
                                 seller=meta.get("seller"))
    signals = signal_view.for_companies(store, run["companies"], fits, lens=lens, segment_key=run["id"])
    for c in companies:
        sig = signals.get((c.get("facts") or {}).get("company_id"))
        if sig:
            c["signals"] = sig
    priority = signal_prioritize.order([
        {"domain": c["domain"], "fit": c.get("fit"), "fit_score": c.get("score"),
         "timing": (c.get("signals") or {}).get("timing")} for c in companies if c.get("status") == "done"])
    done = run["state"] == "done"
    return {
        "id": run["id"], "prompt": run["prompt"], "icp": icp.model_dump(), "source": run["source"],
        "researched_on": run["researched_on"], "state": run["state"],
        "steps": progress_steps(run, run["companies"]),
        "companies": companies,
        "summary": summarize(companies) if done else None,
        # The order for this seller segment (PR 2.4): fit tier, signal state, timing score, fit score. Fit,
        # timing and coverage stay separate; Low never ranks; Needs review is apart.
        "priority": {k: [{"domain": r["domain"], "fit": r["fit"],
                          "tier": (r.get("timing") or {}).get("tier"),
                          "timing_score": (r.get("timing") or {}).get("timing_score")} for r in v]
                     for k, v in priority.items()},
        "segment_lens": {k: lens[k] for k in ("buyer_roles", "buyer_functions", "workflow_functions",
                                              "workflow_technologies", "per_site", "go_to_market", "frontline")},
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
