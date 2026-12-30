"""Company announcements from its own newsroom and feeds: rules, no model (Phase 2.2).

Each item read by prospect/sources/newsroom.py gets:
- a type: leadership (appointment), funding, geographic_expansion, new_location, product_launch,
  business_expansion, or hiring (an announced hiring plan); or none;
- an owner: the announcing subject must be the company itself, "we", or nobody (a headline that
  starts with the verb on the company's own newsroom). A customer's, partner's or investee's news
  on the company's newsroom is theirs (owner, 2026-12-29);
- two dates: the publication date (when it was announced) and the event date, only when the text
  states one ("effective January 5", "will open in March 2027"). They are never mixed;
- a status: verified (a buying-signal event) only when the type, the owner, the publication date
  and the type's own detail (a named person in a leadership role, an amount or round, a place or
  facility) are all clear. Anything else is kept as an unverified observation with its reason and is
  never shown as a signal.

Distinctions kept apart: an appointment (a named person to a leadership role) is not a job opening
("we're hiring a CFO") nor a hiring plan ("to hire 200"); an Account Director is not leadership
(titles.py). A company's business event is a fact; whether it is a buying opportunity for a seller is
assessed later (PR 2.4).
"""

import hashlib
import re
from datetime import datetime, timezone

from prospect.signals import titles
from prospect.sources.newsroom import DATE_PATTERNS, _ymd

TYPES = ("leadership", "funding", "geographic_expansion", "new_location", "product_launch", "business_expansion",
         "hiring")
CATEGORY = {"leadership": "leadership", "funding": "funding", "geographic_expansion": "expansion",
            "new_location": "expansion", "product_launch": "product_launch", "business_expansion": "business_activity",
            "hiring": "hiring"}
STRENGTH = {"leadership": 35, "funding": 30, "geographic_expansion": 25, "new_location": 25, "business_expansion": 25,
            "product_launch": 10, "hiring": 20}
DAY = 86400.0

_AMOUNT = r"(?:[$€£]\s?\d[\d,.]*\s?(?:million|billion|m|mm|mn|bn|b|k)?\b|\b\d[\d,.]*\s?(?:million|billion|mn|bn)\b)"
_ROUND = r"\b(?:pre-?seed|seed|series [a-h]\b(?:\s?extension)?|growth (?:round|equity)|funding round|financing round|" \
         r"investment round|venture round|strategic investment|debt financing|credit facility|ipo\b|initial public offering)"
_ROLE_WORD = r"\b(?:chief|president|ceo|cfo|coo|cto|cmo|cro|cpo|ciso|chro|vp|svp|evp|vice[- ]president|head of|" \
             r"director|board|chair\w*|officer|general manager|managing director|general counsel|partner)\b"
_FACILITY = r"\b(?:office|offices|headquarters|hq|facility|facilities|plant|factory|warehouse|distribution " \
            r"cent(?:er|re)|fulfil?lment cent(?:er|re)|campus|hub|store|stores|flagship|location|locations|studio|" \
            r"branch|branches|data cent(?:er|re)|lab|laboratory|manufacturing site|showroom|site)\b"
_PERSONISH = r"(?:[A-Z][a-z'’.-]+|[A-Z]\.)(?:\s+(?:[A-Z][a-z'’.-]+|[A-Z]\.|de|van|von|da|del|la|le)){1,3}"

# (type, subtype, verb pattern on the headline); the verb's position splits subject from object.
RULES = (
    ("funding", "investor", re.compile(r"\b(?:invests? in|investment in|leads?|led|co-leads?|co-led|participates? in|"
                                        r"backs?|backed)\b(?=.{0,80}?" + _ROUND + r")", re.I)),
    ("funding", "round", re.compile(r"\b(?:raises?|raised|secures?|secured|closes?|closed|lands?|completes?|"
                                     r"completed|announces?|announced|nabs?|gets?|receives?|received)\b(?=.{0,60}?(?:"
                                     + _AMOUNT + "|" + _ROUND + r"))", re.I)),
    ("funding", "ipo", re.compile(r"\b(?:prices?|priced|files? for|completes?)\b(?=.{0,40}?\b(?:ipo|initial public "
                                   r"offering)\b)", re.I)),
    ("business_expansion", "acquired_by", re.compile(r"\b(?:to be acquired by|acquired by|agrees? to be acquired|"
                                                      r"enters? into (?:a )?definitive agreement to be acquired)\b", re.I)),
    ("business_expansion", "acquisition", re.compile(r"\b(?:acquires?|acquired|to acquire|completes? (?:the )?"
                                                      r"acquisition of|announces? (?:the )?acquisition of|"
                                                      r"agrees? to acquire|merges? with)\b", re.I)),
    ("hiring", "hiring_plan", re.compile(r"\b(?:plans? to hire|to hire|will hire|hires?|hired|hiring|to create|creating|will create|"
                                          r"adds?|adding)\b(?=\s+(?:up to |more than |over |nearly |about )?\d[\d,]*\+?\s+"
                                          r"(?:new\s+)?(?:jobs|roles|employees|positions|people|workers|team members))",
                                          re.I)),
    ("hiring", "job_opening", re.compile(r"\b(?:is hiring|we['’]re hiring|we are hiring|now hiring|seeks|seeking|"
                                          r"looking for|search for|job opening|join our team)\b", re.I)),
    ("leadership", "joins", re.compile(r"\b(?:joins|has joined|to join|returns)\b(?=[^.]{0,60}?\bas\b)", re.I)),
    ("leadership", "appointment", re.compile(r"\b(?:appoints?|appointed|names?|named|welcomes?|hires?|hired|"
                                              r"promotes?|promoted|elects?|elected|adds?|taps?|introduces?|"
                                              r"announces? (?:the )?(?:appointment|promotion|hiring) of)\b"
                                              r"(?=[^.]{0,90}?" + _ROLE_WORD + r")", re.I)),
    ("new_location", "opening", re.compile(r"\b(?:opens?|opened|opening|breaks? ground on|broke ground on|"
                                            r"cuts? the ribbon on|relocates?|relocated)\b(?=[^.]{0,60}?" + _FACILITY + r")",
                                            re.I)),
    ("new_location", "new_site", re.compile(r"\b(?:unveils?|unveiled|launches?|launched|debuts?|moves?|moved|expands?|"
                                             r"expanded|establishes?|established|announces?|celebrates?|celebrated|"
                                             r"adds?|added|plans?)\b(?=[^.]{0,40}?\b(?:new|first|second|third|"
                                             r"additional|\d+(?:st|nd|rd|th)?\s+new|flagship)\s+(?:\w+\s+){0,2}?"
                                             + _FACILITY + r")", re.I)),
    ("new_location", "grand_opening", re.compile(r"\b(?:grand opening|ribbon[- ]cutting|now open|groundbreaking)\b", re.I)),
    ("geographic_expansion", "market_entry", re.compile(r"\b(?:expands?|expanded|expanding|expansion|enters?|"
                                                         r"entered|entering|launches?|launched|arrives?|arrived|"
                                                         r"debuts?)\b(?=\s+(?:its\s+\w+\s+|"
                                                         r"operations\s+|services?\s+|presence\s+)?(?:in|into|to|"
                                                         r"across|throughout)\s+(?:the\s+)?[A-Z])", re.I)),
    ("geographic_expansion", "new_markets", re.compile(r"\b(?:expands?|expanded|expanding|launches?|launched|brings?)\b"
                                                        r"(?=[^.]{0,40}?\bto\s+(?:\w+\s+){0,2}(?:new\s+)?(?:markets|"
                                                        r"countries|regions|cities|states)\b)", re.I)),
    ("business_expansion", "new_business", re.compile(r"\b(?:launches?|launched|forms?|formed|creates?|created|"
                                                       r"establishes?|established|unveils?|unveiled)\b(?=[^.]{0,40}?\b"
                                                       r"(?:division|business unit|subsidiary|practice|venture arm|"
                                                       r"business line)\b)", re.I)),
    ("business_expansion", "capacity", re.compile(r"\b(?:expands?|expanded|doubles?|doubled|triples?|tripled|grows?|"
                                                   r"grew|increases?|increased)\b(?=\s+(?:its\s+)?(?:operations|"
                                                   r"workforce|headcount|team|capacity|production|footprint|fleet)\b)",
                                                   re.I)),
    ("product_launch", "launch", re.compile(r"\b(?:launches?|launched|unveils?|unveiled|introduces?|introduced|"
                                             r"debuts?|debuted|releases?|released|rolls? out|rolled out|ships?|shipped|"
                                             r"announces? (?:the )?(?:launch|availability|general availability|"
                                             r"release) of|introducing|announcing|meet)\b", re.I)),
    ("product_launch", "announced", re.compile(r"\b[Aa]nnounces?\b(?=\s+(?:the\s+)?(?:new\s+)?(?!(?:its|new|first|"
                                                r"second|third|fourth|q[1-4]|fiscal|annual|quarterly|full)\b)[A-Z][\w.+-]*"
                                                r"(?:\s+[A-Z][\w.+-]*){0,3}\s*(?:,|:|–|—|$|\bfor\b|\bto\b|\bbringing\b|"
                                                r"\bwith\b|\bthat\b))", 0)),
    ("product_launch", "availability", re.compile(r"\b(?:now (?:generally )?available|general availability|"
                                                   r"is now live|now live)\b", re.I)),
)
_NOT_SIGNAL = {("hiring", "job_opening"): "a job opening, not an appointment or a hiring plan",
               ("funding", "investor"): "the company invests in another company: the round is the other company's",
               ("business_expansion", "acquired_by"): "the company is being acquired: an ownership change, not "
                                                      "expansion"}
_PARTNER = re.compile(r"\b(?:partners? with|partnership with|teams? up with|collaborat\w+ with|alliance with|"
                      r"selects?|selected|chooses?|chose|picks?|deploys?|adopts?|taps)\b", re.I)
_NOT_NEWS = re.compile(r"^(?:how|why|what|when|where|who|\d+\s+(?:ways|tips|reasons|things)|the\s+(?:ultimate|"
                       r"complete)\s+guide|guide|webinar|podcast|episode|case study|customer story|ebook|whitepaper)\b",
                       re.I)
_THIRD_PARTY_MARK = re.compile(r"\b(?:customer|client|partner|portfolio company|investee|member)\b", re.I)
_PREFIX = re.compile(r"^(?:(?:image|press release|news release|news|announcement|update|breaking|blog|media alert|"
                     r"\d+\s*min(?:ute)?s?(?: read)?)\s*[:|–—-]?\s+)+", re.I)
_COMPANY_SUFFIX = re.compile(r"\b(?:inc|incorporated|llc|ltd|limited|corp|corporation|co|company|gmbh|plc|sa|ag|"
                             r"group|holdings|technologies|technology|labs|hq|ai)\b\.?", re.I)
_FILLER = re.compile(r"^(?:,|\s|the|today|officially|formally|announced|announces|that|it|has|have|is|will|"
                     r"proudly|is proud to|proud to|is excited to|excited to|is pleased to|pleased to|is thrilled to|"
                     r"thrilled to|to|and|its|a|an|leading|global|\(|\)|[-–—:])+", re.I)

_EVENT_DATE = re.compile(
    r"\b(?P<cue>effective(?: as of)?|as of|starting(?: on)?|beginning(?: on)?|will (?:open|launch|begin|start|close|"
    r"take effect|join)(?: on| in)?|(?:is|are) (?:scheduled|expected|set|slated) to (?:open|launch|begin|close)(?: on| in)?|"
    r"opens? (?:on|in)|opened (?:on|in)|opening (?:on|in)|closed (?:on|in)|completed (?:on|in)|took effect (?:on|in)|"
    r"joined (?:on|in)|launch(?:ed|es)? (?:on|in))\s+(?P<when>" + "|".join(
        p.pattern.replace("(?P<mon>", "(?:").replace("(?P<day>", "(?:").replace("(?P<year>", "(?:").replace(
            "(?P<month>", "(?:") for p in DATE_PATTERNS) + r"|(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|"
    r"June?|July?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\.?\s+20\d\d|"
    r"(?:Q[1-4]|the (?:first|second|third|fourth) quarter of)\s+20\d\d|20\d\d|immediately)\b", re.I)
_MONTH_YEAR = re.compile(r"^(?P<mon>[A-Za-z]{3})[a-z]*\.?\s+(?P<year>20\d\d)$")


def names_of(name, domain, aliases=()):
    """The ways a headline can name the company: its name without legal suffixes, its aliases and its
    domain's first label."""
    out = set()
    for n in [name, *aliases, (domain or "").split(".")[0]]:
        n = " ".join(_COMPANY_SUFFIX.sub(" ", (n or "").lower().replace("’", "'")).split()).strip(" .,-")
        if len(n) >= 2:
            out.add(n)
            out.add(n.replace(" ", ""))
            out.add(n.replace("-", " "))
    return sorted(out, key=len, reverse=True)


def _norm(text):
    return " ".join(re.sub(r"[^\w&'’ -]+", " ", (text or "").lower()).split())


def _strip_company(subject, names):
    s = " " + _norm(subject) + " "
    hit = False
    for n in names:
        if f" {n} " in s or f" {n}'s " in s or f" {n}’s " in s:
            s = s.replace(f" {n}'s ", " ").replace(f" {n}’s ", " ").replace(f" {n} ", " ")
            hit = True
    return hit, s.strip()


def _owner(subject_raw, names, rule):
    """("own" | "other_party" | "unclear", reason) for the words before the event verb."""
    subject = _PREFIX.sub("", subject_raw).strip(" :,-–—")
    if not subject or re.fullmatch(r"(?:we|we've|we have|we're|our team|our company|today|introducing|announcing)",
                                   subject.strip(), re.I):
        return "own", "the company's own newsroom, with no other subject"
    hit, rest = _strip_company(subject, names)
    if _THIRD_PARTY_MARK.search(rest):
        return "other_party", f"the subject is the company's {_THIRD_PARTY_MARK.search(rest).group(0)}"
    if hit:
        leftover = _FILLER.sub(" ", rest).strip()
        if re.search(r"\b(?:and|&|with|helps?|helping|enables?|powers?|for|by|selects?|partners?|backed|portfolio)\b",
                     rest, re.I) or len(leftover.split()) > 8:
            return "unclear", f"the subject names more than the company: “{subject[:80]}”"
        return "own", "the company is the subject"
    if rule in ("joins",) and re.fullmatch(_PERSONISH, subject.strip()):
        return "own", "a named person joins, on the company's own newsroom"
    if re.fullmatch(r"(?:new\s+)?(?:chief|ceo|cfo|coo|cto|cmo|cro|president|vp|head)\b.*", subject.strip(), re.I):
        return "own", "a role named on the company's own newsroom"
    if re.search(r"\b[A-Z][\w&'-]+", subject):
        return "other_party", f"the subject is another organization or person: “{subject[:80]}”"
    return "unclear", f"the subject isn't clear: “{subject[:80]}”"


_NOT_NAME = {"former", "new", "veteran", "industry", "executive", "leader", "expert", "founder", "head", "chief",
             "president", "vice", "senior", "global", "general", "managing", "board", "directors", "director", "officer",
             "vp", "svp", "evp", "ceo", "cfo", "coo", "cto", "cmo", "cro", "as", "to", "its", "joins", "the", "of",
             "and", "revenue", "operating", "financial", "technology", "marketing", "product", "people", "sales",
             "customer", "growth", "strategy", "operations", "chair", "chairman", "chairwoman", "chairperson"}


def _person(text, names):
    """A personal name at the start of text: two or three capitalized words, none a role word or the
    company's name. None when there isn't one ("Former Beta Executive" is not a name)."""
    words = re.findall(r"[A-Za-z][\w'’.-]*", text)
    out = []
    for w in words:
        if w[0].isupper() and not w.isupper() and w.lower() not in _NOT_NAME and _norm(w) not in names:
            out.append(w)
            if len(out) == 3:
                break
        else:
            break
    return " ".join(out) if len(out) >= 2 else None


_JOINED = re.compile(r"(?P<p>[A-Z][a-z'’.-]+(?:\s+[A-Z][a-z'’.-]+){1,2})\s*(?:,[^,]{0,80},\s*)?(?:has joined|joins|will join|"
                     r"has been (?:appointed|named|promoted)|was (?:appointed|named|promoted)|"
                     r"has been elected|was elected)\b")
_APPOINTED = re.compile(r"\b(?:appointment|promotion|hiring|election) of\s+(?P<p>[A-Z][a-z'’.-]+(?:\s+[A-Z][a-z'’.-]+){1,2})|"
                        r"\b(?:appointed|named|promoted|welcomed|hired)\s+(?P<q>[A-Z][a-z'’.-]+(?:\s+[A-Z][a-z'’.-]+){1,2})")


def _person_in_text(text, names):
    """A personal name from an announcement's opening sentences ("Graham Ganssle has joined ..."), or None."""
    for rx in (_JOINED, _APPOINTED):
        m = rx.search(text[:600])
        if m:
            name = m.group("p") if "p" in m.groupdict() and m.group("p") else m.groupdict().get("q")
            if name and _person(name, names) == name:
                return name
    return None


def _leadership(sub, title, after, names):
    if sub == "joins":
        person = _person(title, names)
        rest = re.split(r"\bas\b", after, maxsplit=1)
        role_text = rest[1] if len(rest) > 1 else ""
    else:
        person = _person(after, names)
        role_text = after
        m = re.search(r"\b(?:as|to(?: the role of| serve as)?|its new|new)\s+(.+)$", after)
        if m:
            role_text = m.group(1)
        elif person:
            role_text = after.split(person, 1)[-1]
    role_text = re.sub(r"^\s*(?:its|the|new|our)\s+", "", role_text.strip(), flags=re.I)
    role = re.split(r"\s+(?:at|for|to (?:lead|drive|accelerate|scale|expand|support|help)|amid|after|following|"
                    r"effective|as part)\b|[,;:|–—(]", role_text, maxsplit=1)[0].strip(" .")
    for n in names:  # "VP of Sales of Acme" -> "VP of Sales"
        role = re.sub(rf"\s+(?:of|at)\s+{re.escape(n)}\b.*$", "", role, flags=re.I)
    if re.search(r"\bboard\b", title, re.I) and not titles.level(role) == "executive":
        board = re.search(r"\b(?:advisory )?board(?: of directors)?\b", title, re.I)
        role = board.group(0) if board else role
        return {"role": role[:120], "level": "board", "person": person}
    return {"role": role[:120], "level": titles.level(role) if role else None, "person": person}


def _detail(kind, sub, title, after, names=()):
    """The type's own detail from the headline, or None when it is missing."""
    if kind == "funding":
        amount = re.search(_AMOUNT, title, re.I)
        rnd = re.search(_ROUND, title, re.I)
        if not (amount or rnd):
            return None
        return {"amount": amount.group(0).strip() if amount else None, "round": rnd.group(0).strip() if rnd else None}
    if kind == "leadership":
        return _leadership(sub, title, after, names)
    if kind in ("new_location", "geographic_expansion"):
        place = re.search(r"\b(?:in|into|to|across|throughout)\s+(?:the\s+)?(?P<p>[A-Z][\w.'-]*(?:,?\s+[A-Z][\w.'-]*){0,3})",
                          after)
        return {"place": place.group("p") if place else None}
    if kind == "hiring":
        n = re.search(r"\d[\d,]*\+?", after)
        return {"count": n.group(0) if n else None}
    if kind == "product_launch":
        what = re.split(r"[,;:|–—(]|\s+(?:to|for|that|which|with|in|as)\s+", after.strip(), maxsplit=1)[0].strip(" .")
        return {"product": what[:100] or None}
    return {}


_NOT_FUNDING = re.compile(r"\b(?:revenue|results|earnings|sales|bookings|contract|order|deal|award|grant|donat\w*|"
                          r"pledge|commitment|program|prize|savings|saved|cost|fund for|scholarship|valuation of)\b", re.I)
_NOT_PRODUCT = re.compile(r"\b(?:podcast|webinar|series|scholarship|campaign|report|survey|study|index|awards?|"
                          r"program|programme|initiative|contest|challenge|newsletter|e-?book|guide|course|event|"
                          r"summit|conference|tour|hackathon|giveaway|sweepstakes|fundraiser|charity|blog)\b", re.I)


_NOT_ANNOUNCED = re.compile(r"\b(?:results?|earnings|partnership|agreement|dividend|date|dates|call|conference|"
                            r"winners?|finalists?|intent|plans?|pricing|availability of results|schedule|webcast)\b", re.I)


def classify(item, names):
    """One newsroom item: None (no event type) or {"type", "subtype", "owner", "owner_reason", "status",
    "reason", "published", "event_date", ...}."""
    title = _PREFIX.sub("", " ".join((item.get("title") or "").split()))
    title = re.sub(r"\s*(?:press release|news release)\s*$", "", title, flags=re.I)
    if "|" in title:  # "Headline | Site name"
        title = title.rsplit("|", 1)[0].strip()
    if not title or _NOT_NEWS.search(title):
        return None
    for kind, sub, rx in RULES:
        m = rx.search(title)
        if not m:
            continue
        subject, after = title[:m.start()], title[m.end():]
        if kind == "funding" and sub == "round" and not re.search(_ROUND, title, re.I) and _NOT_FUNDING.search(title):
            continue  # an amount of revenue, a contract or a grant is not a funding round
        if kind == "product_launch" and (_NOT_PRODUCT.search(after[:80]) or (
                sub == "announced" and _NOT_ANNOUNCED.search(after[:60])) or (
                re.match(r"releas|re-?sign", m.group(0), re.I) and re.fullmatch(r"\s*" + _PERSONISH + r"\s*", after))):
            continue  # content, a results notice, or a person ("releases Josh Ross"): not a product
        owner, why = _owner(subject, names, sub)
        if sub == "joins":  # "Jane Doe joins Beta as CFO": the company joined must be this one, or unnamed
            target = re.split(r"\bas\b", after, maxsplit=1)[0]
            if target.strip(" ,") and not _strip_company(target, names)[0] and not re.fullmatch(
                    r"\s*(?:the\s+)?(?:team|us|our team|company|board)?\s*", target, re.I):
                owner, why = "other_party", f"the person joins another organization: “{target.strip()[:60]}”"
        if owner == "own" and _PARTNER.search(subject):
            owner, why = "unclear", "a partnership or a customer's choice"
        detail = _detail(kind, sub, title, after, names) or {}
        if kind == "leadership" and (not detail.get("person") or title.isupper()):
            detail["person"] = _person_in_text(item.get("body") or item.get("summary") or "", names) or (
                None if title.isupper() else detail.get("person"))
        out = {"type": kind, "subtype": sub, "headline": title, "owner": owner, "owner_reason": why, **detail,
               "published": item.get("published"), "published_field": item.get("published_field"),
               "url": item.get("url"), "listing_url": item.get("listing_url"), "source": item.get("source")}
        out.update(event_date(item, item.get("published")))
        out["status"], out["reason"] = _status(out, kind, sub, detail)
        return out
    return None


def _status(out, kind, sub, detail):
    if (kind, sub) in _NOT_SIGNAL:
        return "unverified", _NOT_SIGNAL[(kind, sub)]
    if out["owner"] != "own":
        return "unverified", f"not shown to be the company's own event: {out['owner_reason']}"
    if not out["published"]:
        return "unverified", "no publication date"
    if kind == "funding" and not (detail.get("amount") or detail.get("round")):
        return "unverified", "no amount or round named"
    if kind == "leadership":
        if not detail.get("person"):
            return "unverified", "no named person: not an appointment"
        if detail.get("level") not in titles.LEADERSHIP_LEVELS:
            return "unverified", f"“{detail.get('role') or 'the role'}” is not an executive, management or board role"
    if kind in ("new_location", "geographic_expansion") and sub not in ("grand_opening",) and not detail.get("place") \
            and kind == "geographic_expansion":
        return "unverified", "no place named"
    if kind == "hiring" and not detail.get("count"):
        return "unverified", "no number of roles named"
    return "verified", None


def event_date(item, published):
    """{"event_date", "event_date_precision", "event_date_quote"}: a date the text gives for the event
    itself, or nothing (the event date is then unknown; the publication date is not it)."""
    text = " ".join(x for x in (item.get("title"), item.get("summary"), item.get("body")) if x)
    m = _EVENT_DATE.search(text)
    if not m:
        return {"event_date": None, "event_date_precision": None, "event_date_quote": None}
    when = m.group("when")
    quote = text[max(0, m.start() - 40):m.end() + 10].strip()
    if when.lower() == "immediately":
        return {"event_date": published, "event_date_precision": "day" if published else None,
                "event_date_quote": quote}
    for rx in DATE_PATTERNS:
        d = rx.search(when)
        if d and _ymd(d):
            return {"event_date": _ymd(d), "event_date_precision": "day", "event_date_quote": quote}
    my = _MONTH_YEAR.match(when.strip())
    if my:
        from prospect.sources.newsroom import MONTHS
        mon = MONTHS.get(my.group("mon").lower())
        if mon:
            return {"event_date": f"{my.group('year')}-{mon:02d}", "event_date_precision": "month", "event_date_quote": quote}
    q = re.match(r"(?:Q([1-4])|the (first|second|third|fourth) quarter of)\s+(20\d\d)", when, re.I)
    if q:
        n = q.group(1) or {"first": "1", "second": "2", "third": "3", "fourth": "4"}[q.group(2).lower()]
        return {"event_date": f"{q.group(3)}-Q{n}", "event_date_precision": "quarter", "event_date_quote": quote}
    if re.fullmatch(r"20\d\d", when):
        return {"event_date": when, "event_date_precision": "year", "event_date_quote": quote}
    return {"event_date": None, "event_date_precision": None, "event_date_quote": None}


def worth_reading(items, names, now, window_days=90):
    """The items whose own page could settle an event (its date, its first sentences): typed, own or
    unclear, recent or undated; verified-looking first."""
    since = datetime.fromtimestamp(now - window_days * DAY, timezone.utc).strftime("%Y-%m-%d")
    scored = []
    for i in items:
        c = classify(i, names)
        if not c or (c["type"], c["subtype"]) in _NOT_SIGNAL or c["owner"] == "other_party":
            continue
        if i.get("published") and i["published"] < since:
            continue
        scored.append((0 if c["status"] == "verified" else 1, 0 if i.get("published") else 1, i))
    return [i for *_, i in sorted(scored, key=lambda t: (t[0], t[1]))]


def observations_for(items, names):
    """The typed items as observations (company facts): verified_quote when verified, else unverified
    with the reason. The quote is the headline as the company's page or feed gives it."""
    out = []
    for item in items:
        c = classify(item, names)
        if not c:
            continue
        key = hashlib.sha256((item.get("url") or c["headline"]).encode()).hexdigest()[:16]
        out.append({"category": CATEGORY[c["type"]], "attribute": "announcement", "key": key,
                    "value": {**{k: v for k, v in c.items() if k not in ("url",)}, "first_party": True},
                    "source_url": item.get("url") or item.get("listing_url"),
                    "evidence": {"quote": c["headline"], "page_url": item.get("url"),
                                 "listing_url": item.get("listing_url"), "published_field": item.get("published_field")},
                    "verification": "verified_quote" if c["status"] == "verified" else "unverified",
                    "method": "rule:announcements:1", "refresh_policy": "news_7d"})
    return out
