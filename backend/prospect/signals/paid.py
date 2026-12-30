"""The paid signal check (Phase 2.3): owner only, on demand, within the providers' credit caps.

For one researched company whose fit isn't Low, after the free look-back:
  - TheirStack (one company record: funding and the tools its postings name; its monthly postings for
    the company and per function; its newest postings in the window as evidence), only when a type it
    can inform isn't already answered by the company's own sources;
  - Tavily searches for the business-event types still insufficient (signals/web_news.py).
Then the look-back runs again on what is stored. Nothing here runs for a visitor, or in research's own
pass: PAID_LOOKUPS "off" stops it, and every call is held to the caps (sources/budget.py) first.
"""

import time

from prospect import config, observations
from prospect.signals import WINDOW_DAYS, lookback, news, web_news
from prospect.sources import budget


class NotAllowed(Exception):
    """Paid lookups can't run here: not the owner, turned off, or no shared database for the caps."""


ANNOUNCEMENT_TYPES = news.TYPES
THEIRSTACK_INFORMS = ("hiring", "hiring_change", "funding", "technology")


def allowed(store, owner):
    if not owner:
        return False, "paid lookups are for the owner only"
    if config.PAID_LOOKUPS == "off":
        return False, "paid lookups are turned off on this server"
    if not budget.usable(store):
        return False, "paid lookups need the shared database for their caps"
    return True, ""


def _open(states):
    """Signal types the free sources couldn't answer: insufficient coverage or not researched (no row). A type
    they answered, with signals or with none, is never searched again with paid credits."""
    return [t for t in lookback.SIGNAL_TYPES
            if ((states.get(t) or {}).get("state") or "not_researched") in ("insufficient_coverage", "not_researched")]


def check(store, company_id, *, owner, name, fetchers, providers=("theirstack", "tavily"), theirstack=None,
          tavily=None, now=None, window_days=WINDOW_DAYS):
    """Run the paid providers for the company's open signal types. Returns {"providers": {key: what it
    did}, "states": {type: state}, "seconds"}. Raises NotAllowed."""
    ok, why = allowed(store, owner)
    if not ok:
        raise NotAllowed(why)
    started, now = time.monotonic(), time.time() if now is None else now
    states = lookback.coverage(store, [company_id], window_days).get(company_id) or {}
    if not states:
        states = lookback.snapshot(store, company_id, now=now, window_days=window_days)
    open_types = _open(states)
    out = {"open_before": open_types, "providers": {}}
    if "theirstack" in providers and set(open_types) & set(THEIRSTACK_INFORMS):
        from prospect.sources.theirstack import TheirStackProvider
        from prospect.technology import categories
        purposes = {"company": sorted(categories()), "analytics": True, "jobs_recent": window_days}
        got = TheirStackProvider(theirstack).lookup(company_id, ("funding", "hiring", "technology"),
                                                    {"store": store, "purposes": purposes})
        sid = observations.touch_source(store, company_id, "theirstack_signals", company_id, refresh_policy="monthly",
                                        meta={"credits": got.credits, "notes": got.notes[:8],
                                              "purposes": got.purposes_done}, now=now)
        observations.record(store, company_id, got.observations, source_id=sid, now=now)
        out["providers"]["theirstack"] = {"credits": got.credits, "observations": len(got.observations),
                                          "notes": got.notes}
    missing = [t for t in open_types if t in ANNOUNCEMENT_TYPES]
    if "tavily" in providers and missing:
        from prospect.sources.tavily import Tavily
        client = tavily or Tavily(store=store)
        if client.store is None:
            client.store = store
        start = len(client.calls)
        meta = web_news.search(store, company_id, news.names(store, company_id, [name]), name or company_id.split(".")[0],
                               missing, fetchers, client, now=now)
        out["providers"]["tavily"] = {"credits": sum(c["credits"] for c in client.calls[start:]), **meta}
    after = lookback.snapshot(store, company_id, now=now, window_days=window_days)
    out["states"] = {t: (after.get(t) or {}).get("state") for t in lookback.SIGNAL_TYPES}
    out["seconds"] = round(time.monotonic() - started, 2)
    return out
