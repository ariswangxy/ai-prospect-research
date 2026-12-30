"""What a researched company shows about its signals (the UI comes in PR 2.5).

Only for companies whose fit is High, Medium or Needs review: Low fit is excluded. A Needs review
company shows its events but never an outreach recommendation (owner, 2026-12-29). Events are observed
facts and say what their date means. A seller's relevance and timing (PR 2.4) sit beside them, under
"assessment" and "timing", labelled inferred; why now and the angle come in PR 2.5.
"""

import time

from prospect.signals import WINDOW_DAYS, assess, events, lookback, tech

OUTREACH_FITS = ("High", "Medium")
LABELS = {"signals_found": "Signals found", "no_signals_found": "No signals found",
          "insufficient_coverage": "Insufficient coverage", "not_researched": "Not researched"}
SHOWN = 10


def for_companies(store, companies, fits, now=None, window_days=WINDOW_DAYS, lens=None, segment_key=None):
    """{company_id: view} for the eligible companies: companies are run rows, fits {domain: fit}. With a seller
    lens (relevance.lens) and its segment key (the run), each event also carries this seller's assessment,
    and each company its timing (PR 2.4): seller-specific, inferred, kept apart from the event's facts."""
    ids = {(c.get("facts") or {}).get("company_id"): fits.get(c["domain"]) for c in companies}
    ids = {cid: fit for cid, fit in ids.items() if cid and lookback.eligible(fit)}
    if not store or not ids:
        return {}
    checked = lookback.coverage(store, ids, window_days)
    now = time.time() if now is None else now
    out = {}
    for cid, fit in ids.items():
        states = checked.get(cid) or {}
        since = min((r["checked_at"] for r in states.values()), default=None)
        found = events.for_company(store, cid, since=(since - window_days * 86400) if since else None) if states else []
        evidence = events.evidence_of(store, [e["id"] for e in found[:SHOWN]])
        out[cid] = {
            "window_days": window_days,
            "checked_at": max((r["checked_at"] for r in states.values()), default=None),
            "outreach_allowed": fit in OUTREACH_FITS,
            "states": {t: {"state": (states.get(t) or {}).get("state") or "not_researched",
                           "label": LABELS[(states.get(t) or {}).get("state") or "not_researched"],
                           "reason": (states.get(t) or {}).get("reason"),
                           "sources_used": (states.get(t) or {}).get("sources_used") or []}
                       for t in lookback.SIGNAL_TYPES},
            "events": [_event(e, evidence.get(e["id"]) or []) for e in found[:SHOWN]],
            "more_events": max(0, len(found) - SHOWN),
            # Phase 2.3: what its site showed over time, and indicators (no longer detected, a possible
            # replacement): never shown as adoption, removal or a signal.
            "technology_history": tech.timeline(store, cid, now),
        }
        if lens is not None and states:
            judged = assess.company(store, cid, lens, segment_key or lens["lens_key"], fit, now=now,
                                    window_days=window_days)
            for e in out[cid]["events"]:
                e["assessment"] = judged["events"].get(e["id"])
            out[cid]["timing"] = judged["account"]
    return out


def _event(e, evidence):
    primary = evidence[0] if evidence else {}
    return {"id": e["id"], "type": e["type"], "subtype": e["subtype"], "title": e["title"],
            "occurred_at": e["occurred_at"], "published_at": e.get("published_at"), "date_meaning": e["date_meaning"],
            "kind": "observed_fact",
            "credibility": e["credibility"], "observed_via": e["observed_via"], "is_baseline": bool(e["is_baseline"]),
            "first_observed_at": e["first_observed_at"], "last_checked_at": e["last_checked_at"],
            "facts": e["facts"], "source_url": primary.get("source_url"), "quote": primary.get("quote"),
            "corroborating": max(0, len(evidence) - 1)}
