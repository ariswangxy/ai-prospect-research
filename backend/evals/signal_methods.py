"""Coverage by source method, measured on verified buyers (evals/data/verified_buyers.json).

The Phase 0 question was "can free sources see buying signals on qualified prospects?" (answer:
rarely, through the tracker's job-board adapters and RSS feeds). This measures what each further
free method adds, in this order, so each method is credited only with what the earlier ones missed:

  0. baseline: the tracker's discovery (Greenhouse, Lever, Ashby boards linked from the site; RSS/Atom
     feeds), exactly as evals/signal_coverage.py measures it;
  1. careers page: job links read straight off the careers page (found by discovery, or at a common
     path such as /careers): open roles now, usually undated;
  2. JobPosting JSON-LD (schema.org) on careers and job pages: dated roles (datePosted);
  3. Workday and Workable public job APIs, for boards linked from the site: dated roles;
  4. newsroom / press / blog pages: dated items in the listing (JSON-LD datePublished, <time>, written
     dates) and feeds linked from those pages that the homepage didn't link;
  5. technology on the company's own pages (script and form signatures: "observed on site", the
     strongest free level short of first-party data) and tools named in job postings ("mentioned").

Per company it reports, by signal type, the source state (dated / undated / none / blocked) and the
four product signal states; per method, standalone and incremental coverage; requests and seconds.

No model calls and no paid services: polite public requests only, through the tracker's Fetcher
(robots.txt honoured, one request at a time per host, declared User-Agent, no personal data). The
one POST (Workday's public job search, the request its own job site makes) is sent only where
robots.txt allows the path.

  backend/.venv/bin/python -m evals.signal_methods --tracker ~/buying-signal-tracker --out FILE
  backend/.venv/bin/python -m evals.signal_methods --report FILE
"""

import argparse
import json
import re
import sys
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from html import unescape
from pathlib import Path
from urllib.parse import urljoin, urlparse

from evals import signal_coverage as base

BUYERS = Path(__file__).parent / "data" / "verified_buyers.json"
NOW = datetime(2026, 12, 26, tzinfo=timezone.utc)
WINDOW = 90
MAX_JOB_PAGES = 4        # job detail pages read per company for JSON-LD
MAX_NEWS_PAGES = 2

CAREER_PROBES = ("/careers", "/jobs", "/company/careers", "/about/careers", "/join-us")
NEWS_PROBES = ("/news", "/newsroom", "/press", "/blog")
NEWS_PATH = re.compile(r"^/(?:[a-z]{2}(?:-[a-z]{2})?/)?(news|newsroom|press|press-releases?|media|media-center|"
                       r"announcements|blog|insights|stories|updates)/?$", re.I)
NEWS_TEXT = {"news", "newsroom", "press", "press releases", "press room", "media", "media center", "blog",
             "announcements", "stories", "insights", "latest news", "in the news"}
JOB_LINK = re.compile(r"/(?:jobs?|careers?|positions?|openings?|vacanc(?:y|ies)|opportunit(?:y|ies)|roles?|requisitions?)"
                      r"/[^/?#]{3,}|[?&](?:gh_jid|jobid|job_id|jid|req)=|/j/[A-Z0-9]{6,}", re.I)
ROLE_WORDS = re.compile(
    r"\b(manager|engineer|representative|director|specialist|associate|coordinator|lead|analyst|barista|server|cook|chef|"
    r"attendant|supervisor|technician|developer|designer|intern|head of|vp|vice president|officer|assistant|agent|"
    r"executive|consultant|administrator|cashier|bartender|host|driver|operator|clerk|nurse|scientist|architect|"
    r"accountant|recruiter|marketer|writer|editor|planner|buyer|controller|counsel|strategist|crew|"
    r"team member|worker|porter|housekeeper|dishwasher|steward|mechanic|electrician|sdr|bdr|ae)\b", re.I)
GENERIC = re.compile(r"^(view|see|browse|search|explore|all|apply|learn|read|more|open|current|join|careers?|jobs?|"
                     r"positions?|openings?|opportunities|back|home|next|previous)\b", re.I)
WORKDAY = re.compile(r"https?://([a-z0-9-]+)\.(wd\d+)\.myworkdayjobs\.com/(?:[a-z]{2}-[A-Z]{2}/)?([A-Za-z0-9_-]+)")
WORKABLE = re.compile(r"(?:apply\.workable\.com/(?!api\b|j\b)([a-z0-9-]{2,})|https?://(?!apply\.|www\.)([a-z0-9-]{2,})"
                      r"\.workable\.com)", re.I)
LD_JSON = re.compile(r"<script[^>]+application/ld\+json[^>]*>(.*?)</script>", re.I | re.S)
TIME_TAG = re.compile(r"<time[^>]+datetime=[\"']([^\"']+)[\"']", re.I)
MONTHS = "jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?"
WRITTEN = [re.compile(rf"\b({MONTHS})\.?\s+(\d{{1,2}}),?\s+(20\d\d)\b", re.I),
           re.compile(rf"\b(\d{{1,2}})\s+({MONTHS})\.?,?\s+(20\d\d)\b", re.I),
           re.compile(r"\b(20\d\d)-(\d\d)-(\d\d)\b")]
DEADLINE = re.compile(r"\b(close[sd]?|closing|deadline|until|expires?|register|apply by|ends?|due)\b[^.]{0,30}$", re.I)
MONTH_NO = {m[:3]: i + 1 for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep",
                                                "oct", "nov", "dec"])}

# Technology signatures on the company's own pages, by the category that bears on each seller's
# segment (evaluation settings, not product code). "observed" = loaded by the site itself.
TECH = {
    "marketing": {"HubSpot": r"js\.hs-scripts\.com|js\.hsforms\.net|hs-analytics|js\.hs-banner|hubspot", "Marketo": r"munchkin|mktoforms|marketo",
                  "Pardot / Account Engagement": r"pi\.pardot\.com|pardot", "6sense": r"6sc\.co|6sense",
                  "Demandbase": r"tag\.demandbase|demandbase", "Segment": r"cdn\.segment\.com",
                  "Drift / Salesloft": r"js\.driftt\.com|drift\.com/", "Qualified": r"js\.qualified\.com",
                  "ZoomInfo": r"ws\.zoominfo\.com|zi-scripts|zoominfo", "Clearbit": r"clearbit",
                  "Mutiny": r"mutinycdn|mutinyhq", "LinkedIn Insight": r"snap\.licdn\.com",
                  "Intercom": r"widget\.intercom\.io", "Optimizely": r"optimizely"},
    "ordering": {"Toast": r"toasttab\.com", "Square": r"squareup\.com|square\.site|squarecdn", "Olo": r"\bolo\.com",
                 "Shopify": r"cdn\.shopify\.com|myshopify\.com", "ChowNow": r"chownow", "Thanx": r"thanx\.com",
                 "Punchh": r"punchh", "Paytronix": r"paytronix", "OpenTable": r"opentable\.com", "Resy": r"resy\.com",
                 "SevenRooms": r"sevenrooms", "Uber Eats / DoorDash links": r"ubereats\.com|doordash\.com"},
    "workforce": {"Workday": r"myworkdayjobs|workday\.com", "UKG": r"ultipro|ukg\.com|ukg\.net", "ADP": r"workforcenow\.adp|adp\.com",
                  "Paylocity": r"paylocity", "Paycom": r"paycom", "Dayforce": r"dayforce|ceridian",
                  "iCIMS": r"icims\.com", "Indeed": r"indeed\.com", "Harri": r"harri\.com", "Fountain": r"fountain\.com",
                  "7shifts": r"7shifts", "Deputy": r"deputy\.com", "When I Work": r"wheniwork", "HotSchedules": r"hotschedules"},
}
SELLER_TECH = {"Different": "marketing", "Artly AI": "ordering", "Instawork": "workforce"}


def _date(value):
    if not value:
        return None
    try:
        d = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00")[:25])
    except ValueError:
        m = re.match(r"(20\d\d)-(\d\d)-(\d\d)", str(value))
        if not m:
            return None
        d = datetime(int(m[1]), int(m[2]), int(m[3]))
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _written_dates(text):
    out = []
    for i, pattern in enumerate(WRITTEN):
        for m in pattern.finditer(text):
            try:
                if i == 0:
                    d = datetime(int(m[3]), MONTH_NO[m[1][:3].lower()], int(m[2]), tzinfo=timezone.utc)
                elif i == 1:
                    d = datetime(int(m[3]), MONTH_NO[m[2][:3].lower()], int(m[1]), tzinfo=timezone.utc)
                else:
                    d = datetime(int(m[1]), int(m[2]), int(m[3]), tzinfo=timezone.utc)
            except (ValueError, KeyError):
                continue
            out.append((d, m.start()))
    return out


def _within(d, days=WINDOW):
    return d is not None and NOW - timedelta(days=days) <= d <= NOW + timedelta(days=1)


def _ld_objects(html):
    out = []
    for raw in LD_JSON.findall(html or ""):
        try:
            data = json.loads(unescape(raw.strip()))
        except ValueError:
            continue
        stack = [data]
        while stack:
            x = stack.pop()
            if isinstance(x, list):
                stack.extend(x)
            elif isinstance(x, dict):
                out.append(x)
                stack.extend(v for k, v in x.items() if k in ("@graph", "itemListElement", "item", "mainEntity"))
    return out


def _types(obj):
    t = obj.get("@type")
    return {str(x) for x in (t if isinstance(t, list) else [t])}


def _visible(html):
    html = re.sub(r"<(script|style|noscript)[^>]*>.*?</\1>", " ", html or "", flags=re.I | re.S)
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", html)))


def code_and_urls(html):
    """What a page loads and links (attribute URLs and script code), never its visible text: a tool
    named in the text is a mention, not usage."""
    return "\n".join(re.findall(r"(?:src|href|action|data-src)=[\"']([^\"']+)", html or "", re.I)
                     + re.findall(r"<script[^>]*>(.*?)</script>", html or "", re.I | re.S))


def observed_tech(pages, category):
    code = "\n".join(code_and_urls(h) for h in pages)
    return sorted(n for n, pat in TECH.get(category, {}).items() if re.search(pat, code, re.I))


def is_role(text):
    return 4 <= len(text) <= 100 and not GENERIC.match(text) and bool(ROLE_WORDS.search(text))


def publication_dates(text):
    """Written dates in visible text, without deadlines ("applications close on ...")."""
    return [(d, i) for d, i in _written_dates(text) if not DEADLINE.search(text[max(0, i - 40):i])]


class Recorder:
    """Keeps the HTML discovery already fetched (per Fetcher), so methods don't fetch it twice."""

    def __init__(self, discovery):
        self.pages, self.found, self.lock = {}, {}, threading.Lock()
        real_fetch, real_discover = discovery._fetch_html, discovery.discover

        def fetch_html(fetcher, url):
            html, final = real_fetch(fetcher, url)
            with self.lock:
                self.pages.setdefault(id(fetcher), {})[final] = html
            return html, final

        def discover(fetcher, domain, name=None, now=None):
            found = real_discover(fetcher, domain, name, now)
            with self.lock:
                self.found[id(fetcher)] = found
            return found
        discovery._fetch_html, discovery.discover = fetch_html, discover


def measure(company, mods, recorder):
    discovery, hiring = mods[0], mods[1]
    fetcher = mods[4]()
    FetchError = sys.modules["tracker.fetcher"].FetchError
    started = time.monotonic()
    row = base.measure(company, (*mods[:4], lambda: fetcher, *mods[5:]), NOW)   # method 0, unchanged
    with recorder.lock:  # released at once: a later Fetcher may reuse this id
        found = recorder.found.pop(id(fetcher), None)
        pages = dict(recorder.pages.pop(id(fetcher), {}))
    out = {"seller": company["seller"], "domain": company["domain"], "name": company.get("name"),
           "baseline": {k: row.get(k) for k in ("reach", "reach_reason", "boards", "unsupported_ats", "feeds",
                                                "careers_pages", "sitemaps")},
           "baseline_hiring": base.type_state(row, "hiring"), "baseline_news": base.type_state(row, "launch")}
    if not found or not found.homepage:
        out.update(reachable=False, seconds=round(time.monotonic() - started, 1), requests=fetcher.requests)
        return out
    out["reachable"] = True
    relevant = base.RELEVANT_FUNCTIONS.get(company["seller"], set())
    home = found.homepage
    owner = (urlparse(home).hostname or "").removeprefix("www.")

    def get_html(url):
        try:
            res = fetcher.get(url, partial=True)
        except (FetchError, ValueError) as exc:
            return None, None, getattr(exc, "kind", "error")
        if "html" not in (res.content_type or "html").lower():
            return None, None, "not_html"
        return res.text, res.url, None

    def links(html, base_url):
        return [(urljoin(base_url, unescape(h)), _visible(t).strip())
                for h, t in re.findall(r"<a\b[^>]*href=[\"']([^\"'#]+)[\"'][^>]*>(.*?)</a>", html or "", re.I | re.S)]

    # --- 1. careers page -------------------------------------------------------------------
    careers = [(u, pages[u]) for u in found.careers_pages if u in pages]
    probed = None
    if not careers:
        for path in CAREER_PROBES:
            html, final, err = get_html(urljoin(home, path))
            if html and final and urlparse(final).path not in ("", "/"):
                careers, probed = [(final, html)], path
                break
            if err == "robots":
                probed = "robots"
    roles = {}
    for url, html in careers:
        for href, text in links(html, url):
            if JOB_LINK.search(urlparse(href).path + ("?" + urlparse(href).query if urlparse(href).query else "")) \
                    and is_role(text) and href.rstrip("/") != url.rstrip("/"):
                roles.setdefault(href, text)
    role_funcs = Counter(hiring.classify(t)[0] for t in roles.values())
    out["careers"] = {"pages": [u for u, _ in careers], "found_by": "probe " + probed if probed else
                      ("discovery" if careers else None), "roles": len(roles),
                      "relevant_roles": sum(n for f, n in role_funcs.items() if f in relevant),
                      "examples": list(roles.values())[:6]}

    # --- 2. JobPosting JSON-LD --------------------------------------------------------------
    postings = []
    seen_pages = [h for _, h in careers]
    for href in list(roles)[:MAX_JOB_PAGES]:
        html, _, _ = get_html(href)
        if html:
            seen_pages.append(html)
    for html in seen_pages:
        for obj in _ld_objects(html):
            if "JobPosting" in _types(obj):
                postings.append({"title": obj.get("title"), "date": obj.get("datePosted"),
                                 "description": _visible(str(obj.get("description") or ""))[:4000]})
    dated = [p for p in postings if _date(p["date"])]
    out["jsonld"] = {"postings": len(postings), "dated": len(dated),
                     "in_window": sum(_within(_date(p["date"])) for p in dated),
                     "relevant_in_window": sum(_within(_date(p["date"])) and hiring.classify(p["title"])[0] in relevant
                                               for p in dated),
                     "examples": [f"{p['title']} ({p['date']})" for p in postings[:4]]}

    # --- 3. Workday and Workable ------------------------------------------------------------
    haystack = "\n".join(list(pages.values()) + [h for _, h in careers]) + "\n" + "\n".join(roles)
    boards = []
    for tenant, wd, site in {m for m in WORKDAY.findall(haystack) if m[2].lower() not in ("wday", "en-us")}:
        url = f"https://{tenant}.{wd}.myworkdayjobs.com/wday/cxs/{tenant}/{site}/jobs"
        b = {"kind": "workday", "locator": f"{tenant}.{wd}/{site}"}
        try:
            if not fetcher.robots(f"https://{tenant}.{wd}.myworkdayjobs.com").allows(url):
                b["error"] = "robots"
            else:
                import requests
                r = requests.post(url, json={"appliedFacets": {}, "limit": 20, "offset": 0, "searchText": ""},
                                  headers={"User-Agent": sys.modules["tracker.config"].USER_AGENT,
                                           "Accept": "application/json"}, timeout=15)
                fetcher.requests += 1
                data = r.json() if r.ok else {}
                jobs = data.get("jobPostings") or []
                recent = [j for j in jobs if re.search(r"today|yesterday|\b([0-9]|[12][0-9]) days? ago", j.get("postedOn") or "", re.I)]
                b.update(status=r.status_code, open=data.get("total"), sample=len(jobs), within_30d_of_sample=len(recent),
                         relevant_30d=sum(hiring.classify(j.get("title"))[0] in relevant for j in recent),
                         examples=[f"{j.get('title')} ({j.get('postedOn')})" for j in jobs[:3]])
        except Exception as exc:
            b["error"] = type(exc).__name__
        boards.append(b)
    for slug in {(a or b).lower() for a, b in WORKABLE.findall(haystack)}:
        b = {"kind": "workable", "locator": slug}
        try:
            res = fetcher.get(f"https://apply.workable.com/api/v1/widget/accounts/{slug}")
            jobs = json.loads(res.text).get("jobs") or []
            ds = [_date(j.get("published_on") or j.get("created_at")) for j in jobs]
            b.update(status=200, open=len(jobs), in_window=sum(_within(d) for d in ds),
                     relevant_in_window=sum(_within(d) and hiring.classify(j.get("title"))[0] in relevant
                                            for d, j in zip(ds, jobs)),
                     examples=[f"{j.get('title')} ({j.get('published_on')})" for j in jobs[:3]])
        except Exception as exc:
            b["error"] = getattr(exc, "kind", type(exc).__name__)
        boards.append(b)
    out["wd_workable"] = boards

    # --- 4. newsroom / press pages ------------------------------------------------------------
    home_html = pages.get(home) or next(iter(pages.values()), "")
    news_urls = []
    for href, text in links(home_html, home):
        p = urlparse(href)
        if (p.hostname or "").removeprefix("www.").endswith(owner) and \
                (NEWS_PATH.match(p.path or "/") or text.lower().strip(" →›»") in NEWS_TEXT):
            u = href.split("?")[0].rstrip("/")
            if u not in news_urls:
                news_urls.append(u)
    found_by = "link" if news_urls else None
    news_pages = []
    for u in news_urls[:MAX_NEWS_PAGES]:
        html, final, _ = get_html(u)
        if html:
            news_pages.append((final, html))
    if not news_pages:
        for path in NEWS_PROBES:
            html, final, _ = get_html(urljoin(home, path))
            if html and final and urlparse(final).path not in ("", "/"):
                news_pages, found_by = [(final, html)], "probe " + path
                break
    items, new_feeds = [], []
    known_feeds = {f.get("url") for f in found.feeds}
    for url, html in news_pages:
        ld = [(_date(o.get("datePublished")), str(o.get("headline") or o.get("name") or "")) for o in _ld_objects(html)
              if _types(o) & {"NewsArticle", "BlogPosting", "Article", "PressRelease"} and o.get("datePublished")]
        tags = [(_date(v), "") for v in TIME_TAG.findall(html)]
        text = _visible(html)
        written = [(d, text[max(0, i - 120):i + 40]) for d, i in publication_dates(text)]
        best = ld or tags or written
        for d, snippet in best:
            if d:
                items.append({"date": d.date().isoformat(), "page": url, "snippet": snippet.strip()[:160]})
        for f in re.findall(r"<link[^>]+type=[\"']application/(?:rss|atom)\+xml[\"'][^>]*>", html, re.I):
            h = re.search(r"href=[\"']([^\"']+)", f)
            if h and urljoin(url, h[1]) not in known_feeds:
                new_feeds.append(urljoin(url, h[1]))
    uniq = {(i["date"], "") for i in items}   # distinct dates: one listing can repeat a date per card
    in_window = sorted({d for d, _ in uniq if _within(_date(d))}, reverse=True)
    if news_pages and not new_feeds:  # a feed under the newsroom itself (e.g. /news/feed), not on the homepage
        for url, _ in news_pages[:1]:
            candidate = url.rstrip("/") + "/feed"
            if candidate not in known_feeds:
                try:
                    res = fetcher.get(candidate)
                    if "xml" in (res.content_type or "").lower() or res.text.lstrip().startswith("<?xml"):
                        new_feeds.append(res.url)
                except Exception:
                    pass
    feed_items = 0
    for f in list(dict.fromkeys(new_feeds))[:1]:
        try:
            _, entries = mods[6](fetcher.get(f).text)
            feed_items = sum(_within(mods[3].parse(e.get("published")) if e.get("published") else None)
                             for e in entries)
        except Exception:
            pass
    out["newsroom"] = {"pages": [u for u, _ in news_pages], "found_by": found_by, "dated_items": len(uniq),
                       "undated_listing": bool(news_pages) and not uniq,  # read, but no dates in its HTML (rendered by script)
                       "in_window": len(in_window), "newest": max((d for d, _ in uniq), default=None),
                       "new_feeds": list(dict.fromkeys(new_feeds))[:2], "new_feed_items_in_window": feed_items,
                       "examples": [i for i in items if _within(_date(i["date"]))][:3]}

    # --- 5. technology --------------------------------------------------------------------------
    category = SELLER_TECH.get(company["seller"])
    observed = observed_tech(pages.values(), category)
    text_of_jobs = " ".join(p["description"] for p in postings)
    mentioned = sorted(n for n, pat in TECH.get(category, {}).items()
                       if re.search(r"\b" + re.escape(n.split(" /")[0]) + r"\b", text_of_jobs, re.I))
    out["technology"] = {"category": category, "observed_on_site": observed, "mentioned_in_jobs": mentioned}
    out.update(seconds=round(time.monotonic() - started, 1), requests=fetcher.requests)
    return out


# --- states --------------------------------------------------------------------------------------

def _guessed(r):
    """Guessed boards (Greenhouse, Lever, Ashby by company-name token) whose board name matches the
    company: usable once a person confirms them."""
    return [b for b in r["baseline"]["boards"] if b.get("status") == "needs_confirmation" and b.get("name_match")]


def hiring_by_method(r):
    """Cumulative hiring state after each method: 'dated' (posting dates: the look-back can say what's
    new in the window), 'undated' (open roles readable, no dates), 'none' (a careers page was read,
    no roles), or None (nothing readable). Methods: 0 tracker boards, 0b + confirmed guesses,
    1 careers page, 2 JSON-LD, 3 Workday/Workable."""
    if not r.get("reachable"):
        return [None] * 5
    b = base.type_state({"reach": r["baseline"]["reach"], "boards": r["baseline"]["boards"]}, "hiring")
    s0 = "dated" if b in ("events", "none_found") else None
    s0b = s0 or ("dated" if _guessed(r) else None)
    careers = r["careers"]
    s1 = s0b or ("undated" if careers["roles"] else ("none" if careers["pages"] else None))
    s2 = "dated" if s1 == "dated" or r["jsonld"]["dated"] else s1
    wd = any(b.get("open") is not None and "error" not in b for b in r["wd_workable"])
    s3 = "dated" if s2 == "dated" or wd else s2
    return [s0, s0b, s1, s2, s3]


def hiring_events(r):
    """Relevant roles posted in the window, from any dated method."""
    n = sum(b.get("relevant_90d", 0) for b in r["baseline"]["boards"] if b.get("status") == "active")
    n += sum(b.get("relevant_90d", 0) for b in _guessed(r))
    n += r.get("jsonld", {}).get("relevant_in_window", 0)
    n += sum(b.get("relevant_30d", 0) + b.get("relevant_in_window", 0) for b in r.get("wd_workable", []))
    return n


def news_by_method(r):
    """Cumulative news state: 'dated' (dated items readable), 'none' (a news page was read, nothing dated)
    or None. Baseline: an active feed is dated."""
    if not r.get("reachable"):
        return [None, None]
    feeds = [f for f in r["baseline"]["feeds"] if f.get("status") in ("active", "stale")]
    s0 = "dated" if feeds else None
    n = r["newsroom"]
    s4 = s0 or ("dated" if n["dated_items"] or n["new_feed_items_in_window"] else ("none" if n["pages"] else None))
    return [s0, s4]


def signal_state(r, upto):
    """The four product states for a newly found prospect, using methods 0..upto (0 or 4)."""
    h = hiring_by_method(r)[0 if upto == 0 else 4]
    n = news_by_method(r)[0 if upto == 0 else 1]
    events = (sum(b.get("relevant_90d", 0) for b in r["baseline"]["boards"] if b.get("status") == "active")
              + sum(f.get("launch_90d", 0) for f in r["baseline"]["feeds"] if f.get("status") == "active"))
    if upto and r.get("reachable"):
        events = hiring_events(r) + sum(f.get("launch_90d", 0) for f in r["baseline"]["feeds"] if f.get("status") == "active") \
            + r["newsroom"]["in_window"]
    if events:
        return "signals_found"
    if h == "dated" and n == "dated":
        return "no_signals_found"
    return "insufficient_coverage"


def report(rows):
    n = len(rows)
    reach = [r for r in rows if r.get("reachable")]
    lines = [f"**{n} verified buyers** ({', '.join(f'{s} {c}' for s, c in Counter(r['seller'] for r in rows).most_common())}); "
             f"{len(reach)} reachable. Window {WINDOW} days to {NOW.date()}.", ""]
    hm = [hiring_by_method(r) for r in rows]
    names = ["0. Tracker boards linked from the site (Greenhouse, Lever, Ashby)",
             "0b. + guessed boards whose name matches, once a person confirms", "1. + careers page extraction",
             "2. + JobPosting JSON-LD", "3. + Workday / Workable APIs"]
    standalone = [sum(1 for r in rows if r.get("reachable") and r["baseline_hiring"] in ("events", "none_found")),
                  sum(1 for r in reach if _guessed(r)),
                  sum(1 for r in reach if r["careers"]["roles"]),
                  sum(1 for r in reach if r["jsonld"]["dated"]),
                  sum(1 for r in reach if any(b.get("open") is not None and "error" not in b for b in r["wd_workable"]))]
    lines += ["### Hiring: cumulative coverage by method", "",
              "| Method (cumulative) | Dated roles | Roles readable (any) | Added by this method | Method alone |",
              "|---|---|---|---|---|"]
    prev = 0
    for i, name in enumerate(names):
        any_ = sum(1 for h in hm if h[i] in ("dated", "undated"))
        dated = sum(1 for h in hm if h[i] == "dated")
        lines.append(f"| {name} | {dated} | {any_} | +{any_ - prev} | {standalone[i]} |")
        prev = any_
    nm = [news_by_method(r) for r in rows]
    lines += ["", "### Launches and news: cumulative coverage by method", "",
              "| Method (cumulative) | Dated items readable | Added | Method alone |", "|---|---|---|---|",
              f"| 0. Tracker feeds (RSS/Atom, active or stale) | {sum(1 for x in nm if x[0] == 'dated')} | | |",
              f"| 4. + newsroom / press / blog pages | {sum(1 for x in nm if x[1] == 'dated')} | "
              f"+{sum(1 for x in nm if x[1] == 'dated') - sum(1 for x in nm if x[0] == 'dated')} | "
              f"{sum(1 for r in reach if r['newsroom']['dated_items'] or r['newsroom']['new_feed_items_in_window'])} |"]
    tech_obs = sum(1 for r in reach if r["technology"]["observed_on_site"])
    tech_men = sum(1 for r in reach if r["technology"]["mentioned_in_jobs"])
    lines += ["", "### Technology evidence (seller-relevant category)", "",
              f"- Observed on the company's own pages: {tech_obs} of {len(reach)}",
              f"- Mentioned in job postings: {tech_men} of {len(reach)}", ""]
    s0 = Counter(signal_state(r, 0) for r in rows)
    s4 = Counter(signal_state(r, 4) for r in rows)
    lines += ["### Four signal states for a new prospect (90-day look-back)", "",
              "| State | Tracker sources only | All free methods |", "|---|---|---|"]
    label = {"signals_found": "candidate events found (relevance not graded yet)",
             "no_signals_found": "no signals found (every type covered by a dated source)",
             "insufficient_coverage": "insufficient coverage"}
    for k in ("signals_found", "no_signals_found", "insufficient_coverage"):
        lines.append(f"| {label[k]} | {s0[k]} | {s4[k]} |")
    secs = sorted(r.get("seconds", 0) for r in rows)
    reqs = sorted(r.get("requests", 0) for r in rows)
    lines += ["", f"Requests per company: median {reqs[len(reqs) // 2]}, max {reqs[-1]}. Seconds: median "
              f"{secs[len(secs) // 2]}, max {secs[-1]}.", "", "### Per company", "",
              "| Seller | Company | Hiring: 0 → 3 | Careers roles (relevant) | JSON-LD dated | Workday/Workable | "
              "News: 0 → 4 | Newsroom dated (90d) | Tech observed | State: tracker → all |",
              "|---|---|---|---|---|---|---|---|---|---|"]
    for r in sorted(rows, key=lambda r: (r["seller"], r["domain"])):
        if not r.get("reachable"):
            lines.append(f"| {r['seller']} | {r['domain']} | unreachable ({r['baseline'].get('reach_reason')}) "
                         f"| | | | | | | {signal_state(r, 0)} |")
            continue
        h, nw = hiring_by_method(r), news_by_method(r)
        wd = "; ".join(f"{b['kind']} {b.get('open', b.get('error'))}" for b in r["wd_workable"]) or "—"
        lines.append(
            f"| {r['seller']} | {r['domain']} | {h[0] or '—'} → {h[4] or '—'} | {r['careers']['roles']} "
            f"({r['careers']['relevant_roles']}) | {r['jsonld']['dated']} | {wd} | {nw[0] or '—'} → {nw[1] or '—'} | "
            f"{r['newsroom']['dated_items']} ({r['newsroom']['in_window']}) | "
            f"{', '.join(r['technology']['observed_on_site']) or '—'} | {signal_state(r, 0)} → {signal_state(r, 4)} |")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tracker")
    ap.add_argument("--out")
    ap.add_argument("--report")
    ap.add_argument("--workers", type=int, default=6)
    args = ap.parse_args()
    if args.report:
        print(report(json.loads(Path(args.report).read_text())["companies"]))
        return 0
    mods = base._tracker(args.tracker)
    recorder = Recorder(mods[0])
    buyers = json.loads(BUYERS.read_text())["buyers"]
    started = time.monotonic()
    with ThreadPoolExecutor(args.workers) as pool:
        rows = list(pool.map(lambda c: _safe(c, mods, recorder), buyers))
    result = {"measured_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "now": NOW.isoformat(),
              "seconds": round(time.monotonic() - started, 1), "companies": rows}
    Path(args.out).write_text(json.dumps(result, indent=1, default=str) + "\n")
    print(report(rows))
    return 0


def _safe(company, mods, recorder):
    try:
        r = measure(company, mods, recorder)
    except Exception as exc:  # a crash is a measurement result, reported as unreachable
        r = {"seller": company["seller"], "domain": company["domain"], "reachable": False,
             "baseline": {"reach": "error", "reach_reason": f"{type(exc).__name__}: {exc}"[:200], "boards": [], "feeds": []}}
    print(f"  {company['seller']:10} {company['domain']:28} {r.get('seconds')}s", file=sys.stderr, flush=True)
    return r


if __name__ == "__main__":
    sys.exit(main())
