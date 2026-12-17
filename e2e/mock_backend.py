"""The real FastAPI backend with OpenAI and the web faked, for offline UI tests.

    cd backend && .venv/bin/python ../e2e/mock_backend.py [port]     (default 8010)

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
  "Websites: a.com, b.com"      research those websites
  "... credits ..."             like "I work at", then OpenAI refuses for lack of credits
  anything else                 a question back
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

import uvicorn  # noqa: E402

import api  # noqa: E402
from prospect import config, research_agent  # noqa: E402
from prospect.discovery import _Candidate, _Candidates  # noqa: E402
from prospect.enrichment import CompanyResearch, CriterionAnswer, Evidence  # noqa: E402
from prospect.scraper import PoliteFetcher, scrape_company  # noqa: E402
from prospect.toolkit import ToolContext  # noqa: E402
from tests.fakes import FakeSession  # noqa: E402

config.DELAY_BETWEEN_REQUESTS = 0
SLOW = float(os.getenv("MOCK_DELAY", "0.6"))  # seconds per fake model call


def site(name, text):
    filler = " ".join([text] * 6)
    return f"<title>{name}</title><h1>{name}</h1><p>{filler}</p>"


SITES = {
    "https://northwind.ai": site("Northwind", "Northwind builds scheduling software for clinics and wealth managers."),
    "https://alpha-wealth.com": site("Alpha Wealth", "Alpha Wealth is an independent advisory firm serving families."),
    "https://beta-advisors.com": site("Beta Advisors", "Beta Advisors is an independent advisory firm for business owners."),
    "https://gamma-capital.com": site("Gamma Capital", "Gamma Capital manages client portfolios."),
    "https://pine-clinic.com": site("Pine Clinic", "Pine Clinic is a family clinic with online booking."),
    "https://oak-health.com": site("Oak Health", "Oak Health runs three outpatient clinics."),
    "https://acme.com": site("Acme Dental", "Acme Dental is a dental clinic that books appointments by phone."),
    "https://zen-spa.com": site("Zen Spa", "Zen Spa offers massages."),
}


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
    "advisory": [{"label": "Independent advisory firm", "description": "Says it is an independent advisory firm", "weight": 60},
                 {"label": "Serves families", "description": "Serves families or business owners", "weight": 40}],
    "clinics": [{"label": "Runs clinics", "description": "Operates one or more clinics", "weight": 60},
                {"label": "Online booking", "description": "Mentions online booking", "weight": 40}],
}


def target(kind, seller):
    segment = "independent advisory firms" if kind == "advisory" else "outpatient clinics"
    return {"seller": seller, "segment": segment, "location": None, "exclude": None,
            "why": "they schedule many client meetings", "criteria": CRITERIA[kind],
            "assumptions": ["Location anywhere", "Up to 3 companies"]}


class FakeAgent:
    """The research agent's model: plans from the request, one tool per call."""

    def create(self, **kw):
        time.sleep(SLOW)
        items = kw["input"]
        last_user = max(i for i, m in enumerate(items) if isinstance(m, dict) and m.get("role") == "user")
        text = items[last_user]["content"]
        outputs = [json.loads(m["output"]) for m in items[last_user:] if isinstance(m, dict)
                   and m.get("type") == "function_call_output"]
        n = len(outputs)
        seller = re.search(r"\bI work at ([A-Z]\w+)", text)
        if "Websites:" in text:
            sites = [w.strip() for w in text.split("Websites:")[1].split(",") if w.strip()]
            plan = [("set_target", target("clinics", None)), ("research_companies", {"websites": sites})]
        elif "instead" in text.lower():
            plan = [("set_target", target("clinics", None)),
                    ("discover_companies", {"search_query": "outpatient clinics", "count": 3}),
                    ("research_companies", {"websites": []})]
        elif seller:
            name = seller.group(1)
            plan = [("read_website", {"url": f"{name.lower()}.ai"}),
                    ("save_seller", {"company": name, "website": f"{name.lower()}.ai", "summary": "Scheduling software",
                                     "facts": [{"text": "Scheduling software for clinics and wealth managers",
                                                "source_url": f"https://{name.lower()}.ai",
                                                "quote": "scheduling software for clinics and wealth managers"}]}),
                    ("set_target", target("advisory", name)),
                    ("discover_companies", {"search_query": "independent advisory firms", "count": 3}),
                    ("research_companies", {"websites": []})]
        else:
            return SimpleNamespace(output=[], output_text="Which company do you sell for, or what kind of companies "
                                                          "should I find?", usage=usage(), model="gpt-4.1-mini")
        if n < len(plan):
            return SimpleNamespace(output=[call(*plan[n], n)], output_text="", usage=usage(), model="gpt-4.1-mini")
        if "credits" in text:  # the research ran; the account runs dry before the reply
            raise QuotaError("You have no credits remaining.")
        results = next((o["results"] for o in reversed(outputs) if "results" in o), [])
        lines = [f"{r.get('name') or r['domain']}: {r.get('fit')}, {r.get('score')}" for r in results]
        reply = ("Mock reply. " + (f"Researched {len(results)} companies.\n" + "\n".join(lines) if results
                                   else "Nothing to research."))
        return SimpleNamespace(output=[], output_text=reply, usage=usage(), model="gpt-4.1-mini")


class FakeTools:
    """The tools' own model calls: web search for companies, and extraction."""

    def parse(self, **kw):
        fmt = kw["text_format"]
        if fmt is _Candidates:
            time.sleep(SLOW)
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
            sentence = body.strip().split(". ")[0].split("\n")[0][:120]
            words = set(re.findall(r"[a-z]+", body.lower()))
            answers = []
            for cid in ids:
                hit = any(w in words for w in cid.split("_") if len(w) > 4)
                answers.append(CriterionAnswer(criterion_id=cid, status="confirmed" if hit else "unknown",
                                               evidence=Evidence(quote=sentence, source_url=source) if hit else None))
            return SimpleNamespace(output=[], usage=usage(3000, 400), model="gpt-4.1-mini",
                                   output_parsed=CompanyResearch(
                                       company_name=None, industry="Services", overview=sentence,
                                       products_and_services=[], target_customers=None, employee_count=None,
                                       employee_count_text=None, employee_evidence=None, answers=answers))
        return SimpleNamespace(output=[], usage=usage(), output_parsed=None, model="gpt-4.1-mini")


def fake_openai(*a, **k):
    return SimpleNamespace(responses=SimpleNamespace(create=FakeAgent().create, parse=FakeTools().parse))


api.OpenAI = fake_openai
research_agent.OpenAI = fake_openai
api.researcher.client_factory = fake_openai
api.researcher.scrape = scrape
api.contact_researcher.client_factory = fake_openai
api.contact_researcher.fetcher_factory = fetchers
api.ToolContext = partial(ToolContext, fetcher_factory=fetchers, url_check=lambda u: None, scrape=scrape)
api.casual_reply = lambda message, after, **k: ("Hi! (mock) Tell me what you sell.", {"cost_usd": 0.0})

if __name__ == "__main__":
    uvicorn.run(api.app, host="127.0.0.1", port=int(sys.argv[1]) if len(sys.argv) > 1 else 8010, log_level="warning")
