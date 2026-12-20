"""Contact discovery: team pages -> people -> persona ranking -> work emails.

Runs in the background per research run, one job at a time, recording real
progress per company. Results replace earlier contacts for the companies the
job covered. Team pages and profile pages are cached per domain for 7 days,
so re-ranking with a different persona doesn't fetch anything again.
"""

import csv
import hashlib
import io
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from urllib.parse import urlparse

import requests
from openai import OpenAI

from prospect import config
from prospect.email_waterfall import Budget, default_providers, default_verifier, find_work_email
from prospect.personas import classify_ai, classify_rules, parse_persona, rank
from prospect.scraper import PoliteFetcher, clean_text, same_site
from prospect.team import (ai_extract_people, extract_bio, extract_people, is_former, is_partner_listing, match_bio_url, merge_people,
                           name_key, next_page_urls, sitemap_bio_urls, sitemap_children, sitemap_locs,
                           sitemap_team_pages, team_candidates, works_elsewhere)

FINISHED = ("done", "no_people", "failed")
# Stored with each team read; a team read by an earlier version is read again.
TEAM_VERSION = 2


def current_staff(people, company):
    """People who work at the company now: not someone whose title names another employer (a
    customer quote, a board member's day job) and not a former, retired or emeritus role."""
    name = company_name(company)
    return [p for p in people if not works_elsewhere(p["title"], name, company["domain"]) and not is_former(p["title"])
            and not is_partner_listing(p["title"], name)]


def contact_id(domain, name):
    return hashlib.sha1(f"{domain}|{name_key(name)}".encode()).hexdigest()[:12]


def company_name(company):
    """The name research found, else the one discovery found it under, else its domain."""
    return company.get("name") or (company.get("discovery") or {}).get("name") or company["domain"]


def _base_url(company):
    u = urlparse(company["url"])
    return f"{u.scheme or 'https'}://{u.netloc or company['domain']}"


class ContactResearcher:
    def __init__(self, store, client_factory=OpenAI, fetcher_factory=PoliteFetcher, ai_enabled=config.openai_enabled):
        self.store = store
        self.client_factory = client_factory
        self.fetcher_factory = fetcher_factory
        self.ai_enabled = ai_enabled
        self._lock = threading.Lock()
        self.listeners = {}  # run_id -> fn(domain, status): told each time a company's status changes

    # --- job state ----------------------------------------------------------
    def _update(self, run_id, domain=None, usage=None, **fields):
        with self._lock:
            job = self.store.get_contact_job(run_id)
            if domain:
                job["companies"][domain].update(fields)
            else:
                job.update(fields)
            for key, value in (usage or {}).items():
                job["usage"][key] = job["usage"].get(key, 0) + value
            self.store.put_contact_job(run_id, job)
        if domain and "status" in fields and (listener := self.listeners.get(run_id)):
            listener(domain, fields["status"])
        return job

    def running(self, run_id):
        job = self.store.get_contact_job(run_id)
        return bool(job and job["state"] == "running")

    def start(self, run, persona, domains, per_company=None, background=True, search_web=False):
        """run: the run view (companies with names and fit). Returns the new job."""
        job, work = self.begin(run, persona, domains, per_company, search_web)
        if background:
            threading.Thread(target=work, daemon=True).start()
        else:
            work()
        return self.store.get_contact_job(run["id"])

    def begin(self, run, persona, domains, per_company=None, search_web=False, wrap=None):
        """Record a contact job. Returns (job, work): call work() to do it. wrap(client): e.g. to
        record each AI call (prospect/telemetry.py)."""
        companies = [c for c in run["companies"] if c["domain"] in domains and c["status"] == "done"]
        companies = companies[: config.MAX_COMPANIES_PER_RUN]
        if not companies:
            raise ValueError("No researched companies to look at.")
        job = {
            "persona": persona.strip(), "targets": parse_persona(persona), "state": "running",
            "per_company": per_company or config.CONTACTS_PER_COMPANY, "started_on": date.today().isoformat(),
            "started_at": time.time(),
            "companies": {c["domain"]: {"name": company_name(c), "status": "queued", "error": None,
                                        "people_found": 0, "team_pages": [], "cached": False} for c in companies},
            "usage": {"pages_fetched": 0, "ai_calls": 0, "input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0,
                      "email_lookups": 0, "email_cost_usd": 0.0},
            "verifier": bool(default_verifier()),
            "search_web": search_web,
            "segment": (run.get("icp") or {}).get("summary"),
            "summary": None,
        }
        # A new search replaces the last one; keep what earlier searches cost so the run's
        # total (and the daily spending limit) still counts them.
        previous = self.store.get_contact_job(run["id"])
        if previous:
            prior = dict(previous.get("prior_usage") or {})
            for key, value in previous["usage"].items():
                prior[key] = round(prior.get(key, 0) + value, 6)
            job["prior_usage"] = prior
        self.store.put_contact_job(run["id"], job)
        args = (run["id"], companies, job["targets"], job["per_company"], run.get("prompt", ""), search_web, wrap)
        return job, lambda: self._run(*args)

    def _run(self, run_id, companies, targets, per_company, context, search_web=False, wrap=None):
        client = None
        if self.ai_enabled():
            try:
                client = self.client_factory()
            except Exception:
                client = None
        if client is not None and wrap:
            client = wrap(client)
        budget = Budget()
        ai_calls = {"left": config.MAX_AI_CONTACT_CALLS_PER_RUN}
        with ThreadPoolExecutor(max_workers=config.PARALLEL_COMPANIES) as pool:
            list(pool.map(lambda c: self._one(run_id, c, targets, per_company, context, client, budget, ai_calls, search_web), companies))
        job = self.store.get_contact_job(run_id)
        self._update(run_id, state="done", summary=summarize(job, self.store.contacts(run_id)))

    # --- one company ----------------------------------------------------------
    def _one(self, run_id, company, targets, per_company, context, client, budget, ai_calls, search_web=False):
        domain = company["domain"]
        fetcher = None
        deadline = time.monotonic() + config.CONTACT_COMPANY_SECONDS  # then use what was read

        def get_fetcher():
            nonlocal fetcher
            fetcher = fetcher or self.fetcher_factory(_base_url(company))
            return fetcher

        def allow_ai():
            with self._lock:
                if client is None or ai_calls["left"] <= 0:
                    return False
                ai_calls["left"] -= 1
                return True

        def keep_earlier(status, error):
            """A search that couldn't read the site never deletes contacts an earlier one found."""
            earlier = [c for c in self.store.contacts(run_id) if c["domain"] == domain]
            if not earlier:
                return False
            self._update(run_id, domain, status=status, error=error, kept=len(earlier))
            return True

        try:
            team = self.store.get_team(domain)
            if team is not None and team.get("version") != TEAM_VERSION:
                team = None  # read by an earlier version: read again
            if team is None:
                self._update(run_id, domain, status="discovering")
                team = self._discover(run_id, domain, company_name(company), get_fetcher, allow_ai, client, deadline)
                if not team.get("transient"):  # a timeout or server error isn't kept for a week
                    self.store.put_team(domain, team)
            else:
                self._update(run_id, domain, cached=True)
            people = [{**p, "id": contact_id(domain, p["name"])} for p in team["people"]]
            # The site names nobody in the target role: look for them on the open web.
            if search_web and targets and not any(classify_rules(p, targets)["relevance"] >= 75
                                                  for p in current_staff(people, company)) and allow_ai():
                from prospect.discovery import find_people_on_web
                try:
                    found, usage, log = find_people_on_web(company, targets, client, self.fetcher_factory)
                    self._update(run_id, domain, web_search=log,
                                 usage={"ai_calls": 1, "web_searches": usage["web_searches"],
                                        "input_tokens": usage["input_tokens"], "output_tokens": usage["output_tokens"],
                                        "cost_usd": usage["cost_usd"], "pages_fetched": len(log)})
                    known = {contact_id(domain, p["name"]) for p in people}
                    people += [{**p, "id": contact_id(domain, p["name"])} for p in found
                               if contact_id(domain, p["name"]) not in known]
                except Exception as exc:
                    self._update(run_id, domain, web_search=[{"name": "", "result": f"Search failed: {exc}"}])
            people = current_staff(people, company)
            self._update(run_id, domain, people_found=len(people), team_pages=team["pages"],
                         partial=bool(team.get("cut_short")))
            if not people:
                if not keep_earlier("no_people", team.get("error")):
                    self.store.replace_contacts(run_id, domain, [])
                    self._update(run_id, domain, status="no_people", error=team.get("error"))
                return

            # Rank by title first, read the best candidates' profile pages, then judge.
            self._update(run_id, domain, status="ranking")
            shortlist = rank(people, targets, per_company * 2)
            self._update(run_id, domain, status="enriching")
            fetched = self._profiles(run_id, domain, team, shortlist, lambda: self.fetcher_factory(_base_url(company)),
                                     deadline)
            if fetched and not team.get("transient"):
                self.store.put_team(domain, team)
            shortlist = [self._with_profile(p, team) for p in shortlist]
            judgements = {}
            if allow_ai():
                try:
                    judgements, usage = classify_ai(shortlist, targets, context, client)
                    self._update(run_id, usage={**usage, "ai_calls": 1})
                except Exception:
                    judgements = {}
            ranked = rank(shortlist, targets, per_company, judgements, relevant_only=True)

            contacts = []
            for p in ranked:
                email = find_work_email(p, default_providers(), default_verifier(), budget)
                self._update(run_id, usage={"email_lookups": sum(1 for a in email["email_attempts"] if a["cost_usd"]),
                                            "email_cost_usd": email["email_cost_usd"]})
                contacts.append(self._contact(company, p, email))
            self.store.replace_contacts(run_id, domain, contacts)
            self._update(run_id, domain, status="done")
        except Exception as exc:
            from prospect.access import describe_error
            if not keep_earlier("failed", describe_error(exc)):
                self._update(run_id, domain, status="failed", error=describe_error(exc))

    def _discover(self, run_id, domain, name, get_fetcher, allow_ai, client, deadline=None):
        """Read the company's team pages: those its homepage links to, then (if they show nobody)
        those its sitemap lists, then common paths. Each listing's further pages are followed, a
        page that mostly names people at other companies (customer quotes) is skipped, and nothing
        more is fetched once `deadline` passes."""
        deadline = deadline or time.monotonic() + config.CONTACT_COMPANY_SECONDS
        fetcher = get_fetcher()
        try:
            home_html, home_url = fetcher.get(fetcher.base_url)
        except Exception as exc:
            status = getattr(getattr(exc, "response", None), "status_code", None)
            raise RuntimeError(f"Website returned HTTP {status}" if status else str(exc)) from exc
        self._update(run_id, usage={"pages_fetched": 1})
        state = {"groups": [], "pages": [], "seen": {home_url}, "attempts": 0, "transient": False,
                 "cut_short": False, "skipped": []}

        def time_left():
            if time.monotonic() < deadline:
                return True
            state["cut_short"] = state["transient"] = True
            return False

        def fetch(url, kinds=("html",)):
            try:
                result = fetcher.get(url, kinds) if kinds != ("html",) else fetcher.get(url)
            except Exception as exc:
                code = getattr(getattr(exc, "response", None), "status_code", None)
                if kinds == ("html",) and (code or 0) >= 500 or (
                        code is None and isinstance(exc, (requests.Timeout, requests.ConnectionError))):
                    state["transient"] = True  # a timeout or a server error, not a missing page
                return None
            self._update(run_id, usage={"pages_fetched": 1})
            return result

        def read(url):
            """One candidate listing and its further pages. True if it named anyone."""
            state["attempts"] += 1
            got = fetch(url)
            if not got or got[1] in state["seen"] or not same_site(got[1], home_url):
                return False  # missing, a page we have, or off the company's site
            html, final = got
            first = final
            state["seen"].add(final)
            people = self._people_on(html, final, domain, allow_ai, client, run_id)
            if not people:
                return False
            elsewhere = sum(works_elsewhere(p["title"], name, domain) or is_partner_listing(p["title"], name)
                            for p in people)
            if len(people) >= 2 and elsewhere * 2 >= len(people):
                state["skipped"].append(final)  # customer quotes or partner logos, not the team
                return False
            group, known = list(people), {name_key(p["name"]) for p in people}
            for _ in range(config.MAX_TEAM_PAGINATION):
                more = [u for u in next_page_urls(html, final) if u not in state["seen"]]
                if not more or not time_left():
                    break
                got = fetch(more[0])
                if not got or got[1] in state["seen"] or not same_site(got[1], home_url):
                    break
                html, final = got
                state["seen"].add(final)
                new = [p for p in extract_people(html, final, domain) if name_key(p["name"]) not in known]
                if not new:
                    break  # the same listing again: the site pages it with JavaScript
                group += new
                known |= {name_key(p["name"]) for p in new}
            state["groups"].append(group)
            state["pages"].append(first)
            return True

        def room():
            return (len(state["pages"]) < config.MAX_TEAM_PAGES
                    and state["attempts"] < config.MAX_TEAM_PAGE_ATTEMPTS and time_left())

        linked, fixed = team_candidates(home_html, home_url)
        for url in linked:
            if not room():
                break
            read(url)
        sitemap = {"urls": [], "bios": []}
        if not state["pages"] and time_left():
            sitemap = self._sitemap(fetch, fetcher, home_url)
            for url in sitemap_team_pages(sitemap["urls"], home_url):
                if not room():
                    break
                if url.rstrip("/") not in {u.rstrip("/") for u in state["seen"]}:
                    read(url)
        if not state["pages"]:
            listed = {u.rstrip("/") for u in sitemap["urls"]}
            for url in fixed:  # common paths; when the sitemap lists pages, only those it has
                if not room():
                    break
                if not listed or url.rstrip("/") in listed:
                    read(url)
        people = merge_people(state["groups"])
        for p in people:  # a profile page the listing didn't link, found in the sitemap by name
            if not p.get("bio_url") and (url := match_bio_url(p, sitemap["bios"])):
                p["bio_url"] = url
        return {"people": people, "pages": state["pages"], "profiles": {}, "version": TEAM_VERSION,
                "fetched_on": date.today().isoformat(), "skipped_pages": state["skipped"],
                "cut_short": state["cut_short"], "transient": state["transient"] and not state["pages"],
                "error": None if state["pages"] else ("The website was too slow to read in time." if state["cut_short"]
                                                      else "No public team page found.")}

    def _people_on(self, html, url, domain, allow_ai, client, run_id):
        people = extract_people(html, url, domain)
        if not people and allow_ai():
            try:
                people, usage = ai_extract_people(clean_text(html), url, client)
                self._update(run_id, usage={**usage, "ai_calls": 1})
            except Exception:
                people = []
        return people

    @staticmethod
    def _sitemap(fetch, fetcher, home_url):
        """URLs the site's sitemaps list (robots.txt names them, else /sitemap.xml), and the
        individual profile pages among them. At most MAX_SITEMAP_FILES files, each read up to
        MAX_SITEMAP_BYTES."""
        root = f"{urlparse(home_url).scheme}://{urlparse(home_url).netloc}"
        robots = getattr(fetcher, "robots", None)
        queue = list((robots.site_maps() if robots else None) or []) or [root + "/sitemap.xml"]
        urls, read = [], 0
        while queue and read < config.MAX_SITEMAP_FILES:
            got = fetch(queue.pop(0), ("xml", "text/plain"))
            read += 1
            if not got:
                continue
            locs = sitemap_locs(got[0][: config.MAX_SITEMAP_BYTES])
            children = sitemap_children(locs)
            queue += [u for u in children if u not in queue]
            urls += [u for u in locs if u not in children]
        return {"urls": urls, "bios": sitemap_bio_urls(urls, home_url)}

    def _profiles(self, run_id, domain, team, people, new_fetcher, deadline=None):
        """Read the shortlist's profile pages a few at a time (PROFILE_WORKERS). Each worker has its
        own fetcher; fetchers of one site share its robots.txt and its pacing, so the site still
        gets one request per delay. Pages not started by `deadline` are left for next time."""
        deadline = deadline or time.monotonic() + config.CONTACT_COMPANY_SECONDS
        todo = list(dict.fromkeys(p["bio_url"] for p in people
                                  if p.get("bio_url") and p["bio_url"] not in team["profiles"]))
        todo = todo[: config.MAX_PROFILE_PAGES_PER_COMPANY]

        def one(url):
            if time.monotonic() >= deadline:
                return 0
            person = next(p for p in people if p.get("bio_url") == url)
            try:
                html, final = new_fetcher().get(url)
                team["profiles"][url] = {**extract_bio(html, final, person, domain), "url": final}
            except Exception:
                team["profiles"][url] = {"bio": None, "emails": [], "linkedin": None, "url": url, "error": True}
            self._update(run_id, usage={"pages_fetched": 1})
            return 1

        if not todo:
            return 0
        with ThreadPoolExecutor(max_workers=min(config.PROFILE_WORKERS, len(todo))) as pool:
            return sum(pool.map(one, todo))

    @staticmethod
    def _with_profile(person, team):
        prof = team["profiles"].get(person.get("bio_url") or "")
        if not prof:
            return person
        p = dict(person)
        p["bio"], p["bio_source_url"] = prof.get("bio"), prof["url"] if prof.get("bio") else None
        p["emails"] = list(p.get("emails") or []) + [
            {"email": e, "source_url": prof["url"], "where": "profile page"}
            for e in prof.get("emails") or [] if all(e != x["email"] for x in p.get("emails") or [])]
        if not p.get("linkedin") and prof.get("linkedin"):
            p["linkedin"], p["linkedin_source_url"] = prof["linkedin"], prof["url"]
        return p

    @staticmethod
    def _contact(company, p, email):
        keep = ("id", "name", "credentials", "title", "seniority", "department", "persona_fit", "relevance",
                "reason", "basis", "bio", "bio_source_url", "bio_url", "linkedin", "linkedin_source_url",
                "source_url", "evidence", "method")
        return {**{k: p.get(k) for k in keep}, "domain": company["domain"],
                "company": company_name(company), **email,
                "researched_on": date.today().isoformat()}

    # --- re-ranking without fetching -----------------------------------------
    def rerank(self, run, persona, domains, per_company=None):
        """Rank cached team members for a new persona. Nothing is fetched; companies
        whose team hasn't been read yet are skipped and reported."""
        targets = parse_persona(persona)
        per_company = per_company or config.CONTACTS_PER_COMPANY
        done, missing = [], []
        for company in (c for c in run["companies"] if c["domain"] in domains):
            team = self.store.get_team(company["domain"])
            if not team or not team["people"]:
                missing.append(company["domain"])
                continue
            people = [self._with_profile({**p, "id": contact_id(company["domain"], p["name"])}, team)
                      for p in current_staff(team["people"], company)]
            ranked = rank(people, targets, per_company, relevant_only=True)
            contacts = [self._contact(company, p, find_work_email(p)) for p in ranked]
            self.store.replace_contacts(run["id"], company["domain"], contacts)
            done.append(company["domain"])
        return {"companies": done, "not_researched": missing, "targets": targets}


# ---------------------------------------------------------------------------
# Progress, summary, filters, export
# ---------------------------------------------------------------------------

def progress_steps(job):
    statuses = [c["status"] for c in job["companies"].values()]
    total, finished = len(statuses), sum(s in FINISHED for s in statuses)
    over = job["state"] == "done"

    def state(done, active):
        return "done" if done else "active" if active else "pending"

    steps = [
        {"label": "Discovering team pages",
         "state": state(over or all(s not in ("queued", "discovering") for s in statuses), "discovering" in statuses)},
        {"label": f"Researching {finished} of {total} companies", "state": state(over, not over)},
        {"label": "Identifying relevant decision-makers", "state": state(over, "ranking" in statuses)},
        {"label": "Enriching work emails", "state": state(over, "enriching" in statuses)},
    ]
    if job.get("verifier"):
        steps.append({"label": "Verifying available emails", "state": state(over, "enriching" in statuses)})
    return steps


def summarize(job, contacts):
    """Built from counts, never from the model. `contacts` is everything the run (the segment's
    People table) holds, so the numbers here are the ones the table and its CSV show."""
    covered = set(job["companies"])
    found = [c for c in contacts if c["domain"] in covered]
    s = lambda n, one, many: one if n == 1 else many  # noqa: E731
    companies = len({c["domain"] for c in found})
    segment = f" for {job['segment']}" if job.get("segment") else ""
    if not found:
        text = f"I didn’t find any contacts on these companies’ public websites{segment}."
    else:
        text = (f"Found {len(found)} {s(len(found), 'contact', 'contacts')} across {companies} "
                f"{s(companies, 'company', 'companies')}{segment}.")
        counts = {st: sum(c["email_status"] == st for c in found) for st in ("Verified", "Published", "Unavailable")}
        parts = []
        if counts["Verified"]:
            parts.append(f"{counts['Verified']} {s(counts['Verified'], 'has a verified', 'have verified')} work email")
        if counts["Published"]:
            parts.append(f"{counts['Published']} {s(counts['Published'], 'has a published', 'have published')} work email")
        if counts["Unavailable"]:
            parts.append(f"{counts['Unavailable']} {s(counts['Unavailable'], 'has', 'have')} no available email")
        if parts:
            text += " " + (", ".join(parts[:-1]) + " and " + parts[-1] if len(parts) > 1 else parts[0]).capitalize() + "."
    statuses = job["companies"].values()
    kept = [c for c in statuses if c.get("kept")]
    if kept:
        n = sum(c["kept"] for c in kept)
        text += (f" {s(len(kept), 'One website', f'{len(kept)} websites')} couldn’t be read this time, so "
                 f"{n} {s(n, 'contact', 'contacts')} from an earlier search {s(n, 'is', 'are')} kept.")
    found_at = {x["domain"] for x in found}
    no_match = sum(c["status"] == "done" and d not in found_at for d, c in job["companies"].items())
    if no_match:
        text += f" {no_match} {s(no_match, 'company lists', 'companies list')} a team but no one matching the persona."
    no_team = sum(c["status"] == "no_people" and not c.get("kept") for c in statuses)
    failed = sum(c["status"] == "failed" and not c.get("kept") for c in statuses)
    if no_team:
        text += f" {no_team} {s(no_team, 'company doesn’t', 'companies don’t')} list a team publicly."
    if failed:
        text += f" {failed} {s(failed, 'website', 'websites')} couldn’t be read."
    if len(contacts) > len(found):
        text += (f" The People tab{segment and ' for this segment'} lists {len(contacts)} in all, including "
                 f"{len(contacts) - len(found)} from earlier searches of other companies.")
    return text


def contacts_view(store, run_id):
    job = store.get_contact_job(run_id)
    contacts = store.contacts(run_id)
    if job:
        job = {**job, "steps": progress_steps(job)}
    return job, contacts


def _norm(t):
    return (t or "").lower().strip()


def filter_contacts(contacts, *, email_status=None, persona_fit=None, company=None, title=None, has_linkedin=None,
                    limit=None):
    rows = []
    for c in contacts:
        if email_status and c["email_status"] not in email_status:
            continue
        if persona_fit and c["persona_fit"] not in persona_fit:
            continue
        if company and _norm(company) not in _norm(c["company"]) + " " + _norm(c["domain"]):
            continue
        if title and _norm(title) not in _norm(c["title"]):
            continue
        if has_linkedin and not c.get("linkedin"):
            continue
        rows.append(c)
    order = {"Decision-maker": 0, "Influencer": 1, "Other": 2}
    rows.sort(key=lambda c: (order.get(c["persona_fit"], 3), -(c.get("relevance") or 0)))
    if limit:
        rows = rows[:limit]
    return {"count": len(rows), "ids": [c["id"] for c in rows],
            "contacts": [{"name": c["name"], "company": c["company"], "title": c["title"], "persona_fit": c["persona_fit"],
                          "reason": c["reason"], "email_status": c["email_status"]} for c in rows]}


def _hunter_check(c):
    skipped = c.get("hunter_skipped")
    if skipped == "limit":
        return "Not checked: monthly limit reached"
    return "Not checked" if skipped else c.get("hunter_result") or ""


def export_contacts_csv(contacts, ids=None, segment=None, hunter=False, scores=None):
    """The segment's People table as CSV: every contact, or those `ids` (the rows the export
    option picked). Stored results only: nothing is looked up. scores: each company's fit score
    by domain. hunter: the owner-only export, with a column saying what Hunter found or verified."""
    rows = [c for c in contacts if ids is None or c["id"] in ids]
    scores = scores or {}
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["Name", "Job title", "Company", "Domain", "Work email", "Email status", "LinkedIn",
                "Role fit (inferred)", "Company fit score", "Source", "Email source", "Relevance (inferred)",
                "Why relevant (inferred)", "Seniority (inferred)", "Department (inferred)", "Email provider",
                "Researched on", "Segment"]
               + (["Hunter check"] if hunter else []))
    for c in rows:
        score = scores.get(c["domain"])
        w.writerow([c["name"], c["title"], c["company"], c["domain"], c.get("email") or "", c["email_status"],
                    c.get("linkedin") or "", c["persona_fit"], "" if score is None else score,
                    c.get("source_url") or "", c.get("email_source_url") or "", c.get("relevance"),
                    c.get("reason"), c.get("seniority"), c.get("department") or "", c.get("email_provider") or "",
                    c.get("researched_on") or "", segment or ""]
                   + ([_hunter_check(c)] if hunter else []))
    return out.getvalue()

