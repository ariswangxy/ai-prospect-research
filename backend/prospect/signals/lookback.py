"""The 90-day look-back (D-028, owner 2026-12-29): after fit research, for companies whose fit is High,
Medium or Needs review (never Low), turn what was read into dated company events and record what was
checked, per signal type, in one of the four signal states:

  signals_found          at least one event in the window
  no_signals_found       the sources that could show it were read, and nothing in the window
  insufficient_coverage  they weren't, or not well enough (no board found, undated postings, too little
                         history to compare): never read as "nothing happened"
  not_researched         no row (the look-back hasn't run for the company)

Store-only and deterministic: the job boards were read by fit research, so this makes no requests and
takes milliseconds. It runs after the qualification result is shown, and a failure never fails research.
"""

import time

from prospect.signals import WINDOW_DAYS, events, hiring, news

ELIGIBLE = ("High", "Medium", "Needs review")
SIGNAL_TYPES = ("hiring", "hiring_change", *news.TYPES)
STATES = ("signals_found", "no_signals_found", "insufficient_coverage", "not_researched")


def eligible(fit):
    return fit in ELIGIBLE


def _board_read(store, company_id):
    """The job boards fit research last read for the company: ([public URLs], {url: posting counts})."""
    meta = (store.row("sources", company_id=company_id, kind="job_boards") or {}).get("meta") or {}
    read = list(meta.get("pages_read") or [])
    return read, {u: c for u, c in (meta.get("boards") or {}).items() if u in read}


def _cut(counts, boards, since):
    """[(board, postings, recorded, undated dropped)] for boards whose read was cut and where the cut
    could hide a posting in the window: an undated posting was dropped, or the oldest kept dated
    posting is inside the window (the kept ones are the newest, so older dropped ones can't be).
    postings None: the total isn't known, only that the read reached the cap."""
    out = []
    for c in boards.values():
        if c.get("postings") is not None and c["postings"] <= c.get("recorded", 0):
            continue
        dropped_undated = c.get("undated", 0) - c.get("undated_recorded", 0)
        oldest = counts["oldest_dated_by_board"].get(c.get("board"))
        if dropped_undated > 0 or oldest is None or oldest >= since:
            out.append((c.get("board"), c["postings"], c["recorded"], dropped_undated))
    return out


def snapshot(store, company_id, now=None, window_days=WINDOW_DAYS):
    """Run the hiring rules on the company's stored postings and record coverage. Idempotent: a second
    run confirms the same events (no duplicates). Returns {signal_type: coverage row} plus "seconds"."""
    started = time.perf_counter()
    now = time.time() if now is None else now
    counts = hiring.detect(store, company_id, now, window_days)
    read, read_counts = _board_read(store, company_id)
    boards = counts["boards"]
    sources_used = [f"job board: {u}" for u in read] or [f"job board: {b}" for b in boards]
    cut = _cut(counts, read_counts, now - window_days * hiring.DAY)
    counts["cut"] = [{"board": b, "postings": n, "recorded": k, "undated_dropped": d} for b, n, k, d in cut]
    cut_note = "; ".join(f"{b}: the newest {k} of {n if n is not None else f'more than {k}'} postings read"
                         for b, n, k, _ in cut)
    if counts["events"]:
        state, reason = "signals_found", None
        notes = [f"{counts['undated']} of {counts['open']} open postings have no posting date and were not counted"
                 if counts["undated"] else "", cut_note]
        reason = "; ".join(n for n in notes if n) or None
    elif cut:
        state, reason = "insufficient_coverage", f"{cut_note}: older or undated postings not read could be in the window"
    elif not read and not boards:
        state, reason = "insufficient_coverage", "no job board found on the company's site"
        if counts["listed_on_site"]:
            reason = (f"no job board found; {counts['listed_on_site']} roles listed on the company's careers page "
                      "have no posting date")
    elif counts["undated"]:
        state = "insufficient_coverage"
        reason = (f"{counts['undated']} of {counts['open']} open postings have no posting date "
                  f"({', '.join(f'{b}: {n}' for b, n in sorted(counts['undated_by_board'].items(), key=str))})")
    else:
        state, reason = "no_signals_found", (
            f"{counts['open']} open postings, none posted in the last {window_days} days" if counts["open"]
            else "the job board had no open postings")
    announced = news.detect(store, company_id, now, window_days)
    if announced["hiring"]["events"] and state != "signals_found":  # an announced hiring plan, from the newsroom
        state, reason = "signals_found", f"an announced hiring plan; job boards: {reason or state}"
    counts["announced_hiring_plans"] = announced["hiring"]["events"]
    rows = {"hiring": _note(store, company_id, "hiring", window_days, now, state, reason, sources_used, counts)}
    for kind, (st, why, used) in news.states(store, company_id, announced, now, window_days).items():
        c = announced[kind]
        rows[kind] = _note(store, company_id, kind, window_days, now, st, why, used,
                           {"events": c["events"], "unverified": len(c["unverified"]), "undated": c["undated"]})

    change, why, _ = hiring.detect_surges(store, company_id, now)
    if change == "checked":
        surges = [e for e in store.rows("events", company_id=company_id, type="hiring", subtype="hiring_surge")
                  if events.when(e) >= now - window_days * hiring.DAY]
        change, why = ("signals_found", why) if surges else ("no_signals_found", why)
    rows["hiring_change"] = _note(store, company_id, "hiring_change", window_days, now, change, why, sources_used,
                                  {"events": None})
    rows["seconds"] = round(time.perf_counter() - started, 4)
    return rows


def _note(store, company_id, signal_type, window_days, now, state, reason, sources_used, counts):
    row = {"company_id": company_id, "signal_type": signal_type, "window_days": window_days, "checked_at": now,
           "state": state, "reason": reason, "sources_used": sources_used, "counts": counts}
    store.put_row("signal_coverage", row)
    return row


def coverage(store, company_ids, window_days=WINDOW_DAYS):
    """{company_id: {signal_type: row}} in one query."""
    ids = sorted(set(company_ids) - {None})
    if not ids:
        return {}
    out = {}
    for r in store.rows("signal_coverage", where=(f"company_id IN ({', '.join('?' * len(ids))})", ids)):
        if r["window_days"] == window_days:
            out.setdefault(r["company_id"], {})[r["signal_type"]] = r
    return out
