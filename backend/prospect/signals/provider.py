"""Provider records as company events (Phase 2.3): TheirStack's postings, its own monthly series and its
funding fields. Supporting evidence only (D-023): credibility "structured_record", and never the reason a
type reads "no signals found". Seller-independent company facts.

| Subtype                    | Rule                                                                      |
|----------------------------|---------------------------------------------------------------------------|
| hiring `role_posted` /     | a role TheirStack found, first posted in the window; the same role on the  |
| `leadership_role`          | company's own board (same title, first published on the board before it or |
|                            | at most 7 days after) is that event's corroborating evidence, not a second |
|                            | event: a provider's date is when its copy was listed, which can trail the  |
|                            | board's first publication by weeks. A role first posted (on the board or   |
|                            | by TheirStack) before the window is not new.                               |
| hiring_change              | TheirStack's monthly postings, the last 3 full months against the 3 before: |
| `provider_growth`          | >= max(GROWTH_MIN, GROWTH_FACTOR x before), for the company or one function |
| funding `provider_round`   | the last round date TheirStack reports is in the window; a funding event   |
|                            | from the company's newsroom within 45 days is corroborated instead         |

Active and historical are kept apart: a posting is an active vacancy only when no copy is closed and it
was posted within 200 days (TheirStack's own rule); otherwise it is history. Either is a posting date,
never a hire. A provider's series is compared only with itself: never with the company's own board reads
(D-029), and labelled "postings across sources, not distinct roles".
"""

from datetime import datetime, timezone

from prospect.signals import events, hiring, titles

DAY = 86400.0
MATCH_DAYS = 7
FUNDING_MATCH_DAYS = 45
GROWTH_MONTHS = 3
GROWTH_MIN = 10
GROWTH_FACTOR = 1.5
STRENGTH = {"role_posted": 20, "leadership_role": 30, "provider_growth": 25, "provider_round": 30}


def _ts(day):
    try:
        return datetime.strptime(str(day)[:10], "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp()
    except (TypeError, ValueError):
        return None


def _rows(store, company_id, category, attribute):
    return [r for r in store.rows("observations", company_id=company_id, category=category, attribute=attribute)
            if r["superseded_by"] is None and (r["evidence"] or {}).get("provider") == "theirstack"]


def postings(store, company_id, now, window_days):
    """TheirStack roles first posted in the window: events, or corroboration of the board's own event."""
    since = now - window_days * DAY
    out = {"roles": 0, "in_window": 0, "active": 0, "historical": 0, "reposts": 0, "corroborated": 0, "events": 0,
           "new_events": 0}
    own = [e for e in store.rows("events", company_id=company_id, type="hiring")
           if e["credibility"] == "first_party" and e["subtype"] in ("role_posted", "leadership_role")]
    # The board's own first-published dates by title: a listing TheirStack found later is a copy of that role.
    board = {}
    for o in store.rows("observations", company_id=company_id, category="hiring", attribute="job_posting"):
        bv = o["value"] or {}
        if o["superseded_by"] is None and bv.get("first_party") and _ts(bv.get("posted")) is not None:
            t = hiring.normalized(bv.get("title"))
            board[t] = min(board.get(t, float("inf")), _ts(bv.get("posted")))
    out["listed_after_the_board"] = 0
    for r in _rows(store, company_id, "hiring", "job_posting"):
        v = r["value"] or {}
        out["roles"] += 1
        out["active" if v.get("open") else "historical"] += 1
        first, last = _ts(v.get("first_posted")), _ts(v.get("last_posted"))
        if first is None or first > now + DAY:
            continue
        if first < since:
            if last is not None and last >= since:
                out["reposts"] += 1  # first posted before the window: a repost is not a new role
            continue
        title = hiring.normalized(v.get("title"))
        on_board = board.get(title)
        if on_board is not None and on_board < since and on_board <= first + MATCH_DAYS * DAY:
            out["listed_after_the_board"] += 1  # the board published it before the window: not a new role
            continue
        out["in_window"] += 1
        evidence = [{"observation_id": r["id"], "source_url": (v.get("own_site_urls") or [None])[0] or r["source_url"],
                     "quote": v.get("title")}]
        match = next((e for e in own if hiring.normalized((e["facts"] or {}).get("role_title")) == title
                      and (e["published_at"] or 0) <= first + MATCH_DAYS * DAY), None)
        if match:
            out["corroborated"] += events.corroborate(store, match["id"], evidence, now) > 0
            continue
        level = titles.level(v.get("title"))
        subtype = "leadership_role" if level in ("executive", "management") else "role_posted"
        status = "an active vacancy" if v.get("open") else f"closed {v.get('closed_at')}" if v.get("closed_at") \
            else "no longer listed as open"
        _, created = events.record(
            store, company_id=company_id, type="hiring", subtype=subtype, title=f"Posted \u201c{v.get('title')}\u201d",
            key=f"posting:{title}|{hiring.normalized(v.get('location'))}|{v.get('first_posted')}",
            occurred_at=None, published_at=first,
            date_meaning=(f"first listed on {', '.join(v.get('sources') or ['a job board'])} as TheirStack reports "
                          f"(when that copy was listed: a posting date, not a hiring date, and the company may have "
                          f"published it earlier; {status})"),
            strength=STRENGTH[subtype], credibility="structured_record",
            facts={"role_title": v.get("title"), "function": v.get("function"), "level": level,
                   "seniority": hiring.seniority(v.get("title")), "location": v.get("location"),
                   "posted": v.get("first_posted"), "last_posted": v.get("last_posted"), "active": bool(v.get("open")),
                   "closed_at": v.get("closed_at"), "reposted": v.get("reposted"), "sources": v.get("sources"),
                   "syndicated": v.get("syndicated"), "provider": "theirstack"},
            evidence=evidence, is_baseline=True, method="rule:signals.provider:1", now=now)
        out["events"] += 1
        out["new_events"] += int(created)
    return out


def series(store, company_id):
    """{segment: [(period start, period end, postings)]} from TheirStack's monthly series, oldest first."""
    out = {}
    for r in _rows(store, company_id, "hiring", "posting_trend"):
        v = r["value"] or {}
        if v.get("interval") != "month" or v.get("postings") is None:
            continue
        out.setdefault(v.get("segment") or "all", {})[v["period"]] = (v["period"], v.get("period_end"), v["postings"], r["id"])
    return {k: [x for _, x in sorted(d.items())] for k, d in out.items()}


def growth(store, company_id, now):
    """Growth events from TheirStack's own series. Returns (checked, events): checked is False when there
    isn't a long enough series to compare."""
    found, checked = 0, False
    this_month = datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m")
    for segment, points in series(store, company_id).items():
        full = [p for p in points if p[0][:7] < this_month]  # the current month isn't over
        if len(full) < 2 * GROWTH_MONTHS:
            continue
        checked = True
        recent, before = full[-GROWTH_MONTHS:], full[-2 * GROWTH_MONTHS:-GROWTH_MONTHS]
        n, m = sum(p[2] for p in recent), sum(p[2] for p in before)
        if n < max(GROWTH_MIN, GROWTH_FACTOR * m):
            continue
        end = _ts(recent[-1][1]) or _ts(recent[-1][0])
        who = "the company" if segment == "all" else f"{segment} roles"
        events.record(
            store, company_id=company_id, type="hiring_change", subtype="provider_growth",
            title=f"{n} postings for {who} in {GROWTH_MONTHS} months, up from {m} (TheirStack)",
            key=f"provider_growth:{segment}:{recent[-1][0][:7]}", occurred_at=None, published_at=end,
            date_meaning=(f"TheirStack's monthly count of postings, {recent[0][0][:7]} to {recent[-1][0][:7]} against the "
                          f"{GROWTH_MONTHS} months before (postings across sources, not distinct roles; a provider "
                          "record, compared only with itself)"),
            strength=STRENGTH["provider_growth"], credibility="structured_record",
            facts={"segment": segment, "recent": n, "before": m, "months": GROWTH_MONTHS,
                   "periods": [p[0] for p in full[-2 * GROWTH_MONTHS:]], "provider": "theirstack"},
            evidence=[{"observation_id": p[3], "source_url": "https://api.theirstack.com/v2/jobs/analytics",
                       "quote": f"{p[0][:7]}: {p[2]} postings"} for p in recent],
            is_baseline=True, method="rule:signals.provider:1", now=now)
        found += 1
    return checked, found


def funding(store, company_id, now, window_days):
    """A round TheirStack dates in the window: a supporting event, or corroboration of the newsroom's."""
    since = now - window_days * DAY
    out = {"events": 0, "corroborated": 0, "last_round": None}
    for r in _rows(store, company_id, "funding", "summary"):
        v = r["value"] or {}
        out["last_round"] = v.get("last_round_date")
        when = _ts(v.get("last_round_date"))
        if when is None or not since <= when <= now + DAY:
            continue
        evidence = [{"observation_id": r["id"], "source_url": r["source_url"],
                     "quote": f"last round {v.get('last_round_date')} ({v.get('stage') or 'stage not given'}"
                              f"{', ' + v['last_round_amount'] if v.get('last_round_amount') else ''})"}]
        match = next((e for e in store.rows("events", company_id=company_id, type="funding")
                      if e["credibility"] != "structured_record"
                      and abs(events.when(e) - when) <= FUNDING_MATCH_DAYS * DAY), None)
        if match:
            out["corroborated"] += events.corroborate(store, match["id"], evidence, now) > 0
            continue
        events.record(
            store, company_id=company_id, type="funding", subtype="provider_round",
            title=f"Funding round reported by TheirStack ({v.get('stage') or 'stage not given'})",
            key=f"provider_round:{v.get('last_round_date')}", occurred_at=when, published_at=None,
            date_meaning=("the round date TheirStack reports (a provider record; the company's own announcement "
                          "wasn't found)"),
            strength=STRENGTH["provider_round"], credibility="structured_record",
            facts={"round": v.get("stage"), "amount": v.get("last_round_amount"), "total_usd": v.get("total_usd"),
                   "investors": v.get("investors"), "provider": "theirstack"},
            evidence=evidence, is_baseline=True, method="rule:signals.provider:1", now=now)
        out["events"] += 1
    return out
