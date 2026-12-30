"""Technology signals (Phase 2.3): what the company's own job postings and pages, and provider records,
show about the tools it uses, and how that changed. Rules, no model; seller-independent company facts.

Two signal types:

  technology         a dated indication that the company runs a tool or plans to:
                       in_use_stated     a posting on its own board says its team works in the tool now
                                         ("administer our marketing automation platform")
                       planned           a posting says it will build or start on it ("implement a new ticketing system")
                       first_found_in_postings
                                         TheirStack first found the tool named in its postings in the window
                                         (a provider record: supporting, never first-party)
                     A skill requirement ("3+ years with <tool>") or an unclear mention is kept as an
                     observation and never becomes an event.
  technology_change  a tool newly detected on a page of its site that an earlier read of the same page
                     didn't show, and seen again on a later read (one sighting can be a banner or a test).

First observed is not adoption (owner, 2026-12-29). Every date says what it is: "posted on D" (a posting
date) or "first detected on its site on D, not on the read of D0". Adoption itself is never dated.

Removal is never an event. A tool no longer detected is an indicator only ("not detected on N reads since
D"), shown with the reason it proves nothing: tags move behind consent banners, tag managers and tests,
and a page can drop a tag the company still uses. Likewise a tool TheirStack hasn't found in postings
for a while. A replacement indicator (a new tool in a category whose old tool is no longer detected) is
also only an indicator.
"""

import hashlib
import re
from datetime import datetime, timezone

from prospect import observations
from prospect.signals import events, hiring

DAY = 86400.0
SAME_READ_SECONDS = 3600
CHANGE_MIN_HISTORY_DAYS = 28      # reads of the same pages at least this far apart before "no change" is said
REMOVAL_MIN_READS = 2             # absent on at least this many reads ...
REMOVAL_MIN_DAYS = 28             # ... spanning at least this long, before it is even an indicator of removal
PROVIDER_STALE_DAYS = 180         # TheirStack: not found in postings for this long: an indicator only
READS = "technology_reads"        # source kind: the log of reads of the company's pages with their assets
KEEP_READS = 24
STRENGTH = {"in_use_stated": 15, "planned": 20, "first_found_in_postings": 10, "newly_detected": 15}
EVENT_CLASSES = {"existing_practice": "in_use_stated", "planned_capability": "planned"}
SITE_METHODS = ("rule:site_facts:1", "rule:technology:1")


def _day(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d")


def _key(*parts):
    return hashlib.sha256("|".join(str(p).lower() for p in parts).encode()).hexdigest()[:16]


# --- the read log ------------------------------------------------------------------------------------
# A duty a posting gives the role, done in a named tool: "Keep the pipeline up to date in <Tool>", "Build
# lists utilizing tools such as <Tool>". The company's team works in it now. Never a skill ("experience
# with"), an integration its product offers, a competitor, or a migration away.
_DUTY_START = re.compile(r"^\s*(?:keep|maintain|manage|build|run|own|administer|use|leverage|operate|configure|"
                         r"track|report|update|monitor|optimi[sz]e|execute|create|launch|send|analy[sz]e)\b", re.I)
_TOOL_CONTEXT = re.compile(r"\b(?:in|using|utilizing|utilising|via|within|with tools such as|tools such as|on)\s+"
                           r"(?:[\w.&-]+,?\s+){0,6}$", re.I)
_NOT_DUTY = re.compile(r"\b(?:experience|familiar\w*|proficien\w*|knowledge|background|track record|you have|you've|"
                       r"integrat\w*|connectors?|apis?\b|partners?|competi\w*|against|migrat\w*|replac\w*|"
                       r"customers?|clients?)\b", re.I)


def duty_in_tool(tool, quote, category=None):
    """Is the sentence a duty done in the named tool (an in-use statement the posting classifier left unclear)?"""
    if not named(tool, quote, category) or not _DUTY_START.match(quote or "") or _NOT_DUTY.search(quote or ""):
        return False
    for part in [p.strip() for p in re.split(r"\s*/\s*", tool) if p.strip()]:
        m = re.search(rf"(?<![\w-]){re.escape(part)}(?![\w-])", quote)
        if m and m.start() > 0 and _TOOL_CONTEXT.search(quote[max(0, m.start() - 80):m.start()]):
            return True
    return False


def _own_names(store, company_id):
    from prospect import companies
    name = ((companies.get(store, company_id) or {}).get("name") or "").strip().lower()
    return {n for n in (name, company_id.split(".")[0].lower()) if n}


def named(tool, quote, category=None):
    """Is the tool named in the sentence, as a name? Only a named tool (not a category of tools) whose name
    appears as written, capitalised: "minimize drift" or "qualified meetings" never name a product."""
    if not tool or not quote or (category and tool.lower() == category.replace("_", " ")):
        return False
    parts = [p.strip() for p in re.split(r"\s*/\s*", tool) if p.strip()]
    for p in parts:  # the sentence's first word is capitalised anyway: it never names a tool by itself
        m = re.search(rf"(?<![\w-]){re.escape(p)}(?![\w-])", quote)
        if p[:1].isupper() and m and quote[:m.start()].strip():
            return True
    return False


def note_read(store, company_id, pages, now, fetched_at=None):
    """Log the reads of the company's pages whose assets were kept: the history technology_change needs.
    A read is when a page's content was fetched, not when it was used: a page served from the cache is
    the earlier read again, so it never confirms or refutes anything. Pages without assets (technology not
    checked) aren't logged. fetched_at(url): the fetch time, or None for "now"."""
    if fetched_at is None:
        fetched_at = lambda url: _fetched(store, url)  # noqa: E731
    by_time = {}
    for p in pages:
        url = (p.get("url") if isinstance(p, dict) else p.url) or ""
        if (p.get("assets") if isinstance(p, dict) else getattr(p, "assets", None)) is None or not url:
            continue
        at = fetched_at(url) or now
        slot = next((t for t in by_time if abs(t - at) <= SAME_READ_SECONDS), at)
        by_time.setdefault(slot, set()).add(url.rstrip("/"))
    if not by_time:
        return None
    log = list(reads(store, company_id))
    for at, urls in by_time.items():
        same = next((r for r in log if abs(r["at"] - at) <= SAME_READ_SECONDS), None)
        if same:
            same["pages"] = sorted(set(same["pages"]) | urls)
        else:
            log.append({"at": at, "pages": sorted(urls)})
    log = sorted(log, key=lambda r: r["at"])[-KEEP_READS:]
    observations.touch_source(store, company_id, READS, company_id, refresh_policy="monthly", meta={"reads": log},
                              now=now)
    return log


def _fetched(store, url):
    from prospect.evidence import domain_of, page_key
    return store.scrape_fetched_at(page_key(url)) or store.scrape_fetched_at(domain_of(url))


def reads(store, company_id):
    src = observations.source(store, company_id, READS, company_id)
    return sorted(((src or {}).get("meta") or {}).get("reads") or [], key=lambda r: r["at"])


# --- what the site showed over time ------------------------------------------------------------------
def _site_rows(store, company_id):
    return [r for r in store.rows("observations", company_id=company_id, category="technology", order="first_seen_at")
            if r["verification"] == "observed_on_site"]


def _tool(r):
    v = r["value"]
    return v.get("tool") if isinstance(v, dict) else v


def site_history(store, company_id):
    """[{tool, category, page, first_detected_at, last_detected_at, absent_reads, absent_since, last_absent_before,
    reappeared, status}] per tool seen on a page of the company's site, over the logged reads."""
    log = reads(store, company_id)
    out = []
    for r in _site_rows(store, company_id):
        page = (r["source_url"] or "").rstrip("/")
        covering = [x["at"] for x in log if page in x["pages"]]
        first, last = r["first_seen_at"], r["last_confirmed_at"] or r["first_seen_at"]
        before = [t for t in covering if t < first - SAME_READ_SECONDS]
        after_close = [t for t in covering if r["valid_until"] is not None and t >= r["valid_until"] - SAME_READ_SECONDS]
        confirmed = [t for t in covering if t > first + SAME_READ_SECONDS and t <= last + SAME_READ_SECONDS]
        if r["valid_until"] is None:
            status = "detected"
        elif len(after_close) >= REMOVAL_MIN_READS and (after_close[-1] - after_close[0]) / DAY >= REMOVAL_MIN_DAYS:
            status = "no_longer_detected"
        else:
            status = "not_detected_on_last_read"
        out.append({"tool": _tool(r), "category": r["attribute"], "page": page, "observation_id": r["id"],
                    "first_detected_at": first, "last_detected_at": last,
                    "last_absent_before": before[-1] if before else None, "confirmed_reads": len(confirmed),
                    "absent_reads": len(after_close), "absent_since": r["valid_until"],
                    "reappeared": bool((r["evidence"] or {}).get("reappeared_at")), "status": status})
    return out


def indicators(store, company_id, now):
    """Removal and replacement indicators: never events and never a signal state. Each says why it
    proves nothing about use."""
    out = []
    hist = site_history(store, company_id)
    for h in hist:
        if h["status"] == "detected":
            continue
        out.append({"kind": "no_longer_detected" if h["status"] == "no_longer_detected" else "not_detected_on_last_read",
                    "tool": h["tool"], "category": h["category"], "page": h["page"], "since": h["absent_since"],
                    "reads": h["absent_reads"],
                    "meaning": (f"not detected on {h['absent_reads']} read(s) of {h['page']} since {_day(h['absent_since'])}; "
                                "a missing tag is not evidence the company stopped using the tool")})
        newer = [x for x in hist if x["category"] == h["category"] and x["tool"] != h["tool"]
                 and x["status"] == "detected" and x["last_absent_before"] is not None
                 and abs(x["first_detected_at"] - h["absent_since"]) <= 90 * DAY]
        if h["status"] == "no_longer_detected" and newer:
            out.append({"kind": "possible_replacement", "tool": h["tool"], "category": h["category"],
                        "replaced_by": newer[0]["tool"], "since": h["absent_since"],
                        "meaning": (f"{newer[0]['tool']} newly detected and {h['tool']} no longer detected in the same "
                                    "category: an indicator of a switch, not evidence of one")})
    for r in store.rows("observations", company_id=company_id, category="technology", valid_until=None):
        v = r["value"] if isinstance(r["value"], dict) else {}
        last = news_ts(v.get("last_found"))
        if v.get("level") == "posting_mentions" and last and now - last > PROVIDER_STALE_DAYS * DAY:
            out.append({"kind": "not_found_in_postings", "tool": v.get("tool"), "category": r["attribute"],
                        "since": last, "meaning": (f"TheirStack hasn't found {v.get('tool')} in its postings since "
                                                   f"{v.get('last_found')}; fewer postings naming a tool is not "
                                                   "evidence it stopped using it")})
    return out


def news_ts(day):
    try:
        return datetime.strptime(str(day)[:10], "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp()
    except (TypeError, ValueError):
        return None


# --- events ------------------------------------------------------------------------------------------
def detect(store, company_id, now, window_days):
    """Record the technology events in the window. Returns counts for both signal types' states."""
    since = now - window_days * DAY
    out = {"technology": {"events": 0, "new_events": 0, "mentions_only": 0, "statements": 0},
           "technology_change": {"events": 0, "new_events": 0, "unconfirmed": 0, "baseline_tools": 0}}

    def add(kind, **kw):
        _, created = events.record(store, company_id=company_id, is_baseline=kw.pop("is_baseline", True),
                                   method="rule:signals.tech:1", now=now, **kw)
        out[kind]["events"] += 1
        out[kind]["new_events"] += int(created)

    # 1. Statements in the company's own postings, dated by the posting. Its own product is never its tool.
    own = _own_names(store, company_id)
    for r in store.rows("observations", company_id=company_id, category="technology", valid_until=None):
        v = r["value"] if isinstance(r["value"], dict) else {}
        if r["method"] != "rule:job_boards:1" or (v.get("tool") or "").strip().lower() in own:
            continue
        for st in v.get("statements") or []:
            out["technology"]["statements"] += 1
            subtype = EVENT_CLASSES.get(st.get("class"))
            if subtype is None and st.get("class") == "unclear" and duty_in_tool(v.get("tool"), st.get("quote"), r["attribute"]):
                subtype = "in_use_stated"
            when = hiring.posted_at({"posted": st.get("posted")})
            if subtype is None or not named(v.get("tool"), st.get("quote"), r["attribute"]):
                out["technology"]["mentions_only"] += 1
                continue
            if when is None:
                continue
            if when < since or when > now + DAY:
                continue
            verb = "says its team works in" if subtype == "in_use_stated" else "plans to start on"
            add("technology", type="technology", subtype=subtype,
                title=f"A posting {verb} {v.get('tool')}", key=f"posting:{_key(v.get('tool'), subtype)}",
                occurred_at=None, published_at=when,
                date_meaning=("posted on the company's job board (a posting date): the posting states it; when the tool "
                              "was adopted is not known"),
                strength=STRENGTH[subtype], credibility="first_party",
                facts={"tool": v.get("tool"), "category": r["attribute"], "statement": st.get("class"),
                       "posting_title": st.get("posting_title"), "posted": st.get("posted")},
                evidence=[{"observation_id": r["id"], "source_url": st.get("posting_url") or r["source_url"],
                           "quote": st.get("quote")}])
            break  # one event per tool and statement kind: the strongest, newest posting leads

    # 2. TheirStack: first found in its postings (a provider record).
    for r in store.rows("observations", company_id=company_id, category="technology", valid_until=None):
        v = r["value"] if isinstance(r["value"], dict) else {}
        first = news_ts(v.get("first_found"))
        if v.get("level") != "posting_mentions" or first is None or not since <= first <= now + DAY:
            continue
        if (v.get("confidence") or "").lower() not in ("medium", "high"):
            continue
        add("technology", type="technology", subtype="first_found_in_postings",
            title=f"{v.get('tool')} first found in its job postings (TheirStack)", key=f"provider:{_key(v.get('tool'))}",
            occurred_at=None, published_at=first,
            date_meaning=("the first posting TheirStack found naming the tool (a posting date): a provider record, and "
                          "a posting may only ask for the skill; when the tool was adopted is not known"),
            strength=STRENGTH["first_found_in_postings"], credibility="structured_record",
            facts={"tool": v.get("tool"), "category": r["attribute"], "confidence": v.get("confidence"),
                   "jobs": v.get("jobs"), "first_found": v.get("first_found"), "last_found": v.get("last_found"),
                   "provider": "theirstack"},
            evidence=[{"observation_id": r["id"], "source_url": r["source_url"],
                       "quote": f"{v.get('tool')}: first found {v.get('first_found')} in {v.get('jobs')} postings"}])

    # 3. Newly detected on a page an earlier read of which didn't show it, and seen again since.
    for h in site_history(store, company_id):
        if h["last_absent_before"] is None:
            out["technology_change"]["baseline_tools"] += 1
            continue
        if h["first_detected_at"] < since:
            continue
        if not h["confirmed_reads"]:
            out["technology_change"]["unconfirmed"] += 1
            continue
        add("technology_change", type="technology_change", subtype="newly_detected",
            title=f"{h['tool']} newly detected on its site", key=f"site:{_key(h['tool'], h['page'])}",
            occurred_at=None, published_at=None,
            date_meaning=(f"first detected on {h['page']} on {_day(h['first_detected_at'])}; not detected when the same "
                          f"page was read on {_day(h['last_absent_before'])}. A tag shows the tool is loaded, not when it "
                          "was adopted or how it is used"),
            strength=STRENGTH["newly_detected"], credibility="first_party",
            facts={"tool": h["tool"], "category": h["category"], "page": h["page"],
                   "detected_at": h["first_detected_at"], "last_absent_at": h["last_absent_before"],
                   "confirmed_reads": h["confirmed_reads"]},
            evidence=[{"observation_id": h["observation_id"], "source_url": h["page"],
                       "quote": f"{h['tool']} loaded on the page"}],
            is_baseline=False)
    return out


def states(store, company_id, counts, hiring_counts, now, window_days):
    """{"technology": (state, reason, sources_used), "technology_change": (...)}."""
    since = now - window_days * DAY
    out = {}
    # technology: posting text read on its own boards, reaching across the window; or a TheirStack record
    text = [r for r in store.rows("observations", company_id=company_id, category="hiring",
                                  attribute="posting_text_classes", valid_until=None)
            if ((r["value"] or {}).get("with_text") or 0) > 0]
    provider = [r for r in store.rows("observations", company_id=company_id, category="technology", valid_until=None)
                if (r["value"] if isinstance(r["value"], dict) else {}).get("level") == "posting_mentions"]
    used = [f"job board text: {r['source_url']}" for r in text] + (["TheirStack technology record"] if provider else [])
    c = counts["technology"]
    oldest = min(hiring_counts.get("oldest_dated_by_board", {}).values(), default=None)
    if c["events"]:
        out["technology"] = ("signals_found", None, used)
    elif not text and not provider:
        out["technology"] = ("insufficient_coverage", "no posting text read on the company's own job boards, and no "
                             "provider technology record", used)
    elif text and (oldest is None or oldest > since) and not provider:
        out["technology"] = ("insufficient_coverage", "its postings with text reach back to "
                             f"{_day(oldest) if oldest else 'no dated posting'} only, not across the {window_days} days",
                             used)
    else:
        n = sum((r["value"] or {}).get("with_text") or 0 for r in text)
        out["technology"] = ("no_signals_found", f"{n} postings with text read; none states a tool in use or planned "
                             f"in the last {window_days} days" + (f" ({c['mentions_only']} only mention or ask for one)"
                                                                   if c["mentions_only"] else ""), used)
    # technology_change: reads of the same pages far enough apart
    log = reads(store, company_id)
    span = (log[-1]["at"] - log[0]["at"]) / DAY if len(log) >= 2 else 0
    ch = counts["technology_change"]
    pages = sorted({p for x in log for p in x["pages"]})
    used = [f"site read: {p}" for p in pages[:5]]
    removal = [i for i in indicators(store, company_id, now) if i["kind"] in ("no_longer_detected", "possible_replacement")]
    note = (f"; {len(removal)} tool(s) no longer detected (an indicator, not evidence of removal)" if removal else "")
    if ch["events"]:
        out["technology_change"] = ("signals_found", note.lstrip("; ") or None, used)
    elif not log:
        out["technology_change"] = ("insufficient_coverage", "the site's technology hasn't been read", used)
    elif ch["unconfirmed"]:
        out["technology_change"] = ("insufficient_coverage", f"{ch['unconfirmed']} tool(s) newly detected once; a later "
                                    "read must confirm them" + note, used)
    elif span < CHANGE_MIN_HISTORY_DAYS:
        out["technology_change"] = ("insufficient_coverage", f"{len(log)} read(s) of its site over {span:.0f} days; a change "
                                    f"needs reads at least {CHANGE_MIN_HISTORY_DAYS} days apart" + note, used)
    else:
        out["technology_change"] = ("no_signals_found", f"{len(log)} reads over {span:.0f} days; no tool newly detected"
                                    + note, used)
    return out


def timeline(store, company_id, now):
    """What the panel shows as the company's technology history: per tool, first and last detected,
    where, and the indicators (never presented as adoption or removal)."""
    return {"site": [{k: h[k] for k in ("tool", "category", "page", "first_detected_at", "last_detected_at", "status")}
                     for h in site_history(store, company_id)],
            "indicators": indicators(store, company_id, now)}
