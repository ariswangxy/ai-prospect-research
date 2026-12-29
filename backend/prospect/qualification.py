"""Qualification: the separate questions that decide whether a company could be a seller's customer.

No AI here. Research (prospect/enrichment.py) gathers verified quotes; technology observed on the
company's pages comes from code (prospect/technology.py). This module answers each question on its
own, with its evidence and how strong that evidence is, and prospect/scoring.py turns the answers
into a fit:

  1. identity   Is this the correct company?
  2. sells      What does the company sell?
  3. workflow   Does it do the relevant work itself?
  4. need       Is there evidence of the operational need?
  5. criteria   Does it meet the required ICP criteria?
  6. role       Is it a competitor, an adjacent vendor or a potential buyer?
  7. unknowns   What is still unknown?

Evidence levels (D-015, as the owner refined it):
  direct         states it about this company in plain words;
  strong         strong supporting evidence: implies it (a quote that only implies the criterion,
                 or two independent supporting facts that agree);
  weak           weak supporting evidence: related, but doesn't show it on its own (a passage set
                 aside, technology observed on site by itself);
  contradictory  states the opposite in plain words;
  unknown        nothing found, or nothing relevant.
Missing or irrelevant evidence is "unknown" or "weak", never "contradictory": only a contradictory
answer can count against a company. Technology observed on site is supporting evidence of adoption
or activity; it never proves an internal workflow, purchasing authority or intent on its own.

Each piece of evidence is a reference shaped like a Phase 1a observation (docs/ARCHITECTURE.md):
kind (quote or observation), category, attribute, value, quote, source URL, verification,
observed_at and level. The answers are a seller assessment: they cite company facts and are kept
apart from them.

Competitors are found from seller-derived offering terms (ground_terms, matches): phrases the
agent takes from the seller's own saved profile when it sets the segment, kept only when the
seller's saved text supports every word. No seller, company or industry is written here.
"""

import re

LEVELS = ("direct", "strong", "weak", "contradictory", "unknown")
VERSION = 1

# --- seller-derived offering terms --------------------------------------------------------------

# Words too general to name a kind of offering on their own: a one-word term must be specific.
GENERIC = {"ai", "app", "apps", "platform", "platforms", "software", "solution", "solutions", "service",
           "services", "system", "systems", "tool", "tools", "technology", "technologies", "product", "products",
           "company", "business", "data", "online", "digital", "cloud", "smart", "automated", "automation",
           "management", "support", "team", "teams", "customer", "customers", "marketing", "sales", "operations"}
_FILLER = {"a", "an", "the", "and", "or", "of", "for", "in", "on", "with", "to", "by", "at", "as", "your", "our", "its"}
MAX_TERMS = 10
PREFIX = 5  # letters two words must share to count as one word ("automates" and "automation")


def _words(text):
    return [w for w in re.findall(r"[a-z0-9]+", (text or "").lower().replace("’", "'"))]


def _root(word):
    return word[:PREFIX] if len(word) > PREFIX else word


def _content(term):
    return [w for w in _words(term) if w not in _FILLER]


def ground_terms(terms, seller_text):
    """(kept, dropped): the offering terms the seller's saved text supports: at least half of each
    term's content words found there (a word by its first letters, a short one as the start of a
    saved word: "gen" in "generation"), so its usual forms stay ("routing platform" for a "routing
    system") and a phrase with nothing from the profile goes. A one-word term must be found and
    specific. Order kept, no repeats, at most MAX_TERMS. dropped: [(term, reason)]."""
    saved = set(_words(seller_text))
    roots = {_root(w) for w in saved}

    def found(word):
        return _root(word) in roots or (len(word) >= 3 and any(w.startswith(word) for w in saved))

    kept, dropped, seen = [], [], set()
    for term in terms or []:
        term = re.sub(r"\s+", " ", (term or "").strip().lower())[:60]
        words = _content(term)
        if not words or term in seen:
            continue
        seen.add(term)
        if len(words) == 1 and (words[0] in GENERIC or len(words[0]) < 5):
            dropped.append((term, "too general on its own"))
        elif sum(found(w) for w in words) * 2 < len(words):
            dropped.append((term, "not in the seller's saved profile"))
        elif len(kept) < MAX_TERMS:
            kept.append(term)
    return kept, dropped


def _pattern(term):
    words = _content(term)
    return re.compile(r"\b" + r"[\s\-/]+(?:(?:and|&|of|for|to|the)[\s\-/]+)?".join(
        re.escape(_root(w)) + r"[a-z0-9]*" for w in words) + r"\b", re.I)


def matches(text, terms):
    """The offering terms that appear in the text as phrases (each word by its first letters, in
    order, adjacent), e.g. "route planning" in "Route-planning tools"."""
    text = (text or "").lower()
    return [t for t in terms or [] if _content(t) and _pattern(t).search(text)]


# Head nouns that name no kind on their own: "a software vendor" is the kind "software".
_KIND_GENERIC = {"company", "companies", "vendor", "vendors", "provider", "providers", "business", "businesses",
                 "organisation", "organisations", "organization", "organizations", "firm", "firms",
                 "group", "groups", "brand", "brands", "operator", "operators", "player", "players",
                 "kind", "type", "one", "ones", "enterprise", "enterprises"}
# Words that end the noun phrase naming the kind ("software companies with a lean team").
_PHRASE_END = re.compile(r"\b(?:with|that|who|which|whose|for|serving|in|of|on|at|from|where|selling|running|"
                         r"offering|using|whom|via|by|to)\b|[,;:(]")


def _heads(phrase):
    """The kind words of a description: the head noun of each conjunct of its first noun phrase,
    the word before a generic head ("software" in "B2B software companies")."""
    first = _PHRASE_END.split((phrase or "").lower(), 1)[0]
    heads = set()
    for part in re.split(r"\band\b|\bor\b|/|&", first):
        words = [w for w in _words(part) if w not in _FILLER]
        while words and words[-1] in _KIND_GENERIC and len(words) > 1:
            words.pop()
        if words and words[-1] not in _KIND_GENERIC:
            heads.add(_root(words[-1]))
    return heads


def shared_kind(other_kind, segment):
    """The kind words an "outside" verdict's other kind shares with the segment it is said to be
    outside of: a "B2B software vendor" said not to be one of "B2B software companies" contradicts
    nothing, while a "B2B marketing agency" is another kind. Empty when the heads differ."""
    return sorted(_heads(other_kind) & _heads(segment))


# --- evidence references -----------------------------------------------------------------------

def quote_ref(attribute, quote, source_url, level, value=None, category="business_activity"):
    return {"kind": "quote", "category": category, "attribute": attribute, "value": value, "quote": quote,
            "source_url": source_url, "verification": "verified_quote", "level": level}


def observation_ref(obs, level):
    return {"kind": "observation", "category": obs.get("category", "technology"), "attribute": obs.get("attribute"),
            "value": obs.get("value"), "quote": obs.get("evidence"), "source_url": obs.get("source_url"),
            "verification": obs.get("verification", "observed_on_site"), "observed_at": obs.get("observed_at"),
            "level": level}


def criterion_level(evidence):
    """The level of a criterion's evidence, from scoring's kind: direct, indirect (strong),
    contradicts (contradictory), set aside (weak) or missing (unknown)."""
    return {"direct": "direct", "indirect": "strong", "contradicts": "contradictory"}.get(
        evidence["evidence"], "weak" if evidence.get("set_aside") else "unknown")


# --- the questions -----------------------------------------------------------------------------

# A name made of a generic word and a letter or number, or a stock example name (prospect/discovery.py
# rejects them before research; research of older runs may still carry one).
def _placeholder(name):
    from prospect.discovery import placeholder_name
    return placeholder_name(name)


def identity(company):
    """Is this the correct company? confirmed: discovery's name and the name the site gives agree,
    or the user gave the website; placeholder: a generic or stock name; mismatch: the two names share
    no distinctive word; unconfirmed: no name to check."""
    found = ((company.get("discovery") or {}).get("name") or "").strip()
    own = ((company.get("profile") or {}).get("company_name") or "").strip()
    name = found or own or (company.get("name") or "").strip()
    if name and _placeholder(name):
        return {"answer": "placeholder", "level": "contradictory", "name": name,
                "evidence": [], "note": f"“{name}” is a placeholder name, not an organisation's own"}
    if found and own:
        from prospect.discovery import name_on_page
        agree = name_on_page(found, own, "") or name_on_page(own, found, "")
        if not agree:
            return {"answer": "mismatch", "level": "weak", "name": found, "evidence": [],
                    "note": f"Found as “{found}”, but its site calls itself “{own}”"}
    if not name:
        return {"answer": "unconfirmed", "level": "unknown", "name": None, "evidence": []}
    return {"answer": "confirmed", "level": "direct", "name": name, "evidence": []}


def sells(membership):
    """What does the company sell? The model's reading of its own site, with the passage behind it."""
    text = (membership.get("sells") or "").strip() or None
    quote = membership.get("overlap_quote") or membership.get("quote")
    source = membership.get("overlap_source") or membership.get("source_url")
    evidence = [quote_ref("sells", quote, source, "direct" if text else "weak", value=text)] if quote else []
    return {"answer": text, "level": ("direct" if text and quote else "weak" if text else "unknown"),
            "evidence": evidence}


def workflow(membership, technology, icp, need_direct, facts=(None, None)):
    """Does it do the work itself? direct: a verified passage shows it, or a stored company fact
    states it (hourly work, an activity: prospect/fact_checks.workflow_support); strong: a fact that
    implies it, or technology for that work observed on its site and a need criterion confirmed
    directly (two independent supports); weak: the technology alone; unknown: none of these."""
    from prospect.technology import relevant
    evidence = []
    fact_level, fact = facts or (None, None)
    if membership.get("workflow_quote"):
        evidence.append(quote_ref("workflow", membership["workflow_quote"], membership.get("workflow_source"),
                                  "direct"))
    elif fact_level == "direct":
        evidence.append({**quote_ref("workflow", fact["quote"], fact["source_url"], "direct"),
                         "kind": "observation", "observation_ids": fact["observation_ids"], "note": fact["note"]})
    tech = relevant(technology, getattr(icp, "workflow_technologies", None) or [])
    if evidence:
        level = "direct"
    elif fact_level == "strong":
        level = "strong"
        evidence.append({**quote_ref("workflow", fact["quote"], fact["source_url"], "strong"),
                         "kind": "observation", "observation_ids": fact["observation_ids"], "note": fact["note"]})
    elif tech and need_direct:
        level = "strong"
    elif tech:
        level = "weak"
    else:
        level = "unknown"
    evidence += [observation_ref(o, "weak" if level != "strong" else "strong") for o in tech]
    return {"answer": {"direct": "shown", "strong": "supported", "weak": "technology only",
                       "unknown": "unknown"}[level], "level": level, "evidence": evidence,
            "technology": [o["value"] for o in tech]}


def need(breakdown):
    """Evidence of the operational need: the need criteria's best level."""
    items = [b for b in breakdown if b.get("basis") == "need"]
    if not items:
        return {"answer": "not asked", "level": "unknown", "criteria": []}
    levels = [criterion_level(b) for b in items]
    best = next((lv for lv in ("direct", "strong", "contradictory", "weak") if lv in levels), "unknown")
    return {"answer": {"direct": "shown", "strong": "implied", "contradictory": "contradicted", "weak": "unclear",
                       "unknown": "unknown"}[best], "level": best,
            "criteria": [{"id": b.get("criterion_id"), "label": b["label"], "level": criterion_level(b)} for b in items]}


def criteria(breakdown):
    """Does it meet the required ICP criteria? met, open (some unknown or only implied) or failed (one
    contradicted), with each required criterion's level."""
    required = [{"id": b.get("criterion_id"), "label": b["label"], "level": criterion_level(b)}
                for b in breakdown if b.get("required")]
    levels = [r["level"] for r in required]
    answer = ("failed" if "contradictory" in levels else "open" if any(lv != "direct" for lv in levels)
              else "met")
    return {"answer": answer, "required": required}


def role(membership, workflow_answer, icp):
    """Competitor, adjacent vendor or potential buyer, from what it sells against the seller's
    offering terms and the model's quoted reading:
      - competitor: its own text names one of the seller's offering terms, with a verified passage
        on what it sells (or, without terms, the model's "same" with a quote, as before terms);
      - possible competitor: the model said "same" but no offering term appears: a reviewer decides;
      - adjacent vendor: it sells other things to the people who do the work (quoted). One whose own
        site shows it does the work itself is not excluded for it;
      - other kind: its site shows it is another kind of organisation (named, quoted);
      - buyer: none of these; unclear: its kind isn't shown."""
    terms = list(getattr(icp, "offering_terms", None) or [])
    text = " ".join(x for x in (membership.get("sells"), membership.get("overlap_quote"), membership.get("quote")) if x)
    quoted = bool(membership.get("overlap_quote") or membership.get("quote"))
    hit = matches(text, terms) if quoted else []
    overlap, status = membership.get("overlap"), membership.get("status")
    # Only the research's own quoted reading shows a vendor or another kind does the work itself: a
    # stored fact (hourly work on a vendor's careers page) may describe the work it sells.
    does_work = workflow_answer["level"] == "direct" and bool(membership.get("workflow_quote"))
    quote = membership.get("overlap_quote") or membership.get("quote")
    source = membership.get("overlap_source") or membership.get("source_url")
    evidence = [quote_ref("sells", quote, source, "direct", value=membership.get("sells"))] if quote else []
    if hit:
        answer, level, basis = "competitor", "direct", f"sells {hit[0]}, the seller's own kind of offering"
    elif overlap == "same" and membership.get("overlap_quote") and not terms:
        answer, level, basis = "competitor", "strong", "its site shows it sells the seller's kind of offering"
    elif overlap == "same":
        answer, level, basis = ("possible_competitor", "weak",
                                "judged to sell the same, but none of the seller's offering terms appears in what it sells")
    elif overlap == "adjacent" and membership.get("overlap_quote"):
        answer, level, basis = ("adjacent_vendor_doing_work" if does_work else "adjacent_vendor", "direct",
                                "it sells to the people who do this work")
    elif status == "outside":
        answer, level, basis = ("other_kind_doing_work" if does_work else "other_kind", "contradictory",
                                f"its site shows it is {membership.get('other_kind') or 'another kind of organisation'}")
    elif status == "in_segment":
        answer, level, basis = "buyer", "direct", "its site shows it is the segment's kind of organisation"
    else:
        answer, level, basis = "unclear", "unknown", "its site doesn't show what kind of organisation it is"
    return {"answer": answer, "level": level, "basis": basis, "terms_matched": hit, "evidence": evidence}


def unknowns(breakdown, answers, technology_checked):
    out = [b["label"] for b in breakdown if criterion_level(b) in ("unknown", "weak")]
    if answers["sells"]["level"] == "unknown":
        out.append("What it sells")
    if answers["workflow"]["level"] in ("unknown", "weak"):
        out.append("Whether it does this work itself")
    if answers["identity"]["answer"] in ("unconfirmed", "mismatch"):
        out.append("Whether this is the company that was found")
    if not technology_checked:
        out.append("Technology on its site (not checked)")
    return out


def stored_technology(observations):
    """Technology observations from the company-facts store, in the research record's shape."""
    return [{"category": "technology", "attribute": o["attribute"], "value": o["value"].get("tool"),
             "level": "observed", "source_url": o.get("source_url"), "evidence": (o.get("evidence") or {}).get("asset"),
             "observed_at": o.get("observed_at"), "verification": o.get("verification"), "id": o.get("id")}
            for o in observations or [] if o.get("category") == "technology" and not o.get("stale")
            and (o.get("value") or {}).get("level") != "mentioned_in_posting"]  # a posting naming a tool isn't adoption


def assess(company, icp, breakdown, workflow_facts=(None, None)):
    """The seven answers for one company and segment (a seller assessment citing company facts).
    workflow_facts: (level, fact) from prospect.fact_checks.workflow_support, for stored facts."""
    membership = company.get("membership") or {}
    technology = company.get("technology") or stored_technology(company.get("observations"))
    need_answer = need(breakdown)
    answers = {"version": VERSION, "identity": identity(company), "sells": sells(membership)}
    answers["workflow"] = workflow(membership, technology, icp, need_answer["level"] == "direct", workflow_facts)
    answers["need"] = need_answer
    answers["criteria"] = criteria(breakdown)
    answers["role"] = role(membership, answers["workflow"], icp)
    answers["unknowns"] = unknowns(breakdown, answers, bool(company.get("technology_checked") or technology
                                                            or company.get("observations")))
    return answers
