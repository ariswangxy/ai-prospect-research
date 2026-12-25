"""Verified seller profiles, reused across sessions for SELLER_CACHE_DAYS.

Researching a seller (reading its site, saving the profile) is the costliest part of a first
message. A profile whose facts were verified on the seller's own website is stored here, by site,
and offered to later sessions that name the same company or website, unless the user asks for a
refresh.

What is stored is only what the seller's public website says: the company, its website, its
verified facts (each with its quote and page) and the organisations its own site names as
customers, partners or logos (each with its evidence and page). Never the summary or the opportunities (the agent
writes those, and they may carry what a user said), never unverified facts, never anything the
user wrote: private instructions stay in their own session.
"""

import re
import time

from prospect import config
from prospect.safety import domain_of, normalize_url
from prospect.website import company_named, mentioned_domains, site_root

INDEX = "seller-index"
MAX_INDEX = 500
FACT_KEYS = ("category", "text", "offering", "source_url", "quote", "verified", "seen_on")
CUSTOMER_KEYS = ("name", "relationship", "evidence", "source_url", "industry", "use_case", "problem", "domain",
                 "verified", "basis")

REFRESH = re.compile(
    r"\b(refresh|re-?research|re-?read|re-?check|update|redo|reload)\b[^.?!]{0,40}"
    r"\b(seller|profile|site|website|company|research|info|information)\b"
    r"|\b(fresh|new|latest|up-to-date)\b[^.?!]{0,20}\b(profile|research|look)\b", re.I)


def wants_refresh(message):
    return bool(REFRESH.search(message or ""))


def _key(website):
    root = site_root(domain_of(normalize_url(website or "")) or "")
    return f"seller:{root}" if root else None


def _name(company):
    return " ".join(re.findall(r"[a-z0-9]+", (company or "").lower()))


def put(store, seller, now=None):
    """Store the verified part of a saved seller profile. Returns True if stored."""
    key = _key((seller or {}).get("website"))
    facts = [{k: f.get(k) for k in FACT_KEYS} for f in (seller or {}).get("facts") or [] if f.get("verified")]
    if not (store and key and facts and seller.get("company")):
        return False
    now = now or time.time()
    customers = [{k: c.get(k) for k in CUSTOMER_KEYS} for c in seller.get("customers") or [] if c.get("verified")]
    store.put_meta(key, {"company": seller["company"], "website": seller["website"], "facts": facts,
                         "customers": customers, "cached_at": min(seller.get("cached_at") or now, now)})
    index = store.get_meta(INDEX) or {}
    index.pop(_name(seller["company"]), None)  # newest last, so the cap drops the oldest
    index[_name(seller["company"])] = key
    store.put_meta(INDEX, dict(list(index.items())[-MAX_INDEX:]))
    return True


def get(store, website=None, company=None, now=None):
    """A fresh profile by website or company name, or None."""
    key = _key(website) if website else (store.get_meta(INDEX) or {}).get(_name(company))
    entry = store.get_meta(key) if key else None
    if not entry or (now or time.time()) - entry.get("cached_at", 0) > config.SELLER_CACHE_DAYS * 86400:
        return None
    return entry


def offer(store, texts, now=None):
    """A fresh cached profile for a company or website the user wrote, or None."""
    if not store:
        return None
    for domain in sorted(mentioned_domains(texts)):
        if found := get(store, website=domain, now=now):
            return found
    for name in reversed(list((store.get_meta(INDEX) or {}).keys())):
        if company_named(name, texts) and (found := get(store, company=name, now=now)):
            return found
    return None


def as_seller(entry):
    """A cached entry as the session's seller profile."""
    return {"company": entry["company"], "website": entry["website"], "summary": "",
            "facts": [dict(f) for f in entry["facts"]], "customers": [dict(c) for c in entry.get("customers") or []],
            "opportunities": [], "cached_at": entry["cached_at"]}


def prepare(session, message, store, emit=lambda text: None, now=None):
    """At the start of a turn: on an explicit refresh, forget the session's seller so it is
    researched again; otherwise, if no seller is saved, offer a fresh cached one in the briefing
    (session["seller_offer"], internal). Returns "refresh", "offered" or None."""
    session.pop("seller_offer", None)
    if wants_refresh(message):
        if session.get("seller"):
            session["seller"] = None
            emit("Refreshing the seller profile from its website")
        return "refresh"
    if session.get("seller") or config.SELLER_CACHE_DAYS <= 0:
        return None
    texts = [m["text"] for m in session["messages"] if m["role"] == "user"]
    entry = offer(store, texts, now=now)
    if not entry:
        return None
    session["seller_offer"] = entry
    return "offered"


def take_offer(session, named):
    """set_target named the offered company: it becomes the session's seller. True if taken."""
    entry = session.get("seller_offer")
    if session.get("seller") or not entry or not named:
        return False
    if not (company_named(named, [entry["company"]]) or company_named(entry["company"], [named])):
        return False
    session["seller"] = as_seller(entry)
    session.pop("seller_offer", None)
    return True
