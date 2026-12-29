"""Company facts as observations (engine 4): one fact about one company, from one source, with its
evidence, dates, verification and refresh policy. Seller-independent: nothing here names a seller,
a segment or a fit. Seller assessments cite observation ids (prospect/fact_checks.py).

An observation (as given to record()):
  category       one of CATEGORIES
  attribute      e.g. employee_count, location, job_posting, tool, webinars
  value          a JSON object, typed per attribute (e.g. {"min": 1200, "phrase": "over 1,200 employees"})
  key            for attributes with many values (tools, postings, places): what tells two apart
  source_url     the page or record it came from
  evidence       {"quote": ...} (a passage of that page) or {"asset": ...} (a URL the page loads), plus context
  verification   verified_quote | observed_on_site | structured_record | unverified | refuted
  method         rule:<name> or model:<model>:<version>
  observed_at    when the fact was stated or happened, if known (else when first seen)
  refresh_policy a key of REFRESH_DAYS (default per category)

History (D-022): the id is a fingerprint of company, category, slot and value, so the same fact seen
again is the same row (last_checked_at and last_confirmed_at move). The slot is what the value is
about: the attribute itself for single-valued ones (employee_count), else attribute:key (one tool,
one posting, one place). A slot whose value changes gets a new row; the old one is closed
(valid_until, superseded_by), so headcount over time is the slot's history.
A many-valued fact no longer on a page that was read again is closed (valid_until), never deleted.
A stale observation (last checked longer ago than its policy) is still returned, marked stale, and is
refreshed before it supports a new decision.
"""

import hashlib
import json
import time

CATEGORIES = ("firmographic", "headcount", "hiring", "technology", "leadership", "funding", "expansion",
              "product_launch", "business_activity", "first_party_usage")
VERIFICATIONS = ("verified_quote", "observed_on_site", "structured_record", "unverified", "refuted")
REFRESH_DAYS = {"page_7d": 7, "news_7d": 7, "daily_monitored": 1, "monthly": 30, "firmographic_90d": 90,
                "on_demand": 30}
DEFAULT_POLICY = {"firmographic": "firmographic_90d", "headcount": "monthly", "hiring": "page_7d",
                  "technology": "monthly", "leadership": "monthly", "funding": "monthly", "expansion": "monthly",
                  "product_launch": "monthly", "business_activity": "monthly", "first_party_usage": "on_demand"}
# Attributes holding one value at a time: a new value supersedes the old.
SINGLE = {("headcount", "employee_count"), ("firmographic", "location_count"), ("firmographic", "offering"),
          ("firmographic", "headquarters"), ("firmographic", "parent_company"), ("firmographic", "name"),
          ("headcount", "employee_count_estimate"), ("funding", "summary")}
# First-party usage (authorized connectors, later) is never mixed with public facts unless asked for.
PRIVATE = ("first_party_usage",)


def _now(now):
    return time.time() if now is None else now


def slot(o):
    """What one value of an attribute is: the attribute itself if single-valued, else attribute:key."""
    if (o["category"], o["attribute"]) in SINGLE:
        return o["attribute"]
    return f"{o['attribute']}:{o.get('key') or json.dumps(o['value'], sort_keys=True)}".lower()


def fingerprint(company_id, o):
    raw = f"{company_id}|{o['category']}|{slot(o)}|{json.dumps(o['value'], sort_keys=True)}"
    return hashlib.sha256(raw.encode()).hexdigest()[:20]


def validate(o):
    if o.get("category") not in CATEGORIES:
        raise ValueError(f"unknown category {o.get('category')!r}")
    if o.get("verification") not in VERIFICATIONS:
        raise ValueError(f"unknown verification {o.get('verification')!r}")
    if not o.get("attribute") or not isinstance(o.get("value"), dict):
        raise ValueError("an observation needs an attribute and a value object")
    if o.get("verification") == "verified_quote" and not (o.get("evidence") or {}).get("quote"):
        raise ValueError("verified_quote needs a quote")
    if o.get("refresh_policy", DEFAULT_POLICY[o["category"]]) not in REFRESH_DAYS:
        raise ValueError(f"unknown refresh policy {o.get('refresh_policy')!r}")


def source_id(company_id, kind, locator=""):
    return hashlib.sha256(f"{company_id}|{kind}|{locator}".encode()).hexdigest()[:16]


def touch_source(store, company_id, kind, locator="", refresh_policy="monthly", changed=False, status="active",
                 meta=None, now=None):
    """Record that a source was checked now; its id."""
    now = _now(now)
    sid = source_id(company_id, kind, locator)
    old = store.row("sources", id=sid)
    store.put_row("sources", {"id": sid, "company_id": company_id, "kind": kind, "locator": locator, "status": status,
                              "refresh_policy": refresh_policy, "last_checked_at": now,
                              "last_changed_at": now if changed or not old else old["last_changed_at"],
                              "meta": {**((old or {}).get("meta") or {}), **(meta or {})}})
    return sid


def source(store, company_id, kind, locator=""):
    return store.row("sources", id=source_id(company_id, kind, locator))


def record(store, company_id, observations, source_id=None, pages_read=(), categories_checked=(), now=None):
    """Store what one check of a source found. pages_read and categories_checked say what was looked
    at, so a many-valued fact from a re-read page that is no longer there is closed (not deleted).
    Returns {"ids": [the current ids found], "new", "confirmed", "superseded", "removed"}."""
    now = _now(now)
    out = {"ids": [], "new": 0, "confirmed": 0, "superseded": 0, "removed": 0}
    chosen, seen_slots = [], set()
    for o in observations:
        validate(o)
        s = (o["category"], slot(o))
        if s in seen_slots:
            continue  # one value per slot and check: the first given wins (extractors order by page)
        seen_slots.add(s)
        chosen.append(o)
    for o in chosen:
        oid = fingerprint(company_id, o)
        old = store.row("observations", id=oid)
        if old and old["company_id"] != company_id:  # moved by a merge: same fact, now this company's
            old = None
        if old:
            fields = {"last_checked_at": now, "last_confirmed_at": now}
            if old["valid_until"] is not None:  # seen again after it was closed: open again
                fields.update(valid_until=None, superseded_by=None,
                              evidence={**(old["evidence"] or {}), "reappeared_at": now})
            store.update_rows("observations", {"id": oid}, **fields)
            out["confirmed"] += 1
        else:
            store.put_row("observations", {
                "id": oid, "company_id": company_id, "category": o["category"], "attribute": o["attribute"],
                "slot": slot(o), "value": o["value"], "observed_at": o.get("observed_at") or now,
                "first_seen_at": now, "last_checked_at": now, "last_confirmed_at": now, "valid_until": None,
                "superseded_by": None, "source_id": source_id, "source_url": o.get("source_url"),
                "evidence": o.get("evidence") or {}, "verification": o["verification"],
                "method": o.get("method") or "rule:unknown",
                "refresh_policy": o.get("refresh_policy") or DEFAULT_POLICY[o["category"]]})
            out["new"] += 1
        # The slot's earlier value (a new headcount, a posting whose kind of work changed) is closed.
        if True:
            for prev in store.rows("observations", company_id=company_id, category=o["category"], slot=slot(o),
                                   valid_until=None):
                if prev["id"] != oid:
                    store.update_rows("observations", {"id": prev["id"]}, valid_until=now, superseded_by=oid)
                    out["superseded"] += 1
        out["ids"].append(oid)
    found = set(out["ids"])
    pages = {u.rstrip("/") for u in pages_read}
    for category in categories_checked:
        for prev in store.rows("observations", company_id=company_id, category=category, valid_until=None):
            if (prev["id"] not in found and prev["source_id"] == source_id and (prev["source_url"] or "").rstrip("/") in pages
                    and (prev["category"], prev["attribute"]) not in SINGLE):
                store.update_rows("observations", {"id": prev["id"]}, valid_until=now)
                out["removed"] += 1
    return out


def stale(o, as_of=None):
    """True when the observation was last checked longer ago than its refresh policy allows."""
    return _now(as_of) - (o.get("last_checked_at") or 0) > REFRESH_DAYS.get(o.get("refresh_policy"), 30) * 86400


def current(store, company_id, categories=None, include_private=False, as_of=None):
    """The company's open observations, oldest first, each with "stale" set."""
    rows = store.rows("observations", company_id=company_id, valid_until=None, order="first_seen_at")
    return [{**r, "stale": stale(r, as_of)} for r in rows
            if (not categories or r["category"] in categories) and (include_private or r["category"] not in PRIVATE)]


def by_ids(store, ids, as_of=None):
    """Observations by id, in the order given (missing ids skipped), each with "stale" set."""
    ids = [i for i in dict.fromkeys(ids or [])]
    if not ids:
        return []
    found = {}
    for start in range(0, len(ids), 200):
        part = ids[start:start + 200]
        for r in store.rows("observations", where=(f"id IN ({', '.join('?' for _ in part)})", part)):
            found[r["id"]] = {**r, "stale": stale(r, as_of)}
    return [found[i] for i in ids if i in found]


def history(store, company_id, category, attribute):
    """Every observation of an attribute, open or closed, oldest first: e.g. headcount over time."""
    return store.rows("observations", company_id=company_id, category=category, attribute=attribute,
                      order="first_seen_at")


def note_coverage(store, company_id, category, state, sources_used, reason=None, now=None):
    """What was checked for a category: found, not_found, not_available (no provider could check it)."""
    store.put_row("coverage_checks", {"company_id": company_id, "category": category, "checked_at": _now(now),
                                      "state": state, "sources_used": list(sources_used), "reason": reason})


def coverage(store, company_id):
    return {r["category"]: r for r in store.rows("coverage_checks", company_id=company_id)}
