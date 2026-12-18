"""The research agent's tools: thin wrappers around the existing pipeline.

Each tool is a plain function run(ctx, args) -> dict, described to the model by a JSON
schema. Tools do the work and report facts; they never decide what to do next. The
policy (prospect/policy.py) has already approved the call when a tool runs.

    read_website        prospect.website            the seller's pages
    save_seller         state                       what the seller offers, with sources
    set_target          prospect.icp.build_icp      1-3 distinct segments, each with weighted criteria
    discover_companies  discovery.search_companies + confirm_candidates, then research (one call)
    research_companies  research.Researcher         scrape -> enrich (quotes checked) -> score
    find_contacts       contacts.ContactResearcher  team pages, web, persona ranking, emails
    query_results       tools.filter_prospects / explain_score
    set_aside_evidence  a confirmed or rejected answer the agent finds unconvincing becomes
                        unknown (kept, labelled as set aside): it can only lower certainty

Results go into a run (the results table) so the existing views, exports and caches work
unchanged. A run belongs to one set of criteria: new criteria start a new run. Each customer
segment has its own criteria and so its own run; discover_companies and research_companies
work on the segment they name (state.use_segment), the first one by default.
"""

import json
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from typing import Callable

from prospect import config
from prospect import seller_cache
from prospect.contacts import company_name
from prospect.discovery import SPARE, add_usage, confirm_candidates, funnel, same_org, search_companies
from prospect.enrichment import _normalize
from prospect.evidence import verified_key
from prospect.icp import ICP, build_icp
from prospect.research import TooManyCompanies, prepare_companies, run_view
from prospect.safety import check_public_url, domain_of, normalize_url
from prospect.scraper import PoliteFetcher, scrape_company
from prospect.state import SEGMENT_KEYS, find_segment, remember, sync_segment, use_segment
from prospect.telemetry import CallLog, Traced
from prospect.tools import explain_score, filter_prospects, find_company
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
    calls: CallLog = field(default_factory=CallLog)  # every model and tool call this turn (prospect/telemetry.py)
    publish: Callable = lambda: None  # sends the session's state (seller, segments, criteria) to the browser now
    outcome: dict = field(default_factory=dict)  # how the turn ended, when its reply wasn't the model's (run_turn)


def traced(ctx, client):
    """A client recorded as part of the tool call ctx serves (see run_turn)."""
    return Traced(client, ctx.calls, tool=getattr(ctx.client, "tool", None), call_id=getattr(ctx.client, "call_id", None))


def _short(url):
    return normalize_url(url or "").split("://", 1)[-1].removeprefix("www.").rstrip("/")


def _nullable(schema):
    return {**schema, "type": [schema["type"], "null"]}


def _obj(properties):
    return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}


_S, _I = {"type": "string"}, {"type": "integer"}

# One customer segment, as set_target takes it (for the first segment and each other one).
_SEGMENT = {
    "segment": {**_S, "description": "One kind of organisation, findable by web search, with what makes it "
                                    "need the offering. Never two industries joined ('banks and insurers')"},
    "offering": _nullable({**_S, "description": "The seller's offering this segment would buy, as saved with "
                                               "save_seller. Required with several segments, and different "
                                               "for each"}),
    "need": _nullable({**_S, "description": "The need or problem that offering meets for them"}),
    "exclude": _nullable({**_S, "description": "Kinds that look similar but aren't buyers, e.g. the seller's "
                                              "competitors"}),
    "why": {**_S, "description": "Why they'd buy: your inference, from the seller's facts"},
    "criteria": {"type": "array", "items": _obj({
        "label": {**_S, "description": "2-5 words. Never the segment itself ('Smartphone maker' for smartphone "
                                      "makers): every organisation found would meet it"},
        "description": {**_S, "description": "What the company's own website must plainly state to confirm it: "
                                            "a product, service, customer type, technology or place. Never a "
                                            "vague quality like innovation or growth"},
        "weight": {**_I, "description": "Relative importance, 5-40 (no criterion gets more than 40%)"},
        "required": {"type": "boolean", "description": "True if an organisation can't be a buyer without it "
                                                       "(1 or 2 per segment). False for a signal that makes it a "
                                                       "better prospect"},
        "basis": {"type": "string", "enum": ["need", "fit"],
                  "description": "need: shows it has the problem the offering solves (volume, pain, demand). "
                                 "fit: shows it can buy and use the offering (its kind, size, technology, channel)"}})},
    "buyer_roles": {"type": "array", "items": _S,
                    "description": "2-4 job titles at such an organisation who would decide on or champion "
                                   "buying the seller's offering, most likely first"},
}
_SEGMENT_NAME = _nullable({**_S, "description": "Which segment from set_target to work on, by its name; null "
                                               "for the one in use (the first, unless another was named)"})
_FITS = {"type": "array", "items": {"type": "string", "enum": ["High", "Medium", "Low", "Needs review"]}}

# ---------------------------------------------------------------------------
# read_website
# ---------------------------------------------------------------------------

def read_website_tool(ctx, args):
    url = args["url"]
    ctx.emit(f"Reading {_short(url)}")
    result = read_website(url, ctx.store, scrape=ctx.scrape, fetcher_factory=ctx.fetcher_factory,
                          resolve=ctx.resolve)
    with _SESSION_WRITE:  # reads of different sites may run at once
        remember(ctx.session, "pages_read", [p["url"] for p in result.get("pages", [])] +
                 ([result["url"]] if result.get("text") else []))
        ctx.session.setdefault("owner_links", [])  # sessions saved before it existed
        remember(ctx.session, "owner_links", result.pop("owner_links", []))
    return result


_SESSION_WRITE = threading.Lock()

# Tools that only read (or write their own keys under _SESSION_WRITE), so the calls of one model
# response may run at once. concurrency_key: calls with the same key still run one after another
# (two reads of one site keep its one-request-at-a-time politeness).
CONCURRENT = {"read_website", "query_results"}


def concurrency_key(name, args):
    if name == "read_website":
        return "site:" + (site_root(domain_of(normalize_url(args.get("url") or ""))) or "")
    return None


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
                             "facts": facts, "opportunities": opportunities,
                             **({"cached_at": old["cached_at"]} if same and old.get("cached_at") else {})}
    ctx.changed.add("seller")
    ctx.emit(f"Profiled {company}: {len(facts)} {'fact' if len(facts) == 1 else 'facts'} from its sources")
    ctx.calls.mark("seller_saved")
    ctx.publish()
    seller_cache.put(ctx.store, ctx.session["seller"])  # its verified facts only, for later sessions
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

MAX_SEGMENTS = 3
MIN_CRITERIA, MAX_CRITERIA, MAX_REQUIRED = 3, 5, 2
_FILLER = {"a", "an", "the", "and", "or", "of", "for", "in", "on", "with", "to", "that", "who", "which", "their",
           "its", "by", "at", "as", "is", "are", "be", "has", "have"}


def _stem(word):
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def _kind_words(text):
    return {_stem(w) for w in re.findall(r"[a-z0-9]+", (text or "").lower()) if w not in _FILLER}


def restates(label, segment):
    """The criterion only names what the segment already is ('Smartphone maker' for 'smartphone
    makers'): every organisation found meets it, so it ranks nothing."""
    words = _kind_words(label)
    return bool(words) and words <= _kind_words(segment)


def seller_offerings(seller):
    """The offerings the seller profile names: offering facts, and the products facts are about."""
    facts = (seller or {}).get("facts") or []
    names = [f.get("offering") or f["text"] for f in facts if f.get("category") == "offering"]
    names += [f["offering"] for f in facts if f.get("offering")]
    return list(dict.fromkeys(n.strip() for n in names if n and n.strip()))


def _offered(offering, seller):
    o = _normalize(offering)
    return any(o in _normalize(n) or _normalize(n) in o for n in seller_offerings(seller))


def _segment_problems(drafts, seller):
    """Why these segments can't be used, or []: criteria that restate the segment, offerings the
    seller doesn't have, and segments that are the same kind or buy the same offering."""
    problems, offerings = [], seller_offerings(seller)
    for d in drafts:
        name, offering = (d.get("segment") or "").strip(), (d.get("offering") or "").strip()
        if not name:
            problems.append("Every segment needs one kind of organisation.")
            continue
        criteria = [c for c in d.get("criteria") or [] if (c.get("label") or "").strip()]
        if not MIN_CRITERIA <= len(criteria) <= MAX_CRITERIA:
            problems.append(f"'{name}' needs {MIN_CRITERIA} to {MAX_CRITERIA} criteria (it has {len(criteria)}).")
        # A required criterion may confirm the kind itself: discovery can find look-alikes (a
        # broker-dealer among independent advisers). As a signal it would only add points to all.
        same = [c.get("label") for c in criteria if restates(c.get("label"), name) and not c.get("required")]
        if same:
            problems.append(f"{', '.join(same)} only restate{'s' if len(same) == 1 else ''} '{name}': every "
                            "organisation found would meet it. Use what sets the best of them apart that their "
                            "website states (a product, service, customer type or technology), or mark it "
                            "required if it is the gate that look-alikes fail.")
        required = [c for c in criteria if c.get("required")]
        if criteria and not 1 <= len(required) <= MAX_REQUIRED:
            problems.append(f"'{name}': mark 1 to {MAX_REQUIRED} criteria required, the ones an organisation can't "
                            f"be a buyer without (it has {len(required)}).")
        if criteria and not any(c.get("basis") == "need" for c in criteria):
            problems.append(f"'{name}': no criterion shows the need for the offering. Add one with basis 'need': "
                            "evidence on their website that they have the problem it solves.")
        if offering and offerings and not _offered(offering, seller):
            problems.append(f"'{offering}' isn't among the seller's saved offerings ({'; '.join(offerings[:12])}). "
                            f"Name the one '{name}' would buy.")
    if len(drafts) > 1:
        if not all((d.get("offering") or "").strip() for d in drafts):
            problems.append("With several segments, each names the seller's offering it would buy.")
        for i, a in enumerate(drafts):
            for b in drafts[i + 1:]:
                na, nb = (a.get("segment") or "").strip(), (b.get("segment") or "").strip()
                ka, kb = _kind_words(na), _kind_words(nb)
                if ka and kb and (ka <= kb or kb <= ka):
                    problems.append(f"'{na}' and '{nb}' are the same kind of organisation: make it one segment.")
                oa, ob = _normalize(a.get("offering")), _normalize(b.get("offering"))
                if oa and ob and (oa in ob or ob in oa):
                    problems.append(f"'{na}' and '{nb}' would buy the same offering ({a['offering']}): segments "
                                    "must differ in what they buy. Keep one, or choose another offering.")
    return list(dict.fromkeys(problems))


def set_target(ctx, args):
    """One to three customer segments, each with its own criteria and (once searched) its own
    results table. The first is the one in use. Replaces the current segments; a segment set
    again with the same criteria keeps its table."""
    session = ctx.session
    if seller_cache.take_offer(session, (args.get("seller") or "").strip()):
        ctx.changed.add("seller")
        ctx.emit(f"Using the saved profile of {session['seller']['company']}")
    drafts = [args] + [d for d in args.get("other_segments") or [] if isinstance(d, dict)][:MAX_SEGMENTS - 1]
    if problems := _segment_problems(drafts, session.get("seller")):
        return {"error": " ".join(problems)}
    location = (args.get("location") or "").strip() or None
    sync_segment(session)
    before = session.get("segments") or ([{k: session.get(k) for k in SEGMENT_KEYS}] if session.get("target") else [])
    old = {_fold(b["target"]["segment"]): b for b in before if b.get("target")}
    segments = []
    for d in drafts:
        name = d["segment"].strip()
        summary = name + (f" in {location}" if location and location.lower() not in name.lower() else "")
        icp = build_icp(summary, [(c["label"], c.get("description") or "", c.get("weight") or 10,
                                   bool(c.get("required")), c.get("basis"))
                                  for c in d.get("criteria") or []]).model_dump()
        target = {"segment": name, "offering": (d.get("offering") or "").strip() or None,
                  "need": (d.get("need") or "").strip() or None, "location": location,
                  "exclude": (d.get("exclude") or args.get("exclude") or "").strip() or None, "why": d.get("why") or ""}
        prev = old.get(_fold(name))
        same = bool(prev) and prev.get("icp") == icp and prev.get("target") == target
        segments.append({"target": target, "icp": icp, "run_id": prev.get("run_id") if same else None,
                         "buyer_roles": _roles(d.get("buyer_roles"))})  # new criteria: a new results table
    session["segments"], session["segment"] = segments, 0
    session.update({k: segments[0][k] for k in SEGMENT_KEYS})
    session["assumptions"] = [a for a in args.get("assumptions") or [] if a.strip()][:6]
    ctx.changed.update({"target", "icp"})
    ctx.emit(f"Chose {len(segments)} customer segments, starting with {segments[0]['target']['segment']}"
             if len(segments) > 1 else f"Looking for {segments[0]['target']['segment']}")
    ctx.calls.mark("criteria_ready")
    ctx.publish()  # the segments and criteria show while the search runs
    out = {"icp": segments[0]["icp"],
           "next": "discover_companies, or research_companies for websites the user gave"}
    if len(segments) > 1:
        out["other_segments"] = [{"segment": g["target"]["segment"], "offering": g["target"]["offering"],
                                  "criteria": [c["label"] for c in g["icp"]["criteria"]]} for g in segments[1:]]
        out["next"] += (". That works on the first segment; pass segment to discover_companies for another one, "
                        "if this message's budget allows, or offer it in the reply.")
    return out


def _use_segment(ctx, args):
    """Work on the segment args names (the one in use when none is named)."""
    name = (args.get("segment") or "").strip()
    i = find_segment(ctx.session, name) if name else None
    if i is not None and i != ctx.session.get("segment"):
        use_segment(ctx.session, i)
        ctx.emit(f"Switching to {ctx.session['target']['segment']}")
        ctx.changed.update({"target", "icp", "run"})
        ctx.publish()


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
    sync_segment(session)  # the segment in use owns this table
    ctx.changed.add("run")
    ctx.publish()  # its tab shows it as searched from now on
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

def shortfall(requested, count, found, retried, refused):
    """Why a discovery ended with fewer companies than asked for, in words for the user; None if
    it didn't. Every reason is a limit or an outcome, never a guess."""
    if found >= requested:
        return None
    if count < requested and found >= count:
        if count < config.MAX_DISCOVERED_COMPANIES:
            return f"this message's research limit left room for {count}"
        return f"one search finds at most {config.MAX_DISCOVERED_COMPANIES} companies"
    if retried:
        return "two searches found no more companies whose websites checked out"
    if refused:
        return f"a second search didn't run: {refused}"
    return "the search found no more companies whose websites checked out"


def discover_companies(ctx, args):
    """Find, confirm and research up to `count` companies for a segment. The first search's
    companies go into the table and are researched straight away; if fewer than `count` checked
    out, a second search (other terms, skipping everything already tried) runs alongside that
    research, within the turn's discoveries, budget and time, and what it confirms is researched
    next. Never more than the evidence and the budget allow: fewer is a valid answer."""
    _use_segment(ctx, args)
    session, target = ctx.session, ctx.session["target"]
    icp = ICP.model_validate(session["icp"])
    seller_site = domain_of(normalize_url((session.get("seller") or {}).get("website") or ""))
    requested = max(1, args.get("count") or config.MAX_DISCOVERED_COMPANIES)
    count = max(1, min(requested, config.MAX_DISCOVERED_COMPANIES, ctx.policy.research_room()))
    plan = {"segment": icp.summary, "search_query": args.get("search_query") or icp.summary,
            "exclude": target.get("exclude"), "count": count, "exclude_domains": [seller_site] if seller_site else []}
    ctx.emit(f"Searching the web for {icp.summary}")
    run_id = _run(ctx)
    ctx.calls.mark("search_started")
    candidates, sources, usage = search_companies(plan, icp.criteria, ctx.client, second=False)
    ctx.calls.mark("candidates_found")
    companies, log, usage = _confirm(ctx, plan, candidates, usage, _session_domains(ctx))
    ctx.policy.record(usage)  # before deciding on a retry, which needs what's left
    _store_found(ctx, run_id, companies, log, sources, usage)

    retried, results, batches = False, [], []
    with ThreadPoolExecutor(max_workers=2) as background:
        # The first companies are researched while the second search runs: the table fills meanwhile.
        first = _queue_research(ctx, run_id)  # its budget is held now, so the retry sees what's left
        if first:
            batches.append(background.submit(_run_research, ctx, run_id, icp, *first))
        if len(companies) < count and ctx.policy.retry_discovery():
            retried = True
            ctx.emit(f"{len(companies)} checked out: searching again with other terms")
            again = {**plan, "retry": True, "count": count - len(companies)}
            tried = {domain_of(normalize_url(c.get("official_website") or "")) for c in candidates}
            ctx.policy.searching += 1  # follow-ups leave its cost alone
            try:
                more, more_sources, more_usage = search_companies(again, icp.criteria, ctx.client, second=False,
                                                                  exclude=[c["name"] for c in candidates])
            finally:
                ctx.policy.searching -= 1
            more = [c for c in more if domain_of(normalize_url(c.get("official_website") or "")) not in tried]
            found, more_log, more_usage = _confirm(ctx, again, more, more_usage,
                                                   [*_session_domains(ctx), *(c["domain"] for c in companies)])
            ctx.policy.record(more_usage)
            _store_found(ctx, run_id, found, more_log, more_sources, more_usage)
            companies, log, sources = companies + found, log + more_log, sources + [
                x for x in more_sources if x not in sources]
            # Its companies start now, alongside the first ones: a slow site there doesn't hold them.
            if second := _queue_research(ctx, run_id):
                batches.append(background.submit(_run_research, ctx, run_id, icp, *second))
        for batch in batches:
            results += batch.result()["results"]
    later = _queue_research(ctx, run_id)
    if later:
        results += _run_research(ctx, run_id, icp, *later)["results"]
    remember(session, "sources", sources)
    ctx.policy.found = len(companies)

    out = {
        "found": [{"name": c["discovery"]["name"], "domain": c["domain"], "why": c["discovery"]["why"],
                   "found_on": c["discovery"]["found_on"]} for c in companies],
        "rejected": [{"name": e["name"], "website": e["website"], "reason": e["result"]}
                     for e in log if e["result"] not in ("Verified", SPARE)],
    }
    steps = funnel(log)
    steps.update(asked=count, discovery_passes=2 if retried else 1, researched=len(results),
                 qualified=sum(r.get("fit") in QUALIFIED for r in results))
    short = shortfall(requested, count, len(companies), retried, ctx.policy.retry_refused)
    if short:
        steps["short_reason"] = short
        out["short_reason"] = short
        ctx.emit(f"Stopped at {len(companies)} of {requested}: {short}")
    out["funnel"] = steps
    _edit_meta(ctx, run_id, lambda m: m.update(funnel=m.get("funnel", []) + [steps]))
    ctx.calls.note("discovery", {"segment": icp.summary, **steps})
    if results:
        view = run_view(ctx.store.get_run(run_id), ctx.store)
        out.update(results=results, table=view["summary"], next="Reply with these results." if len(companies) >= count
                   else (f"{len(companies)} of the {requested} asked for checked out: report them, say why "
                         "there are fewer (short_reason) and why the others were rejected (see rejected). "
                         "Never add companies that weren't confirmed."))
        if len(results) < len(companies):
            out["not_researched"] = (f"{len(companies) - len(results)} confirmed companies weren't researched: "
                                     "this message's research budget ran out. Offer to continue.")
    else:
        out["next"] = ("Nothing checked out: try a different search_query once, or tell the user." if not companies
                       else "No budget left to research them this message: say so, and offer to continue.")
    return out


QUALIFIED = ("High", "Medium")
_META = threading.Lock()  # a run's meta is read, changed and written back from more than one thread


def _edit_meta(ctx, run_id, change):
    with _META:
        meta = ctx.store.get_meta(f"run:{run_id}")
        change(meta)
        ctx.store.put_meta(f"run:{run_id}", meta)


def _store_found(ctx, run_id, companies, log, sources, usage):
    """Put confirmed companies in the table (it shows them at once) and keep the search's log."""
    def change(meta):
        meta["candidates"] += log
        meta["sources"] = (meta["sources"] + [s for s in sources if s not in meta["sources"]])[:40]
        meta["usage"]["search"] = add_usage(dict(meta["usage"].get("search") or {}), usage)
    _edit_meta(ctx, run_id, change)  # the usage is stored with the run, which the daily cap reads
    for c in companies:  # the homepage verification read: research starts from it, not a second fetch
        if home := c.pop("homepage", None):
            ctx.store.put_scrape(verified_key(c["domain"]), home)
    if companies:
        ctx.store.add_companies(run_id, companies)
        for c in companies:
            ctx.calls.company(c["domain"], "visible")
        ctx.changed.add("run")


def _confirm(ctx, plan, candidates, usage, skip):
    """Check candidates' websites (confirm_candidates), adding the checks' cost to usage."""
    ctx.emit(f"Checking {len(candidates)} candidate websites")
    companies, log, check_usage = confirm_candidates(
        candidates, plan, ctx.client, ctx.fetcher_factory, ctx.url_check, skip_domains=skip,
        on_result=lambda e: e["result"] == "Verified" and ctx.emit(f"Confirmed {_short(e['website'])}"))
    return companies, log, add_usage(dict(usage), check_usage)


# ---------------------------------------------------------------------------
# research_companies
# ---------------------------------------------------------------------------

def research_companies(ctx, args):
    _use_segment(ctx, args)
    session = ctx.session
    icp = ICP.model_validate(session["icp"])
    run_id = _run(ctx)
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
            for c in fresh:
                ctx.calls.company(c["domain"], "visible")
            ctx.changed.add("run")
    out = _research_queued(ctx, run_id, icp)
    return out or {"error": "Nothing new to research: give websites, or discover companies first."}


def _research_queued(ctx, run_id, icp):
    """Research and score the run's queued companies (as many as the turn allows), 4 at a time.
    Returns {results, table}, or None when nothing was queued."""
    queued = _queue_research(ctx, run_id)
    return _run_research(ctx, run_id, icp, *queued) if queued else None


def _queue_research(ctx, run_id):
    """The run's queued companies this turn can research, with their worst-case cost held in the
    policy until they're done. (companies, amount held), or None."""
    run = ctx.store.get_run(run_id)
    with ctx.policy.lock, _META:
        claimed = _CLAIMED.setdefault(run_id, set())  # queued, but already taken by a batch under way
        queued = [c for c in run["companies"] if c["status"] == "queued" and c["domain"] not in claimed][:min(
            ctx.policy.research_room(), _affordable(ctx, config.RESERVE_PER_RESEARCHED_USD))]
        if not queued:
            return None
        claimed.update(c["domain"] for c in queued)
        held = len(queued) * config.RESERVE_PER_RESEARCHED_USD
        ctx.policy.hold(held, len(queued))
    return queued, held


_ACTIVE = {}  # run id -> research batches under way (two may overlap: the first search's and the retry's)
_CLAIMED = {}  # run id -> domains a batch has taken, until it finishes


def _run_research(ctx, run_id, icp, queued, held):
    with _META:
        _ACTIVE[run_id] = _ACTIVE.get(run_id, 0) + 1
    _edit_meta(ctx, run_id, lambda m: m.update(active_since=time.time(), finished_at=None))
    ctx.store.set_run_state(run_id, "running")
    ctx.calls.mark("research_started")
    before = dict(ctx.store.get_run(run_id).get("usage") or {})
    ctx.emit(f"Researching {len(queued)} {'company' if len(queued) == 1 else 'companies'}")
    batch, follow_ups = {c["domain"] for c in queued}, []

    def follow_up():
        """A "Needs review" company may take a follow-up if the turn can spare it (Policy.take_follow_up)."""
        take = getattr(ctx.policy, "take_follow_up", None)
        if take is None:
            return False
        waiting = sum(c["status"] == "queued" and c["domain"] not in batch
                      for c in ctx.store.get_run(run_id)["companies"])
        if not take(waiting):
            return False
        follow_ups.append(config.RESERVE_PER_FOLLOW_UP_USD)
        ctx.emit("Following up on missing evidence")
        return True

    try:
        # Each company is its own website, so they all run at once (up to PARALLEL_RESEARCH): a slow
        # site holds only its own row. Each site still gets one request at a time, with its delay.
        with ThreadPoolExecutor(max_workers=max(1, min(config.PARALLEL_RESEARCH, len(queued)))) as pool:
            jobs = {pool.submit(ctx.researcher._research_one, run_id, c, icp, ctx.client, follow_up=follow_up,
                                on_stage=ctx.calls.company): c for c in queued}
            for job in as_completed(jobs):
                job.result()
                ctx.emit(f"Researched {jobs[job]['domain']}")
    finally:
        with _META:
            _ACTIVE[run_id] -= 1
            _CLAIMED.get(run_id, set()).difference_update(c["domain"] for c in queued)
            last = _ACTIVE[run_id] == 0
            if last:
                del _ACTIVE[run_id]
        if last:  # the run is done only when every batch is
            ctx.store.set_run_state(run_id, "done")
            _edit_meta(ctx, run_id, lambda m: m.update(finished_at=time.time()))
        run = ctx.store.get_run(run_id)
        after = run.get("usage") or {}  # every enrichment call, so the turn's call counter includes them
        ctx.policy.record({k: round(v - before.get(k, 0), 6) for k, v in after.items()
                           if isinstance(v, (int, float)) and v != before.get(k, 0)})
        ctx.policy.release(held + sum(follow_ups))
    ctx.changed.add("run")
    view = run_view(run, ctx.store)
    done = {c["domain"] for c in queued}
    return {"results": [_result(c) for c in view["companies"] if c["domain"] in done],
            "table": view["summary"]}


def _result(c):
    """What the agent may say about one company: fit, score and coverage as scored, why, and the
    evidence for each criterion (its kind, quote and the extractor's reading of it)."""
    if c.get("status") == "failed":
        return {"domain": c["domain"], "status": "failed", "error": c.get("error")}
    evidence = [{"criterion": b["label"], "evidence": b.get("evidence") or b["status"], "quote": b["quote"],
                 **({"reading": b["reading"]} if b.get("reading") else {})}
                for b in c.get("breakdown", []) if b["status"] != "unknown"]
    return {"name": c.get("name"), "domain": c["domain"], "fit": c["fit"], "score": c["score"],
            "coverage": c.get("coverage"), "why": c.get("explanation"), "evidence": evidence[:5],
            "missing": [b["label"] for b in c.get("breakdown", []) if b["status"] == "unknown"],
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
    job, work = ctx.contacts.begin(view, ", ".join(roles), domains, search_web=True,
                                   wrap=lambda client: traced(ctx, client))
    _follow_job(ctx, run_id, work)
    job = ctx.store.get_contact_job(run_id)
    u = job["usage"]
    ctx.policy.record({"calls": u.get("ai_calls", 0), "web_searches": u.get("web_searches", 0),
                       "cost_usd": round(u.get("cost_usd", 0) + u.get("email_cost_usd", 0), 6)})
    ctx.changed.add("run")
    in_table = run_view(ctx.store.get_run(run_id), ctx.store)["contacts"]
    contacts = [c for c in in_table if c["domain"] in domains]
    counts = {s: sum(c.get("email_status") == s for c in contacts) for s in ("Verified", "Published", "Unavailable")}
    return {"companies": [company_name(c) for c in view["companies"] if c["domain"] in domains],
            "chosen_by": chosen, "roles": roles, "segment": job.get("segment"),
            "found": len(contacts), "in_people_table": len(in_table),
            "contacts": [{"company": c["company"], "name": c["name"], "title": c["title"],
                          "fit": c.get("persona_fit"), "email": c.get("email"), "email_status": c.get("email_status"),
                          "linkedin": c.get("linkedin"), "source_url": c.get("source_url")} for c in contacts][:30],
            "email_status_counts": counts,
            "summary": job.get("summary"),
            "counts": "Say found (this search) and, if different, in_people_table (what the People tab and its "
                      "CSV hold for this segment). Never count contacts yourself.",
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


def set_aside_evidence(ctx, args):
    """The agent judges that a quote doesn't show its criterion (another subject, another sense of
    a word, a related but different capability): the answer becomes unknown, its quote kept under
    set_aside with the reason, and the company is rescored. It never confirms anything, so the
    agent can only make a score more cautious, and its reply and the scores agree."""
    run_id = ctx.session.get("run_id")
    reason = (args.get("reason") or "").strip()[:200]
    if not reason:
        return {"error": "Say why the quote doesn't show the criterion."}
    view = run_view(ctx.store.get_run(run_id), ctx.store)
    company = find_company([c for c in view["companies"] if c.get("status") == "done"], args.get("company") or "")
    if company is None:
        return {"error": f"No researched company in this table matches {args.get('company')!r}."}
    wanted = _fold(args.get("criterion") or "")
    criterion = next((c for c in view["icp"]["criteria"] if wanted in (_fold(c["label"]), _fold(c["id"]))), None)
    if criterion is None:
        return {"error": "No criterion by that name. The criteria are: "
                         + "; ".join(c["label"] for c in view["icp"]["criteria"])}
    answers = dict(company.get("answers") or {})
    old = answers.get(criterion["id"]) or {}
    if old.get("status") not in ("confirmed", "rejected"):
        return {"error": f"{criterion['label']} has no evidence to set aside for {company['domain']}."}
    answers[criterion["id"]] = {
        "status": "unknown", "quote": None, "source_url": None, "strength": None, "reading": None, "context": None,
        "note": f"Set aside on review: {reason}",
        "set_aside": {"quote": old.get("quote"), "source_url": old.get("source_url"), "reading": old.get("reading"),
                      "reason": reason, "by": "agent"}}
    ctx.store.update_company(run_id, company["domain"], answers=answers)
    ctx.changed.add("run")
    ctx.emit(f"Set aside {criterion['label']} for {company['domain']}")
    rescored = next(c for c in run_view(ctx.store.get_run(run_id), ctx.store)["companies"]
                    if c["domain"] == company["domain"])
    return {"set_aside": criterion["label"], **_result(rescored)}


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
                  "quote": _nullable({**_S, "description": "Exact words from that page, if it was read: the "
                                                         "shortest span that proves the fact, at most 20 words"})})},
              "opportunities": {"type": "array", "items": _obj({
                  "application": {**_S, "description": "A kind of commercial use or buyer the offerings could "
                                                      "serve (your inference)"},
                  "rationale": {**_S, "description": "Why, from the facts"},
                  "based_on": {"type": "array", "items": _S,
                               "description": "The saved offerings or facts it builds on, by name or text"}})}})),
    "set_target": (set_target,
        "Choose whom to look for: 1-3 distinct customer segments, each one concrete kind of organisation that "
        "would buy a specific offering of the seller's for a specific need, with 2-6 weighted criteria that "
        "its own website can confirm. Each segment gets its own results table. The first is searched now; "
        "put the others in other_segments. Replaces the current segments; new criteria start a new table.",
        _obj({"seller": _nullable({**_S, "description": "The company the user sells for or works at, if they "
                                                      "named one ('for X', 'at X', 'X.com'); null only if they "
                                                      "just described what they sell"}),
              **_SEGMENT,
              "location": _nullable({**_S, "description": "Only if the user gave one; applies to every segment"}),
              "other_segments": {"type": "array", "items": _obj(_SEGMENT),
                                 "description": "Up to 2 more segments, each a different kind of organisation "
                                                "buying a different offering. Empty if the seller has one offering "
                                                "or the user asked for one kind"},
              "assumptions": {"type": "array", "items": _S,
                              "description": "What you assumed instead of asking"}})),
    "discover_companies": (discover_companies,
        "Find real organisations matching a segment on the web, confirm their official websites, and research "
        "and score them against the segment's criteria (quotes from their websites), all in one call. Fills "
        "that segment's results table and returns the scored results.",
        _obj({"search_query": {**_S, "description": "A web search that finds such organisations"},
              "count": _nullable({**_I, "description": f"How many to find, up to {config.MAX_DISCOVERED_COMPANIES} "
                                                       "(null: that many). Fewer only if the user asked for fewer"}),
              "segment": _SEGMENT_NAME})),
    "research_companies": (research_companies,
        "Research and score companies against a segment's criteria, with quotes from their websites. "
        "websites: sites the user gave; leave empty to finish companies discovered but not yet researched "
        "(discover_companies researches what it finds itself).",
        _obj({"websites": {"type": "array", "items": _S}, "segment": _SEGMENT_NAME})),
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
    "set_aside_evidence": (set_aside_evidence,
        "Set aside a company's evidence for one criterion when its quote doesn't show that criterion (it is "
        "about another subject, uses a word in another sense, or shows a related but different capability). "
        "The criterion becomes unknown, the quote stays visible as set aside, and the company is rescored. "
        "It can't confirm anything. Use it before replying instead of writing that a scored quote is weak.",
        _obj({"company": {**_S, "description": "Name or domain from the results table"},
              "criterion": {**_S, "description": "The criterion's label"},
              "reason": {**_S, "description": "Why the quote doesn't show it, in one sentence"}})),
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
