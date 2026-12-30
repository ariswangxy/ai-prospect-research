"""Seller relevance of company events (Phase 2.4, D-032): rules, no model, labelled inferred.

Events are company facts (events.py), stored once and reused by every seller. Here one event is read
against one seller segment, the lens, which comes from what the seller's research already holds:

  offering     what the seller sells (the ICP's seller_offering, or the target's offering) and its own
               kind of offering (offering_terms): a company selling the same is a competitor
  segment      who the customers are (the ICP summary) and the categories of tools a company doing the
               work runs (workflow_technologies)
  workflow     the work a customer does that the offering supports (the ICP's workflow)
  buyer roles  the people who own that work and buy for it (the segment's buyer_roles, when known)

Each event is judged on five questions, each answered with what matched (or nothing):
  offering           does it touch the seller's category: a tool of that category in use, or the company
                     selling the same kind of thing (a competitor: never a buying signal)?
  segment            does it concern what defines the segment (its own words, e.g. its team or its need)?
  workflow           is it the workflow itself: a role in the function that does the work, a frontline
                     role when the work is frontline, a tool the work runs on, the work's own words?
  operational need   what the event changes in the company's operations (capacity in a function, a new
                     site, new capital, a launch to take to market), and whether the workflow scales with it
  buyer role         is it a buyer: a leader hired or named in a function that buys for the workflow?

Grades:
  direct      the event is in the workflow or names its buyer: the workflow or buyer-role question matches
  indirect    the event changes operations the workflow scales with, without naming it (a new site for
              work done on site, a launch for go-to-market work, new capital, an individual hire in a
              buyer's function), or it concerns what defines the segment
  irrelevant  neither, or the company sells what the seller sells
Every grade carries its reasoning, which names the event fact, the need it suggests and the seller's
workflow, and says it is inferred: no event states a need, budget or intent to buy.

Generic by design: no company, industry or seller words; the seller's own words come from its research.
"""

import hashlib
import re

from prospect.site_facts import _FUNCTION_RE

VERSION = "relevance:2026-12-29.1"
GRADES = ("direct", "indirect", "irrelevant")
INFERRED = "inferred: the event doesn't state a need, a budget or an intent to buy"

# What kind of work the workflow is, from its own words (and the segment's): generic, no industry.
_PER_SITE = re.compile(r"\b(?:locations?|sites?|branch(?:es)?|facilit(?:y|ies)|premises|physical|on[- ]site|in[- ]person|"
                       r"shifts?|hourly|frontline|front[- ]line|serv(?:e|es|ing)\b(?:\W+\w+){0,6}\W+(?:customers|guests|"
                       r"visitors|patrons)|events?|conferences?|operations)\b", re.I)
_GO_TO_MARKET = re.compile(r"\b(?:campaigns?|demand gen\w*|pipeline|leads?|go[- ]to[- ]market|marketing|advertis\w*|"
                           r"outbound|prospect(?:s|ing)|brand awareness|acquisition campaigns?)\b", re.I)
_FRONTLINE_WORK = re.compile(r"\b(?:hourly|frontline|front[- ]line|shifts?|staff(?:ing)?|labou?r|workers?|"
                             r"prepar(?:e|es|ing)|serv(?:e|es|ing))\b", re.I)
# Frontline and hourly job titles (generic job words, as in site_facts' title heads).
_FRONTLINE_TITLE = re.compile(r"\b(?:server|cook|chef|cashier|bartender|attendant|host(?:ess)?|housekeep\w*|dishwasher|"
                              r"porter|crew|team member|steward|runner|usher|concessions?|food (?:and|&) beverage|f&b|"
                              r"picker|packer|loader|driver|janitor|custodian|security officer|guard|general labou?r|"
                              r"warehouse worker|event staff|part[- ]time|hourly|seasonal|per diem|temporary)\b", re.I)
# Work whose object is labor itself (staffing hours and shifts), so any frontline role is part of it.
_LABOR_WORK = re.compile(r"\b(?:hourly|labou?r|staff(?:ing)?|shifts?|workers?|workforce)\b", re.I)
# A new place that is offices, not where the work is done.
_OFFICE_SITE = re.compile(r"\b(?:headquarters|hq|offices?|hub|campus)\b", re.I)
_SITES_NAMED = re.compile(r"\b(?:locations?|sites?|stores?|branch(?:es)?|facilit(?:y|ies)|plants?|properties)\b", re.I)
_HOURLY_TYPES = {"hourly", "part_time", "shift", "seasonal", "temporary"}
_TOP_ROLE = re.compile(r"\b(?:chief executive|ceo|president|founder|co-founder|managing director|general manager)\b", re.I)
_PLANNED = re.compile(r"\b(?:intent to|intends to|plans? to|planning to|will (?:open|launch|acquire|expand|enter|hire)|"
                      r"to open|agreement to acquire|agrees to acquire|definitive agreement|coming soon|set to)\b", re.I)
_STOP = set("""a an and the of in on at to for with from by or as is are be their them they its it this that these those
our your we you who what which while across including include includes such other more most many any each every
company companies business businesses team teams customer customers client clients people work works working
own owns run runs running manage manages managing plan plans planning make makes provide provides offer offers
offering help helps need needs needed use uses using serve serves serving based like also into through about
large small mid market enterprise enterprises segment level high new them themselves operate operates operating
plan launch launches optimize create creates orchestrate build builds deliver delivers prepare organize handle
require requires shifting date dates peak peaks ensure improve increase drive grow scale support supports
""".split())


def _words(text):
    out = set()
    for w in re.findall(r"[a-z][a-z-]{3,}", (text or "").lower()):
        if w in _STOP or w.endswith("selves"):
            continue
        w = w[:-3] + "y" if w.endswith("ies") else w[:-1] if w.endswith("s") and not w.endswith("ss") else w
        if w not in _STOP:
            out.add(w)
    return out


def functions_of(text):
    return [f for f, rx in _FUNCTION_RE if rx.search(text or "")]


def frontline_title(title):
    """An hourly or shift role, by its title."""
    return bool(_FRONTLINE_TITLE.search(title or ""))


def role_function(title):
    """The function a role's title names: from its head phrase (before a comma, dash or bracket) when that names
    one ("Enterprise Account Executive, Growth" is sales), else the rest; the last function named, as the head
    noun ("Growth Sales" is sales); and "<function> operations" is that function's own operations ("People
    Operations Manager" is people)."""
    parts = [p for p in re.split(r"\s*[,(–—|]\s*|\s+-\s+", title or "") if p.strip()]
    if parts and _FRONTLINE_TITLE.search(parts[0]):
        parts = parts[:1]  # "Bartender - Arena $15/hr": the pay or place after an hourly role names no function
    for part in parts or [""]:
        hits = sorted(((m.start(), f) for f, rx in _FUNCTION_RE for m in rx.finditer(part)), key=lambda x: x[0])
        if not hits:
            continue
        last = hits[-1][1]
        if last == "operations" and len(hits) > 1 and hits[-2][1] != "operations":
            return hits[-2][1]
        return last
    return None


def lens(icp, plan=None, buyer_roles=(), seller=None):
    """The seller segment an event is read against, from the ICP (a dict or model), the target plan and
    buyer roles kept with the run, and the seller (its name and summary)."""
    icp = icp.model_dump() if hasattr(icp, "model_dump") else dict(icp or {})
    plan, seller = plan or {}, seller or {}
    offering = icp.get("seller_offering") or plan.get("offering") or seller.get("summary") or ""
    workflow = icp.get("workflow") or plan.get("need") or ""
    segment = icp.get("summary") or plan.get("segment") or ""
    roles = [r for r in (buyer_roles or []) if r]
    work_text = f"{workflow} {segment}"
    workflow_functions = list(dict.fromkeys(functions_of(workflow) or functions_of(segment)))
    # one function per role ("Marketing Operations Manager" is marketing)
    buyer_functions = list(dict.fromkeys(f for r in roles if (f := role_function(r)))) or workflow_functions
    key_text = f"{offering}|{segment}|{workflow}|{'|'.join(roles)}|{'|'.join(icp.get('offering_terms') or [])}"
    return {
        "seller_key": hashlib.sha256((seller.get("company") or offering).lower().encode()).hexdigest()[:12],
        "lens_key": hashlib.sha256(key_text.encode()).hexdigest()[:12],
        "seller": seller.get("company"), "offering": offering, "segment": segment, "workflow": workflow,
        "offering_terms": [t.lower() for t in icp.get("offering_terms") or [] if t],
        "workflow_technologies": list(icp.get("workflow_technologies") or []),
        "buyer_roles": roles, "buyer_functions": buyer_functions, "workflow_functions": workflow_functions,
        # The work's own objects (its verbs are stop words), and what the segment shares with the offering or
        # the workflow: its need, never the kind of company it describes ("software", a size, a place).
        "workflow_terms": sorted(_words(workflow)),
        "segment_terms": sorted(_words(segment) & (_words(offering) | _words(workflow))),
        # frontline work (serving, preparing, shifts) is done on site, so it grows with sites too
        "per_site": bool(_PER_SITE.search(work_text) or _FRONTLINE_WORK.search(work_text)),
        "go_to_market": bool(_GO_TO_MARKET.search(work_text)), "frontline": bool(_FRONTLINE_WORK.search(work_text)),
        "labor": bool(_LABOR_WORK.search(work_text)),
    }


def _text(event, quote=None):
    f = event.get("facts") or {}
    return " ".join(str(x) for x in (event.get("title"), f.get("role_title"), f.get("headline"), f.get("role"),
                                     f.get("product"), f.get("tool"), quote) if x)


def temporal(event, now, window_days=90):
    """current, historical, planned or technology_indicator: what kind of fact the event is, for timing."""
    f = event.get("facts") or {}
    if event["type"] == "technology" and event.get("subtype") == "planned":
        return "planned"
    if event["type"] in ("technology", "technology_change"):
        return "technology_indicator"
    from prospect.signals import events as ev
    when = ev.when(event)
    if when is not None and when < now - window_days * 86400:
        return "historical"
    if event["type"] == "hiring" and (f.get("active") is False or f.get("open") is False):
        return "historical"
    if _PLANNED.search(f"{event.get('title') or ''} {f.get('headline') or ''}"):
        return "planned"
    return "current"


def _dim(match, why):
    return {"match": bool(match), "why": why}


def _stem_match(title, terms):
    """A title word that starts with one of the work's own words ("Bartender" and "bars")."""
    return sorted({t for w in _words(title) for t in terms if len(t) >= 3 and w.startswith(t)})


def _role_dims(lz, title, level, function, frontline, top):
    """Workflow and buyer-role answers for a role (a posting, a leader named, a function growing)."""
    # A role is judged by its title's function, or as frontline work: single words of a title are too loose
    # ("Events Marketing Manager" isn't event staffing), and a board's department ("Business Operations" for
    # a deal desk) isn't the role's function. A frontline role is part of the work when labor is the work
    # itself, or when its title names the work ("Bartender" for work in bars).
    fn = role_function(title) if title else function
    frontline_in = frontline and lz["frontline"] and (lz["labor"] or bool(_stem_match(title, lz["workflow_terms"])))
    in_workflow = bool((fn and fn in lz["workflow_functions"]) or frontline_in)
    leader = level in ("executive", "management")
    buyer = bool(leader and fn and fn in lz["buyer_functions"])
    if in_workflow:
        why = (f"{fn} does the work ({_mid(lz['workflow']) or 'the workflow'})" if fn and fn in lz["workflow_functions"]
               else "a frontline role, and the work is frontline")
    else:
        why = f"{fn or 'this function'} isn't the function that does {lz['workflow'] or 'the workflow'}"
    buyer_why = (f"a {level} role in {fn or 'the work'}, which buys for the workflow"
                 + (f" (buyer roles: {', '.join(lz['buyer_roles'])})" if lz["buyer_roles"] else "") if buyer else
                 "a chief executive, not a buyer of the workflow" if top else
                 f"not a leader in a buying function ({', '.join(lz['buyer_functions']) or 'none known'})")
    return fn, _dim(in_workflow, why), _dim(buyer, buyer_why), leader


def assess(event, lz, now, window_days=90, quote=None):
    """One event for one seller lens: {relevance, dimensions, need, reasoning, temporal, ...}."""
    f = event.get("facts") or {}
    t, sub = event["type"], event.get("subtype")
    text = _text(event, quote)
    words = _words(text)
    offering_hit = next((o for o in lz["offering_terms"] if o and re.search(rf"\b{re.escape(o)}\b", text, re.I)), None)
    seg_words = sorted(words & set(lz["segment_terms"]))
    dims = {"offering": _dim(False, "doesn't touch the seller's category"),
            "segment": _dim(bool(seg_words), f"names what defines the segment ({', '.join(seg_words)})" if seg_words
                            else "doesn't name what defines the segment"),
            "workflow": _dim(False, "not the workflow itself"),
            "operational_need": _dim(False, ""), "buyer_role": _dim(False, "no buyer named or hired")}
    need, competitor = "", False
    if t == "hiring" or t == "hiring_change":
        title = f.get("role_title") or ""
        frontline = bool(_FRONTLINE_TITLE.search(title)) or bool(set(f.get("work_types") or []) & _HOURLY_TYPES)
        growth = t == "hiring_change" or sub == "hiring_surge"
        level = f.get("level") or (None if growth else "individual_contributor")
        function = f.get("function") or (f.get("segment") if f.get("segment") not in (None, "all") else None)
        fn, dims["workflow"], dims["buyer_role"], leader = _role_dims(lz, title, level, function, frontline, False)
        if growth:
            count = f.get("count") or (f"{f.get('recent')} postings against {f.get('before')}" if f.get("recent") else None)
            need = f"more postings in {fn or 'the company as a whole'} ({count or 'growth'})"
        elif leader:
            need = f"a new leader in {fn or 'a function'} (a posting for “{title}”): new leaders often set the team's tools"
        else:
            need = f"more capacity in {fn or ('frontline work' if frontline else 'a function')} (a posting for “{title}”)"
        served = dims["workflow"]["match"] or (fn in lz["buyer_functions"]) or (lz["go_to_market"] and fn == "sales") \
            or (growth and not fn)
        dims["operational_need"] = _dim(served, need + (" — the workflow scales with it" if served else
                                                        " — the workflow doesn't depend on it"))
    elif t == "leadership":
        role = f.get("role") or ""
        top = bool(_TOP_ROLE.search(role)) and f.get("level") != "board"
        fn, dims["workflow"], dims["buyer_role"], _ = _role_dims(lz, role, f.get("level"), None, False, top)
        if f.get("level") == "board":
            dims["buyer_role"] = _dim(False, "a board seat governs; it doesn't run or buy for the workflow")
        need = f"{f.get('person') or 'a person'} named {role or 'to a role'}"
        served = dims["buyer_role"]["match"] or top
        dims["operational_need"] = _dim(served, need + (": a new chief executive often revisits vendors" if top else
                                                        ": the buyer of the workflow changes" if served else
                                                        ": not a role that buys for the workflow"))
    elif t == "technology" or t == "technology_change":
        cat = f.get("category") or f.get("attribute")
        in_cat = cat in lz["workflow_technologies"]
        tool = f.get("tool") or "a tool"
        dims["offering"] = _dim(in_cat, f"runs {tool}, a {str(cat).replace('_', ' ')} tool: the category the workflow "
                                        f"runs on" if in_cat else f"{tool} isn't in a category the workflow runs on")
        dims["workflow"] = _dim(in_cat, f"its team works in {tool} for the workflow" if in_cat else "not the workflow")
        need = (f"it runs {tool} for {str(cat).replace('_', ' ')}" + (" (stated in a posting)" if sub == "in_use_stated"
                else " (planned)" if sub == "planned" else " (first observed)"))
        dims["operational_need"] = _dim(in_cat, need + (": a tool to complement or replace" if in_cat else ""))
    elif t == "funding":
        need = f"new capital{(' (' + str(f.get('amount') or f.get('round')) + ')') if f.get('amount') or f.get('round') else ''}"
        dims["operational_need"] = _dim(True, need + ": new capital usually funds growth; it doesn't say where")
    elif t == "new_location":
        office = bool(_OFFICE_SITE.search(text))
        need = f"a new {'office' if office else 'site'}" + (f" ({f['place']})" if f.get("place") else "")
        served = lz["per_site"] and not office
        dims["operational_need"] = _dim(served, need + (": a new site has to be staffed and run" if served else
                                                        ": offices, not where the work is done" if office else
                                                        ": the workflow doesn't grow with sites"))
    elif t == "geographic_expansion":
        need = "a new market" + (f" ({f['place']})" if f.get("place") else "")
        dims["operational_need"] = _dim(lz["go_to_market"], need + (": a new market has to be reached"
                                                                    if lz["go_to_market"] else
                                                                    ": a market isn't a site to staff or run"))
    elif t == "business_expansion":
        sites = bool(_SITES_NAMED.search(text))
        need = "an acquisition" + (" of sites" if sites else " (teams and products to bring to market)")
        served = lz["go_to_market"] or (lz["per_site"] and sites)
        dims["operational_need"] = _dim(served, need + (": the workflow grows with them" if served else
                                                        ": no sites named, and the workflow grows with sites"))
    elif t == "product_launch":
        if offering_hit:
            competitor = True
            dims["offering"] = _dim(True, f"the company launches “{offering_hit}”, the seller's own kind of offering: "
                                          f"a competitor, not a buyer")
        wf = sorted(words & set(lz["workflow_terms"]))
        need = f"a launch ({f.get('product') or event.get('title')}) to take to market"
        served = lz["go_to_market"] or bool(wf)
        dims["workflow"] = _dim(bool(wf) and not competitor, f"the launch names the work ({', '.join(wf)})" if wf
                                else "the launch doesn't name the work")
        dims["operational_need"] = _dim(served and not competitor, need + (": launches are marketed" if lz["go_to_market"]
                                                                         else ""))
    else:
        need = event.get("title") or t
        dims["operational_need"] = _dim(False, need)
    role_event = t in ("hiring", "hiring_change")
    if competitor:
        grade = "irrelevant"
    elif (dims["workflow"]["match"] or dims["buyer_role"]["match"]) and t != "product_launch":
        grade = "direct"
    elif dims["operational_need"]["match"] or dims["workflow"]["match"] or (dims["segment"]["match"] and not role_event):
        # a launch naming the work's words is about the company's own offering, not its need: indirect at most;
        # a title's words are too loose to place a role in the segment
        grade = "indirect"
    else:
        grade = "irrelevant"
    kind = temporal(event, now, window_days)
    return {"relevance": grade, "dimensions": dims, "need": need, "temporal": kind, "competitor": competitor,
            "reasoning": reasoning(event, lz, grade, dims, kind), "grader": "rules", "version": VERSION,
            "basis": INFERRED}


_KIND_WORDS = {"current": "", "historical": " (history: no longer current)", "planned": " (planned, not done yet)",
               "technology_indicator": " (an observed technology indicator, not a dated change)"}


def reasoning(event, lz, grade, dims, kind):
    """One paragraph: the fact, the need it suggests, how the seller's offering connects, and that it's inferred."""
    fact = f"{event.get('title')}{_KIND_WORDS.get(kind, '')}"
    offering = lz["offering"] or "the seller's offering"
    workflow = lz["workflow"] or "the workflow it supports"
    if grade == "irrelevant":
        why = dims["offering"]["why"] if dims["offering"]["match"] and "competitor" in dims["offering"]["why"] else \
            dims["operational_need"]["why"] or dims["workflow"]["why"]
        return f"{fact}. Not a signal for this seller: {why}."
    link = dims["buyer_role"]["why"] if dims["buyer_role"]["match"] else dims["workflow"]["why"] \
        if dims["workflow"]["match"] else dims["operational_need"]["why"] or dims["segment"]["why"]
    who = f" Buyer roles: {', '.join(lz['buyer_roles'])}." if lz["buyer_roles"] else ""
    return (f"{fact}. {'Directly' if grade == 'direct' else 'Indirectly'} relevant: {link}. "
            f"What the seller offers: {_clip(offering)}. The workflow it supports: {_clip(workflow)}.{who} "
            f"This is {INFERRED}.")


def _clip(text):
    t = " ".join((text or "").split()).rstrip(".")
    return t if len(t) <= 200 else t[:197].rsplit(" ", 1)[0] + "…"


def _mid(text):
    t = " ".join((text or "").split()).rstrip(".")
    t = t if len(t) <= 160 else t[:157].rsplit(" ", 1)[0] + "…"
    return t[0].lower() + t[1:] if len(t) > 1 and t[0].isupper() and not t[1].isupper() else t
