"""Timing and account prioritization for one seller segment (Phase 2.4, D-028 §3.4–3.5, D-032).

Three dimensions stay separate, never added together:
  fit       can they be a customer? (the fit tier and score: qualification's, unchanged here)
  timing    why now? the best signal cluster's timing score and tier, below
  coverage  how much could we check? the signal states and sources (lookback.py), shown beside

Timing score of one assessed event, 0–80, with no fit points (the tracker's score minus fit):
  strength       0–35  the event rule's strength
  relevance      0–30  direct 30, indirect 15 (irrelevant events get no score: they aren't signals)
  recency        0–10  10 up to 7 days old, 6 up to 14, 3 up to 30; only for current and planned events
  corroboration  0–5   evidence on at least two registrable domains (the event's own evidence only)
Tiers: Act now 60+, This week 40+, Watch. Gates, which cap the tier whatever the score:
  - an event supported only by third-party pages: at most This week (credibility is a gate, not points);
  - an observed technology indicator (not a dated change): at most This week;
  - a historical event (outside the window, or a closed vacancy): Watch;
  - a Needs review company: Watch, and never an outreach angle (owner, 2026-12-29).

Correlated events are one signal: a company's relevant events are grouped into clusters (postings of one
function, one funding round however many sources report it, one person's appointment, one launch, one
tool, one expansion), and a growth event joins its function's postings. The account takes its best
cluster's score, never a sum; the number of independent clusters is shown, never scored.

The order (blueprint, "Prioritization"): fit tier (High, then Medium; Needs review and Low apart, and Low
never ranks), then signal state (relevant signals found, then the rest together: "no signals found" is
not a penalty), then timing score, then fit score.
"""

from prospect.signals import events as ev
from prospect.signals import hiring, relevance

MAX = {"strength": 35, "relevance": 30, "recency": 10, "corroboration": 5}
RELEVANCE_POINTS = {"direct": 30, "indirect": 15, "irrelevant": 0}
TIERS = (("act_now", 60), ("this_week", 40), ("watch", 0))
TIER_LABELS = {"act_now": "Act now", "this_week": "This week", "watch": "Watch"}
TIER_RANK = {"act_now": 0, "this_week": 1, "watch": 2, None: 3}
FIT_GROUPS = {"High": 0, "Medium": 1, "Needs review": 2}
DAY = 86400.0


def recency_points(days):
    return 10 if days <= 7 else 6 if days <= 14 else 3 if days <= 30 else 0


def _registrable(url):
    from prospect.signals.web_news import registrable
    from urllib.parse import urlparse
    return registrable(urlparse(url or "").hostname or "")


def timing(event, assessment, evidence_urls, now):
    """{score, parts, tier, threshold_tier, caps: [why], age_days} for one assessed event, or None when the
    event isn't a signal for this seller (irrelevant)."""
    grade = assessment["relevance"]
    if grade == "irrelevant":
        return None
    kind = assessment["temporal"]
    when = ev.when(event)
    days = None if when is None else max(0, int((now - when) // DAY))
    domains = sorted({d for d in (_registrable(u) for u in evidence_urls) if d})
    parts = {"strength": max(0, min(MAX["strength"], int(event.get("strength") or 0))),
             "relevance": RELEVANCE_POINTS[grade],
             "recency": recency_points(days) if days is not None and kind in ("current", "planned") else 0,
             "corroboration": 5 if len(domains) >= 2 else 0}
    score = sum(parts.values())
    threshold = next(t for t, floor in TIERS if score >= floor)
    tier, caps = threshold, []
    if event.get("credibility") == "third_party":
        tier = _cap(tier, "this_week", caps, "supported only by third-party pages")
    if kind == "technology_indicator":
        tier = _cap(tier, "this_week", caps, "an observed technology indicator, not a dated change")
    if kind == "historical":
        tier = _cap(tier, "watch", caps, "history, not a current event")
    return {"score": score, "parts": parts, "max": dict(MAX), "threshold_tier": threshold, "tier": tier,
            "caps": caps, "age_days": days, "domains": domains}


def _cap(tier, limit, caps, why):
    if TIER_RANK[tier] < TIER_RANK[limit]:
        caps.append(why)
        return limit
    return tier


def cluster_key(event):
    """Events that describe one underlying happening share a key."""
    f, t, sub = event.get("facts") or {}, event["type"], event.get("subtype")
    if t in ("hiring", "hiring_change"):
        segment = f.get("segment") if f.get("segment") not in (None, "all") else None
        if t == "hiring_change" or sub == "hiring_surge":
            return f"hiring:{f.get('function') or segment or 'all'}"
        # The same reading of the title as the grade: hourly and shift roles are one push to staff, whatever the
        # board's department; otherwise the role's own function, then the board's.
        title = f.get("role_title") or ""
        if relevance.frontline_title(title):
            return "hiring:frontline"
        fn = relevance.role_function(title) or f.get("function") or segment
        return f"hiring:{fn or hiring.normalized(title)}"
    if t == "funding":
        return "funding"  # one round however many sources (the newsroom, a provider, reports) carry it
    if t == "leadership":
        return f"leadership:{hiring.normalized(f.get('person') or event.get('title'))}"
    if t in ("technology", "technology_change"):
        return f"technology:{(f.get('tool') or '').lower()}"
    if t in ("new_location", "geographic_expansion"):
        return f"expansion:{hiring.normalized(f.get('place') or event['id'])}"
    if t == "product_launch":
        return f"launch:{hiring.normalized(f.get('product') or event.get('title'))}"
    return f"{t}:{event['id']}"


def account(scored, fit, now=None):
    """The account's timing from its assessed events [(event, assessment, timing or None)]: its best cluster,
    the independent clusters, and what was set aside. Needs review is capped at Watch; Low gets nothing."""
    relevant = [(e, a, t) for e, a, t in scored if t is not None]
    clusters = {}
    for e, a, t in relevant:
        clusters.setdefault(cluster_key(e), []).append((e, a, t))
    ranked = []
    for key, members in clusters.items():
        members.sort(key=lambda m: (TIER_RANK[m[2]["tier"]], -m[2]["score"]))
        e, a, t = members[0]
        ranked.append({"key": key, "best_event_id": e["id"], "title": e.get("title"), "relevance": a["relevance"],
                       "temporal": a["temporal"], "score": t["score"], "tier": t["tier"], "events": len(members),
                       "event_ids": [m[0]["id"] for m in members]})
    ranked.sort(key=lambda c: (TIER_RANK[c["tier"]], -c["score"]))
    best = ranked[0] if ranked else None
    tier = best["tier"] if best else None
    caps = []
    if fit == "Needs review" and tier is not None:
        tier = _cap(tier, "watch", caps, "fit needs review: a person confirms the fit first")
    if fit not in FIT_GROUPS:
        tier, best = None, None
    return {"fit": fit, "signal_state": "relevant_signals_found" if best else "none_relevant",
            "timing_score": best["score"] if best else None, "tier": tier,
            "tier_label": TIER_LABELS.get(tier), "caps": caps, "best": best,
            "independent_signals": len(ranked), "clusters": ranked[:8],
            "events_assessed": len(scored), "irrelevant": len(scored) - len(relevant),
            "outreach_allowed": fit in ("High", "Medium") and best is not None}


def sort_key(row):
    """row: {"fit", "fit_score", "timing": account(...) or None}. Low and unresearched sort last, apart."""
    group = FIT_GROUPS.get(row.get("fit"), 3)
    t = row.get("timing") or {}
    found = t.get("signal_state") == "relevant_signals_found"
    return (group, 0 if found else 1, -(t.get("timing_score") or 0), -(row.get("fit_score") or 0))


def order(rows):
    """The ranked rows (High, then Medium), then Needs review apart, then the rest (Low never ranks)."""
    ranked = sorted(rows, key=sort_key)
    return {"ranked": [r for r in ranked if r.get("fit") in ("High", "Medium")],
            "needs_review": [r for r in ranked if r.get("fit") == "Needs review"],
            "not_ranked": [r for r in ranked if r.get("fit") not in FIT_GROUPS]}
