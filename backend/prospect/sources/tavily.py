"""Tavily web search (paid, key in TAVILY_API_KEY): finds pages for criteria the company's own pages
didn't answer, and dated news (leadership, funding, expansion, launches). Adapted from Buying Signal
Tracker's backend/tracker/tavily_client.py (copied, not imported), with its rules, whatever the caller
asks for:
  - `search_depth` is always `basic` (1 credit) and `auto_parameters` is off, so a request never costs 2;
  - `include_answer` is off: a generated answer can't be traced to a source, so it is never used;
  - `include_raw_content` is off: pages are read by our own polite fetcher, which obeys robots.txt;
  - at most 10 results;
  - every search reserves its credit against the caps first (sources/budget.py) and is not made past them;
  - the same request is answered from the stored result for its refresh policy (a second seller costs 0).

A search result is a lead, never evidence (D-026). Its page is read with the polite fetcher:
  - a page on the company's own domain is read by the same rules as its website (prospect/site_facts.py),
    and its passages are first-party, verified quotes;
  - a page elsewhere (news, directories) gives only sentences that name the company, verified on the page
    as read, marked third_party: supporting evidence only (fact_checks.supporting_only);
  - a snippet whose text isn't on the page is dropped.
Tavily's terms allow internal business use: searches run for the owner, never for visitors. Queries hold
the company's name and the criterion's words only, no personal data.
"""

import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.request

from prospect import observations
from prospect.sources import Lookup, budget

URL = "https://api.tavily.com/search"
TIMEOUT = 20
MAX_RESULTS = 5
SOCIAL = ["linkedin.com", "facebook.com", "instagram.com", "x.com", "twitter.com", "tiktok.com", "youtube.com",
          "pinterest.com", "reddit.com"]
METHOD = "rule:tavily_page:1"
_NEWS = [("leadership", r"\b(?:appoint\w*|names?d?|hires?d?|promot\w*|joins?|steps? down|succeed\w*)\b.{0,80}"
                        r"\b(?:chief|ceo|cfo|cmo|coo|cto|president|head of|vice president|vp|director|officer)\b|"
                        r"\b(?:chief|ceo|cfo|cmo|coo|cto|president)\b.{0,60}\b(?:appointed|named|joins|hired)\b"),
         ("funding", r"\b(?:rais\w+|secur\w+|clos\w+)\b.{0,60}\b(?:funding|round|series [a-h]|seed|investment|capital)\b|"
                     r"\bseries [a-h]\b"),
         ("expansion", r"\b(?:open\w*|expand\w*|launch\w* in|new (?:location|office|site|market)s?|acquir\w+|"
                       r"enters?)\b"),
         ("product_launch", r"\b(?:launch\w*|introduc\w*|unveil\w*|releas\w*|debut\w*)\b")]
_NEWS_RE = [(k, re.compile(p, re.I)) for k, p in _NEWS]


class SearchError(Exception):
    pass


def http_post(url, payload, key, timeout=TIMEOUT):
    req = urllib.request.Request(url, method="POST", data=json.dumps(payload).encode(),
                                 headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise SearchError(f"Tavily did not answer ({type(exc).__name__})") from exc


def build_request(query, topic="general", time_range=None, max_results=MAX_RESULTS, include_domains=None,
                  exclude_domains=None):
    query = " ".join((query or "").split())
    if not 2 <= len(query) <= 400:
        raise ValueError("A search query needs 2 to 400 characters")
    if topic not in ("general", "news") or time_range not in (None, "day", "week", "month", "year"):
        raise ValueError("Unsupported topic or time range")
    request = {"query": query, "search_depth": "basic", "auto_parameters": False, "topic": topic,
               "max_results": max(1, min(int(max_results), 10)), "include_answer": False,
               "include_raw_content": False, "include_images": False, "include_usage": True}
    if time_range:
        request["time_range"] = time_range
    if include_domains:
        request["include_domains"] = sorted(set(include_domains))[:50]
    if exclude_domains:
        request["exclude_domains"] = sorted(set(exclude_domains))[:50]
    return request


def normalize(data):
    """Result fields kept: url, title, Tavily's snippet (to find on the page), its date hint."""
    out = []
    for r in (data or {}).get("results") or []:
        if r.get("url"):
            out.append({"url": r["url"], "title": (r.get("title") or "").strip()[:200],
                        "content": (r.get("content") or "").strip()[:1500], "published_hint": r.get("published_date")})
    return out


class Tavily:
    """The client: one search, held to the caps, answered from the stored result when fresh."""

    def __init__(self, store=None, api_key=None, post=None):
        self.api_key = (os.environ.get("TAVILY_API_KEY", "") if api_key is None else api_key).strip()
        self.store, self.post = store, post or http_post
        self.calls = []

    def available(self):
        return (True, "") if self.api_key else (False, "no TAVILY_API_KEY")

    def search(self, query, company_id="", purpose="", **options):
        request = build_request(query, **options)
        key = hashlib.sha256(json.dumps(request, sort_keys=True).encode()).hexdigest()[:24]
        if self.store is not None and company_id:
            src = observations.source(self.store, company_id, "tavily", key)
            if src and time.time() - (src.get("last_checked_at") or 0) < observations.REFRESH_DAYS["page_7d"] * 86400:
                self.calls.append({"path": "search", "credits": 0, "cached": True, "purpose": purpose, "seconds": 0})
                return {"results": (src.get("meta") or {}).get("results") or [], "cached": True, "key": key}
        if not self.api_key:
            raise budget.LimitReached("tavily", "no TAVILY_API_KEY")
        call_id = budget.reserve(self.store, "tavily", 1, company_id, "search", purpose) if self.store is not None else None
        t = time.time()
        try:
            status, data = self.post(URL, request, self.api_key)
        except SearchError:
            if call_id is not None:
                budget.settle(self.store, call_id, 1, "error", time.time() - t)
            raise
        seconds = time.time() - t
        if status != 200:
            if call_id is not None:
                budget.settle(self.store, call_id, 0, f"http_{status}", seconds)
            if status in (432, 433):
                raise budget.LimitReached("tavily", "the Tavily plan's credit limit is reached")
            raise SearchError(f"Tavily returned HTTP {status}")
        credits = float(((data or {}).get("usage") or {}).get("credits") or 1)
        if call_id is not None:
            budget.settle(self.store, call_id, credits, "ok", seconds)
        results = normalize(data)
        self.calls.append({"path": "search", "credits": credits, "purpose": purpose, "seconds": round(seconds, 2),
                           "results": len(results)})
        if self.store is not None and company_id:  # what was found, for the refresh policy: urls and titles only
            observations.touch_source(self.store, company_id, "tavily", key, "page_7d",
                                      meta={"query": request["query"], "purpose": purpose,
                                            "results": [{k: r[k] for k in ("url", "title", "published_hint")}
                                                        for r in results]})
        return {"results": results, "cached": False, "key": key}


# --- reading what a search found ----------------------------------------------------------------
def _norm(text):
    return " ".join(re.sub(r"[“”\"'’‘]", "", text or "").lower().split())


def _sentences(text):
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", text or "") if 40 <= len(s.strip()) <= 400]


def verified_sentences(snippet, page_text, name):
    """Sentences of a search snippet found, as written, on the page we read, that name the company."""
    body = _norm(page_text)
    names = [n for n in {(name or "").strip().lower()} if len(n) >= 3]
    return [s for s in _sentences(snippet) if _norm(s) in body and (not names or any(n in s.lower() for n in names))]


def news_kind(sentence):
    return next((k for k, p in _NEWS_RE if p.search(sentence)), None)


def own_domain(url, company_id):
    from prospect.sources.theirstack import first_party
    return first_party(url, company_id)


def observe_news(company_id, result, page, name):
    """Dated events about the company from a page a search found: sentences that name it, verified on the
    page we read. On its own domain they are its own statements; elsewhere, third-party (supporting)."""
    out = []
    third = not own_domain(page.url, company_id)
    for s in verified_sentences(result.get("content"), page.text, name)[:2]:
        kind = news_kind(s)
        if not kind:
            continue
        out.append({"category": kind, "attribute": "news", "key": hashlib.sha256(s.encode()).hexdigest()[:16],
                    "value": {"headline": result.get("title"), "published_hint": result.get("published_hint"),
                              "kind": kind, "first_party": not third},
                    "source_url": page.url,
                    "evidence": {"quote": s[:300], "third_party": third, "found_by": "tavily",
                                 "context": "a sentence of a search result, found as written on the page read"},
                    "verification": "verified_quote", "method": METHOD, "refresh_policy": "news_7d"})
    return out


def observe_page(company_id, page):
    """Facts from a page of the company's own site that a search found (the website's own rules)."""
    from prospect import site_facts
    if not own_domain(page.url, company_id):
        return []
    found = site_facts.extract([page])
    for o in found:
        o["evidence"] = {**(o.get("evidence") or {}), "found_by": "tavily"}
    return found


class TavilyProvider:
    """Targeted searches for a company's open criteria and its recent news. Paid: only the searches
    context["purposes"] asks for, within the credit caps."""
    key = "tavily"
    categories = ("business_activity", "firmographic", "headcount", "hiring", "leadership", "funding",
                  "expansion", "product_launch")
    verification = "verified_quote"
    refresh_policy = "page_7d"
    paid = True

    def __init__(self, client=None):
        self.client = client

    def available(self):
        return (self.client or Tavily()).available()

    def lookup(self, company_id, categories, context):
        """context: {"store", "fetchers", "name", "purposes": {"own_site": [(criterion id, terms)],
        "web": [(criterion id, terms)], "news": True}}. Returns the observations, and the pages read
        (Lookup.pages, each with .found_for: the criterion id) for the model to read."""
        from prospect.companies import registrable
        from prospect.evidence import fetch_pages
        from prospect.site_facts import page_kind
        store, fetchers, purposes = context.get("store"), context.get("fetchers"), context.get("purposes") or {}
        client = self.client or Tavily(store=store)
        if client.store is None:
            client.store = store
        name = context.get("name") or company_id.split(".")[0]
        domain = registrable(company_id)
        start = len(client.calls)
        found, pages, notes, requests = [], [], [], 0
        searches = [("own_site", cid, f"{name} {terms}", {"include_domains": [domain]})
                    for cid, terms in purposes.get("own_site") or ()]
        searches += [("web", cid, f'"{name}" {terms}', {"exclude_domains": [domain] + SOCIAL})
                     for cid, terms in purposes.get("web") or ()]
        if purposes.get("news"):
            searches.append(("news", None, f'"{name}" appoints OR funding OR expands OR launches',
                             {"topic": "news", "time_range": "year", "exclude_domains": SOCIAL}))
        seen = set()
        for purpose, cid, query, options in searches:
            try:
                got = client.search(query, company_id=company_id, purpose=f"{purpose}:{cid or ''}", **options)
            except budget.LimitReached as exc:
                notes.append(f"{purpose}:{cid or ''}: not searched ({exc})")
                continue
            except (SearchError, ValueError) as exc:
                notes.append(f"{purpose}:{cid or ''}: failed ({exc})")
                continue
            results = [r for r in got["results"] if r["url"] not in seen
                       and (purpose != "own_site" or own_domain(r["url"], company_id))]
            notes.append(f"{purpose}:{cid or ''}: {len(got['results'])} results"
                         f"{' (from an earlier search)' if got.get('cached') else ''}")
            if fetchers is None:
                continue
            for r in results[:2 if purpose != "news" else 3]:
                seen.add(r["url"])
                read, fetched = fetch_pages([(r["url"], page_kind(r["url"]) if own_domain(r["url"], company_id)
                                              else "search_result")], store, fetchers, limit=1)
                requests += fetched
                if not read:
                    notes.append(f"{purpose}:{cid or ''}: a result couldn't be read")
                    continue
                page = read[0]
                page.found_for = cid
                page.third_party = not own_domain(page.url, company_id)
                if purpose == "news" or page.third_party:
                    found += observe_news(company_id, r, page, name)
                if not page.third_party:
                    found += observe_page(company_id, page)
                if purpose != "news":
                    pages.append(page)
        calls = client.calls[start:]
        out = Lookup(observations=[o for o in found if o["category"] in categories], pages_read=[p.url for p in pages],
                     pages=pages, requests=requests + sum(1 for c in calls if not c.get("cached")), locator=company_id,
                     notes=notes)
        out.credits = sum(c["credits"] for c in calls)
        out.calls = calls
        return out
