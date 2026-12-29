"""The real FastAPI backend with OpenAI and the web faked, for offline UI tests.

    cd backend && .venv/bin/python ../e2e/mock_backend.py [port]     (default 8010)
    MOCK_HUNTER=1 ...                 also the owner-only Hunter lookup (manual and automatic), with Hunter faked

Everything runs for real (api.py, the agent loop, policy, tools, discovery checks, the
research pipeline, scoring, the store) except two things:
  - OpenAI: a deterministic stand-in. The "agent" picks tool calls from the request
    with a small script; the tools' own calls (search, extraction) return canned data.
  - Websites: a handful of fake sites served from memory (no network).
Calls are slowed a little so streaming progress and the table filling up are visible.
Costs it reports are computed from fake token counts: nothing is spent.

Requests the fake agent understands (any wording around them):
  "I work at <Name>"            research the seller, target, discover, research, reply
  "... instead"                 new target (clinics), discover, research, reply
  "Search <segment>"            discover and research that saved segment, with its criteria
  "Find more <segment>"         another discovery for the segment in use (companies found are skipped)
  "yes" to an offer             what the app's note says was accepted ("Search outpatient clinics")
  "Websites: a.com, b.com"      research those websites
  "... credits ..."             like "I work at", then OpenAI refuses for lack of credits
  "Find their CTOs" / "... contacts ..."
                                find_contacts (CTO when named, else the recommended buyer roles);
                                "... guess ..." makes the reply invent an address, which the
                                backend must remove
  anything else                 a question back

Team pages: Alpha Wealth lists a CEO (email published on the team page, LinkedIn on her
profile), a CTO (no email anywhere) and an office manager; Beta Advisors lists a managing
partner whose email and LinkedIn are on her profile page; the others list no team.
"""

import json
import os
import re
import sys
import tempfile
import time
from functools import partial
from pathlib import Path
from types import SimpleNamespace

BACKEND = Path(__file__).resolve().parent.parent / "backend"
sys.path.insert(0, str(BACKEND))
os.environ["DB_PATH"] = os.path.join(tempfile.mkdtemp(), "mock.db")
os.environ["DATABASE_URL"] = ""
os.environ["POSTGRES_URL"] = ""
os.environ["OPENAI_API_KEY"] = "offline-mock-not-a-key"  # live mode on; nothing is ever sent to OpenAI
os.environ.pop("LIVE_ACCESS_CODE", None)
# Paid data providers: never a real key here (config loads backend/.env). Fakes stand in for them below.
os.environ["THEIRSTACK_API_KEY"] = ""
os.environ["TAVILY_API_KEY"] = ""

import uvicorn  # noqa: E402

import api  # noqa: E402
from prospect import config, research_agent  # noqa: E402
from prospect.discovery import _Candidate, _Candidates  # noqa: E402
from prospect.enrichment import CompanyResearch, CriterionAnswer, Evidence, FollowUpResearch  # noqa: E402
from prospect.scraper import PoliteFetcher, scrape_company  # noqa: E402
from prospect.toolkit import ToolContext  # noqa: E402
from tests import sellers  # noqa: E402
from tests.fakes import FakeSession  # noqa: E402

config.DELAY_BETWEEN_REQUESTS = 0
SLOW = float(os.getenv("MOCK_DELAY", "0.6"))  # seconds per fake model call


def _sentence(body):
    """The quote a fake model gives: the page's first real sentence (a title alone is no statement, D-027)."""
    own = body.split("### SOURCE:")[0]  # the cited page's own text, so the quote verifies there
    parts = [x.strip() for x in re.split(r"(?<=\.)\s+|\n", own.strip()) if x.strip()]
    return next((x for x in parts if x.endswith(".") or len(x.split()) >= 6), parts[0] if parts else "")[:120]


def site(name, text, extra=""):
    filler = " ".join([text] * 6)
    return f"<title>{name}</title><h1>{name}</h1><p>{filler}</p>{extra}"


TEAM_LINK = "<a href='/team'>Our team</a>"


SITES = {
    "https://northwind.ai": site("Northwind", "Northwind builds scheduling software for clinics and wealth managers."),
    "https://alpha-wealth.com": site("Alpha Wealth", "Alpha Wealth is an independent advisory firm serving families.",
                                     TEAM_LINK),
    "https://alpha-wealth.com/team": (
        "<div class='card'><h3>Ana Ruiz</h3><p>Chief Executive Officer</p>"
        "<a href='mailto:ana.ruiz@alpha-wealth.com'>Email</a><a href='/team/ana-ruiz'>Profile</a></div>"
        "<div class='card'><h3>Tom Park</h3><p>Chief Technology Officer</p></div>"
        "<div class='card'><h3>Lee Chan</h3><p>Office Manager</p></div>"),
    "https://alpha-wealth.com/team/ana-ruiz": (
        "<h1>Ana Ruiz</h1><p>Ana Ruiz founded Alpha Wealth after twenty years in family wealth planning.</p>"
        "<a href='https://www.linkedin.com/in/ana-ruiz-example'>LinkedIn</a>"),
    "https://beta-advisors.com": site("Beta Advisors", "Beta Advisors is an independent advisory firm for business owners.",
                                      TEAM_LINK),
    "https://beta-advisors.com/team": (
        "<div class='card'><h3>Maya Patel</h3><p>Managing Partner</p><a href='/team/maya-patel'>Profile</a></div>"),
    "https://beta-advisors.com/team/maya-patel": (
        "<h1>Maya Patel</h1><p>Maya Patel leads Beta Advisors and its work with business owners.</p>"
        "<a href='mailto:maya.patel@beta-advisors.com'>maya.patel@beta-advisors.com</a>"
        "<a href='https://www.linkedin.com/in/maya-patel-example'>LinkedIn</a>"),
    # Gamma's first pass misses "Serves families" (FakeTools): the follow-up finds it on its 4th-best page,
    # so the table shows Gamma's preliminary score while that page is read.
    "https://gamma-capital.com": site("Gamma Capital", "Gamma Capital manages client portfolios.",
                                      "<a href='/about'>About our independent advisory firm</a>"
                                      "<a href='/owners'>Business owners we serve</a><a href='/planning'>Wealth planning</a>"
                                      "<a href='/owners/families'>Families we serve</a>"),
    "https://gamma-capital.com/about": "<p>Gamma Capital is an independent advisory firm.</p>",
    "https://gamma-capital.com/owners": "<p>We work with business owners.</p>",
    "https://gamma-capital.com/planning": "<p>We offer wealth planning.</p>",
    "https://gamma-capital.com/owners/families": "<p>Gamma Capital serves families across three generations.</p>",
    "https://pine-clinic.com": site("Pine Clinic", "Pine Clinic is a family clinic with online booking."),
    "https://oak-health.com": site("Oak Health", "Oak Health runs three outpatient clinics."),
    "https://acme.com": site("Acme Dental", "Acme Dental is a dental clinic that books appointments by phone."),
    "https://zen-spa.com": site("Zen Spa", "Zen Spa offers massages."),
    # Not linked from its homepage: only "Research deeper" finds it, through the (fake) web search.
    "https://zen-spa.com/careers": "<h1>Careers</h1><p>Front desk associate, part-time: $18 per hour plus tips.</p>",
}


SITES.update(sellers.pages())  # StepFun, Instawork, Wealth.com, Artly AI and their (invented) prospects
SESSION = FakeSession(SITES)  # unknown pages (and robots.txt) are 404s
fetchers = partial(PoliteFetcher, session=SESSION, url_check=lambda u: None)
scrape = partial(scrape_company, session=SESSION, url_check=lambda u: None)


class QuotaError(Exception):
    code = "insufficient_quota"  # what OpenAI sends when the account has no credits


def usage(i=1500, o=150):
    return SimpleNamespace(input_tokens=i, output_tokens=o)


def call(name, args, n):
    return SimpleNamespace(type="function_call", name=name, call_id=f"{name}-{n}-{time.time_ns()}",
                           arguments=json.dumps(args))


CRITERIA = {
    "advisory": [{"label": "Independent advisory firm", "description": "Says it is an independent advisory firm",
                  "weight": 40, "required": True, "basis": "fit"},
                 {"label": "Serves families", "description": "Serves families or business owners", "weight": 40,
                  "required": False, "basis": "need"},
                 {"label": "Wealth planning", "description": "Offers wealth planning", "weight": 20,
                  "required": False, "basis": "need"}],
    "clinics": [{"label": "Runs clinics", "description": "Operates one or more clinics", "weight": 40,
                 "required": True, "basis": "fit"},
                {"label": "Online booking", "description": "Mentions online booking", "weight": 40,
                 "required": False, "basis": "need"},
                {"label": "Accepts insurance", "description": "Accepts insurance", "weight": 20,
                 "required": False, "basis": "fit"}],
}


def segment(kind):
    name = "advisory practices for business owners" if kind == "advisory" else "outpatient clinics"
    return {"segment": name, "offering": None, "need": None, "exclude": None,
            "why": "they schedule many client meetings", "criteria": CRITERIA[kind],
            "buyer_roles": ["CEO", "Managing Partner"] if kind == "advisory" else ["Practice Manager", "Medical Director"]}


def target(kind, seller, others=()):
    """set_target's arguments: one segment, or with a seller, others it could also sell to."""
    first = segment(kind)
    if others:
        first["offering"] = "Scheduling software"
    rest = [{**segment(k), "offering": offering, "need": need} for k, offering, need in others]
    return {"seller": seller, **first, "location": None, "other_segments": rest,
            "assumptions": ["Location anywhere", "Up to 3 companies"]}


CONTACTS = re.compile(r"\b(find|get|show)\b.*\b(contacts?|ctos?|ceos?|people|decision.makers)\b", re.I)


class FakeAgent:
    """The research agent's model: plans from the request, one tool per call."""

    def create(self, **kw):
        time.sleep(SLOW)
        items = kw["input"]
        last_user = max(i for i, m in enumerate(items) if isinstance(m, dict) and m.get("role") == "user")
        text = items[last_user]["content"]
        # A short reply ("yes") that accepted the app's offer: the server says what it accepted.
        accepted = next((m["content"] for m in items[last_user:] if isinstance(m, dict) and m.get("role") == "developer"
                         and "as if they had written it: " in m.get("content", "")), None)
        if accepted:
            text = accepted.split("as if they had written it: ", 1)[1]
        outputs = [json.loads(m["output"]) for m in items[last_user:] if isinstance(m, dict)
                   and m.get("type") == "function_call_output"]
        n = len(outputs)
        seller = re.search(r"\bI work at ([A-Z]\w+)", text)
        # A first message that is only a company's website or name: the server says it is the seller.
        note = next((m["content"] for m in items if isinstance(m, dict) and m.get("role") == "developer"
                     and "the company they sell for" in m.get("content", "")), "")
        only = re.search(r"the website ([a-z0-9-]+)\.[a-z.]+:|the name “(\w+)", note)
        if only and not seller:
            seller = re.search(r"(\w+)", (only.group(1) or only.group(2)).capitalize())
        # One of the four sellers (tests/sellers.py), named in the first message.
        world = sellers.seller_named(text) if not any(
            isinstance(m, dict) and m.get("role") == "assistant" for m in items) else None
        if CONTACTS.search(text) and not seller and not world:
            plan = [("find_contacts", {"roles": ["CTO"] if re.search(r"\bCTOs?\b", text) else [],
                                       "companies": None, "fit": None, "requested_by_user": text})]
        elif "Websites:" in text:
            sites = [w.strip() for w in text.split("Websites:")[1].split(",") if w.strip()]
            plan = [("set_target", target("clinics", None)), ("research_companies", {"websites": sites})]
        elif "instead" in text.lower():
            plan = [("set_target", target("clinics", None)),
                    ("discover_companies", {"search_query": "outpatient clinics", "count": 3})]
        elif re.match(r"Find more (.+)$", text.strip()):
            plan = [("discover_companies", {"segment": None, "search_query": text.strip()[10:], "count": 3})]
        elif re.match(r"Search (.+)$", text.strip()):  # "Search this segment": that segment's criteria
            name = re.match(r"Search (.+)$", text.strip()).group(1)
            plan = [("discover_companies", {"segment": name, "search_query": name, "count": 3})]
        elif world:
            plan = [("read_website", {"url": sellers.SELLERS[world]["website"]}),
                    ("save_seller", sellers.seller_args(world)),
                    ("set_target", sellers.target_args(world)),
                    ("discover_companies", {"search_query": sellers.SELLERS[world]["segments"][0]["segment"],
                                            "count": 3})]
        elif seller:
            name = seller.group(1)
            plan = [("read_website", {"url": f"{name.lower()}.ai"}),
                    ("save_seller", {"company": name, "website": f"{name.lower()}.ai", "summary": "Scheduling software",
                                     "opportunities": [],
                                     "facts": [{"category": "offering", "offering": "Scheduling software",
                                                "text": "Scheduling software for clinics and wealth managers",
                                                "source_url": f"https://{name.lower()}.ai",
                                                "quote": "scheduling software for clinics and wealth managers"},
                                               {"category": "offering", "offering": "Patient reminders",
                                                "text": "Text reminders that cut missed appointments",
                                                "source_url": f"https://{name.lower()}.ai", "quote": None}]}),
                    ("set_target", target("advisory", name, [("clinics", "Patient reminders",
                                                              "fewer missed appointments")])),
                    ("discover_companies", {"search_query": "independent advisory firms", "count": 3})]
        elif answer := world_answer(text):  # a question about one of the four sellers' prospects
            return SimpleNamespace(output=[], output_text=answer, usage=usage(), model="gpt-4.1-mini")
        else:
            return SimpleNamespace(output=[], output_text="Which company do you sell for, or what kind of companies "
                                                          "should I find?", usage=usage(), model="gpt-4.1-mini")
        if n < len(plan):
            return SimpleNamespace(output=[call(*plan[n], n)], output_text="", usage=usage(), model="gpt-4.1-mini")
        if "credits" in text:  # the research ran; the account runs dry before the reply
            raise QuotaError("You have no credits remaining.")
        found = next((o for o in reversed(outputs) if "contacts" in o or "chosen_by" in o), None)
        if found is not None or (outputs and "error" in outputs[-1] and plan[0][0] == "find_contacts"):
            return SimpleNamespace(output=[], output_text=contacts_reply(found or outputs[-1], "guess" in text),
                                   usage=usage(), model="gpt-4.1-mini")
        results = next((o["results"] for o in reversed(outputs) if "results" in o), [])
        if world or sellers.segment_for(text):
            return SimpleNamespace(output=[], output_text=world_reply(text, results), usage=usage(), model="gpt-4.1-mini")
        # Markdown, as the real model writes it: links to the companies (kept: the research saw them),
        # bold, a list, and a link to a page no tool saw (made plain text by the server).
        lines = [f"- [{r.get('name') or r['domain']}](https://{r['domain']}): **{r.get('fit')}**, {r.get('score')}"
                 for r in results]
        reply = ("Mock reply. " + (f"Researched {len(results)} companies.\n" + "\n".join(lines)
                                   + "\nSee [a made-up page](https://made-up.example/list)." if results
                                   else "Nothing to research."))
        return SimpleNamespace(output=[], output_text=reply, usage=usage(), model="gpt-4.1-mini")


def world_reply(text, results):
    """What the real agent now writes after research: a short paragraph, no list of the table."""
    domains = {r["domain"] for r in results}
    g = next((g for s in sellers.SELLERS.values() for g in s["segments"]
              if domains & {p["domain"] for p in g["prospects"]}), None) or (sellers.segment_for(text) or (None, None))[1]
    if not g:
        return "Nothing new turned up this time."
    best = [r for r in results if r.get("fit") == "High"]
    lead = f"I looked for {g['segment']}, since {g['why']} (likely)."
    if not results:
        return f"No new {g['segment']} turned up this time."
    if not best:
        return lead + " None of their websites states the required criteria plainly, so nothing is confirmed yet."
    top = next(p for p in g["prospects"] if p["domain"] == best[0]["domain"])
    return lead + f" {top['name']} stands out: “{top['says'].split(',')[0].rstrip('.')}.”"


def world_answer(text):
    """The answer to "why is X only medium?": what its website confirmed and what it didn't say."""
    for s in sellers.SELLERS.values():
        for g in s["segments"]:
            for p in g["prospects"]:
                if p["name"].lower() in text.lower():
                    found = sellers.answers(g, p)
                    said = [c["label"] for c in sellers.criteria(g) if c["id"] in found]
                    missing = [c["label"].lower() for c in sellers.criteria(g) if c["id"] not in found]
                    return (f"{p['name']}'s site confirms {', '.join(said).lower() or 'none of the criteria'}"
                            + (f", but says nothing about {' or '.join(missing)}." if missing else "."))
    return None


def contacts_reply(out, guess):
    if "error" in out:
        return f"Mock reply. Couldn't find contacts: {out['error']}"
    lines = []
    for c in out["contacts"]:
        email = c["email"] or ("{}@{}".format(c["name"].lower().replace(" ", "."), "alpha-wealth.com") if guess
                               else "no published email")
        lines.append(f"{c['name']}, {c['title']} at {c['company']}: {email} ({c['email_status']})")
    counts = out["email_status_counts"]
    return (f"Mock reply. Found {len(out['contacts'])} people at {', '.join(out['companies'])}. "
            f"{counts['Published']} published, {counts['Verified']} verified, {counts['Unavailable']} unavailable.\n"
            + "\n".join(lines))


class FakeTools:
    """The tools' own model calls: web search for companies, and extraction."""

    def parse(self, **kw):
        fmt = kw["text_format"]
        if fmt is _Candidates:
            time.sleep(SLOW)
            if world := sellers.segment_for(kw["input"]):  # a segment of one of the four sellers
                found = [_Candidate(name=p["name"], official_website=p["domain"], city=None,
                                    why_it_matches=f"Listed among {world[1]['segment']}",
                                    found_on="https://directory.example/list", kind="organisation", excluded=False)
                         for p in world[1]["prospects"]]
                search = SimpleNamespace(type="web_search_call", action=SimpleNamespace(
                    query=world[1]["segment"], sources=[SimpleNamespace(url="https://directory.example/list")]))
                return SimpleNamespace(output=[search], output_parsed=_Candidates(candidates=found),
                                       usage=usage(8000, 300), model="gpt-4.1-mini")
            clinics = "clinic" in kw["input"]
            names = (["Pine Clinic", "Oak Health", "Zen Spa"] if clinics
                     else ["Alpha Wealth", "Beta Advisors", "Gamma Capital", "Delta Down"])
            domains = {"Pine Clinic": "pine-clinic.com", "Oak Health": "oak-health.com", "Zen Spa": "zen-spa.com",
                       "Alpha Wealth": "alpha-wealth.com", "Beta Advisors": "beta-advisors.com",
                       "Gamma Capital": "gamma-capital.com", "Delta Down": "delta-down.com"}
            found = [_Candidate(name=n, official_website=domains[n], city=None, why_it_matches="Listed in a directory",
                                found_on="https://directory.example/list", kind="organisation", excluded=False)
                     for n in names]
            search = SimpleNamespace(type="web_search_call", action=SimpleNamespace(
                query="companies", sources=[SimpleNamespace(url="https://directory.example/list")]))
            return SimpleNamespace(output=[search], output_parsed=_Candidates(candidates=found), usage=usage(8000, 300),
                                   model="gpt-4.1-mini")
        if fmt is CompanyResearch:
            time.sleep(SLOW * 2)  # research is the slow part: the table fills one company at a time
            ids = re.findall(r"^- (\w+):", kw["input"], re.M)
            source = re.search(r"### SOURCE: (\S+)", kw["input"]).group(1)
            body = kw["input"].split("### SOURCE:", 1)[1].split("\n", 1)[1]
            sentence = _sentence(body)
            words = set(re.findall(r"[a-z]+", body.lower()))
            answers = []
            for cid in ids:
                hit = any(w in words for w in cid.split("_") if len(w) > 4)
                if "gamma-capital" in source and cid == "serves_families":
                    hit = False  # missed on the first pass: the follow-up finds it
                answers.append(CriterionAnswer(criterion_id=cid, status="confirmed" if hit else "unknown",
                                               strength="direct" if hit else "none",
                                               evidence=Evidence(quote=sentence, source_url=source) if hit else None))
            prospect = next((p for s in sellers.SELLERS.values() for g in s["segments"] for p in g["prospects"]
                             if p["domain"] in source), None)
            return SimpleNamespace(output=[], usage=usage(3000, 400), model="gpt-4.1-mini",
                                   output_parsed=CompanyResearch(
                                       company_name=prospect["name"] if prospect else None, industry="Services", overview=sentence,
                                       products_and_services=[], target_customers=None, employee_count=None,
                                       employee_count_text=None, employee_evidence=None, answers=answers))
        if fmt is FollowUpResearch:
            time.sleep(SLOW * 4)  # long enough to see the preliminary score in the table
            ids = re.findall(r"^- (\w+):", kw["input"], re.M)
            source = re.search(r"### SOURCE: (\S+)", kw["input"]).group(1)
            body = kw["input"].split("### SOURCE:", 1)[1].split("\n", 1)[1]
            sentence = _sentence(body)
            return SimpleNamespace(output=[], usage=usage(1200, 120), model="gpt-4.1-mini", output_parsed=FollowUpResearch(
                answers=[CriterionAnswer(criterion_id=cid, status="confirmed", strength="direct",
                                         evidence=Evidence(quote=sentence, source_url=source)) for cid in ids]))
        return SimpleNamespace(output=[], usage=usage(), output_parsed=None, model="gpt-4.1-mini")


def fake_openai(*a, **k):
    return SimpleNamespace(responses=SimpleNamespace(create=FakeAgent().create, parse=FakeTools().parse))


api.OpenAI = fake_openai
research_agent.OpenAI = fake_openai
api.researcher.client_factory = fake_openai
_cached_research = api.store.get_research
# Gamma is researched afresh every time, so each test run sees its follow-up (and preliminary score);
# Zen Spa too, so each run starts with its criteria open and can research deeper.
api.store.get_research = lambda domain, key: (None if domain in ("gamma-capital.com", "zen-spa.com")
                                              else _cached_research(domain, key))
api.researcher.scrape = scrape
api.researcher.fetcher_factory = fetchers  # pages a cached site still needs, and follow-ups
api.contact_researcher.client_factory = fake_openai
api.contact_researcher.fetcher_factory = fetchers
api.ToolContext = partial(ToolContext, fetcher_factory=fetchers, url_check=lambda u: None, scrape=scrape,
                          resolve=lambda host: False)  # a thin fake site never looks up real hosts
api.casual_reply = lambda message, after, **k: ("Hi! (mock) Tell me what you sell.", {"cost_usd": 0.0})


# "Research deeper" (the owner: this machine) asks TheirStack and Tavily, both faked: their real clients
# and the credit caps run, against canned answers. Nothing is sent anywhere.
from prospect import sources  # noqa: E402
from prospect.sources import tavily as tavily_source, theirstack as theirstack_source  # noqa: E402


def theirstack_opener(method, url, body, key):
    path = url.split("theirstack.com", 1)[1]
    if path == "/v1/companies/search":
        domain = body["company_domain_or"][0]
        return 200, {"X-Credits-Charged": "3"}, {"data": [{
            "id": f"mock-{domain}", "domain": domain, "industry": "Professional Services", "country": "United States",
            "country_code": "US", "city": "Austin", "employee_count": 240, "employee_count_range": "201-500",
            "num_jobs": 18, "num_jobs_last_30_days": 2, "total_funding_usd": None, "funding_stage": None}]}
    if path == "/v1/jobs/search/count":
        return 200, {"X-Credits-Charged": "1"}, {"total_jobs": 0}
    return 200, {"X-Credits-Charged": "0"}, {"data": []}


def tavily_post(url, payload, key, timeout=None):
    domains = payload.get("include_domains") or []
    found = [{"url": u, "title": "Page", "content": ""} for u in SITES
             if domains and any(d in u for d in domains) and u.rstrip("/").count("/") > 2][:2]
    return 200, {"results": found, "usage": {"credits": 1}}


sources.register(theirstack_source.TheirStackProvider(
    theirstack_source.TheirStack(ceiling=float("inf"), api_key="mock", opener=theirstack_opener)))
sources.register(tavily_source.TavilyProvider(tavily_source.Tavily(api_key="mock", post=tavily_post)))

# MOCK_HUNTER=1: the owner-only Hunter lookup on, with Hunter itself faked (e2e/hunter_ui.py).
# Owners send HUNTER_OWNER_CODE; anyone else is a visitor. Nothing is sent to Hunter.
HUNTER_OWNER_CODE = "e2e-owner-code"
HUNTER_CALLS = []
if os.getenv("MOCK_HUNTER"):
    from prospect import hunter

    os.environ["LIVE_ACCESS_CODE"] = HUNTER_OWNER_CODE
    os.environ["HUNTER_API_KEY"] = "offline-mock-not-a-key"
    os.environ.setdefault("HUNTER_MONTHLY_REQUESTS", "2")

    from fastapi import HTTPException

    HUNTER_MOCK = {"fail": False}
    hunter.LEASE_SECONDS = 2  # a retry after a failure needn't wait a minute here

    def fake_hunter(path, params, timeout):
        HUNTER_CALLS.append(path)
        time.sleep(SLOW)
        if HUNTER_MOCK["fail"]:
            raise HTTPException(502, "Hunter unavailable. Existing contact saved.")
        if path == "email-verifier":  # every published address checks out as catch-all
            return {"email": params["email"], "status": "accept_all", "accept_all": True}
        world = sellers.hunter_finds(params.get("full_name") or "")
        if world:
            first, last = params["full_name"].split(" ", 1)
            return {"first_name": first, "last_name": last, "email": world[0], "provenance": "found",
                    "verification": {"status": "valid"}, "sources": [{"uri": f"https://{world[1]}/news"}]}
        if params.get("full_name") == "Tom Park":
            return {"first_name": "Tom", "last_name": "Park", "email": "tom.park@alpha-wealth.com",
                    "provenance": "found", "verification": {"status": "valid"},
                    "sources": [{"uri": "https://alpha-wealth.com/news/tom-park-joins"}]}
        return {"email": None, "sources": []}

    hunter._lookup = fake_hunter

    @api.app.get("/api/_mock/hunter-calls")
    def hunter_calls():
        return {"calls": len(HUNTER_CALLS)}

    @api.app.post("/api/_mock/hunter")
    def hunter_control(body: dict):
        """Test controls: {"reset": true} empties the Hunter cache, count and passes; "fail" makes
        fake Hunter fail; "cap" sets HUNTER_MONTHLY_REQUESTS."""
        if body.get("reset"):
            with api.store._db() as db:
                for table in ("hunter_cache", "hunter_usage", "hunter_auto"):
                    db.execute(f"DELETE FROM {table}")
            HUNTER_CALLS.clear()
        if "fail" in body:
            HUNTER_MOCK["fail"] = bool(body["fail"])
        if "cap" in body:
            os.environ["HUNTER_MONTHLY_REQUESTS"] = str(body["cap"])
        return {"calls": len(HUNTER_CALLS)}

if __name__ == "__main__":
    uvicorn.run(api.app, host="127.0.0.1", port=int(sys.argv[1]) if len(sys.argv) > 1 else 8010, log_level="warning")
