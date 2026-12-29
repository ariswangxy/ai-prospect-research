"""What the company panel shows beside the score (no model call, nothing inferred):

  why()           "Why this company": assembled from what its own pages state (verified quotes) and the
                  criteria still open. Phase 1b writes it in the research call; until then it is assembled.
  intelligence()  the company facts the assessment cites, each with its source, how it was verified, when
                  it was observed and last checked, and how often it is refreshed.
  missing()       criteria still open, what was checked for each, and what could still answer it
                  (the routing of prospect/retrieval.py), so "Research deeper" can be offered.

Company facts never name a seller; this module only reads them for display.
"""

from prospect import observations
from prospect.fact_checks import supporting_only

_ORDER = ("firmographic", "headcount", "funding", "hiring", "technology", "business_activity", "leadership",
          "expansion", "product_launch")
_PER_CATEGORY = 8
_HIDDEN = {("hiring", "posting_text_classes"), ("firmographic", "name")}
_ACTIVITY = {"webinars": "Runs webinars", "events": "Runs or hosts events", "gated_content": "Publishes gated content",
             "podcast": "Has a podcast", "newsletter": "Sends a newsletter", "volume": "States its volume"}


def source_of(o):
    """(label, kind) for where a fact came from: kind is first_party, provider or third_party."""
    method, ev = o.get("method") or "", o.get("evidence") or {}
    if method.startswith("provider:theirstack"):
        return "TheirStack", "provider"
    if ev.get("found_by") == "tavily":
        return ("Web search, another site", "third_party") if ev.get("third_party") else \
            ("Web search, its own site", "first_party")
    if method.startswith("rule:job_boards"):
        return "Its job board", "first_party"
    if method.startswith("model:"):
        return "Research reading", "first_party"
    return "Company website", "first_party"


def verified_as(o):
    if (o.get("evidence") or {}).get("third_party"):
        return "Quote found on another site: supporting only"
    return {"verified_quote": "Quote verified on the page", "observed_on_site": "Seen in its page code",
            "structured_record": "Provider record: supporting only"}.get(o.get("verification"), "Not verified")


def _money(n):
    if not n:
        return None
    return f"${n / 1e9:.1f}B" if n >= 1e9 else f"${n / 1e6:.0f}M" if n >= 1e6 else f"${n:,.0f}"


def describe(o):
    """One line for a fact, from its typed value: what it says, not what it means for a seller."""
    c, a, v = o["category"], o["attribute"], o.get("value") or {}
    if c == "headcount":
        return v.get("phrase") or (f"{v['count']:,} employees" if v.get("count") else "Headcount")
    if c == "firmographic":
        if a == "location":
            return f"{'Headquarters: ' if v.get('kind') == 'headquarters' else ''}{v.get('place')}"
        if a == "industry":
            return f"Industry: {v.get('name')}"
        if a == "offering":
            return f"Sells: {v.get('summary')}"
        if a == "parent_company":
            return f"Part of {v.get('name')}"
        if a == "recruiting_agency":
            return "A recruiting agency"
        return v.get("phrase") or a.replace("_", " ").capitalize()
    if c == "funding" and a == "summary":
        parts = [p for p in (_money(v.get("total_usd")) and f"{_money(v.get('total_usd'))} raised in total",
                             v.get("stage") and v["stage"].replace("_", " ").title(),
                             v.get("last_round_date") and f"last round {v['last_round_date']}") if p]
        return "Funding: " + ", ".join(parts) if parts else "Funding"
    if c == "hiring":
        if a == "job_posting":
            kinds = ", ".join(k.replace("_", "-") for k in v.get("work_types") or [])
            state = "" if v.get("open") is None else (" · open" if v.get("open") else " · closed")
            return f"Job: {v.get('title')}{f' ({kinds})' if kinds else ''}{state}"
        if a == "work_type":
            return f"Hires for {str(v.get('type', '')).replace('_', '-')} work"
        if a == "posting_volume":
            return (f"{v.get('postings'):,} job postings found, {v.get('last_30_days') or 0} in the last 30 days "
                    "(postings across sources, not distinct roles)")
        if a == "posting_count":
            what = "describing hourly, part-time, seasonal or temporary work" if v.get("filter") == "hourly" \
                else f"with {str(v.get('filter', '')).removeprefix('function:')} titles"
            return f"{v.get('postings')} postings since {v.get('since')} {what} (all sources)"
        if a == "posting_trend":
            return f"{v.get('postings')} postings, quarter from {v.get('period')}"
        return a.replace("_", " ").capitalize()
    if c == "technology":
        level = v.get("level")
        how = {"posting_mentions": f"named in {v.get('jobs')} of its job postings ({v.get('confidence')} confidence)",
               "adopted_stated": "its own job posting says its team runs it",
               "mentioned_in_posting": "named in a job posting: not adoption"}.get(level, "loaded on its site")
        return f"{v.get('tool')}: {how}"
    if c == "business_activity":
        if a == "stated_practice":
            return f"Its job posting states: {(o.get('evidence') or {}).get('quote', '')[:140]}"
        return _ACTIVITY.get(a, a.replace("_", " ").capitalize())
    if a == "news":
        return v.get("headline") or c.replace("_", " ").capitalize()
    return a.replace("_", " ").capitalize()


def intelligence(facts, as_of=None):
    """The company's facts as panel rows, by category: [{category, items: [{text, quote, source_url,
    source, source_kind, verification, observed_at, last_checked_at, stale, refresh_days}]}]."""
    by = {}
    trend = []
    for o in facts or []:
        if (o["category"], o["attribute"]) in _HIDDEN or o["category"] == "first_party_usage" or o.get("valid_until"):
            continue
        if o["attribute"] == "posting_trend":
            trend.append(o)
            continue
        label, kind = source_of(o)
        ev = o.get("evidence") or {}
        by.setdefault(o["category"], []).append({
            "id": o["id"], "text": describe(o), "quote": ev.get("quote"), "source_url": o.get("source_url"),
            "source": label, "source_kind": kind, "verification": verified_as(o), "supporting_only": supporting_only(o),
            "observed_at": o.get("observed_at"), "last_checked_at": o.get("last_checked_at"),
            "stale": bool(o.get("stale")), "refresh_days": observations.REFRESH_DAYS.get(o.get("refresh_policy"), 30)})
    if trend:
        points = sorted(trend, key=lambda o: o["value"].get("period") or "")
        last = points[-1]
        series = ", ".join(f"{o['value']['period'][:7]}: {o['value']['postings']}" for o in points[-6:])
        by.setdefault("hiring", []).append({
            "id": last["id"], "text": f"Postings per quarter (all sources): {series}", "quote": None,
            "source_url": last.get("source_url"), "source": "TheirStack", "source_kind": "provider",
            "verification": verified_as(last), "supporting_only": True, "observed_at": last.get("observed_at"),
            "last_checked_at": last.get("last_checked_at"), "stale": bool(last.get("stale")),
            "refresh_days": observations.REFRESH_DAYS.get(last.get("refresh_policy"), 30)})
    out = []
    for cat in _ORDER:
        items = by.get(cat) or []
        if items:
            items.sort(key=lambda i: (i["supporting_only"], -(i["last_checked_at"] or 0)))
            out.append({"category": cat, "label": cat.replace("_", " ").capitalize(), "items": items[:_PER_CATEGORY],
                        "more": max(len(items) - _PER_CATEGORY, 0)})
    return out


def why(company, scored):
    """2-3 sentences from verified quotes: what its own pages state, and what is still open. Never a
    claim the quotes don't make."""
    breakdown = scored.get("breakdown") or []
    if company.get("status") != "done" or not breakdown:
        return None
    m = company.get("membership") or {}
    name = company.get("name") or company.get("domain")
    parts = []
    if m.get("sells") and m.get("quote"):
        parts.append({"text": f"{name} sells {m['sells'].rstrip('.')}.", "quote": m["quote"],
                      "source_url": m.get("source_url")})
    direct = [b for b in breakdown if b["evidence"] == "direct"]
    direct.sort(key=lambda b: (not b.get("required"), -(b.get("weight") or 0)))
    for b in direct[:2]:
        if b.get("quote"):
            parts.append({"text": f"{b['label']}: stated on {'its own pages' if not b.get('from_facts') else 'its facts'}.",
                          "quote": b["quote"], "source_url": b.get("source_url")})
    implied = [b["label"] for b in breakdown if b["evidence"] == "indirect"]
    open_required = [b["label"] for b in breakdown if b.get("required") and b["evidence"] in ("missing", "indirect")]
    if open_required:
        tail = f"Still to confirm before outreach: {', '.join(open_required[:3])}."
    elif implied:
        tail = f"Implied, not stated: {', '.join(implied[:3])}."
    else:
        tail = None
    return {"points": parts, "open": tail, "assembled": True}


def missing(scored, plan_rows=None, coverage=None):
    """Open criteria and what could still answer each: [{criterion_id, label, required, state, tried,
    available}], plus categories no source covered."""
    rows = {r["criterion_id"]: r for r in plan_rows or []}
    out = []
    for b in scored.get("breakdown") or []:
        state = "missing" if b["evidence"] == "missing" else ("needs_direct" if b.get("required")
                                                              and b["evidence"] == "indirect" else None)
        if not state:
            continue
        row = rows.get(b["criterion_id"]) or {}
        steps = row.get("steps") or []
        tried = [f"{s['label']}: {s.get('result') or s['status']}" for s in steps
                 if s["status"] in ("checked", "done", "reused", "nothing", "failed", "blocked")]
        available = sorted({s["label"] for s in steps if s["status"] in ("available", "skipped")})
        out.append({"criterion_id": b["criterion_id"], "label": b["label"], "required": bool(b.get("required")),
                    "state": state, "tried": tried, "available": available,
                    "researched_deeper": bool(row.get("outcome"))})
    rows = coverage.values() if isinstance(coverage, dict) else (coverage or [])
    gaps = [{"category": c["category"], "state": c["state"]} for c in rows
            if c.get("state") == "not_available" and c["category"] in _ORDER]
    return {"criteria": out, "coverage": gaps}


def coverage_for(store, companies):
    """{company_id: coverage rows} for a run's companies, in one query."""
    ids = sorted({(c.get("facts") or {}).get("company_id") for c in companies} - {None})
    if not store or not ids:
        return {}
    out = {}
    for row in store.rows("coverage_checks", where=(f"company_id IN ({', '.join('?' * len(ids))})", ids)):
        out.setdefault(row["company_id"], []).append(row)
    return out


def panel(company, scored, facts, coverage=None):
    """The three panel blocks for one researched company."""
    if company.get("status") != "done":
        return {}
    return {"why": why(company, scored), "intelligence": intelligence(facts),
            "missing_info": missing(scored, company.get("evidence_plan"), coverage)}


__all__ = ["panel", "coverage_for", "why", "intelligence", "missing", "describe", "source_of"]
