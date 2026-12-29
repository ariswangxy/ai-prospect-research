"""Evidence retrieval (engine 5's routing, Phase 1c): for the criteria a company's evidence leaves open,
decide which sources could answer each, and ask only those, free and first-party first.

  plan()  for each criterion still open (no evidence, or a required one only implied): the kinds of fact
          that could answer it (fact_checks.kinds), the sources that can supply each kind, and the best
          level each can reach. A source is asked only when it could improve the criterion's evidence:
          a provider record or a third-party page is supporting evidence (indirect, D-023, D-026), so for
          a required criterion that needs a direct statement only first-party sources are asked, unless
          the owner asks to research it deeper, when supporting evidence is gathered too and labelled.
  run()   asks the paid providers the plan picked (TheirStack, Tavily) within their credit caps
          (sources/budget.py), stores what they found as observations (with history and dedup), and
          returns the pages found for the model to read, the new fact ids and what each step did.

The model reads; code decides: the plan, the routing and the levels are code. The research call that
reads the pages found (research.py) can only answer with quotes verified on them, and an answer from a
third party's page is capped at indirect.
"""

import time

from prospect import config, fact_checks, observations, sources
from prospect.scoring import strength_of

LABELS = {"website": "Company website", "job_boards": "Its job boards", "site_pages": "More pages of its site",
          "theirstack": "TheirStack", "tavily_own_site": "Web search, its own site",
          "tavily_web": "Web search, other sites"}
PAID = {"theirstack", "tavily_own_site", "tavily_web"}
SUPPORTING = {"theirstack", "tavily_web"}  # what they find counts at most as indirect
# Kinds whose fact checks are indirect by nature (fact_checks.py): no source settles them from facts alone.
INDIRECT_KINDS = {"staffing", "volume", "technology"}
ROUTES = {
    "size": [("website",), ("site_pages",), ("theirstack", "company")],
    "hourly_work": [("website",), ("job_boards",), ("tavily_own_site",), ("theirstack", "jobs_hourly")],
    "function": [("website",), ("job_boards",), ("theirstack", "jobs_function")],
    "staffing": [("website",), ("job_boards",), ("theirstack", "company")],
    "activity": [("website",), ("site_pages",), ("tavily_own_site",), ("tavily_web",)],
    "campaigns": [("website",), ("job_boards",), ("site_pages",), ("tavily_own_site",), ("theirstack", "company")],
    "volume": [("website",), ("site_pages",), ("tavily_own_site",), ("tavily_web",)],
    "locations": [("website",), ("site_pages",), ("tavily_own_site",)],
    "region": [("website",), ("site_pages",), ("theirstack", "company")],
    "technology": [("website",), ("theirstack", "company")],
    None: [("site_pages",), ("tavily_own_site",), ("tavily_web",)],  # interpretive: a page must say it
}
CHANNEL_TECH = ("advertising_tracking", "marketing_automation", "account_based_marketing", "conversational_marketing")


def _level(source, kind):
    if source in SUPPORTING:
        return "indirect"
    if kind in INDIRECT_KINDS and source in ("website", "job_boards"):
        return "indirect"
    return "direct"


def open_criteria(icp, answers, facts):
    """[(criterion, state)] for criteria not settled: "missing" (no evidence) or "needs_direct" (a
    required criterion only implied). A contradicted criterion is settled."""
    settled, _ = fact_checks.support(icp.criteria, answers or {}, list(facts or []), icp)
    out = []
    for c in icp.criteria:
        a = settled.get(c.id) or {"status": "unknown"}
        if a.get("status") == "unknown":
            out.append((c, "missing"))
        elif a.get("status") == "confirmed" and c.required and strength_of(a) == "indirect":
            out.append((c, "needs_direct"))
    return out


def plan(icp, answers, facts, paid=False, deeper=None, coverage=None):
    """The steps for each open criterion. paid: paid providers may be asked. deeper: criterion ids the
    owner asked to research deeper (supporting evidence is gathered for them too); None: research's own
    pass. coverage: {category: state} (observations.coverage), to show what the free sources found.
    Returns [{criterion_id, label, required, state, kinds, steps: [{source, purpose, level, settles,
    status, why}]}]."""
    out = []
    for c, state in open_criteria(icp, answers, facts):
        if deeper is not None and c.id not in deeper:
            continue
        kinds = fact_checks.kinds(c, icp) or [None]
        target = "direct" if (c.required or state == "needs_direct") else "indirect"
        steps, seen = [], set()
        for kind in kinds:
            for route in ROUTES.get(kind, ROUTES[None]):
                source, purpose = route[0], (route[1] if len(route) > 1 else None)
                if (source, purpose) in seen:
                    continue
                seen.add((source, purpose))
                level = _level(source, kind)
                settles = level == "direct" or target == "indirect"
                step = {"source": source, "label": LABELS[source], "purpose": purpose, "kind": kind, "level": level,
                        "settles": settles}
                if source in ("website", "job_boards"):
                    step.update(status="checked", why="read with the company's facts")
                elif source == "site_pages":
                    step.update(status="planned", why="unread pages of its site chosen for this criterion")
                elif not paid:
                    step.update(status="available", why="paid: used when you choose Research deeper")
                elif not settles and deeper is None:
                    step.update(status="skipped", why=("it can only give supporting evidence, and this required "
                                                       "criterion needs a direct statement"))
                else:
                    step.update(status="planned", why="" if settles else "supporting evidence only")
                steps.append(step)
        out.append({"criterion_id": c.id, "label": c.label, "required": bool(c.required), "state": state,
                    "kinds": [k for k in kinds if k], "steps": steps})
    return out


def _terms(criterion):
    words = " ".join((criterion.label or "").split()[:8])
    return words


def purposes(plan_rows, icp):
    """What to ask each paid provider: {"theirstack": {purpose: detail}, "tavily": {"own_site": [...],
    "web": [...]}}. Required criteria first; one search per criterion and kind of search."""
    by_id = {c.id: c for c in icp.criteria}
    ts, tv = {}, {"own_site": [], "web": []}
    for row in sorted(plan_rows, key=lambda r: (not r["required"], r["state"] != "missing")):
        c = by_id[row["criterion_id"]]
        for step in row["steps"]:
            if step["status"] != "planned" or step["source"] not in PAID:
                continue
            if step["source"] == "theirstack":
                if step["purpose"] == "company":
                    cats = set(ts.get("company") or ())
                    if step["kind"] == "technology":
                        cats |= set(fact_checks.tech_categories(fact_checks._text(c), icp))
                    elif step["kind"] == "campaigns":
                        cats |= set(CHANNEL_TECH)
                    ts["company"] = sorted(cats)
                elif step["purpose"] == "jobs_function":
                    ts["jobs_function"] = sorted(set(ts.get("jobs_function") or ()) | set(fact_checks.functions_asked(c)))
                else:
                    ts[step["purpose"]] = True
            else:
                which = "own_site" if step["source"] == "tavily_own_site" else "web"
                if all(cid != c.id for cid, _ in tv[which]):
                    tv[which].append((c.id, _terms(c)))
    return {"theirstack": ts, "tavily": {k: v for k, v in tv.items() if v}}


def _fresh_purposes(store, company_id, wanted, now):
    """TheirStack purposes not already looked up for this company within its refresh policy (reuse
    across sellers and runs: the facts are already stored)."""
    out = {}
    for purpose, detail in wanted.items():
        src = observations.source(store, company_id, "theirstack", purpose)
        fresh = src and now - (src.get("last_checked_at") or 0) < observations.REFRESH_DAYS["monthly"] * 86400
        asked = set((src or {}).get("meta", {}).get("detail") or ()) if fresh else set()
        if not fresh or (isinstance(detail, list) and not set(detail) <= asked):
            out[purpose] = detail
    return out


def run(store, company_id, icp, plan_rows, name=None, fetchers=None, today=None, now=None, providers=None):
    """Ask the paid providers the plan picked; store what they found. Returns {"observation_ids" (new or
    confirmed), "pages" (for the model to read), "credits": {provider: n}, "calls", "notes", "seconds",
    "plan" (each step with its outcome)}."""
    now = time.time() if now is None else now
    t0 = time.time()
    wanted = purposes(plan_rows, icp)
    ids, pages, notes, credits, calls = [], [], [], {}, []
    providers = providers or {}
    ts_wanted = _fresh_purposes(store, company_id, wanted["theirstack"], now)
    reused = sorted(set(wanted["theirstack"]) - set(ts_wanted))
    if reused:
        notes.append(f"theirstack: reused facts for {', '.join(reused)} (checked this month)")
    jobs = []
    if ts_wanted:
        jobs.append(("theirstack", providers.get("theirstack") or sources.get("theirstack"), {"purposes": ts_wanted}))
    if wanted["tavily"]:
        jobs.append(("tavily", providers.get("tavily") or sources.get("tavily"), {"purposes": wanted["tavily"]}))
    outcome = {}
    for key, provider, extra in jobs:
        if provider is None:
            continue
        ok, why = provider.available()
        if not ok:
            notes.append(f"{key}: not available ({why})")
            outcome[key] = f"not available: {why}"
            continue
        context = {"store": store, "fetchers": fetchers, "name": name, "today": today, "paid": True, **extra}
        try:
            got = provider.lookup(company_id, list(provider.categories), context)
        except Exception as exc:  # a failing provider never sinks research
            notes.append(f"{key}: failed ({type(exc).__name__})")
            outcome[key] = "failed"
            continue
        answered = got.purposes_done if got.purposes_done is not None else list(extra["purposes"])
        for purpose, detail in (extra["purposes"].items() if key == "theirstack" else ()):
            if purpose not in answered:
                continue  # a call that failed or was refused is asked again next time
            observations.touch_source(store, company_id, key, purpose, provider.refresh_policy, now=now,
                                      meta={"detail": detail if isinstance(detail, list) else [], "credits": got.credits})
        sid = observations.touch_source(store, company_id, key, "", provider.refresh_policy, now=now,
                                        meta={"notes": got.notes[:20], "credits": got.credits})
        recorded = observations.record(store, company_id, got.observations, source_id=sid, now=now)
        for category in sorted({o["category"] for o in got.observations}):  # what this provider now covers
            prior = (observations.coverage(store, company_id).get(category) or {}).get("sources_used") or []
            observations.note_coverage(store, company_id, category, "found",
                                       [s for s in prior if not s.startswith(f"{key}:")] + [f"{key}: checked"], now=now)
        ids += recorded["ids"]
        pages += list(got.pages or [])
        notes += [f"{key}: {n}" for n in got.notes]
        credits[key] = credits.get(key, 0) + (got.credits or 0)
        calls += [{**c, "provider": key} for c in got.calls]
        outcome[key] = f"{len(got.observations)} facts, {got.credits:g} credits"
    for row in plan_rows:
        for step in row["steps"]:
            if step["status"] == "planned" and step["source"] in PAID:
                key = "theirstack" if step["source"] == "theirstack" else "tavily"
                if key == "theirstack" and step["purpose"] in reused:
                    step["status"], step["why"] = "reused", "looked up this month: its facts are stored"
                elif key in outcome and outcome[key].startswith(("not available", "failed")):
                    step["status"], step["result"] = "failed", outcome[key]
                elif key in outcome:
                    note = _step_note(notes, key, step, row["criterion_id"])
                    blocked = note and ("not searched" in note or "not called" in note)
                    step["status"] = "blocked" if blocked else ("failed" if note and "failed" in note else "done")
                    step["result"] = note or outcome[key]
    return {"observation_ids": ids, "pages": pages, "credits": credits, "calls": calls, "notes": notes,
            "seconds": round(time.time() - t0, 2), "plan": plan_rows}


_TS_NOTE = {"company": "company:", "jobs_hourly": "hourly:", "jobs_function": "function:", "trend": "trend:"}


def _step_note(notes, key, step, criterion_id):
    """What the provider's notes say about this step: its own search (Tavily, per criterion) or its own
    call (TheirStack, per purpose), without the provider prefix."""
    if key == "tavily":
        prefix = f"tavily: {'own_site' if step['source'] == 'tavily_own_site' else 'web'}:{criterion_id}:"
    else:
        prefix = f"theirstack: {_TS_NOTE.get(step['purpose'], step['purpose'])}"
    hits = [n.removeprefix(prefix).strip(" :") for n in notes if n.startswith(prefix)]
    return "; ".join(dict.fromkeys(hits)) or None


def resolved(plan_rows, before, after):
    """Mark each planned criterion with how its evidence changed: {criterion_id: (before, after)}
    states from open_criteria, None when settled."""
    b, a = dict(before), dict(after)
    for row in plan_rows:
        row["outcome"] = {"before": b.get(row["criterion_id"]), "after": a.get(row["criterion_id"])}
    return plan_rows


def allowed_paid(owner, mode):
    """May paid providers run? mode: "auto" (research's own pass) or "deeper" (the owner asked)."""
    if not owner or config.PAID_LOOKUPS == "off":
        return False
    return mode == "deeper" or config.PAID_LOOKUPS == "auto"
