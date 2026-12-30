"""TheirStack (paid, key in THEIRSTACK_API_KEY): job postings from boards we can't read ourselves, with
history. docs/PROVIDERS.md has the design; this is its client, normalization and mapping.

Rules enforced here, whatever the caller asks:
  - a hard credit ceiling per client (and per call: the worst case, limit x cost per record, is
    reserved before the call and refused if it would cross the ceiling); spend is settled from the
    provider's own X-Credits-Charged header;
  - only read endpoints; nothing here touches billing beyond reading the balance (free);
  - the key travels only in the Authorization header and is never logged or returned.

Postings are deduplicated across sources (the same role syndicated to several boards, or reposted):
one role per normalized title and location within ROLE_DAYS, its sources merged. A role is open when
no copy has closed_at; otherwise historical. Observations are structured_record (at most indirect,
D-023); a posting whose URL is the company's own site or first-party board can be read and verified
there by the caller, which is what makes it first-party (D-024).
"""

import functools
import json
import re
import time
import urllib.error
import urllib.request
from datetime import date
from pathlib import Path
from urllib.parse import urlparse

from prospect.sources import Lookup, budget, env_key

BASE = "https://api.theirstack.com"
COST = {"/v1/jobs/search": 1, "/v1/jobs/search/count": 1, "/v1/companies/search": 3,
        "/v1/companies/technologies": 3, "/v2/jobs/insights": 1,
        # Not stated in TheirStack's docs (read 2026-12-29): reserved as insights was, and settled from the
        # provider's own X-Credits-Charged header. Phase 2.6's live check measures it.
        "/v2/jobs/analytics": 1}  # credits per record (count, insights, analytics: per call)
ROLE_DAYS = 45
OPEN_DAYS = 200  # TheirStack treats an unclosed posting older than this as no longer open


class CreditCeiling(Exception):
    """The call's worst case would cross the ceiling; it was not made."""


class TheirStack:
    key = "theirstack"
    categories = ("hiring",)
    verification = "structured_record"
    refresh_policy = "monthly"

    def __init__(self, ceiling, api_key=None, opener=None, store=None):
        self.api_key = env_key("THEIRSTACK_API_KEY") if api_key is None else api_key.strip()
        self.ceiling, self.spent, self.calls = ceiling, 0, []
        self.opener = opener or _urlopen
        self.store = store  # with a store, every call is also held to the database caps (sources/budget.py)

    def available(self):
        return (True, "") if self.api_key else (False, "no THEIRSTACK_API_KEY")

    def call(self, path, body=None, limit=1, method="POST", company_id="", purpose=""):
        worst = 0 if path.endswith("credit-balance") else COST.get(path, 3) * (1 if path.endswith(("count", "technologies"))
                                                                                or path.startswith("/v2/") else limit)
        if self.spent + worst > self.ceiling:
            raise CreditCeiling(f"{path}: worst case {worst} with {self.spent} spent > ceiling {self.ceiling}")
        call_id = budget.reserve(self.store, "theirstack", worst, company_id, path, purpose) \
            if self.store is not None and worst else None
        t = time.time()
        try:
            status, headers, data = self.opener(method, BASE + path, body, self.api_key)
        except Exception:
            if call_id is not None:  # it may have been counted
                budget.settle(self.store, call_id, worst, "error", time.time() - t)
            raise
        charged = headers.get("X-Credits-Charged") or headers.get("x-credits-charged")
        used = int(float(charged)) if charged not in (None, "") else (worst if status == 200 else 0)
        self.spent += used
        self.calls.append({"path": path, "status": status, "credits": used, "reserved": worst,
                           "seconds": round(time.time() - t, 2), "purpose": purpose})
        if call_id is not None:
            budget.settle(self.store, call_id, used, "ok" if status == 200 else f"http_{status}", time.time() - t)
        if status != 200:
            raise RuntimeError(f"TheirStack {path}: HTTP {status}")
        return data


def _urlopen(method, url, body, key):
    req = urllib.request.Request(url, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": "Bearer " + key, "Content-Type": "application/json",
                                          "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, dict(r.headers), json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            data = json.loads(e.read() or b"{}")
        except ValueError:
            data = {}
        return e.code, dict(e.headers), data


def _norm_title(t):
    t = re.sub(r"\(.*?\)|\[.*?\]", " ", (t or "").lower())
    t = re.sub(r"\b(?:part[- ]time|full[- ]time|seasonal|temporary|hiring now|urgent|now hiring)\b", " ", t)
    return " ".join(re.findall(r"[a-z0-9]+", t))


def _day(s):
    try:
        return date.fromisoformat((s or "")[:10])
    except ValueError:
        return None


def dedupe(jobs, today=None):
    """Postings -> roles: [{title, location, first_posted, last_posted, open, closed_at, sources, postings}].
    A role is open when a copy has no closed_at and was posted within OPEN_DAYS; otherwise historical."""
    today = today or date.today()
    roles = []
    for j in sorted(jobs, key=lambda j: j.get("date_posted") or ""):
        key = (_norm_title(j.get("job_title")), (j.get("short_location") or j.get("location") or "").lower()[:40])
        d = _day(j.get("date_posted"))
        role = next((r for r in roles if r["_key"] == key and d and r["_last"] and (d - r["_last"]).days <= ROLE_DAYS), None)
        src = urlparse(j.get("source_url") or j.get("url") or "").netloc.replace("www.", "")
        if role is None:
            role = {"_key": key, "_last": d, "title": j.get("job_title"), "location": j.get("short_location") or j.get("location"),
                    "first_posted": j.get("date_posted"), "postings": 0, "sources": [], "closed": [], "urls": [],
                    "ids": [], "reposted": False, "discovered_at": (j.get("discovered_at") or "")[:10] or None}
            roles.append(role)
        role["reposted"] = role["reposted"] or bool(j.get("reposted") or j.get("date_reposted"))
        role["postings"] += 1
        role["_last"] = d or role["_last"]
        role["last_posted"] = j.get("date_posted")
        role["ids"].append(j.get("id"))
        if src and src not in role["sources"]:
            role["sources"].append(src)
        if j.get("url") and j["url"] not in role["urls"]:
            role["urls"].append(j["url"])
        role["closed"].append(j.get("closed_at"))
    for r in roles:
        recent = r["_last"] is not None and (today - r["_last"]).days <= OPEN_DAYS
        r["open"] = recent and any(c is None for c in r["closed"])
        r["closed_at"] = None if r["open"] else max((c for c in r["closed"] if c), default=None)
        r["syndicated"] = len(r["sources"]) > 1
        for k in ("_key", "_last", "closed"):
            r.pop(k)
    return roles


_HOURLY = [("hourly", r"hourly|per hour|/\s?h(?:ou)?r\b|an hour\b"), ("part_time", r"part[- ]time"),
           ("seasonal", r"seasonal"), ("temporary", r"temporary|\btemp\b|per diem|on[- ]call|event[- ]based")]


def work_types(job):
    text = " ".join([job.get("job_title") or "", job.get("description") or ""] +
                    [str(x) for x in job.get("employment_statuses") or []])
    return sorted({k for k, p in _HOURLY if re.search(p, text, re.I)})


def first_party(url, company_id):
    """Is a posting URL the company's own site (or a subdomain of it)? Job boards and aggregators aren't."""
    from prospect.companies import registrable
    host = (urlparse(url or "").hostname or "").lower()
    return bool(host) and registrable(host) == registrable(company_id or "")


def observe(company_id, jobs, today=None, function=None):
    """Observations (structured_record, provider ids as evidence) from TheirStack postings. function: the
    job function the search asked for by title (marketing, sales, ...), kept on each role."""
    roles = dedupe(jobs, today)
    by_id = {j.get("id"): j for j in jobs}
    out = []
    for r in roles:
        kinds = sorted({k for i in r["ids"] for k in work_types(by_id.get(i) or {})})
        out.append({"category": "hiring", "attribute": "job_posting", "key": f"theirstack:{r['ids'][0]}",
                    "value": {"title": r["title"], "work_types": kinds, "open": r["open"], "first_posted": r["first_posted"],
                              "location": r["location"], "reposted": r["reposted"], "discovered_at": r["discovered_at"],
                              **({"function": function} if function else {}),
                              "last_posted": r["last_posted"], "closed_at": r["closed_at"], "postings": r["postings"],
                              "sources": r["sources"], "syndicated": r["syndicated"], "first_party": False,
                              "own_site_urls": [u for u in r["urls"] if first_party(u, company_id)]},
                    "source_url": f"https://api.theirstack.com/v1/jobs/search#{company_id}",
                    "evidence": {"provider": "theirstack", "provider_ids": r["ids"][:10], "field": "job_title"},
                    "verification": "structured_record", "method": "provider:theirstack:jobs_search"})
    return out


# --- the provider (prospect/retrieval.py asks it for the purposes a company's open criteria need) ---
PURPOSES = ("company", "jobs_hourly", "jobs_function", "trend", "jobs_recent", "analytics")
JOB_SAMPLE = 2          # postings fetched as evidence once a count shows there are some (1 credit each)
SINCE_DAYS = 365
_HOURLY_TEXT = [r"per hour", r"hourly", r"part[- ]time", r"seasonal", r"temporary", r"/\s?hr\b"]
URL_COMPANY = "https://api.theirstack.com/v1/companies/search"
URL_JOBS = "https://api.theirstack.com/v1/jobs/search"


def _since(today=None, days=SINCE_DAYS):
    from datetime import timedelta
    return ((today or date.today()) - timedelta(days=days)).isoformat()


def _function_titles(function):
    from prospect.site_facts import _FUNCTIONS
    pattern = dict(_FUNCTIONS).get(function)
    return [rf"\b(?:{pattern})\b"] if pattern else []


_SLUGS = Path(__file__).resolve().parent.parent / "data" / "theirstack_slugs.json"


@functools.lru_cache(maxsize=1)
def slug_map():
    """{catalogue tool: [TheirStack slugs]}, each checked in TheirStack's catalog. Never derived from a name:
    one slug TheirStack doesn't know makes it refuse the whole company lookup (HTTP 422)."""
    return {k: v for k, v in json.loads(_SLUGS.read_text()).items() if not k.startswith("_")}


def tool_slugs(categories):
    """TheirStack technology slugs for our catalogue's tools in these categories (prospect/technology.py).
    A tool TheirStack doesn't track has none and isn't asked for."""
    from prospect.technology import categories_full
    full, known = categories_full(), slug_map()
    return sorted({s for c in categories for t in (full.get(c) or {}).get("tools", {}) for s in known.get(t, ())})[:25]


def _provider_obs(category, attribute, value, key, field, provider_id, method, source_url=URL_COMPANY):
    return {"category": category, "attribute": attribute, "value": value, "key": key,
            "source_url": f"{source_url}#{key or attribute}",
            "evidence": {"provider": "theirstack", "provider_ids": [provider_id] if provider_id else [], "field": field},
            "verification": "structured_record", "method": f"provider:theirstack:{method}"}


def observe_company(company_id, c, tech_categories=None):
    """Observations from one companies/search record: firmographics, size, funding, hiring activity and
    the tools asked for (as mentions across its job postings, with TheirStack's confidence)."""
    if not c:
        return []
    pid, out = c.get("id"), []
    if c.get("industry"):
        out.append(_provider_obs("firmographic", "industry", {"name": c["industry"], "provider": "theirstack"},
                                 "theirstack", "industry", pid, "companies_search"))
    if c.get("country_code") or c.get("city"):
        place = ", ".join(x for x in (c.get("city"), c.get("country")) if x)
        out.append(_provider_obs("firmographic", "location", {"place": place, "country": c.get("country_code"),
                                                              "kind": "headquarters", "provider": "theirstack"},
                                 "theirstack:hq", "city,country_code", pid, "companies_search"))
    if c.get("employee_count") or c.get("employee_count_range"):
        lo = hi = c.get("employee_count")
        rng = c.get("employee_count_range") or ""
        if m := re.match(r"(\d+)\s*-\s*(\d+)", rng):
            lo, hi = int(m.group(1)), int(m.group(2))
        elif m := re.match(r"(\d+)\+", rng):
            lo, hi = int(m.group(1)), None
        phrase = f"{c['employee_count']:,} employees" if c.get("employee_count") else f"{rng} employees"
        out.append(_provider_obs("headcount", "employee_count_estimate",
                                 {"count": c.get("employee_count"), "min": lo, "max": hi, "range": rng or None,
                                  "phrase": f"{phrase} (TheirStack estimate)", "provider": "theirstack"},
                                 None, "employee_count,employee_count_range", pid, "companies_search"))
    if c.get("total_funding_usd") or c.get("funding_stage") or c.get("last_funding_round_date"):
        out.append(_provider_obs("funding", "summary", {"total_usd": c.get("total_funding_usd"),
                                                        "stage": c.get("funding_stage"),
                                                        "last_round_date": c.get("last_funding_round_date"),
                                                        "last_round_amount": c.get("last_funding_round_amount_readable"),
                                                        "investors": [str(i) for i in (c.get("investors") or [])][:5],
                                                        "provider": "theirstack"},
                                 None, "total_funding_usd,funding_stage,last_funding_round_date", pid, "companies_search"))
    if c.get("num_jobs") is not None:
        out.append(_provider_obs("hiring", "posting_volume", {"postings": c.get("num_jobs"),
                                                              "last_30_days": c.get("num_jobs_last_30_days"),
                                                              "unit": "postings across sources, not distinct roles",
                                                              "provider": "theirstack"},
                                 "theirstack:all", "num_jobs,num_jobs_last_30_days", pid, "companies_search"))
    if c.get("is_recruiting_agency"):
        out.append(_provider_obs("firmographic", "recruiting_agency", {"value": True, "provider": "theirstack"},
                                 "theirstack", "is_recruiting_agency", pid, "companies_search"))
    from prospect.technology import categories_full
    full = categories_full()
    known = slug_map()
    slug_cat = {s: (cat, t) for cat in (tech_categories or ()) for t in (full.get(cat) or {}).get("tools", {})
                for s in known.get(t, ())}
    for row in c.get("technologies_found") or []:
        t = row.get("technology") or {}
        cat, tool = slug_cat.get(t.get("slug"), (None, None))
        if not cat:
            continue
        # Mentions across many of its postings, with TheirStack's confidence: an adoption indicator,
        # never adoption itself (D-024's distinction); used only at high confidence, and capped at indirect.
        out.append(_provider_obs("technology", cat, {"tool": tool, "level": "posting_mentions",
                                                     "confidence": row.get("confidence"), "jobs": row.get("jobs"),
                                                     "jobs_last_30_days": row.get("jobs_last_30_days"),
                                                     "jobs_last_180_days": row.get("jobs_last_180_days"),
                                                     "first_found": row.get("first_date_found"),
                                                     "last_found": row.get("last_date_found"), "provider": "theirstack"},
                                 tool.lower(), "technologies_found", pid, "companies_search"))
    return out


def observe_count(filter_name, count, since):
    total = (count or {}).get("total_jobs") or (count or {}).get("total_results") or 0
    return _provider_obs("hiring", "posting_count", {"filter": filter_name, "postings": total, "since": since,
                                                     "unit": "postings across sources, not distinct roles",
                                                     "provider": "theirstack"},
                         f"theirstack:{filter_name}", "total_jobs", None, "jobs_count", URL_JOBS), total


def observe_trend(company_id, data, interval="quarter"):
    """Postings per period (all sources): the hiring trend, one observation per period and segment (the
    whole company, or one function's titles). TheirStack's own series, compared only with itself."""
    out = []
    for row in (data or {}).get("data") or []:
        parts = [(None, row.get("series") or [])] + [(sg.get("name"), sg.get("series") or [])
                                                      for sg in row.get("segments") or []]
        for segment, series in parts:
            for point in series:
                period = (point.get("period") or {}).get("gte")
                if not period or point.get("jobs_posted") is None:
                    continue  # a period in the future has no count
                out.append(_provider_obs("hiring", "posting_trend",
                                         {"period": period, "period_end": (point.get("period") or {}).get("lte"),
                                          "interval": interval, "segment": segment or "all",
                                          "postings": point.get("jobs_posted"),
                                          "unit": "postings across sources, not distinct roles", "provider": "theirstack"},
                                         f"theirstack:{interval}:{segment or 'all'}:{period}", "jobs_posted", None,
                                         "jobs_analytics", URL_ANALYTICS))
    return out


URL_ANALYTICS = "https://api.theirstack.com/v2/jobs/analytics"
# Words in a title per function, for the analytics segments (at most 10). Plain words, not patterns.
SEGMENT_WORDS = {"marketing": ["marketing", "growth", "brand", "content"],
                 "sales": ["sales", "account executive", "business development"],
                 "customer": ["customer success", "customer support", "customer service"],
                 "engineering": ["engineer", "developer"], "product_design": ["product manager", "designer"],
                 "operations": ["operations", "logistics"], "people": ["recruit", "talent", "people"],
                 "finance": ["finance", "accounting"]}


def analytics_body(company_id, since, until, segments=True):
    """The monthly series request. Its shape follows TheirStack's OpenAPI spec as read on 2026-12-29
    (filters with company and posted_at bounds; up to 10 named segments, each with its own filters and no
    date bounds); the first live call checks it, and a refusal (HTTP 422) is asked again without segments."""
    body = {"filters": {"company": {"domain": {"in": [company_id]}}, "posted_at": {"gte": since, "lte": until}},
            "metrics": ["jobs_posted"], "interval": "month"}
    if segments:
        body["segments"] = [{"name": f, "filters": {"title": {"contains": words}}} for f, words in SEGMENT_WORDS.items()]
    return body


class TheirStackProvider:
    """Firmographics, size, funding, hiring (current and historical) and technology indicators for one
    company, as structured_record observations: supporting evidence only (D-023, D-025). Paid: only what
    context["purposes"] asks for is called, each within the credit caps."""
    key = "theirstack"
    categories = ("firmographic", "headcount", "funding", "hiring", "technology")
    verification = "structured_record"
    refresh_policy = "monthly"
    paid = True

    def __init__(self, client=None):
        self.client = client

    def available(self):
        ok, why = (self.client or TheirStack(0)).available()
        return ok, why

    def lookup(self, company_id, categories, context):
        """context: {"store", "purposes": {purpose: detail}, "today"}. detail: tool categories for
        "company", function names for "jobs_function"."""
        store, purposes = context.get("store"), dict(context.get("purposes") or {})
        client = self.client or TheirStack(ceiling=float("inf"), store=store)
        if client.store is None:
            client.store = store
        start, found, notes, done = len(client.calls), [], [], set()
        today = context.get("today")
        since = _since(today)
        base = {"company_domain_or": [company_id], "posted_at_gte": since}

        def attempt(purpose, fn):
            try:
                return fn()
            except (budget.LimitReached, CreditCeiling) as exc:
                notes.append(f"{purpose}: not called ({exc})")
            except Exception as exc:  # one failed call never sinks the others
                notes.append(f"{purpose}: failed ({type(exc).__name__}{': ' + str(exc)[-8:] if 'HTTP' in str(exc) else ''})")
            return None

        if "company" in purposes:
            body = {"company_domain_or": [company_id], "limit": 1, "page": 0}
            slugs = tool_slugs(purposes["company"] or ())
            if slugs:
                body["expand_technology_slugs"] = slugs
            data = attempt("company", lambda: client.call("/v1/companies/search", body, limit=1, company_id=company_id,
                                                          purpose="company"))
            if data is None and slugs and any("HTTP 422" in n for n in notes):
                # A tool name TheirStack doesn't know is refused as a whole (charged nothing): ask again
                # without the tools, for the company's own record.
                body.pop("expand_technology_slugs")
                notes.append("company: tool names not recognised; asked again without them")
                data = attempt("company", lambda: client.call("/v1/companies/search", body, limit=1,
                                                              company_id=company_id, purpose="company (no tools)"))
            if data is not None:
                done.add("company")
                rows = data.get("data") or []
                found += observe_company(company_id, rows[0] if rows else None, purposes["company"])
                notes.append(f"company: {'found' if rows else 'no record'}")
        searches = []
        if "jobs_hourly" in purposes:
            searches.append(("hourly", {**base, "job_description_pattern_or": _HOURLY_TEXT,
                                        "job_description_pattern_is_case_insensitive": True}, None))
        for function in purposes.get("jobs_function") or ():
            titles = _function_titles(function)
            if titles:
                searches.append((f"function:{function}", {**base, "job_title_pattern_or": titles}, function))
        for name, body, function in searches:
            count = attempt(name, lambda: client.call("/v1/jobs/search/count", body, company_id=company_id,
                                                      purpose=f"count {name}"))
            if count is None:
                continue
            obs, total = observe_count(name, count, since)
            found.append(obs)
            done.add("jobs_hourly" if name == "hourly" else "jobs_function")
            notes.append(f"{name}: {total} postings since {since}")
            if total:
                jobs = attempt(name, lambda: client.call("/v1/jobs/search", {**body, "limit": JOB_SAMPLE, "page": 0},
                                                         limit=JOB_SAMPLE, company_id=company_id,
                                                         purpose=f"sample {name}"))
                if jobs is not None:
                    found += observe(company_id, jobs.get("data") or [], today, function=function)
        if "jobs_recent" in purposes:  # Phase 2.3 signals: the newest postings in the window, as evidence
            since_w = _since(today, int(purposes["jobs_recent"] or 90))
            body = {"company_domain_or": [company_id], "posted_at_gte": since_w, "limit": JOB_SAMPLE, "page": 0}
            jobs = attempt("jobs_recent", lambda: client.call("/v1/jobs/search", body, limit=JOB_SAMPLE,
                                                              company_id=company_id, purpose="recent postings"))
            if jobs is not None:
                done.add("jobs_recent")
                rows = jobs.get("data") or []
                found += observe(company_id, rows, today)
                total = ((jobs.get("metadata") or {}).get("total_results"))
                if total is not None:
                    found.append(observe_count("recent", {"total_results": total}, since_w)[0])
                notes.append(f"jobs_recent: {len(rows)} of {total if total is not None else '?'} postings since {since_w}")
        if "analytics" in purposes:  # Phase 2.3: twelve months of postings, the company and its functions
            until = (today or date.today()).isoformat()
            since_a = _since(today, 365)
            data = attempt("analytics", lambda: client.call("/v2/jobs/analytics", analytics_body(company_id, since_a, until),
                                                            company_id=company_id, purpose="analytics"))
            if data is None and any("analytics" in n and "HTTP 422" in n for n in notes):
                notes.append("analytics: segments refused; asked again for the company's series only")
                data = attempt("analytics", lambda: client.call(
                    "/v2/jobs/analytics", analytics_body(company_id, since_a, until, segments=False),
                    company_id=company_id, purpose="analytics (no segments)"))
            if data is not None:
                done.add("analytics")
                found += observe_trend(company_id, data, interval="month")
        if "trend" in purposes:
            body = {"filters": {"company": {"domain": {"in": [company_id]}}, "posted_at": {"gte": _since(today, 730)}},
                    "metrics": ["jobs_posted"], "interval": "quarter"}
            data = attempt("trend", lambda: client.call("/v2/jobs/insights", body, company_id=company_id,
                                                        purpose="trend"))
            if data is not None:
                done.add("trend")
                found += observe_trend(company_id, data)
        calls = client.calls[start:]
        out = Lookup(observations=[o for o in found if o["category"] in categories], locator=company_id,
                     requests=len(calls), notes=notes)
        out.credits = sum(c["credits"] for c in calls)
        out.calls = calls
        out.purposes_done = sorted(done)
        return out
