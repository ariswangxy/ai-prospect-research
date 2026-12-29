"""Company events: one dated change at one company, with the observations that show it.

- Seller-independent: nothing here names a seller, a segment or a fit (D-028, owner 2026-12-29).
- The id is a fingerprint of company, type and key (the tracker's keys), so a replay or a second look-back
  never creates a duplicate: the event is confirmed (last_checked_at moves) and new evidence is added as
  corroborating.
- An event is never deleted. is_baseline and observed_via are set when it is first recorded and kept.
- date_meaning says what occurred_at is (a posting date is not a hire date): it is shown with the date.
"""

import hashlib
import time

CREDIBILITY = ("first_party", "structured_record", "third_party")


def fingerprint(company_id, event_type, key):
    return hashlib.sha256(f"{company_id}|{event_type}|{key}".encode()).hexdigest()[:20]


def record(store, *, company_id, type, subtype, title, key, occurred_at, date_meaning, strength, credibility,
           facts, evidence, is_baseline, method, now=None):
    """Store or confirm one event. evidence: [{"observation_id", "source_url", "quote"}], primary first.
    Returns (event_id, created)."""
    if credibility not in CREDIBILITY:
        raise ValueError(f"unknown credibility {credibility!r}")
    if not evidence:
        raise ValueError("an event needs at least one observation")
    now = time.time() if now is None else now
    eid = fingerprint(company_id, type, key)
    created = store.add_row("events", {
        "id": eid, "company_id": company_id, "type": type, "subtype": subtype, "title": title,
        "occurred_at": occurred_at, "date_meaning": date_meaning, "first_observed_at": now, "last_checked_at": now,
        "observed_via": "lookback" if is_baseline else "monitor", "is_baseline": int(bool(is_baseline)),
        "strength": int(strength), "credibility": credibility, "facts": facts, "method": method})
    if not created:
        store.update_rows("events", {"id": eid}, last_checked_at=now)
    have = {r["observation_id"] for r in store.rows("event_evidence", event_id=eid)}
    for i, e in enumerate(evidence):
        if e["observation_id"] in have:
            continue
        role = "primary" if created and i == 0 else "corroborating"
        store.add_row("event_evidence", {"event_id": eid, "observation_id": e["observation_id"], "role": role,
                                         "source_url": e.get("source_url"), "quote": e.get("quote")})
        have.add(e["observation_id"])
    return eid, created


def for_company(store, company_id, since=None, types=None):
    """The company's events, newest first (by occurred_at), optionally since a time and of some types."""
    rows = store.rows("events", company_id=company_id)
    rows = [r for r in rows if (since is None or (r["occurred_at"] or 0) >= since) and (not types or r["type"] in types)]
    return sorted(rows, key=lambda r: -(r["occurred_at"] or 0))


def evidence_of(store, event_ids):
    """{event_id: [evidence rows, primary first]} in one query."""
    ids = list(dict.fromkeys(event_ids))
    if not ids:
        return {}
    out = {}
    for start in range(0, len(ids), 200):
        part = ids[start:start + 200]
        for r in store.rows("event_evidence", where=(f"event_id IN ({', '.join('?' for _ in part)})", part)):
            out.setdefault(r["event_id"], []).append(r)
    for rows in out.values():
        rows.sort(key=lambda r: r["role"] != "primary")
    return out
