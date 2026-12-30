"""What a job description says about the company itself (D-024). Rules, no model.

A posting mixes five kinds of statement, and only two of them describe the company as it is:
  - existing_practice:     work the company does now ("Our growth team brings buyers in through paid
                           media, search and the website"; "We host monthly webinars").
  - adopted_technology:    a tool or kind of tool the company's own team runs now ("Own our
                           marketing automation"; "Administer our HubSpot instance").
  - planned_capability:    something it means to build or start ("Build our webinar program from
                           scratch"; "Launch our first field events").
  - skill_requirement:     what a candidate should know ("3+ years with Marketo"; "Experience running
                           paid social"). Says nothing about the company's own stack or practice.
  - product_capability:    what the company sells or whom it sells to ("Our platform helps teams ...";
                           "brings us to a new buyer"). Never evidence of its own operations, and a
                           shared buyer persona is never evidence of competition.
Anything else is "unclear" and is never evidence.

Only existing_practice and adopted_technology can answer a criterion, and only from a posting on
the company's own job board or careers page (a first-party source). Generic: no company, industry
or seller words here; tool names come from the technology catalogue.
"""

import re

from prospect import technology

# Section headings that change what the lines under them are.
_SKILL_HEAD = re.compile(r"^(?:requirements?|qualifications?|minimum qualifications|preferred qualifications|"
                         r"what you(?:'| a)?(?:ll)? (?:bring|need|have)|who you are|about you|you have|you might be|"
                         r"skills|experience|nice to have|bonus points|must[- ]haves?|ideal candidate|"
                         r"what we(?:'| a)re looking for|we(?:'| a)re looking for|what makes you)\b", re.I)
_DUTY_HEAD = re.compile(r"^(?:responsibilities|what you(?:'| wi)?(?:ll)? do|the role|about the role|in this role|"
                        r"your impact|what you(?:'| wi)?(?:ll)? own|day[- ]to[- ]day|key responsibilities|the job)\b", re.I)
_COMPANY_HEAD = re.compile(r"^(?:about (?:us|the company|the team)|who we are|our (?:company|team|mission|story)|"
                           r"why join|benefits|perks|what we offer)\b", re.I)

_SKILL_LINE = re.compile(r"^(?:\d+\+?\s*(?:years?|yrs)|experience (?:with|in|using|running|managing|building)|"
                         r"(?:deep |strong |proven |hands-on |demonstrated )?(?:experience|expertise|familiarity|"
                         r"proficiency|knowledge|understanding|background|track record) (?:with|in|of|using|running)|"
                         r"familiar(?:ity)? with|proficien\w+ (?:in|with)|you(?:'ve| have) (?:\w+ ){0,3}"
                         r"(?:experience|worked|used|run|managed|built)|comfortable (?:with|using)|bachelor|degree|"
                         r"certifi\w+|ability to|able to|excellent|strong)\b", re.I)
_PLANNED = re.compile(r"\b(?:build(?:ing)? (?:out|up|from|our|the|a|an)|launch(?:ing)? (?:our|the|a|an|new)|establish|"
                      r"stand(?:ing)? up|set(?:ting)? up|introduc\w+|from (?:the ground up|scratch|zero)|0\s?(?:to|->|→)\s?1|"
                      r"first[- ](?:ever|of its kind)|our first|will (?:build|launch|create|start)|plan(?:s|ning)? to|"
                      r"roadmap|in the future|new (?:team|function|program|channel|motion|capabilit\w+|initiative|"
                      r"product line|practice|market)|help us (?:build|launch|start|create|scale up)|creat\w+ (?:our|the|a) "
                      r"(?:first|new)|design and (?:build|launch))\b", re.I)
_PRODUCT = re.compile(r"\b(?:our (?:platform|product|products|solution|solutions|software|app|apps|tool|agents?|"
                      r"technology) (?:helps|enables|lets|gives|powers|is|are|allows|makes|automates|delivers)|"
                      r"(?:customers|clients|users|buyers) (?:use|rely|can|love)|"
                      r"(?:helps|enables|empowers) (?:companies|teams|businesses|organi[sz]ations|customers|brands|sellers|"
                      r"marketers|leaders)|(?:is|as) (?:the|a|an) (?:leading |fastest-growing |ai-native |ai )?"
                      r"(?:\w+ ){0,3}(?:platform|provider|company|solution|marketplace)\b|"
                      r"(?:a |to )new (?:buyers?|markets?|segments?|audiences?|personas?))", re.I)
# A sentence about the candidate, not the company ("We want someone who ...", "You are ...").
_CANDIDATE = re.compile(r"\b(?:we(?:'re| are)? (?:want|looking for|seeking|need|hiring)|you(?:'re| are)\b|"
                        r"the ideal|candidates?\b|someone who|a person who|thrive[sd]? in)", re.I)
_COMPANY_SUBJECT = re.compile(r"^(?:at \w+[, ]+)?(?:we|our (?:\w+ ){0,3}(?:team|teams|org|organi[sz]ation|function|"
                              r"department|group|engine|programs?|motion))\b", re.I)
_PRESENT = re.compile(r"\b(?:run|runs|host|hosts|use|uses|bring|brings|drive|drives|operate|operates|manage|manages|"
                      r"own|owns|support|supports|serve|serves|produce|produces|send|sends|staff|staffs|employ|employs|"
                      r"work|works|rely|relies|invest|invests|power|powers|reach|reaches|generate|generates|"
                      r"is|are|has|have)\b", re.I)
# Duties that presuppose the thing exists already: improving, scaling or running "our" X.
_EXISTING_DUTY = re.compile(r"^(?:scale|optimi[sz]e|maintain|improve|grow|expand|run|own|manage|administer|"
                            r"operate|lead|oversee|support|partner with|work with|report on|analy[sz]e)\b.*\bour\b"
                            r"|^(?:scale|optimi[sz]e|maintain|improve|expand|administer)\b", re.I)
_OWN_TOOL = re.compile(r"\b(?:own|administer|manage|maintain|run|operate|configure|optimi[sz]e|"
                       r"use|uses|using|in|within|across|on)\b(?:\s+\w+){0,3}\s+$", re.I)

# Channels and activities a stated practice can name.
CHANNELS = [
    ("paid_media", r"paid (?:media|search|social|ads?|acquisition)|ppc|sem\b|display ads?|programmatic"),
    ("search", r"\bsearch\b|\bseo\b"),
    ("website", r"\b(?:the |our )?website\b|web traffic"),
    ("email", r"\bemail\b|newsletters?|nurture"),
    ("events", r"\bevents?\b|conferences?|trade ?shows?|field programs?|in-person"),
    ("webinars", r"webinars?|virtual events?|workshops?"),
    ("direct_mail", r"direct mail|gifting"),
    ("social", r"\bsocial\b|linkedin|instagram|tiktok"),
    ("content", r"\bcontent\b|guides?|research reports?|ebooks?|podcasts?"),
    ("account_based", r"\babm\b|account[- ]based|target accounts?"),
    ("outbound", r"\boutbound\b"),
    ("partners", r"partner programs?|affiliates?|co-marketing|syndication|review sites?"),
]
_CHANNEL_RE = [(c, re.compile(rf"(?:{p})", re.I)) for c, p in CHANNELS]


def _tool_patterns():
    """(category, tool or None, pattern, strict). A category label and a distinctive tool name match in any
    case. A tool name that is also an ordinary word is strict: it must be written as the name (see named)."""
    ordinary, excluded = technology.text_names()
    out = []
    for key, cat in technology.categories_full().items():
        label = cat["label"].split(" and ")[0]
        out.append((key, None, re.compile(rf"\b{re.escape(label)}\b", re.I), False))
        for tool in cat["tools"]:
            for name in [n.strip() for n in tool.split(" / ")]:
                if name in excluded:
                    continue
                strict = name in ordinary
                out.append((key, tool, re.compile(rf"(?<![\w-]){re.escape(name)}(?![\w-])", 0 if strict else re.I),
                            strict))
    return out


_PREV_WORD = re.compile(r"([A-Za-z][\w'’-]*)\s+$")
_NEXT_WORD = re.compile(r"^\s+([A-Za-z][\w'’-]*)")


def named(sentence, m):
    """Does this case-sensitive match of a tool name that is also an ordinary word name the tool? Only
    written as the name, never as the first word of a sentence or clause ("Qualified candidates ...",
    "Growth: Qualified pipeline"), and never inside a run of capitalised words ("Segment Routing", "the
    Manufacturing Segment", "Deputy Manager"). An all-capitals word next to it (an acronym: "Greenhouse
    ATS") and the sentence's own first word before it ("Leverage Greenhouse to ...") don't count as a run."""
    before, after = sentence[:m.start()], sentence[m.end():]
    if not before.strip() or before.rstrip()[-1:] in ":–—":
        return False
    prev = _PREV_WORD.search(before)
    if prev and prev.group(1)[:1].isupper() and before[:prev.start(1)].strip():
        return False
    nxt = _NEXT_WORD.match(after)
    if nxt and nxt.group(1)[:1].isupper() and not nxt.group(1).isupper():
        return False
    return True


def sentences(text):
    """(section, sentence) pairs. Bullets and lines are kept as sentences; headings set the section."""
    section, out = "duty", []
    for raw in re.split(r"\n+|(?<=[.!?])\s+(?=[A-Z])|\s+[•·▪◦‣]\s+", text or ""):
        line = raw.strip(" -*•·\t")
        if not line:
            continue
        head = line.rstrip(":").strip()
        if len(head) <= 60 and (line.endswith(":") or len(head.split()) <= 6):
            for name, pattern in (("skill", _SKILL_HEAD), ("duty", _DUTY_HEAD), ("company", _COMPANY_HEAD)):
                if pattern.match(head):
                    section = name
                    break
            else:
                if line.endswith(":"):
                    continue
            if line.endswith(":") or len(head.split()) <= 3:
                continue
        if 4 <= len(line.split()) <= 70:
            out.append((section, line))
    return out


def classify(section, sentence):
    """One of: existing_practice, adopted_technology (via tools()), planned_capability,
    skill_requirement, product_capability, unclear."""
    s = sentence.strip()
    if section == "skill" or _SKILL_LINE.match(s) or _CANDIDATE.search(s):
        return "skill_requirement"
    if _PRODUCT.search(s):
        return "product_capability"
    if _PLANNED.search(s):
        return "planned_capability"
    if _COMPANY_SUBJECT.match(s) and _PRESENT.search(s):
        return "existing_practice"
    if section == "duty" and _EXISTING_DUTY.match(s):
        return "existing_practice"
    return "unclear"


def channels(sentence):
    return [c for c, pattern in _CHANNEL_RE if pattern.search(sentence)]


def tools(sentence, cls):
    """Technology the sentence names: [(category, tool or None, level)]. A tool name that is also an ordinary
    word counts only when written as the name ("qualified meetings" or "minimize drift" name no tool). A tool is
    adopted only in a
    sentence about the company's existing work whose verb puts the company's team on it; otherwise it is
    "mentioned" (a skill, a product integration or a plan never counts as adoption)."""
    out = []
    for key, tool, pattern, strict in _TOOLS():
        m = next((x for x in pattern.finditer(sentence) if not strict or named(sentence, x)), None)
        if not m:
            continue
        adopted = cls == "existing_practice" and (_OWN_TOOL.search(sentence[:m.start()]) or
                                                  re.search(r"\bour\b", sentence[:m.start()], re.I))
        out.append((key, tool, "adopted" if adopted else "mentioned"))
    seen, uniq = set(), []
    for key, tool, level in out:
        if (key, tool) not in seen:
            seen.add((key, tool))
            uniq.append((key, tool, level))
    return uniq


_CACHE = {}


def _TOOLS():
    if "tools" not in _CACHE:
        _CACHE["tools"] = _tool_patterns()
    return _CACHE["tools"]


def statements(text):
    """Every sentence of a description that names a channel, an activity or a tool, with its class:
    [{"class", "section", "quote", "channels", "tools"}]."""
    out = []
    for section, s in sentences(text):
        chans = channels(s)
        cls = classify(section, s)
        tl = tools(s, cls)
        if chans or tl:
            out.append({"class": cls, "section": section, "quote": s, "channels": chans,
                        "tools": [{"category": k, "tool": t, "level": lv} for k, t, lv in tl]})
    return out
