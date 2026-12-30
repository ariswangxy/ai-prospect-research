"""First-party job boards (free, no key): the company's own Greenhouse, Lever, Ashby or Workday board,
found through links and scripts on its own pages. Copied from Buying Signal Tracker's adapters
(tracker/sources/{greenhouse,lever,ashby}.py) and extended with Workday's public job-search JSON.

A board counts as first-party only when the company's own pages link or embed it: the postings are
then the company's own statements, read where it published them (D-024). Every posting becomes a
hiring.job_posting observation; its work type (from the board's own fields and the posting text) a
hiring.work_type; and what its description says about the company itself (prospect/job_text.py) a
business_activity.stated_practice or a technology observation, with the statement's class.

Requests are polite (robots.txt, delay, public hosts only) and capped: one list request per board,
then up to DETAILS description requests for boards whose list carries no text.
"""

import hashlib
import html as _html
import json
import re
from datetime import datetime, timezone
from urllib.parse import quote, unquote, urlparse

from bs4 import BeautifulSoup

from prospect import job_text, site_facts
from prospect.sources import Lookup

# Statement classes kept as observations: what the company does now, means to do, or sells. Skill
# requirements and unclear sentences are only counted (posting_text_classes).
KEPT = ("existing_practice", "planned_capability", "product_capability")
DETAILS = 8          # description requests per board, when the list has no text
MAX_POSTINGS = 80    # postings kept per board


def _epoch_day(ms):
    """A board's millisecond timestamp as its UTC day (YYYY-MM-DD), or "" when there is none."""
    try:
        return datetime.fromtimestamp(int(ms) / 1000, timezone.utc).strftime("%Y-%m-%d") if ms else ""
    except (TypeError, ValueError, OverflowError, OSError):
        return ""


def _text(html):
    return BeautifulSoup(html or "", "html.parser").get_text("\n")


class Board:
    kind = ""
    patterns = ()

    def locators_in(self, text):
        found = []
        for pattern in self.patterns:
            for m in re.finditer(pattern, text or "", re.I):
                token = m.group(1).strip("/")
                if token.lower() not in {"embed", "v1", "api", "jobs", "job_board", "js", "boards", "postings",
                                         "posting-api", "careers", "job"} and token not in found:
                    found.append(token)
        return found


class Greenhouse(Board):
    kind = "greenhouse"
    patterns = (r"(?:boards|job-boards)(?:\.eu)?\.greenhouse\.io/embed/job_board(?:/js)?\?for=([a-z0-9_-]+)",
                r"(?:boards|job-boards)(?:\.eu)?\.greenhouse\.io/(?!embed\b)([a-z0-9_-]+)",
                r"boards-api\.greenhouse\.io/v1/boards/([a-z0-9_-]+)")

    def public_url(self, token):
        return f"https://job-boards.greenhouse.io/{token}"

    def fetch(self, token, get_json, post_json):
        data = get_json(f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs?content=true")
        jobs = data.get("jobs") if isinstance(data, dict) else None
        if not isinstance(jobs, list):
            raise ValueError("not a Greenhouse board")
        out = []
        for j in jobs:
            out.append({"id": str(j.get("id")), "title": j.get("title") or "", "url": j.get("absolute_url"),
                        # The first-published date only: updated_at is an edit, not when the role was posted.
                        "posted": (j.get("first_published") or "")[:10], "date_field": "first_published",
                        "location": (j.get("location") or {}).get("name"),
                        "department": ", ".join(d.get("name") for d in j.get("departments") or [] if d.get("name")),
                        "employment": None,
                        "text": _text(_html.unescape(j.get("content") or ""))})
        return out, 1


class Lever(Board):
    kind = "lever"
    patterns = (r"jobs\.lever\.co/([a-z0-9._-]+)", r"api\.lever\.co/v0/postings/([a-z0-9._-]+)")

    def public_url(self, token):
        return f"https://jobs.lever.co/{token}"

    def fetch(self, token, get_json, post_json):
        data = get_json(f"https://api.lever.co/v0/postings/{token}?mode=json")
        if not isinstance(data, list):
            raise ValueError("not a Lever board")
        out = []
        for j in data:
            parts = [j.get("descriptionPlain") or ""]
            for block in j.get("lists") or []:
                parts += [(block.get("text") or "") + ":", _text(block.get("content") or "")]
            parts.append(j.get("additionalPlain") or "")
            cats = j.get("categories") or {}
            out.append({"id": j.get("id"), "title": j.get("text") or "", "url": j.get("hostedUrl"),
                        "posted": _epoch_day(j.get("createdAt")), "date_field": "createdAt", "location": cats.get("location"), "department": cats.get("team") or cats.get("department"),
                        "employment": cats.get("commitment"), "text": "\n".join(p for p in parts if p)})
        return out, 1


class Ashby(Board):
    kind = "ashby"
    patterns = (r"jobs\.ashbyhq\.com/([a-z0-9._%-]+)", r"api\.ashbyhq\.com/posting-api/job-board/([a-z0-9._%-]+)")

    def locators_in(self, text):
        return [unquote(t) for t in super().locators_in(text)]

    def public_url(self, token):
        return f"https://jobs.ashbyhq.com/{quote(token)}"

    def fetch(self, token, get_json, post_json):
        data = get_json(f"https://api.ashbyhq.com/posting-api/job-board/{quote(token)}?includeCompensation=false")
        jobs = data.get("jobs") if isinstance(data, dict) else None
        if not isinstance(jobs, list):
            raise ValueError("not an Ashby board")
        return [{"id": j.get("id"), "title": j.get("title") or "", "url": j.get("jobUrl"),
                 "posted": (j.get("publishedAt") or "")[:10], "date_field": "publishedAt", "location": j.get("location"),
                 "department": j.get("department"), "employment": j.get("employmentType"),
                 "text": j.get("descriptionPlain") or ""}
                for j in jobs if j.get("isListed") is not False], 1


class Workday(Board):
    """Workday's public job search: POST {host}/wday/cxs/{tenant}/{site}/jobs, then one GET per posting
    for its description. The list gives time type (full or part time)."""
    kind = "workday"
    patterns = (r"((?:[a-z0-9-]+)\.wd\d+\.myworkdayjobs\.com/(?:[a-z]{2}-[A-Z]{2}/)?[A-Za-z0-9_-]+)",)

    def locators_in(self, text):
        out = []
        for raw in super().locators_in(text):
            host, *rest = raw.split("/")
            site = [r for r in rest if not re.fullmatch(r"[a-z]{2}-[A-Z]{2}", r)]
            if site and site[0].lower() not in ("wday", "job", "jobs"):
                loc = f"{host}/{site[0]}"
                if loc not in out:
                    out.append(loc)
        return out

    def public_url(self, locator):
        return f"https://{locator}"

    def fetch(self, locator, get_json, post_json):
        host, site = locator.split("/", 1)
        tenant = host.split(".")[0]
        base = f"https://{host}/wday/cxs/{tenant}/{site}"
        data = post_json(f"{base}/jobs", {"appliedFacets": {}, "limit": 20, "offset": 0, "searchText": ""})
        posts = data.get("jobPostings") if isinstance(data, dict) else None
        if not isinstance(posts, list):
            raise ValueError("not a Workday board")
        out, requests = [], 1
        for p in posts:
            out.append({"id": (p.get("bulletFields") or [p.get("externalPath")])[0], "title": p.get("title") or "",
                        "url": f"https://{host}/{site}{p.get('externalPath') or ''}", "posted": "",
                        "location": p.get("locationsText"), "department": None, "employment": p.get("timeType"),
                        "text": "", "_path": p.get("externalPath")})
        for p in _diverse(out, DETAILS):
            try:
                d = get_json(f"{base}{p['_path']}")
                requests += 1
            except Exception:
                continue
            info = (d or {}).get("jobPostingInfo") or {}
            p["text"] = _text(info.get("jobDescription") or "")
            p["employment"] = info.get("timeType") or p["employment"]
            p["posted"] = (info.get("startDate") or "")[:10]
            p["date_field"] = "startDate"
        return out, requests


def _diverse(posts, n):
    """Up to n postings, spread over functions (round robin), for description requests."""
    by = {}
    for p in posts:
        f = next((f for f, rx in site_facts._FUNCTION_RE if rx.search(p["title"])), "other")
        by.setdefault(f, []).append(p)
    out, groups = [], list(by.values())
    while len(out) < n and any(groups):
        for g in groups:
            if g and len(out) < n:
                out.append(g.pop(0))
    return out


BOARDS = [Greenhouse(), Lever(), Ashby(), Workday()]


def find_boards(pages, link_texts=()):
    """[(board, locator, found_on)] linked or embedded on the company's own pages."""
    out = []
    sources = [(p.url, " ".join([*(p.assets or []), *(getattr(p, "links", None) or [])])) for p in pages]
    sources.append(("homepage links", " ".join(u for u, _ in (link_texts or []))))
    for found_on, text in sources:
        for board in BOARDS:
            for loc in board.locators_in(text):
                if not any(b.kind == board.kind and l.lower() == loc.lower() for b, l, _ in out):
                    out.append((board, loc, found_on))
    return out


GUESSES = 6  # board requests at most when nothing is linked (2 names x 3 boards)


def guesses(company_id, name):
    """Board names to try: the domain's label and the company name, compacted."""
    label = (company_id or "").split(".")[0]
    compact = re.sub(r"[^a-z0-9]", "", (name or "").lower())
    out = []
    for t in (label, compact):
        if t and len(t) >= 3 and t not in out:
            out.append(t)
    return out


def confirmed(posts, name, company_id):
    """A guessed board is the company's own only if its postings name the company: at least half of
    the first ten with text say its name or its domain (a shared token alone is not enough, D-022)."""
    words = [w for w in re.findall(r"[a-z0-9]+", (name or "").lower()) if len(w) > 1]
    if not posts or not words:
        return False
    name_re = re.compile(r"\b" + r"[\s-]*".join(map(re.escape, words)) + r"\b", re.I)
    sample = [p for p in posts if p.get("text")][:10]
    if not sample:
        return False
    hits = sum(bool(name_re.search(p["text"]) or (company_id and company_id in p["text"].lower())) for p in sample)
    return hits * 2 >= len(sample)


def links_to(html, company_id):
    """Does a board's public page link the company's own site (its domain, or a subdomain of it)?"""
    from prospect.companies import registrable
    want = registrable(company_id or "")
    if not want:
        return False
    for host in re.findall(r"https?://([a-z0-9.-]+)", html or "", re.I):
        if registrable(host.lower()) == want:
            return True
    return False


def _work_types(post):
    kinds = set()
    emp = (post.get("employment") or "").lower().replace("-", "").replace(" ", "")
    for key, words in (("part_time", ("parttime",)), ("temporary", ("temporary", "temp", "seasonal", "intern")),
                       ("hourly", ("hourly",))):
        if any(w in emp for w in words):
            kinds.add(key)
    for key, rx in site_facts._WORK_RE:
        if rx.search(post["title"]):
            kinds.add(key)
    for line in (post.get("text") or "").splitlines():
        if site_facts._JOB_WORDS.search(line) or re.search(r"\$\s?\d", line):
            for key, rx in site_facts._WORK_RE:
                if key in ("hourly", "part_time", "seasonal") and rx.search(line):
                    kinds.add(key)
    return sorted(kinds)


def observe(board, locator, found_on, posts):
    """Observations from one board's postings (rules, no model). The newest MAX_POSTINGS are kept: dated
    postings newest first, undated last, so a cut never drops a recent posting for an older one."""
    board_url = board.public_url(locator)
    posts = newest_first(posts)
    obs, tech, classes = [], {}, {}
    for p in posts[:MAX_POSTINGS]:
        title = " ".join(p["title"].split())
        if not title:
            continue
        function = next((f for f, rx in site_facts._FUNCTION_RE if rx.search(title)), None) or (
            next((f for f, rx in site_facts._FUNCTION_RE if rx.search(p.get("department") or "")), None))
        kinds = _work_types(p)
        base = {"source_url": board_url, "verification": "verified_quote", "method": "rule:job_boards:1"}
        obs.append({**base, "category": "hiring", "attribute": "job_posting", "key": f"{board.kind}:{p['id']}",
                    "value": {"title": title, "function": function, "work_types": kinds, "board": board.kind,
                              "department": p.get("department"), "location": p.get("location"),
                              "posted": p.get("posted") or None, "date_field": p.get("date_field") if p.get("posted") else None,
                              "url": p.get("url"), "open": True,
                              "first_party": True, "found_on": found_on},
                    "evidence": {"quote": title, "posting_url": p.get("url")}})
        for k in kinds:
            obs.append({**base, "category": "hiring", "attribute": "work_type", "key": k,
                        "value": {"type": k, "board": board.kind, "first_party": True},
                        "evidence": {"quote": title if any(rx.search(title) for _, rx in site_facts._WORK_RE)
                                     else f"{title} ({p.get('employment')})", "posting_url": p.get("url")}})
        for st in job_text.statements(p.get("text") or ""):
            classes[st["class"]] = classes.get(st["class"], 0) + 1
            ev = {"quote": st["quote"], "posting_url": p.get("url"), "posting_title": title}
            if st["channels"] and st["class"] in KEPT:
                obs.append({**base, "category": "business_activity", "attribute": "stated_practice",
                            "key": f"{p['id']}:{hashlib.sha256(st['quote'].encode()).hexdigest()[:10]}",
                            "value": {"class": st["class"], "channels": st["channels"], "function": function,
                                      "first_party": True}, "evidence": ev})
            for t in st["tools"]:
                if t["category"] == "applicant_tracking":
                    continue
                level = "adopted_stated" if t["level"] == "adopted" else "mentioned_in_posting"
                k = (t["category"], t["tool"] or t["category"].replace("_", " "), level)
                agg = tech.setdefault(k, {"postings": set(), "classes": {}, "ev": ev, "rank": -1, "dated": {}})
                agg["postings"].add(p["id"])
                # Each posting's own date and its strongest statement about the tool, for dated technology
                # signals (prospect/signals/tech.py): a posting date is not an adoption date.
                held = agg["dated"].get(p["id"])
                if held is None or STATEMENT_RANK.get(st["class"], 0) > STATEMENT_RANK.get(held["class"], 0):
                    agg["dated"][p["id"]] = {"posted": p.get("posted") or None, "class": st["class"],
                                             "quote": st["quote"][:300], "posting_url": p.get("url"),
                                             "posting_title": title}
                agg["classes"][st["class"]] = agg["classes"].get(st["class"], 0) + 1
                rank = 3 if level == "adopted_stated" else 2 if st["class"] == "existing_practice" else \
                    0 if st["class"] == "skill_requirement" else 1
                if rank > agg["rank"]:  # quote the strongest sentence: adopted, existing, other, skill
                    agg["ev"], agg["rank"] = ev, rank
    for (cat, tool, level), agg in tech.items():
        obs.append({"source_url": board_url, "verification": "verified_quote", "method": "rule:job_boards:1",
                    "category": "technology", "attribute": cat, "key": f"posting:{tool}:{level}".lower(),
                    "value": {"tool": tool, "level": level, "postings": len(agg["postings"]),
                              "classes": agg["classes"], "first_party": True,
                              "statements": sorted(agg["dated"].values(), key=lambda d: (
                                  -STATEMENT_RANK.get(d["class"], 0), d["posted"] is None, d["posted"] or ""))[:5]},
                    "evidence": agg["ev"]})
    if classes:
        obs.append({"source_url": board_url, "verification": "verified_quote", "method": "rule:job_boards:1",
                    "category": "hiring", "attribute": "posting_text_classes", "key": board.kind,
                    "value": {"classes": classes, "postings": len(posts[:MAX_POSTINGS]), "first_party": True,
                              "with_text": sum(1 for p in posts[:MAX_POSTINGS] if (p.get("text") or "").strip())},
                    "evidence": {"quote": f"{len(posts[:MAX_POSTINGS])} postings read on {board_url}"}})
    return obs


# How much a sentence about a tool says about the company's own use of it (job_text.py's classes).
STATEMENT_RANK = {"existing_practice": 4, "planned_capability": 3, "unclear": 1, "product_capability": 1,
                  "skill_requirement": 0}


def newest_first(posts):
    return sorted(posts, key=lambda p: p.get("posted") or "", reverse=True)


def read_counts(posts):
    """What a read of one board saw, beside what was kept: the look-back's coverage needs to know when
    postings were cut (prospect/signals/lookback.py)."""
    kept = newest_first(posts)[:MAX_POSTINGS]
    return {"postings": len(posts), "recorded": len(kept), "undated": sum(1 for p in posts if not p.get("posted")),
            "undated_recorded": sum(1 for p in kept if not p.get("posted"))}


def json_fetch(fetchers):
    """(get_json, post_json) through the polite fetchers (robots.txt, delay, public hosts), or (None, None)."""
    if fetchers is None:
        return None, None, None

    def fetcher(url):
        parsed = urlparse(url)
        origin = f"{parsed.scheme}://{parsed.netloc}"
        if origin not in fetchers.by_origin:
            fetchers.by_origin[origin] = fetchers.factory(origin)
        return fetchers.by_origin[origin]

    def get_json(url):
        text, _ = fetcher(url).get(url, kinds=("json",))
        return json.loads(text)

    def post_json(url, body):
        return json.loads(fetcher(url).post_json(url, body))

    def get_html(url):
        return fetcher(url).get(url)[0]

    return get_json, post_json, get_html


class JobBoardProvider:
    key = "job_boards"
    categories = ("hiring", "technology", "business_activity")
    verification = "verified_quote"
    refresh_policy = "page_7d"

    def available(self):
        return True, ""

    def lookup(self, company_id, categories, context):
        """context: {"pages": pages read (website provider's included), "site", "json_fetch": (get, post)}."""
        get_json, post_json, get_html = (tuple(context.get("json_fetch") or ()) + (None,))[:3] \
            if context.get("json_fetch") else json_fetch(context.get("fetchers"))
        pages = list(context.get("pages") or []) + list(context.get("more_pages") or [])
        boards = find_boards(pages, (context.get("site") or {}).get("link_texts") or [])
        found, requests, notes, read, counts = [], 0, [], [], {}
        if get_json is None:
            return Lookup(locator=company_id, notes=["no fetcher"])
        guessed = not boards
        if guessed:  # nothing linked: try the company's own name on the boards with public APIs
            boards = [(b, t, "guess") for t in guesses(company_id, context.get("name")) for b in BOARDS
                      if b.kind != "workday"][:GUESSES]
        fetched = []
        for board, loc, found_on in boards[:2] if not guessed else boards:
            try:
                posts, n = board.fetch(loc, get_json, post_json)
            except Exception as exc:
                notes.append(f"{board.kind}:{loc}: {type(exc).__name__}")
                requests += 1
                continue
            if guessed:
                requests += n
                if not confirmed(posts, context.get("name"), company_id):
                    notes.append(f"{board.kind}:{loc}: guessed board not confirmed ({len(posts)} postings)")
                    continue
                # The same name is not the same company (D-022): the board's own page must link its site.
                try:
                    page = get_html(board.public_url(loc)) if get_html else ""
                    requests += 1
                except Exception:
                    page = ""
                if not links_to(page, company_id):
                    notes.append(f"{board.kind}:{loc}: guessed board names the company but doesn't link {company_id}")
                    continue
                found_on = "guess confirmed: its postings name the company and its page links the site"
                n = 0
            requests += n
            fetched.append((board, loc, found_on, posts))
        # A company can keep an old board beside its live one: the busiest boards first, two at most.
        for board, loc, found_on, posts in sorted(fetched, key=lambda f: -len(f[3]))[:2]:
            read.append(board.public_url(loc))
            counts[board.public_url(loc)] = {"board": board.kind, **read_counts(posts)}
            notes.append(f"{board.kind}:{loc}: {len(posts)} postings ({found_on})")
            found += [o for o in observe(board, loc, found_on, posts) if o["category"] in categories]
        return Lookup(observations=found, pages_read=read, requests=requests, locator=company_id, notes=notes,
                      meta={"boards": counts} if counts else {})
