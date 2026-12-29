"""Announcement events and their coverage (Phase 2.2): the newsroom read, kept as company facts, and
the six announcement types' signal states.

- read(): reads the company's newsroom and feeds (prospect/sources/newsroom.py), at most once in 7 days,
  and stores every typed item as an observation: verified_quote when it is the company's own dated
  event with its detail, unverified (with the reason) otherwise. Items are never closed when they leave
  a feed: an announcement stays true.
- detect(): verified items published in the window become events. The publication date is
  published_at; occurred_at is set only when the text states the event's own date (to the day).
- states(): one of the four signal states per type. Unverified candidates, undated typed items, a
  newsroom that doesn't reach back across the window, or no newsroom at all are insufficient coverage:
  never "no signals".
"""

import hashlib
import re
import time
from datetime import datetime, timezone

from prospect import companies, config, observations
from prospect.signals import announcements, events
from prospect.sources import newsroom

TYPES = ("leadership", "funding", "geographic_expansion", "new_location", "product_launch", "business_expansion")
SOURCE = "newsroom"
FRESH_DAYS = 7
DAY = 86400.0
LABEL = {"leadership": "leadership appointment", "funding": "funding announcement",
         "geographic_expansion": "geographic expansion", "new_location": "new facility or location",
         "product_launch": "product launch", "business_expansion": "business expansion",
         "hiring": "hiring announcement"}


def _ts(day):
    if not day or len(day) != 10:
        return None
    try:
        return datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp()
    except ValueError:
        return None


def names(store, company_id, extra=()):
    company = companies.get(store, company_id) or {}
    aliases = [r["value"] for r in store.rows("company_aliases", company_id=company_id, kind="name")]
    return announcements.names_of(company.get("name"), company_id, [*aliases, *[e for e in extra if e]])


def read(store, company_id, site_url, link_texts, pages, fetchers, extra_names=(), now=None, force=False):
    """Read the newsroom unless it was read within FRESH_DAYS. Returns the source meta."""
    now = time.time() if now is None else now
    src = observations.source(store, company_id, SOURCE, company_id)
    if src and not force and now - (src["last_checked_at"] or 0) < FRESH_DAYS * DAY:
        return {**(src.get("meta") or {}), "reused": True}
    known = names(store, company_id, extra_names)
    got = newsroom.read(company_id, site_url, link_texts, pages, fetchers,
                        pick=lambda items: announcements.worth_reading(items, known, now))
    return record(store, company_id, got, known, now)


def record(store, company_id, got, known, now):
    """Store one newsroom read (prospect/sources/newsroom.read's result) as facts and source meta."""
    obs = announcements.observations_for(got["items"], known)
    typed_undated = sum(1 for o in obs if not o["value"].get("published"))
    meta = {"pages_read": got["read"][:10], "feeds": got["feeds"], "newsrooms": got["newsrooms"],
            "items": len(got["items"]), "dated": got["dated"], "oldest": got["oldest"], "newest": got["newest"],
            "typed": len(obs), "typed_undated": typed_undated, "requests": got["requests"],
            "seconds": got.get("seconds"), "timed_out": got["timed_out"], "notes": got["notes"][:6]}
    sid = observations.touch_source(store, company_id, SOURCE, company_id, refresh_policy="news_7d", meta=meta, now=now)
    observations.record(store, company_id, obs, source_id=sid, now=now)  # no pages_read: items are never closed
    return {**meta, "reused": False}


def candidates(store, company_id):
    rows = store.rows("observations", company_id=company_id, attribute="announcement")
    return [r for r in rows if r["superseded_by"] is None and (r["value"] or {}).get("first_party")]


# How well a date is attested: a release's dateline, then the item's own page, then a feed, then a listing.
_DATE_RANK = (("dateline", 0), ("article", 1), ("pubdate", 2), ("published", 2), ("issued", 2), ("datepublished", 2),
              ("date", 3), ("time", 3), ("url path", 4), ("link", 4), ("beside", 4))


def _date_rank(field):
    field = (field or "").lower()
    return next((rank for key, rank in _DATE_RANK if key in field), 5)


def _best_copies(rows):
    """One row per announcement (its headline): the copy with the best-attested date leads; the others
    corroborate. The same release in a feed and on its own page can carry different dates."""
    groups = {}
    for r in rows:
        groups.setdefault(((r["value"] or {}).get("type"), _key((r["value"] or {}).get("headline"))), []).append(r)
    out = []
    for group in groups.values():
        group.sort(key=lambda r: (0 if (r["value"] or {}).get("published") else 1,
                                  _date_rank((r["value"] or {}).get("published_field")), r["id"]))
        out.append((group[0], group[1:]))
    return out


def detect(store, company_id, now, window_days):
    """Record events for verified announcements published in the window. {type: counts}."""
    since = now - window_days * DAY
    out = {t: {"events": 0, "unverified": [], "undated": 0, "new_events": 0} for t in (*TYPES, "hiring")}
    for r, others in _best_copies(candidates(store, company_id)):
        v = r["value"]
        kind = v.get("type")
        if kind not in out:
            continue
        published = _ts(v.get("published"))
        if published is None:
            out[kind]["undated"] += 1
            continue
        if published < since or published > now + DAY:
            continue
        if v.get("status") != "verified":
            if v.get("owner") != "other_party" and (kind, v.get("subtype")) not in announcements._NOT_SIGNAL:
                out[kind]["unverified"].append(v.get("reason") or "unverified")
            continue
        occurred = _ts(v.get("event_date")) if v.get("event_date_precision") == "day" else None
        stated = v.get("event_date")
        meaning = (f"announced on the company's newsroom (publication date); the announcement gives the event's own "
                   f"date as {stated}" if stated else
                   "announced on the company's newsroom (publication date); the event's own date is not stated")
        key = f"news:{kind}:{_key(v.get('headline'))}"
        _, created = events.record(
            store, company_id=company_id, type=kind, subtype=v.get("subtype"), title=v.get("headline"), key=key,
            occurred_at=occurred, published_at=published, date_meaning=meaning,
            strength=announcements.STRENGTH[kind], credibility="first_party",
            facts={k: v.get(k) for k in ("headline", "published", "published_field", "event_date",
                                         "event_date_precision", "event_date_quote", "role", "level", "person",
                                         "amount", "round", "place", "product", "count", "owner_reason", "source")
                   if v.get(k) is not None},
            evidence=[{"observation_id": x["id"], "source_url": x["source_url"], "quote": (x["evidence"] or {}).get("quote")}
                      for x in [r, *others]],
            is_baseline=True, method="rule:signals.news:1", now=now)
        out[kind]["events"] += 1
        out[kind]["new_events"] += int(created)
    return out


def _key(headline):
    norm = " ".join(re.sub(r"[^a-z0-9 ]+", " ", (headline or "").lower()).split())
    return hashlib.sha256(norm.encode()).hexdigest()[:16]


def states(store, company_id, counts, now, window_days):
    """{type: (state, reason, sources_used)} for the announcement types, or {} when the newsroom wasn't
    read (they stay not researched)."""
    src = observations.source(store, company_id, SOURCE, company_id)
    if not src:
        return {}
    meta = src.get("meta") or {}
    used = [f"newsroom: {u}" for u in (meta.get("feeds") or meta.get("newsrooms") or meta.get("pages_read") or [])]
    since_day = datetime.fromtimestamp(now - window_days * DAY, timezone.utc).strftime("%Y-%m-%d")
    out = {}
    for kind in TYPES:
        c = counts[kind]
        if c["events"]:
            out[kind] = ("signals_found", None, used)
        elif c["unverified"]:
            out[kind] = ("insufficient_coverage", f"a possible {LABEL[kind]} couldn't be verified: {c['unverified'][0]}",
                         used)
        elif not (meta.get("feeds") or meta.get("newsrooms")) or not meta.get("items"):
            why = "no newsroom or news feed found on the company's own site"
            if meta.get("timed_out"):
                why = "the newsroom read ran out of time"
            out[kind] = ("insufficient_coverage", why, used)
        elif not meta.get("dated"):
            out[kind] = ("insufficient_coverage", f"the newsroom's {meta.get('items')} items have no publication date",
                         used)
        elif c["undated"]:
            out[kind] = ("insufficient_coverage", f"{c['undated']} possible {LABEL[kind]} items have no publication date",
                         used)
        elif (meta.get("oldest") or "9999") > since_day:
            out[kind] = ("insufficient_coverage", f"the newsroom's dated items reach back to {meta.get('oldest')} only, "
                         f"not across the {window_days} days", used)
        else:
            out[kind] = ("no_signals_found", f"{meta.get('dated')} dated newsroom items read, back to {meta.get('oldest')}; "
                         f"none is a {LABEL[kind]}", used)
    return out


def enabled():
    return config.NEWSROOM
