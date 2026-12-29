"""Company facts read from a company's own website by rules: code, no model.

Two parts:
  - fact_links(): which of the homepage's links to read for facts (about, careers and the job board
    it links to, locations, events and webinars, resources, news), whatever the seller. Research
    already reads the pages a segment's criteria call for; these are the company-level ones.
  - extract(): observations (prospect/observations.py) from pages: stated company size, locations
    and headquarters, job postings and the kinds of work they offer (hourly, part-time, shifts),
    business activities (webinars, events, hosted events, downloadable content, podcasts,
    newsletters, stated volumes), a parent company named in text, and technology loaded on the site.

Every quote is a line of the page's own text, so it is verified by construction (verified_quote).
A rule only says what a page states; what a fact means for a seller is decided elsewhere
(prospect/fact_checks.py). Generic: nothing here is about one company, industry or seller.
"""

import re
from urllib.parse import urlparse

from prospect import technology

METHOD = "rule:site_facts:1"

# --- which pages ----------------------------------------------------------------------------------
_PAGE_KINDS = [  # (kind, path segment or link text pattern), in reading priority
    ("careers", r"careers?|jobs?|join(?:-us|-our-team|-the-team)?|work-with-us|hiring|employment|opportunities|"
                r"open-positions|vacancies"),
    ("about", r"about(?:-us)?|company|who-we-are|our-story|our-company|mission|overview"),
    ("locations", r"locations?|offices?|our-offices|find-us|find-a-location|visit(?:-us)?|venues?|stores?|"
                  r"branches|properties|destinations|contact(?:-us)?"),
    ("events", r"events?|webinars?|conferences?|workshops?|on-demand|summit"),
    ("resources", r"resources?|resource-center|library|ebooks?|white-?papers?|guides?|reports?|downloads?"),
    ("news", r"news|press|newsroom|media|press-releases|announcements"),
]
_KIND_RE = [(kind, re.compile(rf"^(?:{pattern})$", re.I)) for kind, pattern in _PAGE_KINDS]
_TEXT_RE = [(kind, re.compile(rf"^\s*(?:our\s+|view\s+|see\s+)?(?:{pattern.replace('-', '[ -]')})\s*$", re.I))
            for kind, pattern in _PAGE_KINDS]


def _job_boards():
    return technology.catalogue().get("applicant_tracking", {}).get("tools", {})


def page_kind(url, text=""):
    """The fact-page kind of a link, or None."""
    segs = [s for s in urlparse(url).path.lower().split("/") if s]
    host = (urlparse(url).hostname or "").lower()
    if any(p.search(url) for p in _job_boards().values()):
        return "job_board"
    if host.startswith(("careers.", "jobs.")):
        return "careers"
    for kind, pattern in _KIND_RE:
        if segs[:1] and pattern.match(segs[0]):
            return kind
        if len(segs) == 2 and pattern.match(segs[1]) and kind in ("careers", "about", "locations"):
            return kind
    for kind, pattern in _TEXT_RE:
        if text and pattern.match(text):
            return kind
    return None


def fact_links(link_texts, read=(), n=5):
    """Up to n links to read for facts: [(url, kind)], one per kind, in priority order, skipping
    pages already read."""
    seen = {u.rstrip("/") for u in read}
    best = {}
    for url, text in link_texts or []:
        url = url.rstrip("/")
        if url in seen:
            continue
        kind = page_kind(url, text)
        if kind and (kind not in best or len(url) < len(best[kind])):
            best[kind] = url
    order = ["careers", "job_board", "about", "locations", "events", "resources", "news"]
    return [(best[k], k) for k in order if k in best][:n]


def job_board_links(pages):
    """Job board pages a careers page links to (one per board), to read next."""
    out = []
    for page in pages:
        for asset in page.assets or []:
            for pattern in _job_boards().values():
                if pattern.search(asset) and not re.search(r"\.(js|css|png|svg|jpg|gif)(\?|$)", asset, re.I):
                    if asset not in out:
                        out.append(asset)
    return out[:1]


# --- rules ----------------------------------------------------------------------------------------
_NUM = r"(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?\s?[kK]\b|\d+)"
_QUAL = r"(?P<q>over|more than|nearly|almost|about|approximately|around|close to|upwards of|some|roughly)?\s*"
_STAFF = r"employees|team members|staff members|staff|associates|colleagues|teammates|crew members"
_PEOPLE = r"people|professionals|workers|experts"
_EMPLOYEES = re.compile(rf"{_QUAL}{_NUM}\s*(?P<plus>\+)?\s*(?:full[- ]time\s+|dedicated\s+|talented\s+|global\s+)?"
                        rf"(?P<noun>{_STAFF}|{_PEOPLE})\b(?P<after>[^.\n]{{0,40}})", re.I)
_TEAM_OF = re.compile(rf"\b(?:team|workforce|staff|family) of {_QUAL}{_NUM}\s*(?P<plus>\+)?", re.I)
_PERSON_TEAM = re.compile(rf"{_NUM}\s*(?P<plus>\+)?[- ](?:person|people|strong) team", re.I)
_PEOPLE_CONTEXT = re.compile(r"^\s*(?:work|working|employed|strong|on staff|on our team|in our team|across|worldwide|"
                             r"globally|around the world|in \d+|who work|at \w+ work|call \w+ home)", re.I)
_NOT_STAFF = re.compile(r"(customers|clients|users|businesses|brands|companies|members|subscribers|students|"
                        r"patients|visitors|guests|fans|attendees|trust|rely|use)\W*$", re.I)

_PLACES = (r"locations|offices|venues|stores|branches|properties|facilities|campuses|studios|outlets|"
           r"restaurants|hotels|clinics|warehouses|centers|centres|shops|units")
_LOCATION_COUNT = re.compile(rf"{_QUAL}{_NUM}\s*(?P<plus>\+)?\s*(?:[A-Za-z-]+\s+)?(?P<noun>{_PLACES})\b", re.I)
_THEIRS = re.compile(r"\b(?:customers?|clients?|servic\w*|serving|serves|power(?:s|ing)?|protect\w*|support\w*|"
                     r"helps?|trusted by|used (?:by|in|at)|for (?:our|their|its)|across their)\b", re.I)
_MARKETS = re.compile(rf"{_QUAL}{_NUM}\s*(?P<plus>\+)?\s*(?P<noun>countries|cities|states|markets|provinces)\b", re.I)
_HQ = re.compile(r"\b(?i:headquartered|headquarters|head office|based|hq)\s*(?i:is\s+|are\s+)?(?i:located\s+)?(?i:in|at)\s+"
                 r"(?P<place>[A-Z][\w.'-]+(?:,?\s+[A-Z][\w.'-]+){0,3})")
_US_STATES = ("AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND "
              "OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY").split()
_CA_PROVINCES = "AB BC MB NB NL NS NT NU ON PE QC SK YT".split()
_ADDRESS = re.compile(rf"\b(?P<city>[A-Z][A-Za-z.'-]+(?:\s[A-Z][A-Za-z.'-]+){{0,2}}),?\s+(?P<st>{'|'.join(_US_STATES)})"
                      r"\s+\d{5}(?:-\d{4})?\b")
_CA_ADDRESS = re.compile(rf"\b(?P<city>[A-Z][A-Za-z.'-]+(?:\s[A-Z][A-Za-z.'-]+){{0,2}}),?\s+(?P<st>{'|'.join(_CA_PROVINCES)})"
                         r"\s+[A-Z]\d[A-Z]\s?\d[A-Z]\d\b")

_TITLE_HEADS = re.compile(
    r"\b(manager|director|head of|vp|vice president|chief|engineer|developer|designer|specialist|coordinator|"
    r"associate|assistant|analyst|representative|rep|lead|supervisor|technician|operator|attendant|agent|clerk|"
    r"driver|crew|team member|intern|consultant|administrator|officer|executive|strategist|scientist|accountant|"
    r"recruiter|writer|editor|producer|planner|advisor|architect|marketer|generalist|partner|captain|helper|"
    r"handler|porter|runner|host|hostess|server|cook|chef|cashier|steward|housekeeper|janitor|custodian|guard|"
    r"mechanic|electrician|installer|nurse|therapist|teacher|tutor|instructor|trainer|stocker|picker|packer|"
    r"loader|dispatcher|scheduler|receptionist|concierge|valet|usher|associate)s?\b", re.I)
_NOT_TITLE = re.compile(r"^(we|our|you|your|join|apply|view|see|learn|read|explore|find|search|why|how|what|the|a|an|"
                        r"meet|life at|benefits|perks|culture|values|equal|all|no|current|become|contact|request|get|"
                        r"talk|book|download|watch|discover|start|try|sign|log|register|browse|shop|more|about|"
                        r"partners?\b|executive (?:team|leaders?|leadership))\b", re.I)
# After a title's head word: nothing, or what job lists put there (a dash, a place, a kind of work).
_TITLE_END = re.compile(r"^\s*(?:$|[-–—|,(/:]|\b(?:i{1,3}|iv|[1-4])\b|\b(?:part[- ]time|full[- ]time|seasonal|"
                        r"remote|hybrid|on[- ]site|contract|temporary|hourly)\b)", re.I)
_FUNCTIONS = [  # (function, words in a title)
    ("marketing", r"marketing|marketer|demand gen\w*|growth|content|brand|seo|sem|campaign\w*|communications|"
                  r"social media|product marketing|field marketing|lifecycle|events? market\w*|abm"),
    ("sales", r"sales|account executive|business development|sdr|bdr|account manager|revenue"),
    ("customer", r"customer success|customer support|customer service|support|client services|guest services"),
    ("engineering", r"engineer\w*|developer|software|devops|sre|data scien\w*|machine learning|it\b"),
    ("product_design", r"product manager|product designer|ux|ui|designer"),
    ("operations", r"operations|ops\b|logistics|supply chain|warehouse|facilities|maintenance"),
    ("people", r"recruit\w*|talent|people|human resources|\bhr\b"),
    ("finance", r"finance|accounting|accountant|controller|payroll|billing"),
]
_FUNCTION_RE = [(f, re.compile(rf"\b(?:{p})\b", re.I)) for f, p in _FUNCTIONS]
_WORK_TYPES = [
    ("hourly", r"hourly|per hour|/\s?hr\b|/\s?hour\b|an hour\b"),
    ("part_time", r"part[- ]time"),
    ("seasonal", r"seasonal"),
    ("shift", r"\bshifts?\b(?! key)|shift work|weekend availability|evening availability|overnight availability"),
    ("temporary", r"temporary|\btemp\b|event[- ]based|on[- ]call|per diem|gig\b"),
]
_WORK_RE = [(t, re.compile(rf"(?:{p})", re.I)) for t, p in _WORK_TYPES]
_JOB_WORDS = re.compile(r"\b(?:positions?|roles?|jobs?|hire|hiring|apply|pay|wages?|per hour|openings?)\b|\$\d", re.I)
_HIRING_NOW = re.compile(r"\b(now hiring|we'?re hiring|we are hiring|join our team|open positions|open roles|"
                         r"current openings|job openings)\b", re.I)

_ACTIVITIES = [  # (attribute, pattern), each a business activity a line states
    ("webinars", r"\bwebinars?\b|\bvirtual events?\b|\blive sessions?\b"),
    ("events", r"\bupcoming events\b|\bevents? calendar\b|\bjoin us at\b|\bconferences?\b|\bsummit 20\d\d\b|"
               r"\bannual summit\b|\btrade ?shows?\b|\bexpos? 20\d\d\b|\bmeetups?\b|\bworkshops?\b|\broadshows?\b|"
               r"\bregister (?:now|today|for (?:the|our))\b"),
    ("hosts_events", r"\bprivate events?\b|\bevent spaces?\b|\bhost (?:your|an|a) (?:next )?(?:event|party|meeting)\b|"
                     r"\bmeeting spaces?\b|\bbook (?:an|your) event\b|\bgroup bookings?\b"),
    ("gated_content", r"\b(?:download|get the|get your|access the)\b.{0,40}\b(?:e-?books?|white ?papers?|reports?|"
                      r"guides?|playbooks?|templates?|benchmarks?|toolkits?)\b"),
    ("podcast", r"\bpodcasts?\b"),
    ("newsletter", r"\bnewsletters?\b|\bsubscribe to our\b"),
]
_ACTIVITY_RE = [(a, re.compile(p, re.I)) for a, p in _ACTIVITIES]
_VOLUME = re.compile(rf"{_QUAL}{_NUM}\s*(?P<mult>million|thousand|m\b|k\b)?\s*(?P<plus>\+)?\s*(?:annual\s+|yearly\s+)?"
                     r"(?P<unit>visitors|guests|fans|attendees|customers|patrons|diners|passengers|meals|events|orders|"
                     r"deliveries|shipments|students|patients|members|riders|cups|drinks|covers)\b"
                     r"(?P<after>[^.\n]{0,40}?\b(?:a|per|each|every)\s+(?:year|day|week|month|season|night)\b|"
                     r"[^.\n]{0,20}?\bannually\b|[^.\n]{0,20}?\byearly\b)", re.I)
_PARENT = re.compile(r"\b(?:a|an|is a|is an|is part of|part of)?\s*(?:wholly[- ]owned\s+)?(?:subsidiary|division|"
                     r"member company|portfolio company|business unit) of (?:the\s+)?"
                     r"(?P<name>[A-Z][\w&.'-]+(?:\s+[A-Z][\w&.'-]+){0,4})"
                     r"|\bpart of the (?P<name2>[A-Z][\w&.'-]+(?:\s+[A-Z][\w&.'-]+){0,3}) (?:family|group)\b")


def _number(text):
    text = text.replace(",", "").strip().lower()
    mult = 1000 if text.endswith("k") else 1
    try:
        return int(float(text.rstrip("k").strip()) * mult)
    except ValueError:
        return None


def _bounds(m, n):
    q = (m.group("q") or "").lower() if "q" in m.re.groupindex else ""
    plus = bool(m.groupdict().get("plus"))
    if q in ("nearly", "almost", "close to"):
        return {"min": None, "max": n, "approximate": True}
    if plus or q in ("over", "more than", "upwards of"):
        return {"min": n, "max": None, "approximate": False}
    if q:
        return {"min": n, "max": n, "approximate": True}
    return {"min": n, "max": n, "approximate": False}


def _quote(line):
    line = " ".join(line.split())
    return line[:300]


def _lines(page):
    return [ln for ln in (page.text or "").split("\n") if ln.strip()]


def _obs(category, attribute, value, page, quote=None, key=None, asset=None, verification="verified_quote"):
    ev = {"quote": _quote(quote)} if quote else {}
    if asset:
        ev["asset"] = asset[:300]
    return {"category": category, "attribute": attribute, "value": value, "key": key, "source_url": page.url,
            "evidence": ev, "verification": verification, "method": METHOD}


_PRICING = re.compile(r"[$€£]|\bpric\w*|\bplans?\b|\bfree\b|\bon us\b|\bper (?:user|seat|employee|month)\b|\bseats?\b|"
                      r"\blicen[cs]\w*\b|\bfirst \d|\bup to \d|\bteams? (?:of|with) up to\b|\bfor (?:teams|companies) "
                      r"(?:of|with)\b", re.I)
_SELF = re.compile(r"\b(?:we|we're|we are|our|us|employs|employed|employing|workforce|team of|family of|strong)\b",
                   re.I)
_OTHERS_STAFF = re.compile(r"\b(?:with|for|to|of|helps?|serv\w*)\s*(?:up to\s*|over\s*|more than\s*)?$", re.I)


def employee_count(page):
    """Stated headcounts. "self": the line speaks of the company itself ("we employ", "our 800
    people"); a statistic on its about or careers page counts as its own too. Pricing lines ("the
    first 50 employees are free") never count."""
    found = []
    for line in _lines(page):
        if _PRICING.search(line):
            continue
        for m in _EMPLOYEES.finditer(line):
            n = _number(m.group(2))
            if not n or n < 2 or n > 3_000_000 or (1900 <= n <= 2100 and "," not in m.group(2)):
                continue
            before = line[max(0, m.start() - 40):m.start()]
            if _NOT_STAFF.search(before) or (_OTHERS_STAFF.search(before) and not re.search(
                    r"(team|workforce|family) of\s*$", before, re.I)):
                continue  # someone else's staff ("businesses with 50 employees")
            if re.match(_PEOPLE, m.group("noun"), re.I) and not (_PEOPLE_CONTEXT.match(m.group("after") or "")
                                                                  or re.search(r"(team|workforce|family) of\s*$", before, re.I)):
                continue
            found.append((n, _bounds(m, n), line[m.start():m.end("noun")].strip(), line))
        for pattern in (_TEAM_OF, _PERSON_TEAM):
            for m in pattern.finditer(line):
                n = _number(m.group(2) if pattern is _TEAM_OF else m.group(1))
                if n and 2 <= n <= 3_000_000:
                    found.append((n, _bounds(m, n), m.group(0).strip(), line))
    seen, out = set(), []
    for n, b, phrase, line in found:
        if (n, line) not in seen:  # "a team of 240 people" matches two patterns
            seen.add((n, line))
            out.append(_obs("headcount", "employee_count", {**b, "phrase": phrase, "self": bool(_SELF.search(line)),
                                                            "page_kind": page.kind}, page, quote=line))
    return out


def locations(page):
    out = []
    for line in _lines(page):
        for m in _LOCATION_COUNT.finditer(line):
            n = _number(m.group(2))
            if _THEIRS.search(line[max(0, m.start() - 60):m.end() + 40]):
                continue  # its customers' locations ("servicing 10,000 locations"), not its own
            if n and 2 <= n <= 100_000 and not (1900 <= n <= 2100 and "," not in m.group(2)):
                out.append(_obs("firmographic", "location_count", {**_bounds(m, n), "noun": m.group("noun").lower(),
                                                                    "phrase": m.group(0).strip()}, page, quote=line))
        for m in _MARKETS.finditer(line):
            n = _number(m.group(2))
            if n and 2 <= n <= 300:
                out.append(_obs("firmographic", "market_count", {**_bounds(m, n), "noun": m.group("noun").lower(),
                                                                  "phrase": m.group(0).strip()}, page, quote=line,
                                key=m.group("noun").lower()))
        for m in _HQ.finditer(line):
            out.append(_obs("firmographic", "headquarters", {"place": m.group("place").strip(" ,")}, page, quote=line))
        for pattern, country in ((_ADDRESS, "US"), (_CA_ADDRESS, "CA")):
            for m in pattern.finditer(line):
                place = f"{m.group('city').strip()}, {m.group('st')}"
                out.append(_obs("firmographic", "location", {"place": place, "country": country}, page, quote=line,
                                key=place.lower()))
    return out


def hiring(page):
    """Job postings listed on a careers or job board page, the kinds of work stated, and 'we're hiring'."""
    out, lines = [], _lines(page)
    path = urlparse(page.url).path
    careers = page.kind in ("careers", "job_board") or bool(re.search(r"career|jobs?\b|hiring|join", path, re.I))
    for i, line in enumerate(lines):
        for t, pattern in _WORK_RE:
            # Only the company's own employment: a short line of a careers page or one about a job there
            # (a careers page's mission paragraph may describe the work its product serves).
            on_careers = careers and (len(line.split()) <= 25 or _JOB_WORDS.search(line))
            if pattern.search(line) and (on_careers or _HIRING_NOW.search(line)
                                         or re.search(r"\b(we'?re hiring|apply now|join us|open (?:roles|positions))\b",
                                                      line, re.I)):
                out.append(_obs("hiring", "work_type", {"type": t}, page, quote=line, key=t))
        if _HIRING_NOW.search(line) and careers:
            out.append(_obs("hiring", "actively_hiring", {"stated": True}, page, quote=line, key="stated"))
        if careers and _looks_like_title(line):
            near = " ".join(lines[i:i + 3])
            work = [t for t, pattern in _WORK_RE if pattern.search(near)]
            function = next((f for f, pattern in _FUNCTION_RE if pattern.search(line)), "other")
            out.append(_obs("hiring", "job_posting", {"title": _quote(line)[:120], "function": function,
                                                      "work_types": work}, page, quote=line,
                            key=" ".join(line.lower().split())[:120]))
    postings = [o for o in out if o["attribute"] == "job_posting"][:60]
    return [o for o in out if o["attribute"] != "job_posting"] + postings


def _looks_like_title(line):
    """A job title as job lists show them: a short line whose role word ("manager", "cook") is singular
    and ends the title ("Senior Marketing Manager", "Line Cook - Part Time"), not navigation ("Partners",
    "Analyst Reports") or a sentence."""
    words = line.split()
    if len(words) == 1:  # a one-word title ("Cook") only when the word is a role word itself
        return bool(re.fullmatch(_TITLE_HEADS.pattern.replace(r"s?\b", r"\b"), line.strip(), re.I))
    if not (2 <= len(words) <= 9 and len(line) <= 90) or line.rstrip().endswith((".", "!", "?", ":")):
        return False
    if _NOT_TITLE.match(line.strip()):
        return False
    for m in _TITLE_HEADS.finditer(line):
        if not m.group(0).lower().endswith("s") or m.group(0).lower().endswith(("ss", "sales")):
            if _TITLE_END.match(line[m.end():]):
                return True
    return False


_NONE_SCHEDULED = re.compile(r"\b(?:no|not any|none)\s+(?:upcoming|scheduled|current)\b|\bthere are no\b|"
                             r"\bconference call\b|\bearnings\b", re.I)


def activities(page):
    out = {}
    for line in _lines(page):
        if _NONE_SCHEDULED.search(line):
            continue  # "there are no upcoming events", an earnings conference call
        for attribute, pattern in _ACTIVITY_RE:
            if pattern.search(line) and len(line.split()) >= 2:
                if attribute not in out:
                    out[attribute] = {"quote": line, "mentions": 0}
                out[attribute]["mentions"] += 1
        for m in _VOLUME.finditer(line):
            n = _number(m.group(2))
            mult = (m.group("mult") or "").lower()
            n = n * (1_000_000 if mult in ("million", "m") else 1000 if mult in ("thousand", "k") else 1) if n else None
            if n:
                period = re.search(r"year|day|week|month|season|night|annually|yearly", m.group("after"), re.I).group(0)
                out.setdefault(f"volume:{m.group('unit').lower()}", {"quote": line, "count": n,
                                                                     "unit": m.group("unit").lower(),
                                                                     "period": period.lower(), "mentions": 1})
    obs = []
    for attribute, v in out.items():
        if attribute.startswith("volume:"):
            obs.append(_obs("business_activity", "volume", {k: v[k] for k in ("count", "unit", "period")}, page,
                            quote=v["quote"], key=v["unit"]))
        else:
            obs.append(_obs("business_activity", attribute, {"mentions": v["mentions"]}, page, quote=v["quote"],
                            key=attribute))
    return obs


def parent(page):
    for line in _lines(page):
        m = _PARENT.search(line)
        if m:
            name = (m.group("name") or m.group("name2") or "").strip()
            if len(name) > 2:
                return [_obs("firmographic", "parent_company", {"name": name}, page, quote=line)]
    return []


def tools(pages):
    """Technology loaded by the pages (prospect/technology.py): supporting evidence, never proof."""
    by_url = {p.url: p for p in pages}
    out = []
    for t in technology.observe(pages):
        page = by_url.get(t["source_url"]) or pages[0]
        out.append(_obs("technology", t["attribute"], {"tool": t["value"], "level": "adopted"}, page,
                        key=t["value"].lower(), asset=t["evidence"], verification="observed_on_site"))
    return out


_ORDER = {"about": 0, "careers": 1, "job_board": 2, "homepage": 3, "locations": 4}


def extract(pages):
    """Observations from pages, the most telling page first (about, careers, homepage, then the rest)."""
    pages = sorted(pages, key=lambda p: _ORDER.get(p.kind, 9))
    out = []
    for page in pages:
        out += employee_count(page) + locations(page) + hiring(page) + activities(page) + parent(page)
    out += tools(pages) if pages else []
    return out
