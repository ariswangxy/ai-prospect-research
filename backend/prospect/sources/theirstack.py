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

import json
import os
import re
import time
import urllib.error
import urllib.request
from datetime import date
from urllib.parse import urlparse

BASE = "https://api.theirstack.com"
COST = {"/v1/jobs/search": 1, "/v1/jobs/search/count": 1, "/v1/companies/search": 3,
        "/v1/companies/technologies": 3, "/v2/jobs/insights": 1}  # credits per record (count: per call)
ROLE_DAYS = 45
OPEN_DAYS = 200  # TheirStack treats an unclosed posting older than this as no longer open


class CreditCeiling(Exception):
    """The call's worst case would cross the ceiling; it was not made."""


class TheirStack:
    key = "theirstack"
    categories = ("hiring",)
    verification = "structured_record"
    refresh_policy = "monthly"

    def __init__(self, ceiling, api_key=None, opener=None):
        self.api_key = (os.environ.get("THEIRSTACK_API_KEY", "") if api_key is None else api_key).strip()
        self.ceiling, self.spent, self.calls = ceiling, 0, []
        self.opener = opener or _urlopen

    def available(self):
        return (True, "") if self.api_key else (False, "no THEIRSTACK_API_KEY")

    def call(self, path, body=None, limit=1, method="POST"):
        worst = 0 if path.endswith("credit-balance") else COST.get(path, 3) * (1 if path.endswith("count") else limit)
        if self.spent + worst > self.ceiling:
            raise CreditCeiling(f"{path}: worst case {worst} with {self.spent} spent > ceiling {self.ceiling}")
        t = time.time()
        status, headers, data = self.opener(method, BASE + path, body, self.api_key)
        charged = headers.get("X-Credits-Charged") or headers.get("x-credits-charged")
        used = int(float(charged)) if charged not in (None, "") else (worst if status == 200 else 0)
        self.spent += used
        self.calls.append({"path": path, "status": status, "credits": used, "reserved": worst,
                           "seconds": round(time.time() - t, 2)})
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
                    "ids": []}
            roles.append(role)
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


def observe(company_id, jobs, today=None):
    """Observations (structured_record, provider ids as evidence) from TheirStack postings."""
    roles = dedupe(jobs, today)
    by_id = {j.get("id"): j for j in jobs}
    out = []
    for r in roles:
        kinds = sorted({k for i in r["ids"] for k in work_types(by_id.get(i) or {})})
        out.append({"category": "hiring", "attribute": "job_posting", "key": f"theirstack:{r['ids'][0]}",
                    "value": {"title": r["title"], "work_types": kinds, "open": r["open"], "first_posted": r["first_posted"],
                              "last_posted": r["last_posted"], "closed_at": r["closed_at"], "postings": r["postings"],
                              "sources": r["sources"], "syndicated": r["syndicated"], "first_party": False,
                              "own_site_urls": [u for u in r["urls"] if first_party(u, company_id)]},
                    "source_url": f"https://api.theirstack.com/v1/jobs/search#{company_id}",
                    "evidence": {"provider": "theirstack", "provider_ids": r["ids"][:10], "field": "job_title"},
                    "verification": "structured_record", "method": "provider:theirstack:jobs_search"})
    return out
