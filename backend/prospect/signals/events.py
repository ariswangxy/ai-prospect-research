"""Company events: one dated change at one company, with the observations that show it.

- Seller-independent: nothing here names a seller, a segment or a fit (D-028, owner 2026-12-29).
- The id is a fingerprint of company, type and key (the tracker's keys), so a replay or a second look-back
  never creates a duplicate: the event is confirmed (last_checked_at moves) and new evidence is added as
  corroborating.
- An event is never deleted. is_baseline and observed_via are set when it is first recorded and kept.
- Two dates, never mixed: published_at is when the company made it public (a posting, an announcement);
  occurred_at is the event's own date, only when the source states it. date_meaning says what each is
  (a posting date is not a hire date) and is shown with them.
"""

import hashlib
import time

# first_party: the company's own site, board or newsroom. company_release: its release on a newswire.
# structured_record: a provider's field (supporting). third_party: a publisher's report, corroborated.
CREDIBILITY = ("first_party", "company_release", "structured_record", "third_party")


def fingerprint(company_id, event_type, key):
    return hashlib.sha256(f"{company_id}|{event_type}|{key}".encode()).hexdigest()[:20]


def record(store, *, company_id, type, subtype, title, key, occurred_at, date_meaning, strength, credibility,
           facts, evidence, is_baseline, method, published_at=None, now=None):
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
        "occurred_at": occurred_at, "published_at": published_at, "date_meaning": date_meaning, "first_observed_at": now, "last_checked_at": now,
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


def when(e):
    """The time an event is known by: made public (published_at), else its own date, else (a tool newly
    detected on the site) when it was first detected: an observation date, never an adoption date."""
    return e.get("published_at") or e.get("occurred_at") or (e.get("facts") or {}).get("detected_at") or 0


def for_company(store, company_id, since=None, types=None):
    """The company's events, newest first (by when made public), optionally since a time and of some types."""
    rows = store.rows("events", company_id=company_id)
    rows = [r for r in rows if (since is None or when(r) >= since) and (not types or r["type"] in types)]
    return sorted(rows, key=lambda r: -when(r))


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


def corroborate(store, event_id, evidence, now=None):
    """Add evidence from another source to an event already recorded (the same role seen by a provider,
    the same round reported elsewhere). Returns how many rows were added."""
    now = time.time() if now is None else now
    have = {r["observation_id"] for r in store.rows("event_evidence", event_id=event_id)}
    added = 0
    for e in evidence:
        if e["observation_id"] in have:
            continue
        store.add_row("event_evidence", {"event_id": event_id, "observation_id": e["observation_id"],
                                         "role": "corroborating", "source_url": e.get("source_url"),
                                         "quote": e.get("quote")})
        have.add(e["observation_id"])
        added += 1
    store.update_rows("events", {"id": event_id}, last_checked_at=now)
    return added

