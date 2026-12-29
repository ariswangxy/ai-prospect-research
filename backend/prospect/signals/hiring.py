"""Hiring rules on stored job postings (deterministic, no model calls; adapted from Buying Signal Tracker).

| Subtype           | Rule                                                                       | Strength |
|-------------------|----------------------------------------------------------------------------|----------|
| `leadership_role` | a posting dated within the window, seniority C-level, VP, Head or Director   | 30       |
| `role_posted`     | any other posting dated within the window                                    | 20       |
| `hiring_surge`    | new postings in one function in 14 days >= max(3, 2 x the 14-day average      | 25       |
|                   | over the previous 8 weeks), on one board read repeatedly for >= 28 days      |          |

Strengths are provisional until signal grading (PR 2.4). Strict dates (owner, 2026-12-29):
- occurred_at is the board's own posting date, labelled "posted": a posting date is not a hiring date,
  and nothing here says a role was filled. An undated posting is never an event: it is counted, so the
  coverage can say how many postings could not be dated.
- A surge needs comparable history: the same board, read at least SURGE_MIN_HISTORY_DAYS apart. A
  provider's counts from other boards are not comparable and are not used.
- A repost (the same title within 30 days after a posting with that title closed) is not an event.
Seller relevance is not decided here: an event is a fact about the company, reused by every seller.
"""

import re
from datetime import datetime, timezone

from prospect.signals import events

SENIORITY = (
    ("C-level", r"\bchief\b|\bc[efoirtm]o\b|\bciso\b|\bchro\b|\bclo\b"),
    ("VP", r"\bvp\b|vice president|\bsvp\b|\bevp\b"),
    ("Head or Director", r"\bhead of\b|\bhead,|\bdirector\b"),
    ("Manager", r"\bmanager\b|\blead\b|\bsupervisor\b"),
)
LEADERSHIP = {"C-level", "VP", "Head or Director"}
STRENGTH = {"leadership_role": 30, "role_posted": 20, "hiring_surge": 25}
REPOST_DAYS = 30
SURGE_WINDOW_DAYS = 14
SURGE_HISTORY_WEEKS = 8
SURGE_MIN_COUNT = 3
SURGE_FACTOR = 2
SURGE_MIN_HISTORY_DAYS = 28
# Postings first seen in the same read of a board share its time; a read takes well under an hour.
SAME_READ_SECONDS = 3600
DAY = 86400.0
POSTED_MEANING = "posted on the company's job board (a posting date, not a hiring date)"


def seniority(title):
    text = (title or "").lower()
    return next((name for name, pattern in SENIORITY if re.search(pattern, text)), "IC")


def normalized(text):
    return " ".join(re.sub(r"[^a-z0-9 ]+", " ", (text or "").lower()).split())


def posted_at(value):
    """The posting's own date as a UTC timestamp, or None when it has none or it doesn't parse."""
    raw = (value or {}).get("posted")
    if not raw:
        return None
    try:
        return datetime.strptime(str(raw)[:10], "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp()
    except ValueError:
        return None


def postings(store, company_id):
    """Every first-party job posting, open or closed, oldest first: one row per posting (its board slot),
    the latest version. A posting whose value changed (a new work type, a field added by a later release)
    is superseded, not new: first_seen_at is the slot's earliest, so it keeps its baseline and history."""
    rows = [r for r in store.rows("observations", company_id=company_id, category="hiring", attribute="job_posting",
                                  order="first_seen_at") if (r["value"] or {}).get("first_party")]
    since = {}
    for r in rows:
        since[r["slot"]] = min(since.get(r["slot"], r["first_seen_at"]), r["first_seen_at"])
    latest = [{**r, "version_seen_at": r["first_seen_at"], "first_seen_at": since[r["slot"]]}
              for r in rows if r["superseded_by"] is None]
    return sorted(latest, key=lambda r: (r["first_seen_at"], r["id"]))


def listed_on_site(store, company_id):
    """Open roles listed on the company's own careers page (prospect/site_facts): they carry no posting
    date, so they show the company is hiring but can't place a role in the window."""
    return sum(1 for r in store.rows("observations", company_id=company_id, category="hiring", attribute="job_posting",
                                     valid_until=None) if not (r["value"] or {}).get("first_party"))


def board_history(rows):
    """{board: {"baseline_at", "last_seen_at"}}: when each board was first read (its first postings) and
    when a posting on it was last confirmed. Board reads are not logged one by one, so this is a floor."""
    out = {}
    for r in rows:
        b = out.setdefault((r["value"] or {}).get("board"), {"baseline_at": r["first_seen_at"], "last_seen_at": 0})
        b["baseline_at"] = min(b["baseline_at"], r["first_seen_at"])
        b["last_seen_at"] = max(b["last_seen_at"], r["last_confirmed_at"] or r["first_seen_at"], r["valid_until"] or 0)
    return out


def _is_baseline(row, history):
    return row["first_seen_at"] - history[(row["value"] or {}).get("board")]["baseline_at"] <= SAME_READ_SECONDS


def _is_repost(row, rows):
    title = normalized(row["value"].get("title"))
    since = row["first_seen_at"] - REPOST_DAYS * DAY
    return any(o["slot"] != row["slot"] and o["valid_until"] is not None and since <= o["valid_until"] <= row["first_seen_at"]
               and normalized(o["value"].get("title")) == title for o in rows)


def detect(store, company_id, now, window_days):
    """Record role events for postings dated within the window. Returns the counts for coverage:
    {"postings", "open", "dated", "undated", "undated_by_board", "in_window", "reposts", "future",
     "events", "new_events", "boards"}."""
    rows = postings(store, company_id)
    history = board_history(rows)
    since = now - window_days * DAY
    counts = {"postings": len(rows), "open": 0, "dated": 0, "undated": 0, "undated_by_board": {}, "in_window": 0,
              "reposts": 0, "future": 0, "events": 0, "new_events": 0, "boards": sorted(b for b in history if b),
              "listed_on_site": listed_on_site(store, company_id), "oldest_dated_by_board": {}}
    groups = {}
    for r in rows:
        v = r["value"] or {}
        if r["valid_until"] is None:
            counts["open"] += 1
        when = posted_at(v)
        if when is None:
            if r["valid_until"] is None:
                counts["undated"] += 1
                counts["undated_by_board"][v.get("board")] = counts["undated_by_board"].get(v.get("board"), 0) + 1
            continue
        if r["valid_until"] is None:
            counts["dated"] += 1
            old = counts["oldest_dated_by_board"].get(v.get("board"))
            counts["oldest_dated_by_board"][v.get("board")] = when if old is None else min(old, when)
        if when > now + DAY:  # a date after the read is a board error, not an event
            counts["future"] += 1
            continue
        if when < since:
            continue
        if _is_repost(r, rows):
            counts["reposts"] += 1
            continue
        counts["in_window"] += 1
        key = f"posting:{normalized(v.get('title'))}|{normalized(v.get('location'))}|{v.get('posted')}"
        groups.setdefault(key, []).append(r)
    for key, group in groups.items():
        group.sort(key=lambda r: (r["first_seen_at"], r["id"]))
        first = group[0]
        v = first["value"]
        level = seniority(v.get("title"))
        subtype = "leadership_role" if level in LEADERSHIP else "role_posted"
        _, created = events.record(
            store, company_id=company_id, type="hiring", subtype=subtype, title=f"Posted \u201c{v.get('title')}\u201d",
            key=key, occurred_at=posted_at(v), date_meaning=POSTED_MEANING, strength=STRENGTH[subtype],
            credibility="first_party",
            facts={"role_title": v.get("title"), "function": v.get("function"), "seniority": level,
                   "location": v.get("location"), "department": v.get("department"), "posted": v.get("posted"),
                   "date_field": v.get("date_field"), "boards": sorted({g["value"].get("board") for g in group}),
                   "openings": len(group), "open": any(g["valid_until"] is None for g in group)},
            evidence=[{"observation_id": g["id"], "source_url": g["value"].get("url") or g["source_url"],
                       "quote": (g["evidence"] or {}).get("quote")} for g in group],
            is_baseline=all(_is_baseline(g, history) for g in group), method="rule:signals.hiring:1", now=now)
        counts["events"] += 1
        counts["new_events"] += int(created)
    return counts


def surge_history(rows):
    """The board with the longest repeated reading and its days, or (None, 0)."""
    best = (None, 0.0)
    for board, h in board_history(rows).items():
        days = (h["last_seen_at"] - h["baseline_at"]) / DAY
        if board and days > best[1]:
            best = (board, days)
    return best


def detect_surges(store, company_id, now):
    """At most one surge per board, function and ISO week. Returns (state, reason, new_events): state is
    "checked" or "insufficient_coverage" (no board read for long enough to compare)."""
    rows = postings(store, company_id)
    history = board_history(rows)
    board, days = surge_history(rows)
    if days < SURGE_MIN_HISTORY_DAYS:
        reason = (f"needs {SURGE_MIN_HISTORY_DAYS} days of repeated reads of the same job board "
                  f"({'none read yet' if board is None else f'{board}: {days:.0f} so far'})")
        return "insufficient_coverage", reason, 0
    window_start = now - SURGE_WINDOW_DAYS * DAY
    created, found = 0, 0
    for b, h in history.items():
        if not b or (h["last_seen_at"] - h["baseline_at"]) / DAY < SURGE_MIN_HISTORY_DAYS:
            continue
        prior_start = max(h["baseline_at"] + SAME_READ_SECONDS, window_start - 7 * SURGE_HISTORY_WEEKS * DAY)
        prior_days = max(0.0, (window_start - prior_start) / DAY)
        mine = [r for r in rows if r["value"].get("board") == b and not _is_baseline(r, history)
                and r["first_seen_at"] >= prior_start and not _is_repost(r, rows)]
        by_function = {}
        for r in mine:
            by_function.setdefault(r["value"].get("function") or "other", []).append(r)
        for function, items in sorted(by_function.items()):
            recent = sorted((r for r in items if r["first_seen_at"] >= window_start), key=lambda r: r["first_seen_at"])
            prior = [r for r in items if r["first_seen_at"] < window_start]
            average = len(prior) / (prior_days / SURGE_WINDOW_DAYS) if prior_days > 0 else 0.0
            if len(recent) < max(SURGE_MIN_COUNT, SURGE_FACTOR * average):
                continue
            found += 1
            week = datetime.fromtimestamp(now, timezone.utc).isocalendar()
            _, new = events.record(
                store, company_id=company_id, type="hiring", subtype="hiring_surge",
                title=f"{len(recent)} new {function} postings in {SURGE_WINDOW_DAYS} days on {b}",
                key=f"surge:{b}:{function}:{week[0]}-W{week[1]:02d}", occurred_at=recent[-1]["first_seen_at"],
                date_meaning="the latest new posting was first seen on the board", strength=STRENGTH["hiring_surge"],
                credibility="first_party",
                facts={"function": function, "board": b, "count": len(recent), "window_days": SURGE_WINDOW_DAYS,
                       "previous_average": round(average, 2), "history_days": round((h["last_seen_at"] - h["baseline_at"]) / DAY),
                       "roles": [r["value"].get("title") for r in recent[:10]]},
                evidence=[{"observation_id": r["id"], "source_url": r["value"].get("url") or r["source_url"],
                           "quote": (r["evidence"] or {}).get("quote")} for r in recent[:5]],
                is_baseline=False, method="rule:signals.hiring:1", now=now)
            created += int(new)
    return "checked", f"{board}: {days:.0f} days of reads compared", created
