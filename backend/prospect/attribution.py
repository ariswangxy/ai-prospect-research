"""Who a quote is about and what kind of statement it is: does it establish the criterion? Rules, no model.

A quote can be verified on the company's own page and still not show the criterion. The usual misreads:
  - product:      what the company sells, described for its buyers ("Our platform automates your campaigns",
                  "Built for hourly teams"). It shows what its customers can do, not what it does itself.
  - customer:     a customer's practice, a testimonial, or who its customers are ("Trusted by 80% of the
                  Fortune 500", "Acme's marketing team lost a week…"). About other organisations.
  - educational:  a definition or guide ("B2B marketing focuses on selling to other companies").
  - planned:      something it means to do, or a recommendation ("We will launch…", "Use automation to…").
  - hiring:       a hiring notice or a candidate requirement.
Statements that can establish a criterion: its own operations ("We host 300 events a year"), technology
its own team runs, firmographics it states (headcount, address) and what kind of organisation it says it is.

judge() applies the result to one verified answer and only ever lowers it: a statement that doesn't
establish the criterion becomes unknown (kept as set aside, never negative evidence), and one that only
supports it becomes indirect. The model's own attribution, when given, can lower it further, never raise it.
Generic: no company, industry or seller words here (D-027).
"""

import re
from urllib.parse import urlparse

from prospect import job_text

# --- what a criterion asks about ----------------------------------------------------------------
# What the company sells, how, or to whom: here a product statement is the evidence ("Pay per task: $0.02",
# "the REST API and Python SDK", "for B2B SaaS teams").
_MARKET = re.compile(r"\b(?:b2b|b2c|d2c|business[- ]to[- ](?:business|consumer)|sellers?|sells|selling|vendors?|"
                     r"software (?:company|seller|vendor|provider)|saas|products?|product pages?|pricing|priced|"
                     r"prices?|charges?|billed|per (?:task|seat|user|run|token|month)|subscriptions?|plans? (?:page|from)|"
                     r"api|apis|sdks?|developer|docs|documentation|integrations?|features?|builds? (?:\w+[- ]){0,2}"
                     r"(?:agents?|software|apps?|products?|tools?|models?)|its (?:\w+ ){0,2}(?:agents?|products?|apps?|"
                     r"platform|software|robots?|models?|devices?))\b", re.I)
# A tool the company uses: "Uses a mid-market ERP", "Use of AI in marketing", "Technology adoption".
_TECHNOLOGY = re.compile(r"^(?:uses?|use of|using|runs on|adopt\w*)\b|\b(?:technology|tools?|software user|stack|"
                         r"erp)\b|\buse$", re.I)
_SIZE = re.compile(r"\b(?:size|sized|headcount|employee count|number of (?:employees|staff|people)|"
                   r"(?:many|\d[\d,]*\+?|or more|hundreds of|thousands of) (?:\w+ ){0,2}employees|mid[- ]market|"
                   r"enterprise[- ]size|smb|small business|large (?:company|organi[sz]ation|employer)|revenue|"
                   r"annual revenue|team size)\b", re.I)
_LOCATION = re.compile(r"\b(?:north america|europe|emea|apac|latam|region|regional|country|countries|located|"
                       r"presence|based in|operates in|headquarter\w*|footprint|nationwide|local)\b", re.I)
_TYPE = re.compile(r"\b(?:type|kind|category|sector|industry|vertical)\b|^\w+ or \w+(?: operations?)?$", re.I)
_HIRING = re.compile(r"\b(?:hiring|job openings?|openings|postings?|recruit\w*|hourly|workforce|workers|"
                     r"staff|staffing|shifts?|part[- ]time|seasonal|roles?|positions?|jobs?|careers?)\b", re.I)


def subject(criterion):
    """What a criterion is about: market (what the company sells, how, or to whom), technology (a tool it
    uses), size, location, type (what kind of organisation it is), hiring, or operations (the default:
    something it does or has itself)."""
    label = (getattr(criterion, "label", "") or "").strip()
    text = f"{label} {getattr(criterion, 'description', '')}"
    if _MARKET.search(text):
        return "market"
    if _TECHNOLOGY.search(label):
        return "technology"
    if _SIZE.search(text):
        return "size"
    if _LOCATION.search(text):
        return "location"
    if _TYPE.search(label):
        return "type"
    if _HIRING.search(text):
        return "hiring"
    return "operations"


# --- what a quote is ------------------------------------------------------------------------------
_EDU_PATH = re.compile(r"/(?:glossary|dictionary|definitions?|what-is|learn|academy|encyclopedia|wiki|"
                       r"guides?/what|terms?)(?:/|$|-)", re.I)
_DEFINITION = re.compile(r"^(?:the )?[a-z][\w-]*(?: [\w-]+){0,4} (?:refers to|focuses on|means|is defined as|"
                         r"(?:is|are) the (?:process|practice|act|art|study) of|(?:is|are) (?:a|an) (?:type|form|kind|"
                         r"method|strategy|way|term|set) of)\b", re.I)
# Testimonials and customer statements.
_TESTIMONIAL = re.compile(r"(?:^|\W)(?:i|my) (?:could|can|have|was|am|use|love|would|couldn't)\b|\bmy (?:job|team|company)\b|"
                          r"\bit(?:'s|’s| is) (?:making|helping|given|saved)\b (?:our|us)\b", re.I)
_CUSTOMERS = re.compile(
    r"\btrusted by\b|\brelied on by\b|\b(?:customers|clients) (?:include|includes|like|such as)\b|"
    r"\b(?:\d[\d,.]*\s*\+?|more than \d[\d,.]*|over \d[\d,.]*|thousands of|hundreds of|millions of)\s*%?\s*"
    r"(?:of )?(?:the )?(?:\w+ ){0,2}(?:companies|organi[sz]ations|businesses|brands|enterprises|customers|teams|users|"
    r"clients|retailers|operators)\b(?:[^.]{0,40}\b(?:trust|use|rely|run on|choose|love))?|"
    r"\b(?:top|leading|world's|world’s|largest|fastest-growing|best) (?:\w+ ){0,2}(?:companies|organi[sz]ations|"
    r"enterprises|brands|teams|businesses)\b[^.]{0,30}\b(?:rely|trust|use|run on|choose)\b|"
    r"\b(?:teams|companies|brands|organi[sz]ations|businesses|enterprises) (?:\w+ ){0,2}run on \w+|"
    r"\b(?:work|works|partner|partners) with (?:\w+ ){0,2}(?:brands|companies|clients|"
    r"customers|organi[sz]ations|businesses)\b|\bfrom (?:\w+[- ]){0,2}startups? to\b|"
    r"\b(?:startup|small business)(?:es)?, (?:a )?mid-?sized\b|\bfortune \d+|\bglobal \d{3,4}\b", re.I)
# The buyer's own things, addressed by a vendor: "your team", "your website", "your guests".
_YOUR_ORG = re.compile(r"\byour (?:own )?(?:team|teams|business|businesses|company|organi[sz]ation|brand|brands|"
                       r"website|site|store|guests|customers|clients|employees|staff|workforce|reps|"
                       r"marketing|sales|campaigns?|pipeline|data|apps?|apis|front ?line|managers|"
                       r"operations|tools|stack|cms|funnel|leads|revenue|ads?|content)\b"
                       r"|\b(?:ensures?|keeps?|helps?|lets?|makes?|gives?) your \w+", re.I)
_PRODUCT_SUBJECT = re.compile(
    r"\b(?:our|its|the) (?:\w+[- ]){0,2}(?:platform|software|app|application|solutions?|tools?|agents?|ai|models?|"
    r"technology|system|systems|units?|machines?|devices?|api|integrations?|workspace|suite|products?|engine|"
    r"assistant|copilot|dashboard)s?\b|"
    r"\b(?:platform|software|app|solution|tool|agents?) (?:that|which|to|for|helps|lets|enables|automates|gives|"
    r"powers|connects)\b", re.I)
_VENDOR_OBJECT = re.compile(r"\b(?:deliver|provide|offer|build|sell|bring|power|develop|replace)s?\b(?: [\w,-]+){0,6} "
                            r"(?:solutions?|software|platforms?|automation|tools?|technology|systems?|apps?|agents?|"
                            r"products?|machines?|units?|devices?)\b", re.I)
_FOR_MARKET = re.compile(r"\b(?:built|designed|made|purpose-built) for\b|\bfor (?:\w+[- ]){0,3}(?:teams|businesses|"
                         r"companies|organi[sz]ations|brands|marketers|leaders|enterprises|operators|managers)\b|"
                         r"\b(?:helps|helping|enables|enabling|empowers|empowering|lets|allows|allowing) (?:\w+ ){0,2}"
                         r"(?:you|teams|businesses|companies|"
                         r"organi[sz]ations|brands|marketers|reps|managers|customers|operators|leaders)\b|"
                         r"\bso (?:that )?(?:you|your|teams)\b|\byou can\b", re.I)
_DEPLOYED = re.compile(r"\b(?:installed|deployed|placed|in use|runs|operating) (?:in|at|across) (?:\w+, ){1,}|"
                       r"\b(?:installed|deployed|placed) (?:in|at)\b|\bruns in (?:\w+, ){1,}", re.I)
# A product named as the actor: "AI helps turn plans into action", "Acme's agent works alongside each team",
# features "built into" it, "built-in templates", or work "brought into one workspace".
_PRODUCT_ACTOR = re.compile(
    r"^(?:[\w-]+ ){0,2}(?:ai|agents?|automation|copilot)\b(?: [\w-]+)? (?:helps|turns|lets|automates|executes|works|runs|"
    r"builds|acts|gives|handles|makes)\b|['’]s (?:ai|agents?|platform|app|software|copilot|assistant)\b|"
    r"\b(?:tools?|features?|capabilit\w+) (?:built|included) (?:\w+ )?into\b|\bbuilt-in\b|\bcustomi[sz]able\b|"
    r"\bout of the box\b|\b(?:brings|unifies|combines|connects)\b[^.]{0,160}\binto (?:one|a single)\b|"
    r"(?:^|\s)#1 [^.]{0,40}\b(?:platform|software|app|solution)\b", re.I)
# A buyer-facing imperative opening a sentence ("Automate your…", "Orchestrate customer experiences…").
_VENDOR_IMPERATIVE = re.compile(
    r"^(?:build|save|orchestrate|unify|put|streamline|automate|enhance|empower|get|hire|elevate|leverage|create|"
    r"share|sell|surface|simplify|embrace|track|centralize|analy[sz]e|tailor|engage|boost|capture|transform|"
    r"optimi[sz]e|personali[sz]e|connect|increase|reduce|eliminate|accelerate|scale your|grow your|manage your|"
    r"run your|power your|turn|deliver relevant|drive|integrate|replace|align|run|plan|analy[sz]e)\b", re.I)
_PLAN_VERB = r"(?:launch|open|build|start|introduce|expand|add|grow|hire|offer|roll out|enter|move|adopt|create|develop)"
_PLANNED = re.compile(rf"\b(?:will {_PLAN_VERB}|(?:plans?|planning|aims?|intends?) to {_PLAN_VERB}|is going to|"
                      r"coming soon|to be launched|upcoming launch)\b", re.I)
_RECOMMEND = re.compile(r"^(?:use|adopt|consider|invest in|implement|leverage|focus on|explore)\b", re.I)
_HIRING_NOTICE = re.compile(r"\b(?:we(?:'re| are) hiring|now hiring|apply (?:now|for|today)|open positions|"
                            r"job openings|join (?:our|the) (?:team|crew)|careers? page|positions (?:with|at|available))\b",
                            re.I)
_FIRMOGRAPHIC = re.compile(r"\b\d[\d,.]*\+?\s*(?:[a-z-]+ )?(?:employees|people|team members|staff|associates|colleagues|"
                           r"crew members|scientists|engineers|workers|nurses|physicians|advisors|advisers|agents)\b|"
                           r"\b(?:thousands|hundreds|dozens) (?:of (?:\w+ )?)?(?:employees|people|staff|work|workers)\b|"
                           r"\b(?:headquartered|based) in\b|\b\d{5}(?:-\d{4})?\b|\b\d+ [a-z]+ (?:street|st|avenue|ave|road|rd|"
                           r"way|blvd|boulevard)\b|\b(?:largest|second-largest|third-largest|fourth-largest|"
                           r"fifth-largest)\b[^.]{0,60}\b(?:company|companies|group|employer)\b|"
                           r"\b(?:\d[\d,]*\+?|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|dozens of|"
                           r"hundreds of)\s+(?:[\w&'’-]+ ){0,3}(?:branches|locations|offices|stores|sites|outlets|plants|"
                           r"facilities|properties|campuses)\b", re.I)
_OWN_TECH = re.compile(r"\bwe (?:use|run on|rely on|built (?:\w+ ){0,2}on)\b|\bour (?:team|teams|stack) (?:uses|runs)\b", re.I)
_OWN_OPERATION = re.compile(r"\b(?:we|our team|our teams|our staff)\b|\bour (?:\w+ ){0,2}(?:locations?|stores?|"
                            r"sites?|facilit\w+|offices?|events?|programs?|crews?|rooms?|spaces?|properties|guests|"
                            r"members|premises)\b", re.I)
_OPERATES = re.compile(r"\b(?:operates|operated|hosts|hosted|hosting|attracts|welcomes|welcomed|seats|employs|"
                       r"serves|serving|staffs|runs|manages|oversees)\b", re.I)


def _names(company, domain):
    stem = (domain or "").lower().split(".")[0]
    names = {stem} if len(stem) >= 3 else set()
    for word in re.findall(r"[a-z0-9][\w&-]+", (company or "").lower()):
        if len(word) >= 4:
            names.add(word)
    return names


def _mentions(text, names):
    letters = re.sub(r"[^a-z0-9 ]", "", text.lower())
    squashed = letters.replace(" ", "")
    return any(n and (n in squashed or re.search(rf"\b{re.escape(n)}\b", letters)) for n in names)


def _other_org_possessive(quote, names):
    """A sentence about another organisation's own team or practice: "Acme's paid marketing teams…"."""
    m = re.match(r"^([A-Z][\w&.-]+(?: [A-Z][\w&.-]+){0,2})['’]s (?:\w+ ){0,2}(?:team|teams|marketing|sales|staff|"
                 r"employees|operations|organi[sz]ation|org|reps|people|leaders?|head|ceo|cmo|cro|department)\b",
                 quote.strip())
    return bool(m) and not _mentions(m.group(1), names)


def _title_like(q):
    """A page title, heading or tagline: short, no figures (a count in brackets aside), and set out as a title
    (separators, or most words capitalised)."""
    words = q.split()
    if not words or len(words) > 12 or re.search(r"\d", re.sub(r"\(\d+\)", "", q)):
        return False
    if re.search(r"\s[-–|:]\s|\s\|\s", q):
        return True
    alpha = [w for w in words if w[:1].isalpha()]
    lower = [w for w in alpha if w[:1].islower() and len(w.strip(".,;")) >= 4]
    return len(alpha) >= 3 and not lower


def _vendor_sentence(quote):
    """Any sentence or line of the quote opening with a buyer-facing imperative."""
    return any(_VENDOR_IMPERATIVE.match(part.strip()) for part in re.split(r"(?<=[.!?])\s+|\n+", quote) if part.strip())


def _is_job_page(url):
    return bool(url and re.search(r"/(?:careers?|jobs?|positions?|openings?)(?:/|$)|^https?://(?:jobs|careers|boards?|apply)\.", url, re.I))


def classify(quote, source_url="", company="", domain=""):
    """{"statement", "actor", "why"} for one verified quote. statement: educational, testimonial (a
    customer's words or practice), customer (who its customers are), product (a vendor's pitch for its
    buyers), offering (a capability it offers), planned, hiring, technology, firmographic, operation,
    identity or unclear. actor: general, customer, the company's product, the company, or unclear."""
    raw = quote or ""
    q = re.sub(r"\s+", " ", raw).strip()
    path = urlparse(source_url or "").path or "/"
    names = _names(company, domain or urlparse(source_url or "").hostname or "")
    own = _mentions(q, names) or bool(re.search(r"\b(?:we|our|us)\b", q, re.I))
    if _EDU_PATH.search(path) or (_DEFINITION.match(q) and not own and not _YOUR_ORG.search(q)):
        return {"statement": "educational", "actor": "general", "why": "general content, not about this company"}
    said = re.match(r"^(?:\w+ ){1,3}(?:has|have|helped|helps|made|makes|lets|let|gave|gives|transformed|changed)\b"
                    r"[^.]{0,60}\b(?:our|us)\b", q, re.I)
    if _TESTIMONIAL.search(q) or _other_org_possessive(q, names) or (said and _mentions(said.group(0), names)):
        return {"statement": "testimonial", "actor": "customer", "why": "a customer's own words or practice"}
    if _OWN_TECH.search(q):
        return {"statement": "technology", "actor": "company", "why": "technology its own team runs"}
    if _CUSTOMERS.search(q):
        return {"statement": "customer", "actor": "customer", "why": "about who its customers are"}
    if (_YOUR_ORG.search(q) or _VENDOR_OBJECT.search(q) or _FOR_MARKET.search(q) or _DEPLOYED.search(q)
            or _PRODUCT_ACTOR.search(q) or _vendor_sentence(raw)):
        return {"statement": "product", "actor": "product", "why": "describes what it sells, for its buyers"}
    if _PRODUCT_SUBJECT.search(q):
        return {"statement": "offering", "actor": "company", "why": "what it offers"}
    # The job-posting plan rules ("establish", "set up", "plan to") read website copy as plans: postings only.
    if _PLANNED.search(q) or (_is_job_page(source_url) and job_text._PLANNED.search(q)):
        return {"statement": "planned", "actor": "company", "why": "a plan, not current practice"}
    if _HIRING_NOTICE.search(q) or job_text.classify("duty", q) == "skill_requirement":
        return {"statement": "hiring", "actor": "company", "why": "a hiring notice or requirement"}
    if _FIRMOGRAPHIC.search(q):
        return {"statement": "firmographic", "actor": "company", "why": "its size or location"}
    if _OWN_OPERATION.search(q) or (_mentions(q, names) and _OPERATES.search(q)):
        return {"statement": "operation", "actor": "company", "why": "its own operations"}
    if _title_like(q):
        return {"statement": "identity", "actor": "company", "why": "a title or tagline"}
    return {"statement": "unclear", "actor": "unclear", "why": ""}


# The model's own attribution (optional fields of its answer), mapped onto the same statements.
MODEL_KINDS = {"own_operations": "operation", "product_or_service": "product", "customers": "customer",
               "general_content": "educational", "hiring": "hiring", "planned": "planned",
               "technology_in_use": "technology", "identity": "identity"}

LOWERING = ("product", "customer", "educational", "planned", "hiring")
NOTES = {
    "educational": "Set aside: general content, not a statement about this company",
    "customer": "Set aside: about its customers, not the company itself",
    "product": "Set aside: describes what it sells, not what it does itself",
    "planned": "Set aside: a plan or recommendation, not current practice",
    "hiring": "Set aside: a hiring requirement, not its current practice",
}
CAPPED = {
    "customer": "Counted as implied only: its customers suggest it, the company doesn't state it",
    "size": "Counted as implied only: size needs the company's own figures",
    "hiring": "Counted as implied only: a hiring notice",
    "identity": "Counted as implied only: a title or tagline, not a statement",
    "offering": "Counted as implied only: what it offers, not a tool its own team is said to use",
    "market": "Counted as implied only: the quote doesn't name the market the criterion asks for",
}

_MARKET_WORDS = [(re.compile(r"\bb2b\b|business[- ]to[- ]business", re.I),
                  re.compile(r"\bb2b\b|business[- ]to[- ]business|\bbusinesses\b|\bother companies\b", re.I)),
                 (re.compile(r"\bb2c\b|\bd2c\b|business[- ]to[- ]consumer", re.I),
                  re.compile(r"\bb2c\b|\bd2c\b|business[- ]to[- ]consumer|\bconsumers\b|\bshoppers\b", re.I))]


def _names_market(quote, criterion):
    """For a criterion about whom the company sells to: does the quote name that market in plain words?
    A criterion that names no market (only "seller", "vendor") needs no more than the statement."""
    text = f"{getattr(criterion, 'label', '')} {getattr(criterion, 'description', '')}"
    asked = [said for ask, said in _MARKET_WORDS if ask.search(text)]
    return not asked or any(said.search(quote or "") for said in asked)


def judge(answer, criterion, company="", domain="", model_kind=None):
    """(strength, note, attribution) for a verified confirmed answer: the strength it may keep ("direct",
    "indirect", or None when the statement doesn't establish the criterion: unknown), a note for a change,
    and the attribution kept with the answer. It never raises the model's strength."""
    got = classify(answer.get("quote"), answer.get("source_url"), company, domain)
    kind = subj = subject(criterion)
    statement = got["statement"]
    model_statement = MODEL_KINDS.get(model_kind or "")
    # The model can only make it stricter: its attribution counts when the rules saw nothing worse.
    if model_statement in LOWERING and statement in ("operation", "offering", "identity", "unclear"):
        statement, got = model_statement, {**got, "statement": model_statement, "why": "the model's attribution"}
    attribution = {**got, "criterion_about": subj}
    strength = answer.get("strength") or "indirect"
    if statement == "product":
        if kind != "market":
            return None, NOTES["product"], attribution
        if strength == "direct" and not _names_market(answer.get("quote"), criterion):
            return "indirect", CAPPED["market"], attribution
        return strength, None, attribution  # what it sells is the evidence here
    if statement == "testimonial":
        return None, NOTES["customer"], attribution
    if statement == "customer":
        if kind == "technology":
            return None, NOTES["customer"], attribution  # its customers' tools are not its own
        return "indirect", CAPPED["customer"] if strength == "direct" else None, attribution
    if statement in ("educational", "planned"):
        return None, NOTES[statement], attribution
    if statement == "hiring" and kind not in ("hiring", "operations", "location"):
        return None, NOTES["hiring"], attribution
    if statement == "offering" and kind == "technology" and strength == "direct":
        return "indirect", CAPPED["offering"], attribution
    if statement == "identity" and kind not in ("type", "hiring", "technology") and strength == "direct":
        return "indirect", CAPPED["identity"], attribution
    if kind == "market" and strength == "direct" and not _names_market(answer.get("quote"), criterion):
        return "indirect", CAPPED["market"], attribution
    if kind == "size" and statement != "firmographic" and strength == "direct":
        return "indirect", CAPPED["size"], attribution
    return strength, None, attribution
