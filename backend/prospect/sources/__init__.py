"""Data providers (engine 5): one contract, replaceable (docs/ARCHITECTURE.md, "Data providers").

Every outside source of company facts implements Provider and returns observations in the shared
schema (prospect/observations.py). The rest of the product never imports a provider: it asks
gather() for categories of facts about a company. A provider that isn't available (no key, over
quota) is reported as "not available" and skipped, never an error, so a category it alone covers
reads "insufficient coverage", never "nothing found".

The company's own website is the first provider (sources/website.py). Paid providers (job and
company APIs, news search) are added as adapters plus a registry entry, and only after the coverage
framework measures them (D-010).
"""

import os
from dataclasses import dataclass, field
from typing import Protocol


@dataclass
class Lookup:
    """What one provider found for one company."""
    observations: list = field(default_factory=list)
    pages_read: list = field(default_factory=list)     # URLs actually read (for closing facts no longer there)
    pages: list = field(default_factory=list)          # the Page objects read, for providers that follow
    requests: int = 0                                  # network requests made (cached pages cost none)
    cost_usd: float = 0.0
    locator: str = ""                                  # what was looked up (a domain, a board token)
    notes: list = field(default_factory=list)
    credits: float = 0.0                               # a paid provider's own units charged (sources/budget.py)
    calls: list = field(default_factory=list)          # a paid provider's calls: endpoint, credits, seconds
    purposes_done: list | None = None                  # the purposes a paid provider answered (None: all asked)
    meta: dict = field(default_factory=dict)           # kept on the source row: e.g. each board's posting counts


class Provider(Protocol):
    key: str                 # "website", later "greenhouse", "theirstack", ...
    categories: tuple        # observation categories it can supply
    verification: str        # "verified_quote" (pages read) or "structured_record" (provider fields)
    refresh_policy: str      # how long its check stays fresh (prospect.observations.REFRESH_DAYS)

    # paid = True: never run by research's own gather(); only prospect/retrieval.py calls it, for the
    # criteria the free sources left open, within its credit caps (context["paid"]).

    def available(self) -> tuple:      # (True, "") or (False, why): a missing key is not an error
        ...

    def lookup(self, company_id, categories, context) -> Lookup:
        ...


_REGISTRY = []


def env_key(name):
    """A provider key from the environment, tidied of what pasting into a host's settings adds: whitespace,
    a trailing newline, or quotes around it. "" when unset. Never logged."""
    value = (os.environ.get(name) or "").strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
        value = value[1:-1].strip()
    return value


def status(store=None):
    """What an owner may check about the paid providers on this server, with no secret in it: whether each key
    is set, whether paid lookups can run here, the mode, and this month's credits left."""
    from prospect import config
    from prospect.sources import budget
    usable = budget.usable(store)
    out = {"mode": config.PAID_LOOKUPS, "caps_shared": usable,
           "why_not": None if usable else "paid lookups need the shared Postgres database on this host"}
    for key, env in (("theirstack", "THEIRSTACK_API_KEY"), ("tavily", "TAVILY_API_KEY")):
        provider = get(key)
        ok, why = provider.available() if provider else (False, "not registered")
        row = {"configured": bool(ok), "reason": None if ok else why,
               "ready": bool(ok and usable and config.PAID_LOOKUPS != "off")}
        if usable:
            row["credits_left_this_month"] = budget.left(store, key)
        out[key] = row
    return out


def register(provider):
    """Add a provider (in order of preference within each category)."""
    if not any(p.key == provider.key for p in _REGISTRY):
        _REGISTRY.append(provider)
    return provider


def unregister(key):
    _REGISTRY[:] = [p for p in _REGISTRY if p.key != key]


def providers(category=None):
    _defaults()
    return [p for p in _REGISTRY if category is None or category in p.categories]


def _defaults():
    if not any(p.key == "website" for p in _REGISTRY):
        from prospect.sources.website import WebsiteProvider
        _REGISTRY.insert(0, WebsiteProvider())
    from prospect import config
    if config.JOB_BOARDS and not any(p.key == "job_boards" for p in _REGISTRY):
        from prospect.sources.job_boards import JobBoardProvider
        _REGISTRY.insert(1, JobBoardProvider())
    if not any(p.key == "theirstack" for p in _REGISTRY):
        from prospect.sources.theirstack import TheirStackProvider
        _REGISTRY.append(TheirStackProvider())
    if not any(p.key == "tavily" for p in _REGISTRY):
        from prospect.sources.tavily import TavilyProvider
        _REGISTRY.append(TavilyProvider())


def get(key):
    return next((p for p in providers() if p.key == key), None)


def gather(company_id, categories, context, only=None):
    """Run every available provider for these categories: ([(provider, Lookup)], {category: [state per
    provider]}) where a state is "checked" or "not available: <why>". Paid providers run only when
    context["paid"] is set (prospect/retrieval.py); only: these provider keys alone."""
    results, states = [], {c: [] for c in categories}
    for p in providers():
        wanted = [c for c in categories if c in p.categories]
        if not wanted or (only is not None and p.key not in only):
            continue
        if getattr(p, "paid", False) and not context.get("paid"):
            for c in wanted:
                states[c].append((p.key, "not requested: paid, used only for open criteria"))
            continue
        ok, why = p.available()
        if not ok:
            for c in wanted:
                states[c].append((p.key, f"not available: {why}"))
            continue
        try:
            found = p.lookup(company_id, wanted, context)
        except Exception as exc:  # one failing provider never sinks the others
            for c in wanted:
                states[c].append((p.key, f"failed: {type(exc).__name__}"))
            continue
        results.append((p, found))
        if found.pages:  # later providers (the job boards) see the pages this one read
            context = {**context, "more_pages": list(context.get("more_pages") or []) + list(found.pages)}
        for c in wanted:
            states[c].append((p.key, "checked"))
    return results, states
