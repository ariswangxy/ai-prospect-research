"""Assess a company's events for one seller segment and store the result (Phase 2.4, D-032).

The events stay the company's facts; each assessment is a separate, seller-specific row in
`signal_assessments` (relevance, the five dimensions, reasoning, timing, tier, grader, version, when),
keyed by the event, the segment (the run) and the seller's inputs, so later changes add rows and never
rewrite one. Rules only: no model, no network.
"""

import hashlib
import time

from prospect.signals import WINDOW_DAYS, events, prioritize, relevance


def _id(event_id, segment_key, lens_key):
    return hashlib.sha256(f"{event_id}|{segment_key}|{lens_key}|{relevance.VERSION}".encode()).hexdigest()[:24]


def company(store, company_id, lz, segment_key, fit, now=None, window_days=WINDOW_DAYS, persist=True):
    """{"account": prioritize.account(...), "events": {event_id: assessment + timing}} for one company and one
    seller lens. Events from the window (and undated technology indicators) are assessed; with persist, each
    assessment is stored once."""
    now = time.time() if now is None else now
    found = events.for_company(store, company_id, since=now - window_days * 86400)
    evidence = events.evidence_of(store, [e["id"] for e in found])
    scored, per_event = [], {}
    for e in found:
        rows = evidence.get(e["id"]) or []
        a = relevance.assess(e, lz, now, window_days, quote=(rows[0] if rows else {}).get("quote"))
        t = prioritize.timing(e, a, [r.get("source_url") for r in rows], now)
        scored.append((e, a, t))
        per_event[e["id"]] = {**a, "timing": t}
        if persist and store is not None:
            try:
                store.add_row("signal_assessments", {
                    "id": _id(e["id"], segment_key, lz["lens_key"]), "event_id": e["id"], "company_id": company_id,
                    "seller_key": lz["seller_key"], "segment_key": segment_key, "lens_key": lz["lens_key"],
                    "relevance": a["relevance"], "temporal": a["temporal"], "dimensions": a["dimensions"],
                    "reasoning": a["reasoning"], "timing": t, "tier": (t or {}).get("tier"), "grader": a["grader"],
                    "version": a["version"], "assessed_at": now})
            except Exception:  # noqa: BLE001 - a read-only store still shows the assessment
                pass
    return {"account": prioritize.account(scored, fit, now), "events": per_event}


def stored(store, segment_key, company_id=None):
    match = {"segment_key": segment_key, **({"company_id": company_id} if company_id else {})}
    return store.rows("signal_assessments", **match)
