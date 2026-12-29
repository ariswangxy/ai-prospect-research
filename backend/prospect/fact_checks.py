"""Stored company facts as evidence for a seller's criteria: code, no model (D-023).

A seller assessment reads company facts (prospect/observations.py) and never writes them. For each
criterion, the checks below look at its label and description for what kind of fact it asks about,
then at the company's observations for that kind. The answer cites the observation ids and keeps
the evidence hierarchy (D-019):

  direct         a passage of the company's own site states the fact the criterion asks for, in
                 plain words: a stated headcount at or above the size asked, a job post or careers
                 line saying the work is hourly, part-time or in shifts, a job post in the function
                 the criterion names, a page listing the activity named (webinars, hosted events),
                 two or more locations stated or listed, an address in the region named;
  indirect       facts that imply it without stating it: two or more marketing channels observed
                 for a "campaigns" criterion, a stated volume for a "traffic" criterion, job posts
                 for a staffing criterion, technology for the work (technology is never more than
                 this, and never establishes an internal workflow on its own);
  contradicts    only a stated fact that excludes it: an exact headcount below the size asked;
  nothing        otherwise. Missing or unrelated facts never count against a company.

Facts only fill what the model's reading left open: an unknown answer (or one set aside), or an
indirect one a direct fact can raise. A model's confirmed-direct answer or rejection is never
changed. Stale facts (past their refresh policy when the assessment was made) are not used.

Generic: the words below name kinds of facts (size, hourly work, functions, activities, places),
never a company, industry or seller.
"""

import re

from prospect import config, technology

_W = lambda p: re.compile(p, re.I)  # noqa: E731

# --- what a criterion asks about -----------------------------------------------------------------
_TEAM_SIZE = _W(r"\bteam size\b|\bsize of (?:the|its|their) \w+ team\b")
_SIZE = _W(r"\bsize[d]?\b|\bemployees?\b|\bheadcount\b|\bstaff count\b|\bsmb\b|\bsmall (?:and medium|business)|"
           r"\b(?:mid-?market|mid-?sized?|enterprise|large|small)[- ](?:company|companies|organi[sz]ations?|businesses|"
           r"firms?|brands?)\b")
_RANGE = _W(r"(\d[\d,]*)\s*\+?\s*(?:-|–|to)\s*(\d[\d,]*)\s*(?:employees|staff|people|fte)")
_ATLEAST = _W(r"(?:over|more than|at least|above|>)?\s*(\d[\d,]*)\s*(\+)?\s*(?:employees|staff|people|fte)")
_HOURLY = _W(r"\bhourly\b|\bshifts?\b|\bfront-?line\b|\bpart-?time\b|\bseasonal\b|\btemp(?:orary)?\b|"
             r"\bflex(?:ible)? (?:staff|labou?r|workforce|workers)\b|\bon-demand (?:staff|labou?r|workers)\b")
_STAFFING = _W(r"\bstaffing\b|\bhiring\b|\brecruit\w*\b|\bjob openings?\b|\bopen (?:roles|positions)\b|\bvacanc\w+\b|"
               r"\bworkforce\b|\blabou?r needs?\b")
_FUNCTION_WORDS = [  # (function in prospect/site_facts.py, words in a criterion)
    ("marketing", r"marketing|demand[- ]gen\w*|growth marketing|content marketing"),
    ("sales", r"sales|business development"),
    ("customer", r"customer success|customer support|customer service"),
    ("engineering", r"engineering|developers?|software development"),
    ("operations", r"operations"),
    ("people", r"recruiting|talent acquisition|human resources|\bhr\b|people team"),
    ("finance", r"finance|accounting"),
]
_FUNCTION_RE = [(f, _W(rf"\b(?:{p})\b")) for f, p in _FUNCTION_WORDS]
_IN_HOUSE = _W(r"\bin-?house\b|\binternal\b|\bown\b|\bdedicated\b|\bteams?\b|\bdepartments?\b|\bstaff\b|\bfunction\b")
_ACTIVITY_WORDS = [  # (activity attributes that state it, words in a criterion)
    (("webinars",), r"webinars?|virtual events?"),
    (("events", "hosts_events"), r"events?|conferences?|trade ?shows?|summits?"),
    (("gated_content",), r"content|e-?books?|white ?papers?|guides?|reports?"),
    (("podcast",), r"podcasts?"),
    (("newsletter",), r"newsletters?"),
]
_ACTIVITY_RE = [(attrs, _W(rf"\b(?:{p})\b")) for attrs, p in _ACTIVITY_WORDS]
_NOT_ACTIVITY = _W(r"\bevent staffing\b|\bstaffing\b|\bevent-driven\b")
_CAMPAIGNS = _W(r"\bcampaigns?\b|\bmulti-?channel\b|\bomni-?channel\b|\bdemand[- ]gen\w*\b|\babm\b|\baccount[- ]based\b|"
                r"\b(?:target|named) accounts?\b|\bpipeline\b|\bacquisition channels?\b|\bpaid (?:media|ads|demand)\b|"
                r"\blead gen\w*\b")
# Account targeting is a narrower practice than running channels: webinars or a newsletter don't show it.
_ACCOUNTS = _W(r"\babm\b|\baccount[- ]based\b|\b(?:target|named|key) accounts?\b|\baccount targeting\b")
_CHANNEL_ACTIVITIES = ("webinars", "events", "gated_content", "podcast", "newsletter")
_CHANNEL_TECH = ("advertising_tracking", "marketing_automation", "account_based_marketing", "conversational_marketing")
_VOLUME = _W(r"\btraffic\b|\bvolume\b|\bvisitors\b|\bfootfall\b|\bbusy\b|\bpeak\b|\bthroughput\b|\bguests?\b|\bcovers\b")
_LOCATIONS = _W(r"\blocations\b|\boutlets\b|\bbranches\b|\bsites\b|\bvenues\b|\boffices\b|\bstores\b|\bfootprint\b|"
                r"\bmulti-?(?:location|site|unit|venue)\b|\bmultiple (?:locations|sites|outlets|venues|offices|stores|"
                r"properties)\b|\bnationwide\b|\bchains?\b")
_COUNT = _W(r"(\d+)\s*\+?\s*(?:locations|outlets|branches|sites|venues|offices|stores|properties)")
_REGIONS = {"north america": {"US", "CA", "MX"}, "united states": {"US"}, "canada": {"CA"}, "mexico": {"MX"}}
_REGION_RE = _W(r"\b(north america|united states|canada|mexico)\b")
_US = re.compile(r"\bU\.?S\.?A?\b")  # case-sensitive: "us" is a word
_TECH_WORDS = _W(r"\btechnolog\w*\b|\bautomation\b|\bsoftware\b|\btools?\b|\bplatforms?\b|\bsystems?\b|\bstack\b|\bai\b")


def _text(criterion):
    return f"{getattr(criterion, 'label', '')} {getattr(criterion, 'description', '') or ''}".strip()


def _int(s):
    return int(s.replace(",", ""))


def size_asked(text):
    """(min, max) employees a criterion asks for, or None (it isn't about company size)."""
    if _TEAM_SIZE.search(text) or not _SIZE.search(text):
        return None
    if m := _RANGE.search(text):
        return _int(m.group(1)), _int(m.group(2))
    if (m := _ATLEAST.search(text)) and (m.group(2) or re.search(r"over|more than|at least|above|>", m.group(0), re.I)):
        return _int(m.group(1)), None
    t = text.lower()
    mid = bool(re.search(r"mid-?market|mid-?sized?", t))
    ent = bool(re.search(r"\benterprise\b|\blarge\b", t))
    if mid:
        return 100, (None if ent else 999)
    if ent:
        return 1000, None
    if re.search(r"\bsmb\b|small (?:and medium|business)|\bsmall\b", t):
        return None, 499
    return None


# --- the checks: each returns (status, strength, [observations], note) or None --------------------
def _check_size(text, obs, icp):
    asked = size_asked(text)
    if not asked:
        return None
    lo, hi = asked
    for o in obs:
        if o["category"] != "headcount" or o["attribute"] not in ("employee_count", "employee_count_estimate"):
            continue
        v = o["value"]
        omin, omax, approx = v.get("min"), v.get("max"), v.get("approximate")
        # A provider's estimate only supports (evaluate() caps it at indirect and drops its contradictions).
        own = v.get("self") or v.get("page_kind") in ("about", "careers", "homepage") or v.get("provider")
        if not own:
            continue  # a number of employees the page doesn't say are the company's own
        if lo is not None and omin is not None and omin >= lo and (hi is None or (omax or omin) <= hi):
            return "confirmed", "direct", [o], f"its site states {v.get('phrase')}"
        if hi is not None and omax is not None and omax <= hi and (lo is None or (omin or 0) >= lo):
            return "confirmed", "direct", [o], f"its site states {v.get('phrase')}"
        # Only the company's own statement of its headcount ("we are 40 people") can contradict a size.
        if v.get("self") and not approx and ((lo is not None and omax is not None and omax < lo)
                                             or (hi is not None and omin is not None and omin > hi)):
            return "rejected", "direct", [o], f"its site states {v.get('phrase')}, outside the size asked"
    return None


def _check_hourly(text, obs, icp):
    if not _HOURLY.search(text):
        return None
    types = [o for o in obs if o["category"] == "hiring" and o["attribute"] == "work_type"]
    posts = [o for o in obs if o["category"] == "hiring" and o["attribute"] == "job_posting" and o["value"].get("work_types")]
    counted = [o for o in obs if o["category"] == "hiring" and o["attribute"] == "posting_count"
               and o["value"].get("filter") == "hourly" and o["value"].get("postings")]
    hits = posts[:2] + types[:2]
    if not hits and counted:  # a provider's count of postings describing hourly or part-time work
        v = counted[0]["value"]
        return "confirmed", "direct", counted[:1], (f"{v['postings']} postings since {v['since']} describe hourly, "
                                                    "part-time, seasonal or temporary work")
    if hits:
        kinds = sorted({t for o in posts for t in o["value"]["work_types"]} | {o["value"]["type"] for o in types})
        return "confirmed", "direct", hits, f"its job postings state {', '.join(k.replace('_', '-') for k in kinds)} work"
    return None


def _check_staffing(text, obs, icp):
    if not _STAFFING.search(text) or _HOURLY.search(text) or _TECH_WORDS.search(text):
        return None  # "uses technology for staffing" asks about tools, not its hiring
    posts = [o for o in obs if o["category"] == "hiring" and o["attribute"] in ("job_posting", "actively_hiring")]
    volume = [o for o in obs if o["category"] == "hiring" and o["attribute"] == "posting_volume"
              and (o["value"].get("last_30_days") or 0) > 0]
    if not posts and volume:
        v = volume[0]["value"]
        return "confirmed", "indirect", volume[:1], f"{v['last_30_days']} job postings in the last 30 days (all sources)"
    if posts:
        n = sum(o["attribute"] == "job_posting" for o in posts)
        return "confirmed", "indirect", posts[:3], (f"its careers pages list {n} open roles" if n else
                                                     "its careers pages say it is hiring")
    return None


def _check_function(text, obs, icp):
    wanted = [f for f, pattern in _FUNCTION_RE if pattern.search(text)]
    if not wanted or not _IN_HOUSE.search(text) or _CAMPAIGNS.search(text) and not re.search(r"\bteams?\b|in-?house", text, re.I):
        return None
    posts = [o for o in obs if o["category"] == "hiring" and o["attribute"] == "job_posting"
             and o["value"].get("function") in wanted]
    if posts:
        strength = "indirect" if _TEAM_SIZE.search(text) else "direct"
        titles = "; ".join(o["value"]["title"] for o in posts[:2])
        return "confirmed", strength, posts[:3], f"it posts {wanted[0]} roles on its own careers pages ({titles})"
    return None


def _check_activity(text, obs, icp):
    if _NOT_ACTIVITY.search(text):
        return None
    for attrs, pattern in _ACTIVITY_RE:
        if pattern.search(text):
            hits = [o for o in obs if o["category"] == "business_activity" and o["attribute"] in attrs]
            if hits:
                return "confirmed", "direct", hits[:2], f"its site lists {hits[0]['attribute'].replace('_', ' ')}"
            said = _stated(obs, [a for a in attrs if a in ("webinars", "events")])
            if said:
                return "confirmed", "direct", said[:2], f"its own job postings say it runs {attrs[0].replace('_', ' ')}"
    return None


def _tech(obs):
    """Technology the company uses as far as its facts show: seen on its pages, or stated as its own in a
    first-party posting. A tool a posting only names (a skill, a plan, a product integration) is left out."""
    return [o for o in obs if o["category"] == "technology" and (o.get("value") or {}).get("level") != "mentioned_in_posting"
            and not ((o.get("value") or {}).get("level") == "posting_mentions"
                     and (o.get("value") or {}).get("confidence") != "high")]


def _stated(obs, channels=None):
    """D-024: existing practices stated in the company's own postings (first-party boards), when enabled."""
    if not config.JOB_TEXT_EVIDENCE:
        return []
    return [o for o in obs if o["category"] == "business_activity" and o["attribute"] == "stated_practice"
            and o["value"].get("class") == "existing_practice" and o["value"].get("first_party")
            and (channels is None or set(o["value"].get("channels") or ()) & set(channels))]


_PAID = _W(r"\bpaid\b|\bppc\b|\bsem\b|\badvertis\w*")


def _check_stated_campaigns(text, obs):
    # Campaigns are marketing work: a sales role's outreach channels don't show them.
    stated = [o for o in _stated(obs) if o["value"].get("function") == "marketing"]
    if _PAID.search(text):  # a criterion about paid programs needs a paid channel stated
        stated = [o for o in stated if "paid_media" in o["value"]["channels"]]
    if not stated:
        return None
    if _ACCOUNTS.search(text):
        hits = [o for o in stated if "account_based" in o["value"]["channels"]]
        if hits:
            return "confirmed", "direct", hits[:2], "its own job postings say it runs account-based programs"
        return None
    best = max(stated, key=lambda o: len(o["value"]["channels"]))
    union = sorted({c for o in stated for c in o["value"]["channels"]})
    if len(best["value"]["channels"]) >= 2 or len(union) >= 3:
        hits = [best] + [o for o in stated if o is not best][:2]
        return "confirmed", "direct", hits, ("its own job postings state the channels it runs ("
                                             f"{', '.join(c.replace('_', ' ') for c in union[:5])})")
    return None


def _check_campaigns(text, obs, icp):
    if not _CAMPAIGNS.search(text):
        return None
    stated = _check_stated_campaigns(text, obs)
    if stated:
        return stated
    acts = {o["attribute"]: o for o in obs if o["category"] == "business_activity" and o["attribute"] in _CHANNEL_ACTIVITIES}
    tech = {o["attribute"]: o for o in _tech(obs) if o["attribute"] in _CHANNEL_TECH}
    channels = list(acts.values()) + list(tech.values())
    if _ACCOUNTS.search(text):  # needs an account-based tool on its site, plus an activity it states
        if "account_based_marketing" in tech and acts:
            found = [tech["account_based_marketing"]] + list(acts.values())[:2]
            return "confirmed", "indirect", found, (f"its site loads an account-based marketing tool and shows "
                                                    f"{', '.join(o['attribute'].replace('_', ' ') for o in found[1:])}")
        return None
    if len(channels) >= 2 and acts:  # at least one activity it states: technology alone never establishes the work
        names = [o["attribute"].replace("_", " ") for o in channels]
        return "confirmed", "indirect", channels[:4], f"its site shows {len(channels)} channels ({', '.join(names[:4])})"
    return None


def _check_volume(text, obs, icp):
    if not _VOLUME.search(text):
        return None
    hits = [o for o in obs if o["category"] == "business_activity" and o["attribute"] == "volume"]
    if hits:
        v = hits[0]["value"]
        return "confirmed", "indirect", hits[:1], f"its site states {v['count']:,} {v['unit']} a {v['period']}"
    return None


def _check_locations(text, obs, icp):
    if not _LOCATIONS.search(text):
        return None
    need = int(m.group(1)) if (m := _COUNT.search(text)) else 2
    counts = [o for o in obs if o["category"] == "firmographic" and o["attribute"] == "location_count"
              and (o["value"].get("min") or 0) >= need]
    if counts:
        return "confirmed", "direct", counts[:1], f"its site states {counts[0]['value']['phrase']}"
    places = [o for o in obs if o["category"] == "firmographic" and o["attribute"] == "location"]
    if len({o["value"]["place"] for o in places}) >= need:
        return "confirmed", "direct", places[:need], f"its site lists {len(places)} addresses"
    return None


def _check_region(text, obs, icp):
    m = _REGION_RE.search(text)
    if not m and not _US.search(text):
        return None
    wanted = _REGIONS[m.group(1).lower()] if m else {"US"}
    for o in obs:
        if o["category"] == "firmographic" and o["attribute"] == "location" and o["value"].get("country") in wanted:
            return "confirmed", "direct", [o], f"its site gives an address in {o['value']['place']}"
    return None


def _check_technology(text, obs, icp):
    cats = technology.categories()
    named = [k for k, label in cats.items() if re.search(rf"\b{re.escape(label.split(' and ')[0].lower())}\b", text.lower())
             or re.search(rf"\b{re.escape(k.replace('_', ' '))}\b", text.lower())]
    if not named and _TECH_WORDS.search(text):
        named = list(getattr(icp, "workflow_technologies", None) or [])
    if not named:
        return None
    hits = [o for o in _tech(obs) if o["attribute"] in named]
    own = [o for o in hits if o["value"].get("level") == "adopted_stated" and o["value"].get("first_party")]
    if own and config.JOB_TEXT_EVIDENCE:  # D-024: its own posting says its team runs the tool
        tools = ", ".join(o["value"]["tool"] for o in own[:3])
        return "confirmed", "direct", own[:3], f"its own job postings say its team runs {tools}"
    hits = [o for o in hits if o["value"].get("level") != "adopted_stated"] or hits
    if hits:
        tools = ", ".join(o["value"]["tool"] for o in hits[:3])
        if all(o["value"].get("level") == "posting_mentions" for o in hits[:3]):
            return "confirmed", "indirect", hits[:3], (f"TheirStack finds {tools} named across its job postings "
                                                       "(high confidence): an adoption indicator, not proof")
        return "confirmed", "indirect", hits[:3], f"its site loads {tools}: supporting evidence, not proof"
    return None


CHECKS = [("size", _check_size), ("hourly_work", _check_hourly), ("function", _check_function),
          ("activity", _check_activity), ("locations", _check_locations), ("region", _check_region),
          ("staffing", _check_staffing), ("campaign_channels", _check_campaigns), ("volume", _check_volume),
          ("technology", _check_technology)]
_RANK = {("confirmed", "direct"): 3, ("rejected", "direct"): 2, ("confirmed", "indirect"): 1}


def supporting_only(o):
    """A fact that can support a criterion but never settle a required one or count against a company:
    a provider's record, or a passage verified on a third party's page."""
    return o.get("verification") == "structured_record" or bool((o.get("evidence") or {}).get("third_party"))


# What kind of fact could answer a criterion: the checks whose words it uses (prospect/retrieval.py
# routes each kind to the sources that can supply it). A criterion none of them reads is interpretive:
# only a page that says it in words can answer it.
_TRIGGERS = {
    "size": lambda t, icp: size_asked(t) is not None,
    "hourly_work": lambda t, icp: bool(_HOURLY.search(t)),
    "function": lambda t, icp: bool([f for f, p in _FUNCTION_RE if p.search(t)] and _IN_HOUSE.search(t)),
    "staffing": lambda t, icp: bool(_STAFFING.search(t) and not _HOURLY.search(t) and not _TECH_WORDS.search(t)),
    "activity": lambda t, icp: not _NOT_ACTIVITY.search(t) and any(p.search(t) for _, p in _ACTIVITY_RE),
    "campaigns": lambda t, icp: bool(_CAMPAIGNS.search(t)),
    "volume": lambda t, icp: bool(_VOLUME.search(t)),
    "locations": lambda t, icp: bool(_LOCATIONS.search(t)),
    "region": lambda t, icp: bool(_REGION_RE.search(t) or _US.search(t)),
    "technology": lambda t, icp: bool(tech_categories(t, icp)),
}


def tech_categories(text, icp=None):
    """The technology categories (prospect/technology.py) a criterion names, or the segment's workflow
    technologies when it asks about tools in general."""
    cats = technology.categories()
    named = [k for k, label in cats.items() if re.search(rf"\b{re.escape(label.split(' and ')[0].lower())}\b", text.lower())
             or re.search(rf"\b{re.escape(k.replace('_', ' '))}\b", text.lower())]
    if not named and _TECH_WORDS.search(text):
        named = list(getattr(icp, "workflow_technologies", None) or [])
    return named


def kinds(criterion, icp=None):
    text = _text(criterion)
    return [k for k, trigger in _TRIGGERS.items() if trigger(text, icp)]


def functions_asked(criterion):
    return [f for f, p in _FUNCTION_RE if p.search(_text(criterion))]


def evaluate(criterion, observations, icp=None):
    """The strongest fact answer for one criterion, or None:
    {status, strength, quote, source_url, observation_ids, check, note}."""
    text = _text(criterion)
    usable = [o for o in observations or [] if not o.get("stale") and o.get("valid_until") is None
              and o.get("verification") not in ("unverified", "refuted")]  # a search snippet is never evidence
    best = None
    # Facts read on the company's own pages first; a provider's record (structured_record), or a quote
    # verified on someone else's page (a search result, D-026), counts at most as indirect, whatever the
    # check (D-023), so it is judged on its own and capped.
    provided = [o for o in usable if supporting_only(o)]
    own = [o for o in usable if not supporting_only(o)]
    for pool, capped in ((own, False), (provided, True)):
        if not pool:
            continue
        for name, check in CHECKS:
            found = check(text, pool, icp)
            if found and capped and found[1] == "direct":
                found = (found[0], "indirect", found[2], f"{found[3]}, from a provider record: supporting evidence")
                if found[0] != "confirmed":
                    continue  # a provider record never contradicts
            if found and (best is None or _RANK[found[:2]] > _RANK[best[1][:2]]):
                best = (name, found)
    if not best:
        return None
    name, (status, strength, hits, note) = best
    first = next((o for o in hits if (o.get("evidence") or {}).get("quote")), hits[0])
    ev = first.get("evidence") or {}
    return {"status": status, "strength": strength, "quote": ev.get("quote") or ev.get("asset"),
            "source_url": first.get("source_url"), "observation_ids": [o["id"] for o in hits], "check": name,
            "note": f"From company facts: {note}"}


def _open(answer):
    return (not answer or answer.get("status") == "unknown"
            or (answer.get("status") == "confirmed" and answer.get("strength") == "indirect"))


def support(criteria, answers, observations, icp=None):
    """The answers with company facts filled in where the reading left them open. Returns
    (answers, {criterion id: fact answer used})."""
    if not observations:
        return answers, {}
    out, used = dict(answers or {}), {}
    for c in criteria:
        a = out.get(c.id)
        if not _open(a):
            continue
        f = evaluate(c, observations, icp)
        if not f:
            continue
        if a and a.get("status") == "confirmed" and not (f["status"] == "confirmed" and f["strength"] == "direct"):
            continue  # an indirect reading is only replaced by a direct fact
        out[c.id] = {"status": f["status"], "strength": f["strength"], "quote": f["quote"], "source_url": f["source_url"],
                     "note": f["note"], "basis": "observation", "observation_ids": f["observation_ids"],
                     "check": f["check"], "set_aside": (a or {}).get("set_aside")}
        used[c.id] = f
    return out, used


def workflow_support(icp, observations):
    """Facts bearing on the segment's workflow sentence (the same checks): (level, fact) or (None, None).
    A direct fact makes the workflow "direct"; an indirect one "strong" at most; technology never."""
    text = getattr(icp, "workflow", None)
    if not text or not observations:
        return None, None

    class _W:
        label, description = text, ""
    f = evaluate(_W, [o for o in observations if o["category"] != "technology"], icp)
    if not f or f["status"] != "confirmed":
        return None, None
    # A post in the function shows the team exists, not that it does this work: supporting only.
    # A practice its own postings state (D-024, when enabled) shows the work itself.
    direct = f["strength"] == "direct" and (f["check"] in ("hourly_work", "activity") or (
        f["check"] == "campaign_channels" and any(o.get("attribute") == "stated_practice" for o in
                                                  observations if o["id"] in f["observation_ids"])))
    return ("direct" if direct else "strong"), f
