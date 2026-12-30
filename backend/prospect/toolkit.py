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
from prospect import qualification, retrieval, seller_cache, technology
from prospect.contacts import company_name
from prospect.discovery import SPARE, add_usage, confirm_candidates, diversify, funnel, same_org, search_companies
from prospect.enrichment import _normalize
from prospect.evidence import verified_key
from prospect.icp import ICP, build_icp
from prospect.research import TooManyCompanies, prepare_companies, run_view
from prospect.safety import check_public_url, domain_of, normalize_url
from prospect.scraper import PoliteFetcher, scrape_company
from prospect.state import SEGMENT_KEYS, find_segment, remember, sync_segment, use_segment
from prospect.telemetry import CallLog, Traced
from prospect.tools import explain_score, filter_prospects, find_company
from prospect.customers import contains as names_org
from prospect.customers import key as name_key
from prospect.customers import match as match_customer
from prospect.website import company_named, owned_sites, page_mentions, page_texts, read_website, site_root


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
    owner: bool = False  # the owner's session (LIVE_ACCESS_CODE or this machine): paid providers may run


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

# The offering terms' description (D-021). The earlier one asked for the offering "the way a company
# selling it would describe" it, and the agent wrote the seller's own product phrasing, which other
# companies don't use (evals/offering_terms_experiment.py measures both).
OFFERING_TERMS_DESCRIPTION = (
    "2-8 phrases of 1-4 words naming the category of offering the seller sells, in the generic words any "
    "company selling that kind of product or service uses for it on its own site: the category's usual "
    "names and their common forms, built from words in the seller's saved profile. Never the seller's own "
    "product name, tagline or feature words, brand names, the buyers' own work, or words as general as "
    "'software'. A company whose own text names one is a competitor")
OFFERING_TERMS_DESCRIPTION_BEFORE = (
    "2-8 phrases of 1-4 words naming the seller's own kind of offering the way a company selling it would "
    "describe its product or service on its own site, in the words of the seller's saved profile and their "
    "usual forms. A company whose own text names one is a competitor. Never brand names, the buyers' own "
    "work, or words as general as 'software'")

# One customer segment, as set_target takes it (for the first segment and each other one).
_SEGMENT = {
    "segment": {**_S, "description": "One kind of organisation, findable by web search, with what makes it "
                                    "need the offering: an industry, or, when the seller's customers span "
                                    "industries, the business model, size or function they share ('B2B software "
                                    "companies with an in-house demand-generation team'). Never two industries "
                                    "joined ('banks and insurers')"},
    "offering": _nullable({**_S, "description": "The seller's offering this segment would buy, as saved with "
                                               "save_seller. Required with several segments, and different "
                                               "for each"}),
    "need": _nullable({**_S, "description": "The need or problem that offering meets for them"}),
    "workflow": {**_S, "description": "The work organisations of this kind do themselves that the offering "
                                     "supports, as their own website, job posts or case studies would show it "
                                     "(the campaigns they run, the cafes they operate, the shifts they staff). "
                                     "Never a product they sell to others: a company selling tools for that "
                                     "work is a vendor, not a buyer"},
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
    "customer_evidence": {"type": "array", "items": _S,
                          "description": "The seller's confirmed customers (relationship customer) that are this "
                                         "kind of organisation and buy it for this need, by name as saved. Never "
                                         "a logo or name shown without a relationship: that says nothing about "
                                         "who buys or why. Empty if none"},
    "fact_evidence": {"type": "array", "items": _S,
                      "description": "Saved facts this segment rests on: a use case, a kind of customer it serves, "
                                     "a need or value proposition (and the capability that meets it), by their "
                                     "text as saved"},
    "accessibility": {"type": "string", "enum": ["high", "medium", "low"],
                      "description": "How readily such organisations can buy it (your inference): high when they "
                                     "are many, findable and buy tools like it; low when few, hard to reach or "
                                     "with long procurement"},
    "buyer_roles": {"type": "array", "items": _S,
                    "description": "1-4 job titles at such an organisation who own that workflow and would "
                                   "decide on or champion buying the offering, most likely first"},
    "offering_terms": {"type": "array", "items": _S,
                       "description": OFFERING_TERMS_DESCRIPTION},
    "workflow_technologies": {"type": "array", "items": {"type": "string", "enum": list(technology.categories())},
                              "description": "Technology categories a company that does this workflow itself "
                                             "would load on its own website (empty if none fits). Seen on a site, "
                                             "they support that it does the work; they never prove it"},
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
    "customer": "a kind of customer it says it serves (named organisations go in customers)",
    "partner": "a named partner, reseller or integration",
    "market": "a country, region or language it serves",
}
MAX_FACTS = 40
MAX_OPPORTUNITIES = 8
MAX_CUSTOMERS = 40

# How an organisation the seller names relates to it. Only "customer" is ever excluded from
# discovery, and only when the seller's own site shows it: a logo is no proof of a relationship.
RELATIONSHIPS = {
    "customer": "the source shows it buys or uses the seller's offering: a case study, a testimonial by its "
                "staff, or a passage saying so",
    "partner": "named as a partner, reseller, integration or channel",
    "investor": "named as an investor or backer ('backed by', 'our investors')",
    "press": "a publication or outlet that wrote about the seller ('as seen in', 'press')",
    "mentioned": "only its logo or name appears ('trusted by', a logo wall), with nothing saying how it relates",
}
_RANK = {"customer": 4, "partner": 3, "investor": 3, "press": 2, "mentioned": 1}


def _shown_as(mentions, heading_partner=False):
    """The relationship the seller's own wording gives these logos, or None: an investor or press
    heading first (whatever a name says), then partner wording in the label (or, when
    heading_partner, a heading that says partners: loose wording, enough only to downgrade a
    customer claim)."""
    for kind in ("investor", "press"):
        if any(m.get("heading_says") == kind for m in mentions):
            return kind
    if any(m.get("says_partner") or (heading_partner and m.get("under_partners")) for m in mentions):
        return "partner"
    return None
# Words that say an organisation buys or uses something (a quote with these, or one that names the
# seller, can show a customer; a line that only names it, such as a past employer, can't).
_CUSTOMER_WORDS = re.compile(r"\b(customers?|clients?|uses?|used|using|chose|choose|selected|switched|adopted|"
                             r"deployed|rolled out|partnered with|works? with|runs? .{0,40} with|relies on|trusts?|"
                             r"powered by|signed|went all-in)\b", re.I)


def customers_of(seller, relationship="customer", verified=True):
    """The seller's recorded organisations with this relationship (verified on its own site, by default)."""
    return [c for c in (seller or {}).get("customers") or []
            if c.get("relationship") == relationship and (c.get("verified") or not verified)]


def _check_customer(item, ctx, own, read, seen, seller_names=()):
    """One customer record checked against the pages read: (record, None) or (None, reason).

    The name must be on the page cited (its text, or a logo, testimonial or story link there), or
    the source a search result seen this conversation (kept, unverified). "customer" stays only
    when the seller's own site shows it: a quoted passage naming it and the seller (or saying it
    uses, chose or is a customer of something), a testimonial by its staff or a story about it. A logo alone becomes "mentioned" ("partner" when its wording or heading says
    partner): it never proves a customer."""
    name = (item.get("name") or "").strip()
    src = normalize_url(item.get("source_url") or "")
    if not name:
        return None, None
    from_page, from_search = _same_source(src, read), _same_source(src, seen)
    if not (from_page or from_search):
        return None, "Source not read or found in this conversation"
    k = name_key(name)
    texts = page_texts(src, ctx.store) if from_page else []
    mentions = page_mentions(src, ctx.store) if from_page else []
    named = [m for m in mentions if (m.get("name") and name_key(m["name"]) == k)
             or (m["kind"] == "story" and names_org(m["text"], name))]
    in_text = any(names_org(t, name) for t in texts)
    if from_page and not (named or in_text):
        return None, "Its name isn't on the page cited"
    evidence = (item.get("evidence") or "").strip()
    quoted = (bool(evidence) and any(_normalize(evidence) in _normalize(t) for t in texts)
              and names_org(evidence, name)
              and (_CUSTOMER_WORDS.search(evidence) or any(n and names_org(evidence, n) for n in seller_names)))
    told = [m for m in named if m["kind"] in ("testimonial", "story")]
    own_site = from_page and site_root(domain_of(src)) in own
    shown_as = _shown_as(named)
    downgraded_to = _shown_as(named, heading_partner=True)
    claimed = item.get("relationship") if item.get("relationship") in RELATIONSHIPS else "mentioned"
    relationship, note = claimed, None
    if claimed == "customer" and from_page and not (own_site and (quoted or told)):
        relationship = downgraded_to or "mentioned"
        note = ("only its logo or name is shown: no passage, testimonial or story on the seller's site says it "
                "is a customer")
    elif claimed in ("mentioned", "partner") and shown_as in ("investor", "press") and not (quoted or told):
        relationship, note = shown_as, f"its logo is under a heading that says {shown_as}"
    elif claimed == "mentioned" and shown_as == "partner":
        relationship, note = "partner", "its logo's own wording says partner"
    if not evidence:
        evidence = next((m["text"] for m in told or named), None)
    basis = ("search result" if not from_page else "quoted" if quoted
             else (told or named or [{"kind": "page text"}])[0]["kind"])
    record = {"name": name, "relationship": relationship, "evidence": evidence, "source_url": src,
              "industry": (item.get("industry") or "").strip() or None,
              "use_case": (item.get("use_case") or "").strip() or None,
              "problem": (item.get("problem") or "").strip() or None,
              "domain": next((m["domain"] for m in named if m.get("domain")), None),
              "verified": bool(own_site), "basis": basis}
    if note:
        record["note"] = f"Recorded as {relationship}, not customer: {note}" if claimed == "customer" else \
            f"Recorded as {relationship}: {note}"
    return record, None


def _unrecorded_mentions(ctx, own, records):
    """Logos and testimonials on the seller's pages read that no record names, as "mentioned"
    ("partner" when the logo's wording says so): every name the site shows is kept, and none is
    taken for a customer without evidence."""
    known = {name_key(r["name"]) for r in records}
    out = []
    for url in ctx.session.get("pages_read") or []:
        if site_root(domain_of(normalize_url(url))) not in own:
            continue
        for m in page_mentions(url, ctx.store):
            if m["kind"] == "story" or not m.get("name") or name_key(m["name"]) in known:
                continue
            known.add(name_key(m["name"]))
            out.append({"name": m["name"], "relationship": _shown_as([m]) or "mentioned",
                        "evidence": m["text"], "source_url": url, "industry": None, "use_case": None,
                        "problem": None, "domain": m.get("domain"), "verified": True, "basis": m["kind"],
                        "note": "Shown on the seller's site; not recorded by the agent"})
    return out


def _merge_customers(old, new):
    """Records by name, the best-supported one kept: a customer over a partner over a mention,
    verified over not."""
    by = {}
    for r in list(old) + list(new):
        k = name_key(r["name"])
        best = by.get(k)
        if best is None or (_RANK[r["relationship"]], r["verified"]) > (_RANK[best["relationship"]], best["verified"]):
            by[k] = {**r, **{f: best.get(f) for f in ("industry", "use_case", "problem") if best and not r.get(f)}}
    return list(by.values())[:MAX_CUSTOMERS]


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

    checked = []
    for item in args.get("customers") or []:
        record, reason = _check_customer(item, ctx, own, read, seen,
                                         {company, site_root(domain_of(website or "")).split(".")[0]})
        if record:
            checked.append(record)
        elif reason:
            rejected.append({"customer": (item.get("name") or "").strip(), "reason": reason})
    customers = _merge_customers(list(old.get("customers") or []) if same else [], checked)
    customers = _merge_customers(customers, _unrecorded_mentions(ctx, own, customers))

    summary = (args.get("summary") or "").strip() or (old.get("summary") if same else "") or ""
    ctx.session["seller"] = {"company": company, "website": website, "summary": summary,
                             "facts": facts, "customers": customers, "opportunities": opportunities,
                             **({"cached_at": old["cached_at"]} if same and old.get("cached_at") else {})}
    ctx.changed.add("seller")
    ctx.emit(f"Profiled {company}: {len(facts)} {'fact' if len(facts) == 1 else 'facts'} from its sources")
    ctx.calls.mark("seller_saved")
    ctx.publish()
    seller_cache.put(ctx.store, ctx.session["seller"])  # its verified facts only, for later sessions
    coverage = {c: sum(f["category"] == c for f in facts) for c in CATEGORIES}
    gaps = [c for c, n in coverage.items() if not n]
    out = {"saved": {"company": company, "facts": len(facts), "added": added,
                     "verified": sum(f["verified"] for f in facts), "opportunities": len(opportunities),
                     "customers": {r: [c["name"] for c in customers if c["relationship"] == r][:15]
                                   for r in RELATIONSHIPS}},
           "offerings": sorted({f["offering"] or f["text"] for f in facts if f["category"] == "offering"})[:15],
           "coverage": coverage, "rejected": rejected}
    if elsewhere:
        out["not_verified"] = (f"Quotes from {', '.join(sorted(elsewhere))} are kept as unverified: nothing shows "
                               "it is the seller's own site" + ("" if website else " (no seller website given)")
                               + ". Only the seller's website, and same-name sites it links to, verify a quote.")
    if changed := [f"{c['name']}: {c['note']}" for c in checked if c.get("note")]:
        out["relationships_changed"] = changed[:10]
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


def seller_offering_text(seller, offering=None):
    """What the seller sells, in its saved words (the segment's offering and the profile's summary),
    so research can tell a company that sells the same from one that would buy it. None without."""
    seller = seller or {}
    parts = [x for x in ((offering or "").strip(), (seller.get("summary") or "").strip()) if x]
    if not parts:
        return None
    text = (f"{seller['company']}: " if seller.get("company") else "") + " — ".join(parts)
    return text if len(text) <= 300 else text[:298].rsplit(" ", 1)[0] + "…"


def seller_profile_text(seller):
    """Everything the seller's saved profile says it is and sells (summary, facts, offerings), for
    grounding the offering terms that find its competitors."""
    seller = seller or {}
    facts = seller.get("facts") or []
    return " ".join([seller.get("summary") or ""] + [f.get("text") or "" for f in facts]
                    + [f.get("offering") or "" for f in facts])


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
        problems += _criteria_problems(name, criteria, offering, seller)
        required = [c for c in criteria if c.get("required")]
        if criteria and not 1 <= len(required) <= MAX_REQUIRED:
            problems.append(f"'{name}': mark 1 to {MAX_REQUIRED} criteria required, the ones an organisation can't "
                            f"be a buyer without (it has {len(required)}).")
        if criteria and not any(c.get("basis") == "need" for c in criteria):
            problems.append(f"'{name}': no criterion shows the need for the offering. Add one with basis 'need': "
                            "evidence on their website that they have the problem it solves.")
        # The model always sends both (strict schema); a caller that predates them sends neither.
        if "workflow" in d and not (d.get("workflow") or "").strip():
            problems.append(f"'{name}': say in workflow what work these organisations do themselves that the "
                            "offering supports, as their own site would show it.")
        if "buyer_roles" in d and not _roles(d.get("buyer_roles")):
            problems.append(f"'{name}': name 1-4 buyer_roles, the people who own that work and would buy it.")
        records, facts = _cited(d, seller)
        logos_only = [r["name"] for r in records if not _confirmed([r])]
        if logos_only and not _confirmed(records) and not facts:
            problems.append(f"'{name}' rests only on names the seller's site shows without a relationship "
                            f"({_names(logos_only)}): a logo says nothing about who buys or why. Base it on saved "
                            "facts (a use case, a kind of customer it serves, a need) or confirmed customers, and "
                            "describe the need, not what those names have in common.")
        elif "fact_evidence" in d and (seller or {}).get("facts") and not facts and not _confirmed(records):
            problems.append(f"'{name}' cites no saved fact or confirmed customer. Base it on a use case, a kind of "
                            "customer the seller serves or a need its profile records, and cite it in "
                            "fact_evidence.")
        if offering and offerings and not _offered(offering, seller):
            problems.append(f"'{offering}' isn't among the seller's saved offerings ({'; '.join(offerings[:12])}). "
                            f"Name the one '{name}' would buy.")
    confirmed = customers_of(seller)
    if len(confirmed) >= 2 and not any(_confirmed(_cited(d, seller)[0]) for d in drafts):
        problems.append("The seller's site confirms customers (" + ", ".join(c["name"] for c in confirmed[:8])
                        + "), but no segment cites any in customer_evidence. Base at least one segment on the need "
                        "they bought it for (their use case and the work it supports, not only their industry or "
                        "size), and cite the ones it covers.")
    if len(drafts) > 1:
        if not all((d.get("offering") or "").strip() for d in drafts):
            problems.append("With several segments, each names the seller's offering it would buy.")
        for i, a in enumerate(drafts):
            for b in drafts[i + 1:]:
                na, nb = (a.get("segment") or "").strip(), (b.get("segment") or "").strip()
                ka, kb = _kind_words(na), _kind_words(nb)
                if ka and kb and (ka <= kb or kb <= ka):
                    problems.append(f"'{na}' and '{nb}' are the same kind of organisation: make it one segment.")
    return list(dict.fromkeys(problems))


def _criteria_problems(name, criteria, offering, seller):
    """Circular criteria (they ask whether the organisation already has the seller's product) and
    redundant pairs (two criteria asking the same thing)."""
    problems = []
    company = ((seller or {}).get("company") or "").strip()
    offer_words = _kind_words(offering) - _kind_words(name)
    for c in criteria:
        label, text = c.get("label") or "", f"{c.get('label') or ''} {c.get('description') or ''}"
        # The seller's name as a name (its own capitals, not a sentence's first word): "Different"
        # in "Lists Different as a vendor", never "Different teams" or "different channels".
        if len(company) >= 3 and re.search(r"(?<![.!?]\s)(?<!^)\b" + re.escape(company) + r"\b", text):
            problems.append(f"'{label}' names the seller itself: whether they already use it isn't evidence of need.")
        elif len(offer_words) >= 2 and offer_words <= _kind_words(label):
            problems.append(f"'{label}' restates the offering ({offering}): an organisation only states it once it "
                            "has such a product. Ask for the need it meets instead.")
    for i, a in enumerate(criteria):
        for b in criteria[i + 1:]:
            ka, kb = _kind_words(a.get("label")), _kind_words(b.get("label"))
            if ka and kb and (ka == kb or (min(len(ka), len(kb)) >= 2 and (ka <= kb or kb <= ka))):
                problems.append(f"'{a.get('label')}' and '{b.get('label')}' ask the same thing: merge them, or ask "
                                "for something else.")
    return problems


def _cited(draft, seller):
    """(customer records, facts) a segment cites that the seller profile has."""
    records = []
    for name in draft.get("customer_evidence") or []:
        found = match_customer(name, None, (seller or {}).get("customers"))
        if found and found.get("relationship") in ("customer", "mentioned") and found not in records:
            records.append(found)
    facts = []
    saved = [f["text"] for f in (seller or {}).get("facts") or []]
    for text in draft.get("fact_evidence") or []:
        t = _normalize(text)
        hit = next((f for f in saved if t and (t in _normalize(f) or _normalize(f) in t)), None)
        if hit and hit not in facts:
            facts.append(hit)
    return records, facts


def _confirmed(records):
    return [r["name"] for r in records if r.get("relationship") == "customer" and r.get("verified")]


ACCESS = {"high": 2, "medium": 1, "low": 0}


def rank_segments(drafts, seller):
    """The segments in order of priority, each with its evidence and the points behind its rank:
    confirmed customers of that kind (3 each, up to 3), saved facts it rests on (1 each, up to 3),
    an offering the profile has (1), and a need as its gate (1: a required criterion with basis
    'need', so it is chosen for the work they do rather than for resembling someone). Names shown
    on the seller's site without a relationship (logos) are kept with the evidence but never earn
    points: a logo shows neither who buys nor why. Accessibility, an inference, only breaks ties;
    then the agent's order."""
    ranked = []
    for i, d in enumerate(drafts):
        records, facts = _cited(d, seller)
        confirmed = _confirmed(records)
        shown = [r["name"] for r in records if r["name"] not in confirmed]
        offered = bool((d.get("offering") or "").strip()) and _offered(d["offering"], seller)
        need_gate = any(c.get("required") and c.get("basis") == "need" for c in d.get("criteria") or [])
        points = 3 * min(len(confirmed), 3) + min(len(facts), 3) + offered + need_gate
        ranked.append(((-points, -ACCESS.get(d.get("accessibility"), 1), i), d,
                       {"confirmed": confirmed, "shown": shown, "facts": facts,
                        "accessibility": d.get("accessibility"), "points": points}))
    ranked.sort(key=lambda x: x[0])
    return [(d, ev) for _, d, ev in ranked]


def priority_reason(segment, evidence, others, seller):
    """Why the first segment was chosen, in one sentence built from its evidence (no AI)."""
    parts = []
    if evidence["confirmed"]:
        parts.append(f"{_names(evidence['confirmed'])} {'is a confirmed customer' if len(evidence['confirmed']) == 1 else 'are confirmed customers'} of this kind")
    if evidence["facts"]:
        fact = evidence["facts"][0]
        parts.append(f"it rests on “{fact if len(fact) <= 90 else fact[:88].rsplit(' ', 1)[0] + '…'}”")
    if not parts:
        known = (seller or {}).get("customers") or []
        parts.append("no customer the seller names is this kind of organisation, so it rests on the offering alone"
                     if known else "the seller's sources name no customers, so it rests on the offering alone")
    if evidence.get("accessibility"):
        parts.append(f"accessibility is {evidence['accessibility']} (inferred)")
    head = f"{segment} comes first" + (f" of {len(others) + 1}" if others else "")
    return f"{head}: " + "; ".join(parts) + "."


def _names(names):
    names = list(names)[:3]
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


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
    ranked = rank_segments(drafts, session.get("seller"))
    drafts = [d for d, _ in ranked]
    location = (args.get("location") or "").strip() or None
    sync_segment(session)
    before = session.get("segments") or ([{k: session.get(k) for k in SEGMENT_KEYS}] if session.get("target") else [])
    old = {_fold(b["target"]["segment"]): b for b in before if b.get("target")}
    segments, dropped_terms = [], []
    for d, ev in ranked:
        name = d["segment"].strip()
        summary = name + (f" in {location}" if location and location.lower() not in name.lower() else "")
        icp = build_icp(summary, [(c["label"], c.get("description") or "", c.get("weight") or 10,
                                   bool(c.get("required")), c.get("basis"))
                                  for c in d.get("criteria") or []])
        icp.workflow = (d.get("workflow") or "").strip() or None
        icp.seller_offering = seller_offering_text(session.get("seller"), d.get("offering"))
        icp.offering_terms, dropped = qualification.ground_terms(d.get("offering_terms"),
                                                                 seller_profile_text(session.get("seller")))
        icp.workflow_technologies = technology.known(d.get("workflow_technologies"))
        if dropped:
            dropped_terms.extend(f"'{t}' ({why})" for t, why in dropped)
        icp = icp.model_dump()
        terms_dropped = [t for t, _ in dropped]
        target = {"segment": name, "offering": (d.get("offering") or "").strip() or None,
                  "need": (d.get("need") or "").strip() or None, "location": location,
                  "workflow": (d.get("workflow") or "").strip() or None,
                  "exclude": (d.get("exclude") or args.get("exclude") or "").strip() or None, "why": d.get("why") or "",
                  "evidence": {k: v for k, v in ev.items() if k != "points"},
                  "offering_terms_dropped": terms_dropped}
        prev = old.get(_fold(name))
        same = bool(prev) and prev.get("icp") == icp and _comparable(prev.get("target")) == _comparable(target)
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
    reason = priority_reason(segments[0]["target"]["segment"], ranked[0][1], segments[1:], session.get("seller"))
    segments[0]["target"]["priority_reason"] = reason
    session["target"] = segments[0]["target"]
    out = {"icp": segments[0]["icp"], "priority": reason,
           "next": "discover_companies, or research_companies for websites the user gave"}
    if dropped_terms:
        out["offering_terms_dropped"] = ("Not used to find competitors: " + "; ".join(dropped_terms[:8])
                                         + ". Terms must use the seller's saved words.")
    if ranked[0][0] is not args:
        out["reordered"] = (f"Ranked by evidence, {segments[0]['target']['segment']} comes first, not "
                            f"{args['segment']}: discover_companies works on it unless you name another segment.")
    if len(segments) > 1:
        out["other_segments"] = [{"segment": g["target"]["segment"], "offering": g["target"]["offering"],
                                  "criteria": [c["label"] for c in g["icp"]["criteria"]]} for g in segments[1:]]
        out["next"] += (". That works on the first segment; pass segment to discover_companies for another one, "
                        "if this message's budget allows, or offer it in the reply.")
    return out


def _own_kind(target, seller):
    """What discovery leaves out when the agent names nothing: organisations selling the seller's own
    kind of offering (its competitors), so the homepage check runs for every segment."""
    offering = (target.get("offering") or "").strip() or next(iter(seller_offerings(seller)), "")
    return f"the seller's own kind of offering: {offering}" if offering else None


def _comparable(target):
    """A segment's definition, without what is derived from it (its rank's reason, its evidence)."""
    return {k: v for k, v in (target or {}).items() if k not in ("priority_reason", "evidence", "offering_terms_dropped")}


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
        # The segment's buyer roles and the seller, for signal relevance (prospect/signals/relevance.py).
        "buyer_roles": list(session.get("buyer_roles") or []),
        "seller": {k: seller.get(k) for k in ("company", "summary") if seller.get(k)},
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
    confirmed = customers_of(session.get("seller"))
    plan = {"segment": icp.summary, "search_query": args.get("search_query") or icp.summary,
            "exclude": target.get("exclude") or _own_kind(target, session.get("seller")), "count": count,
            "exclude_domains": [seller_site] if seller_site else [],
            "existing_customers": [{"name": c["name"], "domain": c.get("domain")} for c in confirmed],
            "workflow": target.get("workflow") or icp.workflow,
            "customer_examples": [c["name"] + (f" ({'; '.join(x for x in (c.get('industry'), c.get('use_case')) if x)})"
                                               if c.get("industry") or c.get("use_case") else "")
                                  for c in confirmed]}
    ctx.emit(f"Searching the web for {icp.summary}")
    run_id = _run(ctx)
    ctx.calls.mark("search_started")
    candidates, sources, usage = search_companies(plan, icp.criteria, ctx.client, second=False)
    candidates = diversify(candidates)
    queries = [plan["search_query"]]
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
            more = diversify([c for c in more if domain_of(normalize_url(c.get("official_website") or "")) not in tried])
            queries.append(f"(second search, other terms than) {plan['search_query']}")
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
                 qualified=sum(r.get("fit") in QUALIFIED for r in results), search_queries=queries,
                 vendors_to_function=sum(bool(e.get("search_hint", "").startswith("The search found it sells"))
                                         for e in log),
                 industries=len({e["industry"].lower() for e in log if e.get("industry") and e["result"] == "Verified"}))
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
        out.update(**_standing(results), table=view["summary"], next="Reply with these results." if len(companies) >= count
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
        label_relation(c, ctx.session.get("seller"), (c.get("discovery") or {}).get("name"))
    if companies:
        ctx.store.add_companies(run_id, companies)
        for c in companies:
            ctx.calls.company(c["domain"], "visible")
        ctx.changed.add("run")


def label_relation(company, seller, name=None):
    """Mark a company the seller's site names (a partner, a logo, or a customer the user asked to
    research): it is researched and scored as any other, and its explanation says so."""
    found = match_customer(name, company["domain"], (seller or {}).get("customers"))
    if found:
        company["seller_relation"] = {k: found.get(k) for k in ("name", "relationship", "evidence", "source_url",
                                                               "verified")}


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
        for c in fresh:
            label_relation(c, session.get("seller"))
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
            paid = retrieval.allowed_paid(ctx.owner, "auto")  # paid providers only for the owner, PAID_LOOKUPS=auto
            jobs = {pool.submit(ctx.researcher._research_one, run_id, c, icp, ctx.client, follow_up=follow_up,
                                on_stage=ctx.calls.company, paid=paid): c for c in queued}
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
    return {**_standing([_result(c) for c in view["companies"] if c["domain"] in done]), "table": view["summary"]}


_FIT_ORDER = {"High": 0, "Medium": 1, "Needs review": 2, "Low": 3}


def _standing(results):
    """Results best first (fit, then score), with the names the reply may present as strong: only
    High and Medium. A famous name at Needs review is not a highlight."""
    results = sorted(results, key=lambda r: (_FIT_ORDER.get(r.get("fit"), 4), -(r.get("score") or 0)))
    qualified = [r.get("name") or r["domain"] for r in results if r.get("fit") in QUALIFIED]
    out = {"results": results, "qualified": qualified}
    if results and not qualified:
        out["none_qualified"] = ("No company is High or Medium yet: present none as strong, promising or standing "
                                 "out. Say that none qualified yet and what evidence the closest ones are missing.")
    return out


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
            "industry": (c.get("profile") or {}).get("industry"),
            **({"segment": c["membership"]} if c.get("membership") else {}),
            **({"seller_names_it_as": c["seller_relation"]["relationship"]} if c.get("seller_relation") else {})}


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
              "customers": {"type": "array", "description": (
                  "Every organisation the seller's pages or the search results name as a customer, partner or "
                  "logo (see customer_evidence in read_website), with what the source shows. Only a case study, "
                  "a testimonial or a passage saying so makes a customer: a logo alone is 'mentioned'"),
                  "items": _obj({
                      "name": {**_S, "description": "The organisation, as the source names it"},
                      "relationship": {"type": "string", "enum": list(RELATIONSHIPS),
                                       "description": "; ".join(f"{k}: {v}" for k, v in RELATIONSHIPS.items())},
                      "evidence": _nullable({**_S, "description": "Exact words from the page that show the "
                                                                 "relationship (at most 25 words), or the logo or "
                                                                 "testimonial line from customer_evidence"}),
                      "source_url": {**_S, "description": "The page or search result it comes from"},
                      "industry": _nullable({**_S, "description": "Its industry or kind, only if the source "
                                                                 "or its name makes it plain"}),
                      "use_case": _nullable({**_S, "description": "What it uses the offering for, as the source "
                                                                 "says"}),
                      "problem": _nullable({**_S, "description": "The business problem the source says it had"})})},
              "opportunities": {"type": "array", "items": _obj({
                  "application": {**_S, "description": "A kind of commercial use or buyer the offerings could "
                                                      "serve (your inference)"},
                  "rationale": {**_S, "description": "Why, from the facts"},
                  "based_on": {"type": "array", "items": _S,
                               "description": "The saved offerings or facts it builds on, by name or text"}})}})),
    "set_target": (set_target,
        "Choose whom to look for: 1-3 distinct customer segments, as many as the evidence supports, each one "
        "concrete kind of organisation that would buy a specific offering of the seller's for a specific need, "
        "with 3-5 weighted criteria that its own website can confirm, and the customers and facts it rests on. "
        "The segments are ranked by that evidence: the first is searched now. Each gets its own results table. "
        "Replaces the current segments; new criteria start a new table.",
        _obj({"seller": _nullable({**_S, "description": "The company the user sells for or works at, if they "
                                                      "named one ('for X', 'at X', 'X.com'); null only if they "
                                                      "just described what they sell"}),
              **_SEGMENT,
              "location": _nullable({**_S, "description": "Only if the user gave one; applies to every segment"}),
              "other_segments": {"type": "array", "items": _obj(_SEGMENT),
                                 "description": "Up to 2 more segments, each a different kind of organisation "
                                                "or a different need. Empty when the evidence points to one kind "
                                                "of buyer or the user asked for one kind"},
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
