"""The company intelligence layer (engine 4): what research asks for and what scoring reads.

  refresh()   resolve the company's identity, then, unless its website was checked recently, ask the
              providers (prospect/sources) for its facts and store them as observations with history.
              Returns the facts an assessment may cite: ids, when, and what it cost.
  note_reading()  company-level facts the research call read (the name the site gives, what the
              company sells, with the verified quote), stored as observations too.
  for_assessment()  the observations a seller assessment cites, as they were when it was made.

Company facts never name a seller; a seller's assessment cites their ids (prospect/fact_checks.py).
Research cached before Phase 1a has no facts and scores exactly as it did.
"""

import time

from prospect import companies, config, observations, site_facts, sources


def name_on_page(name, title, text):
    from prospect.discovery import name_on_page as named  # discovery imports research, which imports this
    return named(name, title, text)

WEBSITE = "website"


def _fresh(source, now):
    days = observations.REFRESH_DAYS.get((source or {}).get("refresh_policy") or "page_7d", 7)
    return bool(source) and now - (source.get("last_checked_at") or 0) < days * 86400


def refresh(store, url, name=None, site=None, pages=(), fetchers=None, force=False, now=None):
    """The company's facts for an assessment made now: {"company_id", "observation_ids", "as_of",
    "reused", "requests", "pages_read", "found": counts}."""
    now = time.time() if now is None else now
    home = pages[0] if pages else None
    verified = bool(name and home and name_on_page(name, home.title, home.text))
    company_id = companies.resolve(store, url, name=name, final_url=home.url if home else None,
                                   name_verified=verified, now=now)
    src = observations.source(store, company_id, WEBSITE)
    if _fresh(src, now) and not force:
        ids = [o["id"] for o in observations.current(store, company_id, as_of=now) if not o["stale"]]
        return {"company_id": company_id, "observation_ids": ids, "as_of": now, "reused": True, "requests": 0,
                "pages_read": [], "found": {}}
    context = {"pages": list(pages), "site": site or {}, "store": store, "fetchers": fetchers, "name": name}
    categories = sorted({c for p in sources.providers() for c in p.categories})
    results, states = sources.gather(company_id, categories, context)
    requests, read, found = 0, [], {}
    for provider, got in results:
        sid = observations.touch_source(store, company_id, provider.key, got.locator if provider.key != WEBSITE else "",
                                        provider.refresh_policy, now=now,
                                        meta={"pages_read": got.pages_read[:20], "requests": got.requests,
                                              **(got.meta or {})})
        out = observations.record(store, company_id, got.observations, source_id=sid, pages_read=got.pages_read,
                                  categories_checked=[c for c in provider.categories], now=now)
        requests += got.requests
        read += got.pages_read
        if provider.key == WEBSITE:
            try:  # the technology read log (prospect/signals/tech.py): additive, never fails the facts
                from prospect.signals import tech
                tech.note_read(store, company_id, got.pages or [], now)
            except Exception:  # noqa: BLE001
                pass
        found = {k: found.get(k, 0) + out[k] for k in ("new", "confirmed", "superseded", "removed")}
        for o in got.observations:
            if o["category"] == "firmographic" and o["attribute"] == "parent_company":
                page = next((p for p in context["pages"] if p.url == o["source_url"]), None)
                linked = [a for a in (getattr(page, "assets", None) or []) if a.startswith("http")]
                companies.note_parent(store, company_id, o["value"]["name"],
                                      [companies.canonical(a) for a in linked], o["evidence"].get("quote"),
                                      o["source_url"], now=now)
    current = observations.current(store, company_id, as_of=now)
    for category, by in states.items():
        have = [o for o in current if o["category"] == category]
        checked = [k for k, state in by if state == "checked"]
        state = "found" if have else ("not_found" if checked else "not_available")
        observations.note_coverage(store, company_id, category, state, [f"{k}: {s}" for k, s in by], now=now)
    return {"company_id": company_id, "observation_ids": [o["id"] for o in current if not o["stale"]], "as_of": now,
            "reused": False, "requests": requests, "pages_read": read, "found": found}


def note_reading(store, company_id, profile, membership, pages, model=None, now=None):
    """Company-level facts the research call read: the name its site gives (an alias once the site
    shows it) and what it sells (the model's summary, kept with the passage it was verified against)."""
    now = time.time() if now is None else now
    name = (profile or {}).get("company_name")
    home = pages[0] if pages else None
    if name and home:
        companies.resolve(store, company_id, name=name, name_verified=name_on_page(name, home.title, home.text),
                          now=now)
    m = membership or {}
    if m.get("sells") and m.get("quote") and m.get("source_url"):
        sid = observations.touch_source(store, company_id, "research_reading", "", "monthly", now=now)
        observations.record(store, company_id, [{
            "category": "firmographic", "attribute": "offering", "value": {"summary": m["sells"][:200]},
            "source_url": m["source_url"], "evidence": {"quote": m["quote"][:300],
                                                        "context": "the model's summary of the quoted passage"},
            "verification": "verified_quote", "method": f"model:{model or config.OPENAI_MODEL}:research"}],
            source_id=sid, now=now)


def for_assessment(store, facts):
    """The observations an assessment cites ({"observation_ids", "as_of"} as refresh() gave them),
    each marked stale as of when the assessment was made."""
    if not facts or not facts.get("observation_ids"):
        return []
    return observations.by_ids(store, facts["observation_ids"], as_of=facts.get("as_of"))


def summary(store, company_id):
    """A company's record for display or review: identity, open facts by category, coverage, matches."""
    company = companies.get(store, company_id)
    if not company:
        return None
    facts = observations.current(store, company["id"])
    by = {}
    for o in facts:
        by.setdefault(o["category"], []).append(o)
    return {"company": company, "aliases": store.rows("company_aliases", company_id=company["id"]),
            "observations": by, "coverage": observations.coverage(store, company["id"]),
            "identity_matches": companies.matches(store, company["id"])}


__all__ = ["refresh", "note_reading", "for_assessment", "summary", "site_facts"]
