"""Targeted web searches for the business events the company's own sources didn't show (Phase 2.3; paid:
Tavily, owner only, on demand, within its credit caps).

A search result is a lead, never evidence (D-026). Each result's page is read with the polite fetcher
(robots.txt) and judged by the same rules as the company's newsroom (signals/announcements.py): the
headline is the page's own, its subject must be the company, and the date is the page's own (its
metadata or the release's dateline). Tavily's date hint is never used as a date.

Source credibility is kept with every item:
  first_party      a page on the company's own domain
  company_release  the company's release on a newswire: the company issued it
  third_party      a publisher's report. The reader looks for the original: a link from the report to
                   the company's own site or a newswire, read and judged the same way. Found, the
                   original leads and the report corroborates. Not found, a report becomes an event only
                   when two publishers report the same event (same type and detail, within 7 days);
                   one report stays an unverified observation.
On another site an empty headline subject is never the company (on its own newsroom it is).
"""

import hashlib
import re
import time
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from prospect import observations
from prospect.signals import announcements
from prospect.sources import budget, newsroom

SOURCE = "web_news"
READ_PER_SEARCH = 3
ORIGINAL_LINKS = 2
CORROBORATE_DAYS = 7
ORIGINAL_DAYS = 3
WIRES = ("businesswire.com", "prnewswire.com", "globenewswire.com", "accessnewswire.com", "newsfilecorp.com",
         "prweb.com")
# What to search for, per group of the types the free sources left open: the company's quoted name and
# the event's verbs. Ordered by strength (signals/announcements.STRENGTH).
GROUPS = (("leadership", ("leadership",),
           'appoints OR names OR hires chief OR president OR "vice president" OR head OR "board of directors"'),
          ("funding", ("funding",), 'raises OR funding OR "series" OR investment round'),
          ("expansion", ("geographic_expansion", "new_location", "business_expansion"),
           'opens OR expands OR acquires OR "new office" OR "new location"'),
          ("product_launch", ("product_launch",), "launches OR introduces OR unveils"))
_NEWSISH = re.compile(r"/(?:news|newsroom|press|press-releases?|releases?|media|blog|stories|announcements?)(?:/|$)|"
                      r"/20\d\d/", re.I)


def registrable(host):
    from prospect.companies import registrable as reg
    return reg((host or "").lower())


def credibility(url, company_id):
    host = registrable(urlparse(url or "").hostname or "")
    if host and host == registrable(company_id):
        return "first_party", host
    if host in WIRES:
        return "company_release", host
    return "third_party", host


def plan(open_types, cap):
    """The searches to make: groups covering the open types, strongest first, at most `cap`."""
    out = [(g, kinds, verbs) for g, kinds, verbs in GROUPS if set(kinds) & set(open_types)]
    return out[:max(0, int(cap))]


def _norm(text):
    return " ".join(re.sub(r"[^a-z0-9 ]+", " ", (text or "").lower()).split())


def _read(fetchers, url):
    """(article, html) for one page, or (None, None). The polite fetcher obeys robots.txt."""
    try:
        html, final = fetchers.get(url)
    except Exception:
        return None, None
    art = newsroom.parse_article(html, final)
    newsroom.settle(art)
    return art, html


def _judge(art, names, cred):
    item = {"title": art.get("title"), "published": art.get("published"), "published_field": art.get("published_field"),
            "summary": (art.get("body") or "")[:newsroom.SUMMARY_CHARS], "body": art.get("body"), "url": art.get("url")}
    c = announcements.classify(item, names)
    if not c:
        return None
    if cred != "first_party" and c["owner"] == "own" and not _names_company(c["headline"], names):
        c.update(owner="unclear", owner_reason="on another site, the headline doesn't name the company",
                 status="unverified", reason="not shown to be the company's own event: the headline doesn't name it")
    return c


def _names_company(headline, names):
    h = _norm(headline)
    return any(n and re.search(rf"\b{re.escape(_norm(n))}\b", h) for n in names)


def _originals(html, page_url, company_id):
    """Links from a report to the company's own site or a newswire that look like a release."""
    soup = BeautifulSoup(html or "", "html.parser")
    out = []
    for a in soup.find_all("a", href=True):
        url = urljoin(page_url, a["href"]).split("#")[0]
        cred, host = credibility(url, company_id)
        if cred != "third_party" and _NEWSISH.search(urlparse(url).path or "") and url not in out:
            out.append(url)
    return out[:ORIGINAL_LINKS]


_MONEY = re.compile(r"([$€£])\s*(\d+(?:[.,]\d+)?)\s*(billion|bn|b|million|mn|m|thousand|k)?\b", re.I)
_SCALE = {"b": 1e9, "bn": 1e9, "billion": 1e9, "m": 1e6, "mn": 1e6, "million": 1e6, "k": 1e3, "thousand": 1e3}


def _amount(text):
    """An amount as currency and value, so "$65 Million", "$ 65 m" and "$65M" are one amount."""
    m = _MONEY.search(text or "")
    if not m:
        return None
    value = float(m.group(2).replace(",", ".") if m.group(2).count(",") == 1 and len(m.group(2).split(",")[1]) != 3
                  else m.group(2).replace(",", ""))
    return f"{m.group(1)}{round(value * _SCALE.get((m.group(3) or '').lower(), 1))}"


def _detail(c):
    if c.get("amount"):
        return _amount(c["amount"]) or _norm(str(c["amount"])) or None
    return _norm(str(c.get("person") or c.get("place") or c.get("product") or "")) or None


def read(company_id, names, results, fetchers, deadline=None):
    """Judge the pages of one search's results. Returns ([items], requests). Each item: the classify()
    result plus credibility, publisher, url, original_url, found_by."""
    items, requests = [], 0
    for r in results[:READ_PER_SEARCH]:
        if deadline is not None and time.monotonic() > deadline:
            break
        cred, host = credibility(r["url"], company_id)
        art, html = _read(fetchers, r["url"])
        requests += 1
        if art is None:
            continue
        c = _judge(art, names, cred)
        if c is None:
            continue
        item = {**c, "credibility": cred, "publisher": host, "url": art["url"], "original_url": None,
                "reported_by": [host] if cred == "third_party" else [], "found_by": "tavily",
                "search_title": r.get("title"), "date_hint": r.get("published_hint")}
        if cred == "third_party":
            for link in _originals(html, art["url"], company_id):
                if deadline is not None and time.monotonic() > deadline:
                    break
                o_art, _ = _read(fetchers, link)
                requests += 1
                if o_art is None:
                    continue
                o_cred, o_host = credibility(o_art["url"], company_id)
                o = _judge(o_art, names, o_cred)
                if not o or o["type"] != c["type"] or not o.get("published"):
                    continue
                o_day, c_day = newsroom_day(o["published"]), newsroom_day(c.get("published"))
                if c_day is not None and abs(o_day - c_day) > ORIGINAL_DAYS * 86400:
                    continue
                item = {**o, "credibility": o_cred, "publisher": o_host, "url": o_art["url"], "original_url": o_art["url"],
                        "reported_by": [host], "report_url": art["url"], "found_by": "tavily",
                        "search_title": r.get("title"), "date_hint": r.get("published_hint")}
                break
        items.append(item)
    return _corroborate(items), requests


def newsroom_day(day):
    from prospect.signals.news import _ts
    return _ts(day)


def _corroborate(items):
    """A third-party report stands only with a second publisher's report of the same event."""
    for it in items:
        if it["credibility"] != "third_party" or it["status"] != "verified":
            continue
        day, detail = newsroom_day(it.get("published")), _detail(it)
        others = {o["publisher"] for o in items if o is not it and o["type"] == it["type"] and o["publisher"] != it["publisher"]
                  and detail and _detail(o) == detail and day is not None and newsroom_day(o.get("published")) is not None
                  and abs(newsroom_day(o["published"]) - day) <= CORROBORATE_DAYS * 86400}
        if others:
            it["reported_by"] = sorted({it["publisher"], *others})
        else:
            it.update(status="unverified", reason="one third-party report; the original source wasn't found")
    return items


def observations_for(items):
    out = []
    for it in items:
        key = "web:" + hashlib.sha256((it["url"] or it["headline"]).encode()).hexdigest()[:16]
        out.append({"category": announcements.CATEGORY[it["type"]], "attribute": "announcement", "key": key,
                    "value": {**{k: v for k, v in it.items() if k != "url"}, "first_party": it["credibility"] == "first_party"},
                    "source_url": it["url"],
                    "evidence": {"quote": it["headline"], "page_url": it["url"], "publisher": it["publisher"],
                                 "credibility": it["credibility"], "report_url": it.get("report_url"),
                                 "published_field": it.get("published_field")},
                    "verification": "verified_quote" if it["status"] == "verified" else "unverified",
                    "method": "rule:announcements:1+web", "refresh_policy": "news_7d"})
    return out


def search(store, company_id, names, name, open_types, fetchers, client, now=None, cap=None, seconds=20.0):
    """Search for the open types, read what was found and store it. Returns the source meta."""
    now = time.time() if now is None else now
    cap = budget.caps("tavily")[1] if cap is None else cap
    deadline = time.monotonic() + seconds
    done, notes, items, requests = [], [], [], 0
    for group, kinds, verbs in plan(open_types, cap):
        query = f'"{name}" {verbs}'
        try:
            got = client.search(query, company_id=company_id, purpose=f"signals:{group}", topic="news", time_range="year",
                                exclude_domains=["linkedin.com", "facebook.com", "instagram.com", "x.com", "twitter.com",
                                                 "youtube.com", "reddit.com"])
        except budget.LimitReached as exc:
            notes.append(f"{group}: not searched ({exc})")
            continue
        except Exception as exc:  # one failed search never sinks the others
            notes.append(f"{group}: failed ({type(exc).__name__})")
            continue
        found, n = read(company_id, names, got["results"], fetchers, deadline)
        requests += n
        items += [i for i in found if i["type"] in kinds]
        done.append(group)
        notes.append(f"{group}: {len(got['results'])} results, {len(found)} typed"
                     f"{' (from an earlier search)' if got.get('cached') else ''}")
    obs = observations_for(items)
    meta = {"searched_at": now, "groups": done, "types": sorted({k for g, kinds, _ in GROUPS if g in done for k in kinds}),
            "items": len(items), "verified": sum(1 for i in items if i["status"] == "verified"),
            "requests": requests, "notes": notes[:8]}
    sid = observations.touch_source(store, company_id, SOURCE, company_id, refresh_policy="news_7d", meta=meta, now=now)
    observations.record(store, company_id, obs, source_id=sid, now=now)
    return meta
