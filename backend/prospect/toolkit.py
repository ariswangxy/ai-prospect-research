"""The research agent's tools: thin wrappers around the existing pipeline.

Each tool is a plain function run(ctx, args) -> dict, described to the model by a JSON
schema. Tools do the work and report facts; they never decide what to do next. The
policy (prospect/policy.py) has already approved the call when a tool runs.

    read_website        prospect.website            the seller's pages
    save_seller         state                       what the seller offers, with sources
    set_target          prospect.icp.build_icp      segment + weighted criteria
    discover_companies  discovery.search_companies + confirm_candidates
    research_companies  research.Researcher         scrape -> enrich (quotes checked) -> score
    find_contacts       contacts.ContactResearcher  team pages, web, persona ranking, emails
    query_results       tools.filter_prospects / explain_score

Results go into a run (the results table) so the existing views, exports and caches work
unchanged. A run belongs to one set of criteria: new criteria start a new run.
"""

import json
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from typing import Callable

from prospect import config
from prospect.contacts import company_name
from prospect.discovery import add_usage, confirm_candidates, same_org, search_companies
from prospect.enrichment import _normalize
from prospect.icp import ICP, build_icp
from prospect.research import TooManyCompanies, prepare_companies, run_view
from prospect.safety import check_public_url, domain_of, normalize_url
from prospect.scraper import PoliteFetcher, scrape_company
from prospect.state import remember
from prospect.tools import explain_score, filter_prospects
from prospect.website import company_named, owned_sites, page_texts, read_website, site_root


@dataclass
class ToolContext:
    store: object
    session: dict
    policy: object
    client: object                      # OpenAI client for the tools' own model calls
    researcher: object
    contacts: object
    emit: Callable = lambda text: None  # progress line shown in the chat
    fetcher_factory: Callable = PoliteFetcher
    url_check: Callable = check_public_url
    scrape: Callable = scrape_company
    resolve: Callable = None  # does a host exist (DNS); None: really look it up
    changed: set = field(default_factory=set)  # parts of the session a tool changed
    trace: list = field(default_factory=list)  # every tool call this turn: {tool, args, refused | error}
    checkpoint: Callable = lambda: None  # saves the session; called after every tool, so a cut-off turn keeps its work
    selected: list = field(default_factory=list)  # domains the user ticked in the table when sending this message


def _short(url):
    return normalize_url(url or "").split("://", 1)[-1].removeprefix("www.").rstrip("/")


def _nullable(schema):
    return {**schema, "type": [schema["type"], "null"]}


def _obj(properties):
    return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}


_S, _I = {"type": "string"}, {"type": "integer"}
_FITS = {"type": "array", "items": {"type": "string", "enum": ["High", "Medium", "Low", "Needs review"]}}

# ---------------------------------------------------------------------------
# read_website
# ---------------------------------------------------------------------------

def read_website_tool(ctx, args):
    url = args["url"]
    ctx.emit(f"Reading {_short(url)}")
    result = read_website(url, ctx.store, scrape=ctx.scrape, fetcher_factory=ctx.fetcher_factory,
                          resolve=ctx.resolve)
    remember(ctx.session, "pages_read", [p["url"] for p in result.get("pages", [])] +
             ([result["url"]] if result.get("text") else []))
    ctx.session.setdefault("owner_links", [])  # sessions saved before it existed
    remember(ctx.session, "owner_links", result.pop("owner_links", []))
    return result


# ---------------------------------------------------------------------------
# save_seller
# ---------------------------------------------------------------------------

# What a seller profile records about the company. Facts come from sources; opportunities
# are the agent's inferences and are kept apart, labelled as such.
CATEGORIES = {
    "offering": "a distinct product or service, by name",
    "capability": "what an offering can do",
    "use_case": "what customers use it for, as the source states",
    "business_model": "how it charges or sells: pricing, plans, licensing, channels",
    "value_proposition": "the benefit it claims over alternatives",
    "customer": "a named customer or a kind of customer it serves",
    "partner": "a named partner, reseller or integration",
    "market": "a country, region or language it serves",
}
MAX_FACTS = 40
MAX_OPPORTUNITIES = 8


def _same_source(url, seen):
    url = url.rstrip("/")
    return any(url == normalize_url(u).rstrip("/") for u in seen)


def save_seller(ctx, args):
    """Record or extend the seller's profile. A fact is kept only if its source was read or
    seen in a search this conversation; it is 'verified' when its quote is on a page that was
    read on the seller's own site (its website, or a same-name site one of its sites links or
    redirects to), and otherwise rests on a search result or another site's page. Opportunities
    are inferences, kept only when they build on a saved fact. Saving the same seller again adds
    to its profile."""
    read, seen = ctx.session["pages_read"], ctx.session["sources"]
    company = args["company"].strip()
    old = ctx.session.get("seller") or {}
    same = bool(old) and (company_named(company, [old.get("company", "")]) or
                          company_named(old.get("company", ""), [company]))
    facts = list(old.get("facts") or []) if same else []
    website = normalize_url(args.get("website") or "") or (old.get("website") if same else None)
    own = owned_sites(domain_of(website or ""), ctx.session.get("owner_links") or [])
    elsewhere = set()  # sites whose quotes checked out but that aren't shown to be the seller's
    known = {_normalize(f["text"]) for f in facts}
    added, rejected = 0, []
    for fact in args.get("facts") or []:
        text = (fact.get("text") or "").strip()
        src = normalize_url(fact.get("source_url") or "")
        from_page, from_search = _same_source(src, read), _same_source(src, seen)
        if not text:
            continue
        if not (from_page or from_search):
            rejected.append({"text": text, "reason": "Source not read or found in this conversation"})
            continue
        quote = _normalize(fact.get("quote") or "")
        on_page = bool(quote) and from_page and any(quote in _normalize(t) for t in page_texts(src, ctx.store))
        verified = on_page and site_root(domain_of(src)) in own
        if on_page and not verified:
            elsewhere.add(domain_of(src))
        category = fact.get("category") if fact.get("category") in CATEGORIES else "offering"
        entry = {"text": text, "category": category, "offering": (fact.get("offering") or "").strip() or None,
                 "source_url": src, "quote": fact.get("quote") if verified else None, "verified": verified,
                 "seen_on": "page" if from_page else "search"}
        if _normalize(text) in known:  # said again: keep the better-supported version
            facts = [entry if _normalize(f["text"]) == _normalize(text) and verified and not f["verified"] else f
                     for f in facts]
            continue
        if len(facts) >= MAX_FACTS:
            rejected.append({"text": text, "reason": f"The profile already has {MAX_FACTS} facts"})
            continue
        facts.append(entry)
        known.add(_normalize(text))
        added += 1
    if not facts:
        return {"error": "No fact had a source seen in this conversation. Read the website or search first.",
                "rejected": rejected}

    basis = {_normalize(f["text"]) for f in facts} | {_normalize(f["offering"]) for f in facts if f["offering"]}
    opportunities = list(old.get("opportunities") or []) if same else []
    for opp in args.get("opportunities") or []:
        application = (opp.get("application") or "").strip()
        based_on = [b.strip() for b in opp.get("based_on") or [] if b and b.strip()]
        grounded = [b for b in based_on if any(_normalize(b) in k or k in _normalize(b) for k in basis if k)]
        if not application:
            continue
        if not grounded:
            rejected.append({"opportunity": application,
                             "reason": "based_on must name saved facts or offerings it builds on"})
            continue
        if any(_normalize(o["application"]) == _normalize(application) for o in opportunities):
            continue
        opportunities.append({"application": application, "rationale": (opp.get("rationale") or "").strip(),
                              "based_on": grounded, "inferred": True})
    opportunities = opportunities[:MAX_OPPORTUNITIES]

    summary = (args.get("summary") or "").strip() or (old.get("summary") if same else "") or ""
    ctx.session["seller"] = {"company": company, "website": website, "summary": summary,
                             "facts": facts, "opportunities": opportunities}
    ctx.changed.add("seller")
    coverage = {c: sum(f["category"] == c for f in facts) for c in CATEGORIES}
    gaps = [c for c, n in coverage.items() if not n]
    out = {"saved": {"company": company, "facts": len(facts), "added": added,
                     "verified": sum(f["verified"] for f in facts), "opportunities": len(opportunities)},
           "offerings": sorted({f["offering"] or f["text"] for f in facts if f["category"] == "offering"})[:15],
           "coverage": coverage, "rejected": rejected}
    if elsewhere:
        out["not_verified"] = (f"Quotes from {', '.join(sorted(elsewhere))} are kept as unverified: nothing shows "
                               "it is the seller's own site" + ("" if website else " (no seller website given)")
                               + ". Only the seller's website, and same-name sites it links to, verify a quote.")
    if gaps:
        out["gaps"] = gaps
        out["next"] = ("Nothing saved yet about: " + ", ".join(gaps) + ". If site reads are left and a page "
                       "likely covers them (pricing, docs, customers, partners), read it and save again; "
                       "otherwise leave them unknown. Never fill a gap from memory.")
    return out


# ---------------------------------------------------------------------------
# set_target
# ---------------------------------------------------------------------------

def set_target(ctx, args):
    segment = args["segment"].strip()
    location = (args.get("location") or "").strip() or None
    summary = segment + (f" in {location}" if location and location.lower() not in segment.lower() else "")
    icp = build_icp(summary, [(c["label"], c.get("description") or "", c.get("weight") or 10)
                              for c in args.get("criteria") or []])
    target = {"segment": segment, "location": location, "exclude": (args.get("exclude") or "").strip() or None,
              "why": args.get("why") or ""}
    session = ctx.session
    if session.get("icp") != icp.model_dump() or session.get("target") != target:
        session["run_id"] = None  # new criteria: the next companies go into a new results table
    session["icp"], session["target"] = icp.model_dump(), target
    session["assumptions"] = [a for a in args.get("assumptions") or [] if a.strip()][:6]
    session["buyer_roles"] = _roles(args.get("buyer_roles"))
    ctx.changed.update({"target", "icp"})
    return {"icp": icp.model_dump(), "next": "discover_companies, or research_companies for websites the user gave"}


# ---------------------------------------------------------------------------
# The results table (a run)
# ---------------------------------------------------------------------------

def _run(ctx):
    """The current run, created for the current criteria when there is none."""
    session = ctx.session
    if session.get("run_id") and ctx.store.get_run(session["run_id"]):
        return session["run_id"]
    icp = ICP.model_validate(session["icp"])
    seller = session.get("seller") or {}
    prompt = (f"{seller['company']}: {seller.get('summary') or ''} " if seller.get("company") else "") + \
        f"Looking for {icp.summary}."
    run_id = ctx.store.create_run(prompt.strip(), icp, [], source="agent")
    ctx.store.set_run_state(run_id, "done")  # nothing to do until companies are added
    ctx.store.put_meta(f"run:{run_id}", {
        "mode": "agent", "plan": session.get("target"), "started_at": time.time(), "finished_at": None,
        "active_since": time.time(), "steps": [], "candidates": [], "sources": [], "error": None,
        "usage": {"planning": {}, "search": {}}})
    session["run_id"] = run_id
    session["runs"].append(run_id)
    ctx.changed.add("run")
    return run_id


def _session_domains(ctx):
    domains = set()
    for run_id in ctx.session["runs"]:
        run = ctx.store.get_run(run_id)
        domains |= {c["domain"] for c in (run or {}).get("companies", [])}
    return domains


# ---------------------------------------------------------------------------
# discover_companies
# ---------------------------------------------------------------------------

def discover_companies(ctx, args):
    session, target = ctx.session, ctx.session["target"]
    icp = ICP.model_validate(session["icp"])
    seller_site = domain_of(normalize_url((session.get("seller") or {}).get("website") or ""))
    count = max(1, min(args.get("count") or config.MAX_DISCOVERED_COMPANIES, config.MAX_DISCOVERED_COMPANIES,
                       ctx.policy.research_room()))
    plan = {"segment": icp.summary, "search_query": args.get("search_query") or icp.summary,
            "exclude": target.get("exclude"), "count": count, "exclude_domains": [seller_site] if seller_site else []}
    ctx.emit(f"Searching the web for {icp.summary}")
    # A second search call (when the first finds too few) only if the budget covers both.
    second = _affordable(ctx, config.RESERVE_PER_DISCOVERY_CALL_USD) >= 2
    candidates, sources, usage = search_companies(plan, icp.criteria, ctx.client, second=second)
    remember(session, "sources", sources)
    ctx.emit(f"Checking {len(candidates)} candidate websites")
    run_id = _run(ctx)
    companies, log, check_usage = confirm_candidates(
        candidates, plan, ctx.client, ctx.fetcher_factory, ctx.url_check, skip_domains=_session_domains(ctx),
        on_result=lambda e: e["result"] == "Verified" and ctx.emit(f"Confirmed {_short(e['website'])}"))
    usage = add_usage(dict(usage), check_usage)
    ctx.policy.record(usage)  # stored with the run below, which the daily cap reads
    meta = ctx.store.get_meta(f"run:{run_id}")
    meta["candidates"] += log
    meta["sources"] = (meta["sources"] + [s for s in sources if s not in meta["sources"]])[:40]
    meta["usage"]["search"] = add_usage(dict(meta["usage"].get("search") or {}), usage)
    ctx.store.put_meta(f"run:{run_id}", meta)
    ctx.policy.found = len(companies)
    if companies:
        ctx.store.add_companies(run_id, companies)
        ctx.changed.add("run")
    return {
        "found": [{"name": c["discovery"]["name"], "domain": c["domain"], "why": c["discovery"]["why"],
                   "found_on": c["discovery"]["found_on"]} for c in companies],
        "rejected": [{"name": e["name"], "website": e["website"], "reason": e["result"]}
                     for e in log if e["result"] != "Verified"],
        "next": "research_companies to qualify them" if companies else
                "Nothing checked out: try a different search_query once, or tell the user.",
    }


# ---------------------------------------------------------------------------
# research_companies
# ---------------------------------------------------------------------------

def research_companies(ctx, args):
    session = ctx.session
    icp = ICP.model_validate(session["icp"])
    run_id = _run(ctx)
    room = ctx.policy.research_room()
    websites = [w for w in args.get("websites") or [] if w.strip()]
    if websites:
        try:
            given = prepare_companies(websites, url_check=ctx.url_check)
        except (TooManyCompanies, ValueError) as exc:
            return {"error": str(exc)}
        have = {c["domain"] for c in ctx.store.get_run(run_id)["companies"]}
        fresh = [c for c in given if not any(same_org(c["domain"], d) for d in have)]
        if fresh:
            ctx.store.add_companies(run_id, fresh)
            ctx.changed.add("run")
    run = ctx.store.get_run(run_id)
    queued = [c for c in run["companies"] if c["status"] == "queued"][:min(
        room, _affordable(ctx, config.RESERVE_PER_RESEARCHED_USD))]
    if not queued:
        return {"error": "Nothing new to research: give websites, or discover companies first."}

    meta = ctx.store.get_meta(f"run:{run_id}")
    ctx.store.put_meta(f"run:{run_id}", {**meta, "active_since": time.time(), "finished_at": None})
    ctx.store.set_run_state(run_id, "running")
    before = (run.get("usage") or {}).get("cost_usd", 0)
    ctx.emit(f"Researching {len(queued)} {'company' if len(queued) == 1 else 'companies'}")
    try:
        with ThreadPoolExecutor(max_workers=config.PARALLEL_COMPANIES) as pool:
            jobs = {pool.submit(ctx.researcher._research_one, run_id, c, icp, ctx.client): c for c in queued}
            for job in as_completed(jobs):
                job.result()
                ctx.emit(f"Researched {jobs[job]['domain']}")
    finally:
        ctx.store.set_run_state(run_id, "done")
        meta = ctx.store.get_meta(f"run:{run_id}")
        ctx.store.put_meta(f"run:{run_id}", {**meta, "finished_at": time.time()})
    ctx.policy.researched(len(queued))
    run = ctx.store.get_run(run_id)
    ctx.policy.record({"cost_usd": round((run.get("usage") or {}).get("cost_usd", 0) - before, 6)})
    ctx.changed.add("run")
    view = run_view(run, ctx.store)
    done = {c["domain"] for c in queued}
    return {"results": [_result(c) for c in view["companies"] if c["domain"] in done],
            "table": view["summary"]}


def _result(c):
    """What the agent may say about one company: score, fit and the quoted evidence."""
    if c.get("status") == "failed":
        return {"domain": c["domain"], "status": "failed", "error": c.get("error")}
    confirmed = [{"criterion": b["label"], "quote": b["quote"], "source_url": b["source_url"]}
                 for b in c.get("breakdown", []) if b["status"] == "confirmed"]
    return {"name": c.get("name"), "domain": c["domain"], "fit": c["fit"], "score": c["score"],
            "coverage": c.get("coverage"), "confirmed": confirmed[:4],
            "not_found": [b["label"] for b in c.get("breakdown", []) if b["status"] == "unknown"],
            "ruled_out": [b["label"] for b in c.get("breakdown", []) if b["status"] == "rejected"],
            "industry": (c.get("profile") or {}).get("industry")}


# ---------------------------------------------------------------------------
# find_contacts
# ---------------------------------------------------------------------------

def _roles(values):
    return [r.strip()[:60] for r in values or [] if r and r.strip()][:5]


def _fold(text):
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


def contact_companies(ctx, view, args):
    """(domains, how they were chosen). The companies the user named win, then the ones
    ticked in the table, then fit (High by default, Medium when there's no High)."""
    done = [c for c in view["companies"] if c["status"] == "done"]
    named = [n for n in args.get("companies") or [] if n and n.strip()]
    if named:
        picked = [c for c in done if any(
            same_org(c["domain"], domain_of(normalize_url(n))) if "." in n and " " not in n.strip()
            else _fold(n) and (_fold(n) in _fold(c.get("name")) or _fold(c.get("name")) in _fold(n))
            for n in named)]
        return [c["domain"] for c in picked], "named"
    if args.get("fit"):
        return [c["domain"] for c in done if c["fit"] in args["fit"]], "fit " + ", ".join(args["fit"])
    if ctx.selected:
        return [c["domain"] for c in done if c["domain"] in set(ctx.selected)], "selected in the table"
    high = [c["domain"] for c in done if c["fit"] == "High"]
    return (high, "fit High") if high else ([c["domain"] for c in done if c["fit"] == "Medium"], "fit Medium")


_CONTACT_STEPS = {"discovering": "Reading {name}’s team pages", "enriching": "Checking profiles at {name}",
                  "no_people": "{name} lists no team publicly", "failed": "Couldn’t read {name}’s website"}


def _follow_job(ctx, run_id, work):
    """Run a contact job here, reporting each company's real progress as it happens."""
    def on_status(domain, status):
        name = ((ctx.store.get_contact_job(run_id) or {}).get("companies", {}).get(domain) or {}).get("name") or domain
        if status == "done":
            n = sum(x["domain"] == domain for x in ctx.store.contacts(run_id))
            ctx.emit(f"{n} {'contact' if n == 1 else 'contacts'} at {name}" if n else f"No one matching at {name}")
        elif status in _CONTACT_STEPS:
            ctx.emit(_CONTACT_STEPS[status].format(name=name))

    listeners = getattr(ctx.contacts, "listeners", None)
    if listeners is not None:
        listeners[run_id] = on_status
    try:
        work()
    finally:
        if listeners is not None:
            listeners.pop(run_id, None)


def find_contacts(ctx, args):
    run_id = ctx.session["run_id"]
    view = run_view(ctx.store.get_run(run_id), ctx.store)
    domains, chosen = contact_companies(ctx, view, args)
    if not domains:
        return {"error": f"No researched companies match ({chosen}). Name companies from the results table, "
                         "or research some first."}
    domains = domains[: min(config.AGENT_MAX_CONTACT_COMPANIES,
                            _affordable(ctx, config.RESERVE_PER_CONTACT_COMPANY_USD))]
    if not domains:
        return {"error": "Not enough of this message's budget is left to search for contacts."}
    roles = _roles(args.get("roles")) or ctx.session.get("buyer_roles") or []
    if not roles:
        return {"error": "Name the roles to look for."}
    previous = ctx.store.get_contact_job(run_id)
    if previous and previous.get("state") == "running":
        return {"error": "Already finding contacts for these results."}
    ctx.emit(f"Finding {', '.join(roles)} at {len(domains)} {'company' if len(domains) == 1 else 'companies'}")
    job, work = ctx.contacts.begin(view, ", ".join(roles), domains, search_web=True)
    _follow_job(ctx, run_id, work)
    job = ctx.store.get_contact_job(run_id)
    u = job["usage"]
    ctx.policy.record({"calls": u.get("ai_calls", 0), "web_searches": u.get("web_searches", 0),
                       "cost_usd": round(u.get("cost_usd", 0) + u.get("email_cost_usd", 0), 6)})
    ctx.changed.add("run")
    contacts = [c for c in run_view(ctx.store.get_run(run_id), ctx.store)["contacts"] if c["domain"] in domains]
    counts = {s: sum(c.get("email_status") == s for c in contacts) for s in ("Verified", "Published", "Unavailable")}
    return {"companies": [company_name(c) for c in view["companies"] if c["domain"] in domains],
            "chosen_by": chosen, "roles": roles,
            "contacts": [{"company": c["company"], "name": c["name"], "title": c["title"],
                          "fit": c.get("persona_fit"), "email": c.get("email"), "email_status": c.get("email_status"),
                          "linkedin": c.get("linkedin"), "source_url": c.get("source_url")} for c in contacts][:30],
            "email_status_counts": counts,
            "summary": job.get("summary"),
            "note": "Published: the address is shown on a public page. Verified: confirmed by a verification "
                    "service" + ("" if job.get("verifier") else " (none is set up, so none are verified)") +
                    ". Unavailable: no public address, and none is guessed. Mention only these addresses."}


# ---------------------------------------------------------------------------
# query_results
# ---------------------------------------------------------------------------

def query_results(ctx, args):
    view = run_view(ctx.store.get_run(ctx.session["run_id"]), ctx.store)
    if args.get("company"):
        return explain_score(view["companies"], args["company"])
    return filter_prospects(view["companies"], fit=args.get("fit") or None, min_score=args.get("min_score"))


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------

TOOLS = {
    "read_website": (read_website_tool,
        "Read a website: a domain gives its main pages and a list of its other pages, a page URL gives that "
        "page. Only for the seller's own site or a site the user wrote.",
        _obj({"url": {**_S, "description": "Domain or page URL"}})),
    "save_seller": (save_seller,
        "Record what the seller (the company the user sells for) is and sells, from pages you read or search "
        "results you saw in this conversation: every distinct product or service, not only the one its "
        "headline or a news story stresses. Each fact cites its source; quote the page when you can. "
        "opportunities are your own inferences, kept apart from facts. Calling it again for the same seller "
        "adds to the profile.",
        _obj({"company": {**_S, "description": "The seller's name as the user gave it"},
              "website": _nullable({**_S, "description": "The seller's own domain. Quotes are verified only "
                                                    "on it and on same-name sites it links or redirects to"}),
              "summary": {**_S, "description": "What it offers across all its products and how it makes money, "
                                              "one or two sentences. Facts only: no target market of your own"},
              "facts": {"type": "array", "items": _obj({
                  "category": {"type": "string", "enum": list(CATEGORIES),
                               "description": "; ".join(f"{k}: {v}" for k, v in CATEGORIES.items())},
                  "text": {**_S, "description": "One fact, as the source states it"},
                  "offering": _nullable({**_S, "description": "The product or service it is about, if one"}),
                  "source_url": {**_S, "description": "The page or search result it comes from"},
                  "quote": _nullable({**_S, "description": "Exact words from that page, if it was read"})})},
              "opportunities": {"type": "array", "items": _obj({
                  "application": {**_S, "description": "A kind of commercial use or buyer the offerings could "
                                                      "serve (your inference)"},
                  "rationale": {**_S, "description": "Why, from the facts"},
                  "based_on": {"type": "array", "items": _S,
                               "description": "The saved offerings or facts it builds on, by name or text"}})}})),
    "set_target": (set_target,
        "Choose whom to look for: one concrete kind of organisation, and 2-6 weighted criteria that its own "
        "website can confirm. Replaces the current target; new criteria start a new results table.",
        _obj({"seller": _nullable({**_S, "description": "The company the user sells for or works at, if they "
                                                      "named one ('for X', 'at X', 'X.com'); null only if they "
                                                      "just described what they sell"}),
              "segment": {**_S, "description": "One kind of organisation, findable by web search, with what "
                                              "makes it need the offering"},
              "location": _nullable({**_S, "description": "Only if the user gave one"}),
              "exclude": _nullable({**_S, "description": "Kinds that look similar but aren't buyers, "
                                                       "e.g. the seller's competitors"}),
              "why": {**_S, "description": "Why they'd buy: your inference, from the seller's facts"},
              "criteria": {"type": "array", "items": _obj({
                  "label": {**_S, "description": "2-5 words"},
                  "description": {**_S, "description": "What the company's own website must plainly state to "
                                                       "confirm it: a product, service, customer type, technology "
                                                       "or place. Never a vague quality like innovation or growth"},
                  "weight": {**_I, "description": "Relative importance, 5-60"}})},
              "assumptions": {"type": "array", "items": _S,
                              "description": "What you assumed instead of asking"},
              "buyer_roles": {"type": "array", "items": _S,
                              "description": "2-4 job titles at such an organisation who would decide on or "
                                             "champion buying the seller's offering, most likely first"}})),
    "discover_companies": (discover_companies,
        "Find real organisations matching the current target on the web and confirm their official websites. "
        "Adds them to the results table, unresearched.",
        _obj({"search_query": {**_S, "description": "A web search that finds such organisations"},
              "count": _nullable({**_I, "description": f"How many, up to {config.MAX_DISCOVERED_COMPANIES}"})})),
    "research_companies": (research_companies,
        "Research and score companies against the current criteria, with quotes from their websites. "
        "websites: sites the user gave; leave empty to research the companies discover_companies found.",
        _obj({"websites": {"type": "array", "items": _S}})),
    "find_contacts": (find_contacts,
        "Find people at researched companies, from their own sites and public web pages: name, title, "
        "LinkedIn and work email when published (never guessed). Only when the user asked for people or "
        "contacts. Companies: those named, else the ones the user ticked in the table, else by fit (High).",
        _obj({"roles": {"type": "array", "items": _S,
                        "description": "Job titles the user asked for; empty for the recommended buyer roles"},
              "companies": _nullable({"type": "array", "items": _S,
                                      "description": "Names or domains from the results table, if the user named some"}),
              "fit": _nullable({**_FITS, "description": "Only if the user asked by fit"}),
              "requested_by_user": {**_S, "description": "The user's own words asking for contacts"}})),
    "query_results": (query_results,
        "Look at the results table: filter by fit or score, or explain one company's score.",
        _obj({"fit": _nullable(_FITS), "min_score": _nullable(_I),
              "company": _nullable({**_S, "description": "Name or domain to explain"})})),
}


def specs(only=None):
    """Function tool definitions for the Responses API (only: a set of tool names)."""
    return [{"type": "function", "name": name, "description": desc, "parameters": params, "strict": True}
            for name, (_, desc, params) in TOOLS.items() if only is None or name in only]


def _affordable(ctx, per_item):
    """How many items (companies) the turn's remaining budget covers at their worst-case cost."""
    room = getattr(ctx.policy, "room_usd", None)
    return int(room() // per_item) if room else 10 ** 6


def run_tool(ctx, name, args):
    """Run an approved tool. Errors come back as {"error": ...}, never as exceptions."""
    try:
        return TOOLS[name][0](ctx, args)
    except Exception as exc:
        from prospect.access import describe_error
        return {"error": describe_error(exc)}


def dumps(result, limit=12000):
    """Tool output for the model, trimmed so one big page can't flood the context."""
    text = json.dumps(result, ensure_ascii=False, default=str)
    return text if len(text) <= limit else text[:limit] + "…(truncated)"
