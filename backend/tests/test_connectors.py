"""Phase 1c connectors brought forward: TheirStack and Tavily behind the provider contract, their credit
caps, the routing of open criteria to sources (prospect/retrieval.py), the evidence levels of what they
find (D-023, D-025, D-026) and what the company panel shows. No network, no keys, no paid calls: every
provider response here is a fixture or a fake."""

import json
import pathlib

import pytest

from prospect import company_view, config, fact_checks, observations, retrieval, sources
from prospect.icp import ICP, Criterion
from prospect.scraper import Page
from prospect.sources import budget, tavily, theirstack
from tests.test_company_intelligence import store  # noqa: F401  (sqlite and, with TEST_DATABASE_URL, postgres)

T0 = 1_800_000_000.0


def crit(cid, label, required=True, weight=50, description=""):
    return Criterion(id=cid, label=label, description=description or label, weight=weight, required=required,
                     basis="fit")


def icp_of(*criteria, techs=()):
    return ICP(summary="Companies", criteria=list(criteria), workflow_technologies=list(techs))


# --- credit caps -------------------------------------------------------------------------------------
def test_a_call_over_the_monthly_or_company_cap_is_never_made(store, monkeypatch):
    monkeypatch.setattr(config, "THEIRSTACK_MONTHLY_CREDITS", 10.0)
    monkeypatch.setattr(config, "THEIRSTACK_CREDITS_PER_COMPANY", 6.0)
    a = budget.reserve(store, "theirstack", 3, "acme.com", "/v1/companies/search", "company", now=T0)
    budget.settle(store, a, 3)
    b = budget.reserve(store, "theirstack", 3, "acme.com", "/v1/jobs/search", "jobs", now=T0)
    budget.settle(store, b, 2)  # settled from what the provider says it charged
    assert budget.company_spent(store, "theirstack", "acme.com", budget.period(T0)) == 5
    with pytest.raises(budget.LimitReached):  # 5 + 3 > 6 for this company
        budget.reserve(store, "theirstack", 3, "acme.com", now=T0)
    c = budget.reserve(store, "theirstack", 5, "other.com", now=T0)  # 5 + 5 = 10: the month's cap exactly
    with pytest.raises(budget.LimitReached):
        budget.reserve(store, "theirstack", 1, "third.com", now=T0)
    budget.settle(store, c, 0, "http_500")  # a failed call that charged nothing frees its reservation
    assert budget.left(store, "theirstack", now=T0) == 5
    rows = budget.calls(store, "theirstack")
    assert [r["outcome"] for r in rows] == ["ok", "ok", "http_500"] and all("key" not in json.dumps(r).lower()
                                                                            for r in rows)


def test_no_code_path_touches_billing_beyond_reading_the_balance():
    for name in ("theirstack.py", "tavily.py", "budget.py"):
        text = (pathlib.Path(__file__).parents[1] / "prospect" / "sources" / name).read_text().lower()
        for word in ("/checkout", "recharge(", "purchase(", "subscribe(", "/billing/plan", "/topup"):
            assert word not in text, (name, word)


# --- TheirStack ----------------------------------------------------------------------------------------
COMPANY = {"id": "ts1", "name": "Acme", "domain": "acme.com", "industry": "Hospitality", "country": "United States",
           "country_code": "US", "city": "Denver", "employee_count": 640, "employee_count_range": "501-1000",
           "num_jobs": 210, "num_jobs_last_30_days": 12, "total_funding_usd": 25_000_000, "funding_stage": "series_a",
           "last_funding_round_date": "2025-03-01", "is_recruiting_agency": False,
           "technologies_found": [
               {"technology": {"name": "HubSpot", "slug": "hubspot"}, "confidence": "high", "jobs": 40,
                "jobs_last_30_days": 3, "first_date_found": "2024-02-01", "last_date_found": "2026-12-01"},
               {"technology": {"name": "Marketo", "slug": "marketo"}, "confidence": "low", "jobs": 1}]}
JOB = {"id": 77, "job_title": "Event Server (Part-Time)", "date_posted": "2026-11-20", "closed_at": None,
       "location": "Denver, CO", "source_url": "https://www.linkedin.com/jobs/view/77",
       "url": "https://www.linkedin.com/jobs/view/77", "description": "$19 per hour, event shifts",
       "hiring_team": [{"name": "A Person"}]}


class Opener:
    """A fake HTTP layer: answers by path, charges like TheirStack (X-Credits-Charged), records calls."""

    def __init__(self, counts=None):
        self.calls, self.counts = [], counts or {}

    def __call__(self, method, url, body, key):
        path = url.split("theirstack.com", 1)[1]
        self.calls.append((path, body))
        assert key == "test-key"
        if path == "/v1/companies/search":
            return 200, {"X-Credits-Charged": "3"}, {"data": [COMPANY]}
        if path == "/v1/jobs/search/count":
            name = "hourly" if "job_description_pattern_or" in body else "function"
            return 200, {"X-Credits-Charged": "1"}, {"total_jobs": self.counts.get(name, 0)}
        if path == "/v1/jobs/search":
            return 200, {"X-Credits-Charged": str(min(body["limit"], 1))}, {"data": [JOB][:body["limit"]]}
        return 404, {}, {}


def test_theirstack_maps_firmographics_size_funding_hiring_and_tool_indicators(store):
    opener = Opener(counts={"hourly": 3})
    provider = theirstack.TheirStackProvider(theirstack.TheirStack(20, api_key="test-key", opener=opener, store=store))
    got = provider.lookup("acme.com", list(provider.categories),
                          {"store": store, "purposes": {"company": ["marketing_automation"], "jobs_hourly": True}})
    by = {(o["category"], o["attribute"]): o for o in got.observations}
    assert by[("headcount", "employee_count_estimate")]["value"]["min"] == 501
    assert by[("funding", "summary")]["value"]["stage"] == "series_a"
    assert by[("firmographic", "location")]["value"]["country"] == "US"
    assert by[("hiring", "posting_count")]["value"]["postings"] == 3
    assert by[("hiring", "job_posting")]["value"]["work_types"] == ["hourly", "part_time"]
    tools = [o["value"]["tool"] for o in got.observations if o["category"] == "technology"]
    assert tools == ["HubSpot", "Marketo"]
    assert all(o["verification"] == "structured_record" for o in got.observations)
    assert "A Person" not in json.dumps(got.observations)  # no personal data from the hiring team
    # The worst case is reserved before each call; only what was asked for was called.
    assert [c[0] for c in opener.calls] == ["/v1/companies/search", "/v1/jobs/search/count", "/v1/jobs/search"]
    assert got.credits == 3 + 1 + theirstack.JOB_SAMPLE - 1  # the sample returned one posting
    assert sum(r["charged"] for r in budget.calls(store, "theirstack", "acme.com")) == got.credits


def test_a_provider_record_supports_but_never_settles_or_contradicts(store):
    got = theirstack.observe_company("acme.com", COMPANY, ["marketing_automation"])
    facts = [{**o, "id": f"t{i}", "valid_until": None, "stale": False} for i, o in enumerate(got)]
    size = fact_checks.evaluate(crit("size", "Mid-market or enterprise size"), facts)
    assert size["status"] == "confirmed" and size["strength"] == "indirect"
    small = fact_checks.evaluate(crit("smb", "Small business, under 500 employees"), facts)
    assert small is None  # a provider's estimate never counts against a company
    tech = fact_checks.evaluate(crit("tech", "Uses marketing automation software"), facts)
    assert tech["strength"] == "indirect" and "HubSpot" in tech["note"] and "Marketo" not in tech["note"]
    hourly = theirstack.observe_count("hourly", {"total_jobs": 4}, "2025-12-28")[0]
    found = fact_checks.evaluate(crit("hourly", "Hourly workforce"), [{**hourly, "id": "h", "valid_until": None}])
    assert found["strength"] == "indirect" and "4 postings" in found["note"]


def test_theirstack_without_a_key_is_not_available():
    assert theirstack.TheirStackProvider(theirstack.TheirStack(5, api_key="")).available() == \
        (False, "no THEIRSTACK_API_KEY")


# --- Tavily ------------------------------------------------------------------------------------------
class FakeFetchers:
    def __init__(self, pages):
        self.pages, self.asked = pages, []

    def get(self, url):
        self.asked.append(url)
        if url not in self.pages:
            raise OSError("unreadable")
        return self.pages[url], url


def html(title, body):
    return f"<html><head><title>{title}</title></head><body>{body}</body></html>"


class Post:
    def __init__(self, results):
        self.results, self.requests = results, []

    def __call__(self, url, payload, key, timeout=None):
        self.requests.append(payload)
        found = next((v for k, v in self.results.items() if k in payload["query"]), [])
        return 200, {"results": found, "usage": {"credits": 1}}


def test_tavily_requests_follow_the_trackers_rules():
    r = tavily.build_request("Acme events", include_domains=["acme.com"])
    assert r["search_depth"] == "basic" and r["auto_parameters"] is False
    assert r["include_answer"] is False and r["include_raw_content"] is False and r["max_results"] <= 10


def test_a_search_result_is_a_lead_its_page_is_read_and_only_verified_text_counts(store):
    own = "https://acme.com/events/summer-series"
    news = "https://news.example/acme-names-ceo"
    pages = {own: html("Events", "<h1>Events</h1><p>We host weekly webinars and live events for our customers.</p>"),
             news: html("News", "<p>Acme names Jane Doe as chief executive officer of the company, effective today.</p>")}
    post = Post({"Event programs": [{"url": own, "title": "Events", "content": "weekly webinars"},
                             {"url": "https://other.example/x", "title": "Not its site", "content": "x"}],
                 "appoints": [{"url": news, "title": "Acme names CEO",
                             "content": "Acme names Jane Doe as chief executive officer of the company, effective today. "
                                        "Acme raised a Series C of $1B last week, sources say."}]})
    # (the second sentence is a snippet that isn't on the page: dropped)
    client = tavily.Tavily(store=store, api_key="k", post=post)
    provider = tavily.TavilyProvider(client)
    got = provider.lookup("acme.com", list(provider.categories), {
        "store": store, "fetchers": FakeFetchers(pages), "name": "Acme",
        "purposes": {"own_site": [("events", "Event programs")], "news": True}})
    activity = [o for o in got.observations if o["category"] == "business_activity"]
    assert activity and all(not o["evidence"].get("third_party") and o["source_url"] == own for o in activity)
    news_obs = [o for o in got.observations if o["attribute"] == "news"]
    assert [o["category"] for o in news_obs] == ["leadership"]
    assert news_obs[0]["evidence"]["third_party"] is True and "Series C" not in json.dumps(news_obs)
    assert [p.url for p in got.pages] == [own]  # for the model to read: the search for the criterion only
    assert got.credits == 2 and all(r["search_depth"] == "basic" for r in post.requests)
    assert post.requests[0]["include_domains"] == ["acme.com"]
    # The same search again is answered from what was stored: no credit.
    again = provider.lookup("acme.com", list(provider.categories), {
        "store": store, "fetchers": FakeFetchers(pages), "name": "Acme",
        "purposes": {"own_site": [("events", "Event programs")]}})
    assert again.credits == 0 and len(post.requests) == 2


def test_a_quote_from_another_site_supports_and_a_snippet_never_counts():
    third = {"category": "business_activity", "attribute": "events", "value": {}, "id": "x", "valid_until": None,
             "verification": "verified_quote", "evidence": {"quote": "Acme hosts events", "third_party": True},
             "source_url": "https://news.example/a"}
    found = fact_checks.evaluate(crit("events", "Runs events"), [third])
    assert found["strength"] == "indirect"
    snippet = {**third, "verification": "unverified", "evidence": {"quote": "Acme hosts events"}}
    assert fact_checks.evaluate(crit("events", "Runs events"), [snippet]) is None


def test_tavily_stops_at_its_cap(store, monkeypatch):
    monkeypatch.setattr(config, "TAVILY_CREDITS_PER_COMPANY", 1.0)
    post = Post({})
    provider = tavily.TavilyProvider(tavily.Tavily(store=store, api_key="k", post=post))
    got = provider.lookup("acme.com", ["business_activity"], {
        "store": store, "fetchers": FakeFetchers({}), "name": "Acme",
        "purposes": {"own_site": [("a", "Alpha one"), ("b", "Beta two")]}})
    assert len(post.requests) == 1 and any("cap" in n for n in got.notes)


# --- routing -----------------------------------------------------------------------------------------
HOURLY = crit("hourly", "Hourly workforce")
SIZE = crit("size", "Mid-market or enterprise size", required=False, weight=20)
BAR = crit("bar", "On-site bar program", weight=30)


def test_each_open_criterion_is_routed_to_the_sources_that_could_answer_it():
    icp = icp_of(HOURLY, SIZE, BAR)
    rows = {r["criterion_id"]: r for r in retrieval.plan(icp, {}, [], paid=True)}
    steps = {cid: {(s["source"], s["purpose"]): s for s in r["steps"]} for cid, r in rows.items()}
    # Required and needing a direct statement: first-party sources only in research's own pass.
    assert steps["hourly"][("tavily_own_site", None)]["status"] == "planned"
    assert steps["hourly"][("theirstack", "jobs_hourly")]["status"] == "skipped"
    # Optional: supporting evidence earns half points, so the provider is asked.
    assert steps["size"][("theirstack", "company")]["status"] == "planned"
    # Interpretive: only a page saying it in words can answer it.
    assert [s for s, _ in steps["bar"]] == ["site_pages", "tavily_own_site", "tavily_web"]
    assert steps["bar"][("tavily_web", None)]["status"] == "skipped"
    # Asked to research deeper, supporting evidence is gathered too, labelled.
    deeper = {r["criterion_id"]: r for r in retrieval.plan(icp, {}, [], paid=True, deeper={"hourly"})}
    assert list(deeper) == ["hourly"]
    st = {(s["source"], s["purpose"]): s for s in deeper["hourly"]["steps"]}
    assert st[("theirstack", "jobs_hourly")]["status"] == "planned" and not st[("theirstack", "jobs_hourly")]["settles"]
    # Without paid access, paid sources are offered, never called.
    free = retrieval.plan(icp, {}, [], paid=False)
    assert all(s["status"] in ("checked", "planned", "available") for r in free for s in r["steps"]
               if s["source"] in retrieval.PAID) and not retrieval.purposes(free, icp)["theirstack"]


def test_purposes_ask_each_provider_once_per_company():
    icp = icp_of(HOURLY, SIZE, crit("tech", "Uses marketing automation", required=False, weight=10))
    rows = retrieval.plan(icp, {}, [], paid=True, deeper={"hourly", "size", "tech"})
    wanted = retrieval.purposes(rows, icp)
    assert set(wanted["theirstack"]) == {"company", "jobs_hourly"}
    assert "marketing_automation" in wanted["theirstack"]["company"]
    assert [cid for cid, _ in wanted["tavily"]["own_site"]] == ["hourly"]


def test_paid_lookups_are_for_the_owner_only(monkeypatch):
    monkeypatch.setattr(config, "PAID_LOOKUPS", "on_demand")
    assert retrieval.allowed_paid(True, "deeper") and not retrieval.allowed_paid(True, "auto")
    assert not retrieval.allowed_paid(False, "deeper")
    monkeypatch.setattr(config, "PAID_LOOKUPS", "auto")
    assert retrieval.allowed_paid(True, "auto") and not retrieval.allowed_paid(False, "auto")
    monkeypatch.setattr(config, "PAID_LOOKUPS", "off")
    assert not retrieval.allowed_paid(True, "deeper")


class FakeProvider:
    categories = ("hiring", "headcount", "firmographic", "funding", "technology", "business_activity")

    def __init__(self, key, found=(), pages=()):
        self.key, self.paid, self.refresh_policy = key, True, "monthly"
        self.obs, self.pages, self.asked = list(found), list(pages), []

    def available(self):
        return True, ""

    def lookup(self, company_id, categories, context):
        self.asked.append(context["purposes"])
        out = sources.Lookup(observations=self.obs, pages=self.pages, locator=company_id)
        out.credits = 3 if self.obs else 1
        return out


def test_run_stores_what_providers_find_and_reuses_it_next_time(store):
    icp = icp_of(SIZE)
    obs = theirstack.observe_company("acme.com", COMPANY)
    ts = FakeProvider("theirstack", obs)
    rows = retrieval.plan(icp, {}, [], paid=True)
    out = retrieval.run(store, "acme.com", icp, rows, providers={"theirstack": ts, "tavily": FakeProvider("tavily")},
                        now=T0)
    assert ts.asked == [{"company": []}] and out["credits"]["theirstack"] == 3
    stored = observations.by_ids(store, out["observation_ids"])
    assert {o["attribute"] for o in stored} >= {"employee_count_estimate", "industry"}
    assert [s["status"] for s in out["plan"][0]["steps"] if s["source"] == "theirstack"] == ["done"]
    # A second seller (or a second run) the same month: the facts are reused, the provider isn't asked.
    again = retrieval.run(store, "acme.com", icp, retrieval.plan(icp, {}, [], paid=True), now=T0 + 3600,
                          providers={"theirstack": ts})
    assert len(ts.asked) == 1 and any("reused" in n for n in again["notes"])
    assert [s["status"] for s in again["plan"][0]["steps"] if s["source"] == "theirstack"] == ["reused"]
    # History: a new headcount supersedes the estimate, which stays as history.
    bigger = theirstack.observe_company("acme.com", {**COMPANY, "employee_count": 900})
    observations.record(store, "acme.com", bigger, now=T0 + 7200)
    hist = observations.history(store, "acme.com", "headcount", "employee_count_estimate")
    assert len(hist) == 2 and sum(o["valid_until"] is None for o in hist) == 1


# --- research's second look with the routing ----------------------------------------------------------
def test_a_third_party_answer_supports_and_never_contradicts():
    from prospect.research import _cap_third_party
    before = {"a": {"status": "unknown"}, "b": {"status": "unknown"}}
    answers = {"a": {"status": "confirmed", "strength": "direct", "source_url": "https://news.example/x", "quote": "q"},
               "b": {"status": "rejected", "strength": "direct", "source_url": "https://news.example/y", "quote": "q"}}
    out, kept = _cap_third_party(answers, before, ["a", "b"], "acme.com")
    assert out["a"]["strength"] == "indirect" and out["a"]["third_party"] and kept == ["a"]
    assert out["b"] == {"status": "unknown"}


# --- the company panel -------------------------------------------------------------------------------
def test_the_panel_shows_each_fact_with_its_source_dates_and_status(store):
    obs = theirstack.observe_company("acme.com", COMPANY, ["marketing_automation"])
    observations.record(store, "acme.com", obs, now=T0)
    facts = [{**o, "stale": False} for o in observations.current(store, "acme.com", as_of=T0 + 60)]
    blocks = company_view.intelligence(facts)
    cats = [b["category"] for b in blocks]
    assert cats == ["firmographic", "headcount", "funding", "hiring", "technology"]
    item = blocks[1]["items"][0]
    assert item["source"] == "TheirStack" and item["supporting_only"] and item["last_checked_at"] == T0
    assert item["verification"].startswith("Provider record") and item["refresh_days"] == 30
    assert "TheirStack estimate" in item["text"]
    assert company_view.describe(obs[3]).startswith("Funding: $25M raised in total, Series A")


def test_why_this_company_is_assembled_from_quotes_and_names_what_is_open():
    company = {"status": "done", "name": "Acme", "membership": {"sells": "event catering", "quote": "We cater events",
                                                                "source_url": "https://acme.com"}}
    scored = {"breakdown": [
        {"criterion_id": "a", "label": "Event operations", "evidence": "direct", "required": True, "weight": 50,
         "quote": "We run 300 events a year", "source_url": "https://acme.com/about"},
        {"criterion_id": "h", "label": "Hourly workforce", "evidence": "indirect", "required": True, "weight": 30,
         "quote": None}]}
    why = company_view.why(company, scored)
    assert why["points"][0]["quote"] == "We cater events" and why["points"][1]["quote"] == "We run 300 events a year"
    assert why["open"] == "Still to confirm before outreach: Hourly workforce."
    missing = company_view.missing(scored, [{"criterion_id": "h", "steps": [
        {"label": "TheirStack", "status": "available"}, {"label": "Its job boards", "status": "checked"}]}])
    assert missing["criteria"][0]["state"] == "needs_direct"
    assert missing["criteria"][0]["available"] == ["TheirStack"] and missing["criteria"][0]["tried"]


def test_the_connectors_name_no_company_industry_or_seller():
    root = pathlib.Path(__file__).parents[1] / "prospect"
    text = " ".join((root / n).read_text().lower() for n in
                    ("retrieval.py", "company_view.py", "sources/tavily.py", "sources/theirstack.py", "sources/budget.py"))
    for term in ("nooks", "different.ai", "instawork", "artly", "barista", "stadium", "carnival", "venue"):
        assert term not in text, term


def test_researchs_second_look_asks_paid_sources_only_for_open_criteria(tmp_path, monkeypatch):
    from evals.qualification_eval import OfflineExtractor, _evidence
    from evals.qualification_fixtures import AGENTS
    from prospect.research import new_company
    from prospect.store import Store
    from tests.test_evidence import _prospect, _researcher
    monkeypatch.setattr("prospect.config.DELAY_BETWEEN_REQUESTS", 0)
    found = {"category": "business_activity", "attribute": "webinars", "value": {"phrase": "webinars"},
             "key": "w", "source_url": "https://quillagents.example/webinars", "verification": "verified_quote",
             "evidence": {"quote": "Join our weekly webinars", "found_by": "tavily"}, "method": tavily.METHOD}
    fake = FakeProvider("tavily", [found])
    monkeypatch.setattr(sources, "get", lambda key: fake if key == "tavily" else None)
    store = Store(tmp_path / "r.db")
    researcher, _ = _researcher(store, AGENTS)
    p = _prospect(AGENTS, "quillagents.example")
    company = new_company(p.get("url") or "https://quillagents.example")
    run_id = store.create_run("p", AGENTS["icp"], [company], source="live")
    researcher._research_one(run_id, company, AGENTS["icp"], OfflineExtractor(_evidence(AGENTS)),
                             follow_up=lambda: True, paid=True)
    done = store.get_run(run_id)["companies"][0]
    asked = fake.asked[0]["own_site"]
    assert [cid for cid, _ in asked] == ["usage_based_ai_pricing"]  # the open criterion, and only it
    assert done["evidence_plan"][0]["criterion_id"] == "usage_based_ai_pricing"
    new = [o for o in observations.by_ids(store, done["facts"]["observation_ids"]) if o["attribute"] == "webinars"]
    assert new and new[0]["evidence"]["found_by"] == "tavily"  # stored as a company fact, cited by the assessment
    assert done["follow_up"]["resolved"] == ["usage_based_ai_pricing"]  # the free page still answered it

    # Without paid access the same research asks no paid source.
    fake.asked.clear()
    run2 = store.create_run("p", AGENTS["icp"], [company], source="live")
    researcher._research_one(run2, company, AGENTS["icp"], OfflineExtractor(_evidence(AGENTS)), follow_up=lambda: True,
                             fresh=True)
    assert fake.asked == []


def test_the_research_deeper_endpoint_guards_the_sample_and_unknown_companies():
    from fastapi.testclient import TestClient

    from api import app
    from prospect.icp import DEFAULT_ICP
    from tests.helpers import start_run
    client = TestClient(app)
    run_id = start_run(client, {"prompt": "p", "icp": DEFAULT_ICP.model_dump(), "use_demo": True})
    assert client.post(f"/api/runs/{run_id}/companies/nope.com/deeper", json={}).status_code == 404
    r = client.post(f"/api/runs/{run_id}/companies/savantwealth.com/deeper", json={"criteria": None})
    assert r.status_code == 403 and "sample" in r.json()["detail"]


def test_tool_names_theirstack_refuses_dont_lose_the_company_record(store):
    asked = []

    def opener(method, url, body, key):
        asked.append(dict(body))
        if "expand_technology_slugs" in body:
            return 422, {}, {"detail": "unknown technology slug"}
        return 200, {"X-Credits-Charged": "3"}, {"data": [COMPANY]}
    provider = theirstack.TheirStackProvider(theirstack.TheirStack(10, api_key="test-key", opener=opener, store=store))
    got = provider.lookup("acme.com", list(provider.categories), {"store": store, "purposes": {"company": ["loyalty"]}})
    assert len(asked) == 2 and "expand_technology_slugs" not in asked[1]
    assert any(o["attribute"] == "employee_count_estimate" for o in got.observations) and got.credits == 3
    assert [r["outcome"] for r in budget.calls(store, "theirstack")] == ["http_422", "ok"]


def _page_reader(answer_for):
    """A model stand-in for the follow-up call: answers each criterion asked, quoting the page given."""
    import types

    from prospect.enrichment import CriterionAnswer, Evidence, FollowUpResearch

    def parse(**kw):
        import re as _re
        ids = _re.findall(r"^- (\w+):", kw["input"], _re.M)
        source = _re.search(r"### SOURCE: (\S+)", kw["input"]).group(1)
        answers = [CriterionAnswer(criterion_id=cid, status="confirmed", strength="direct",
                                   evidence=Evidence(quote=answer_for, source_url=source)) for cid in ids]
        return types.SimpleNamespace(output_parsed=FollowUpResearch(answers=answers), output=[], model="gpt-4.1-mini",
                                     usage=types.SimpleNamespace(input_tokens=100, output_tokens=10,
                                                                 input_tokens_details=None, output_tokens_details=None))
    return types.SimpleNamespace(responses=types.SimpleNamespace(parse=parse))


@pytest.mark.parametrize("url,strength", [("https://acme.com/bars", "direct"), ("https://news.example/acme", "indirect")])
def test_research_deeper_reads_what_search_found_even_without_a_cached_site(tmp_path, monkeypatch, url, strength):
    from prospect.research import Researcher
    from prospect.store import Store
    quote = "Our on-site bar program serves guests every night."
    page = Page(url, "page", "Bars", f"Bars. {quote} Come by.")
    page.found_for, page.third_party = "bar", not url.startswith("https://acme.com")
    fake = FakeProvider("tavily", [], [page])
    monkeypatch.setattr(sources, "get", lambda key: fake if key == "tavily" else None)
    store = Store(tmp_path / "d.db")
    icp = icp_of(BAR, crit("other", "Something else", required=False, weight=70))
    run_id = store.create_run("p", icp, [{"domain": "acme.com"}], source="live")
    answers, pages, info, new_ids = Researcher(store)._follow_up(
        run_id, "acme.com", {}, [Page("https://acme.com", "homepage", "", "")], {}, icp, _page_reader(quote),
        lambda: True, None, facts=[], paid=True, company_id="acme.com", name="Acme", deeper={"bar"})
    assert info["search_pages"] == [url] and answers["bar"]["status"] == "confirmed"
    assert answers["bar"]["strength"] == strength  # another site's page supports, never states
    assert "other" not in answers  # only the criterion asked about


def test_technology_slugs_come_only_from_the_checked_catalog_map():
    from prospect.technology import categories_full
    tools = {t for c in categories_full().values() for t in c["tools"]}
    known = theirstack.slug_map()
    assert set(known) == tools  # every catalogue tool is decided: slugs, or [] when TheirStack doesn't track it
    asked = theirstack.tool_slugs(list(categories_full()))
    assert asked and set(asked) <= {s for v in known.values() for s in v}
    assert all(s == s.lower() and " " not in s and "/" not in s for s in asked)


def test_a_technology_theirstack_returns_maps_back_to_the_catalogue_tool():
    tool, slugs = next((t, v) for t, v in theirstack.slug_map().items() if v)
    from prospect.technology import categories_full
    cat = next(k for k, c in categories_full().items() if tool in c["tools"])
    row = {**COMPANY, "technologies_found": [{"technology": {"slug": slugs[0], "name": tool}, "confidence": "high",
                                              "jobs": 4}]}
    tech = [o for o in theirstack.observe_company("acme.com", row, [cat]) if o["category"] == "technology"]
    assert [(o["attribute"], o["value"]["tool"]) for o in tech] == [(cat, tool)]


@pytest.mark.parametrize("raw,expected", [("  abc123\n", "abc123"), ('"abc123"', "abc123"), ("'abc123' ", "abc123"),
                                          ("", ""), (None, "")])
def test_provider_keys_are_tidied_of_what_pasting_adds(monkeypatch, raw, expected):
    if raw is None:
        monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    else:
        monkeypatch.setenv("TAVILY_API_KEY", raw)
    assert sources.env_key("TAVILY_API_KEY") == expected
    assert tavily.Tavily().available()[0] is bool(expected)


def test_the_owner_sees_which_provider_keys_are_set_never_their_values(monkeypatch):
    from fastapi.testclient import TestClient

    from api import app
    secret_t, secret_s = "tvly-secret-value-123", "ts-secret-value-456"
    monkeypatch.setenv("TAVILY_API_KEY", secret_t)
    monkeypatch.setenv("THEIRSTACK_API_KEY", "")
    monkeypatch.setattr(sources, "_REGISTRY", [p for p in sources._REGISTRY if p.key not in ("tavily", "theirstack")])
    sources.register(tavily.TavilyProvider())
    sources.register(theirstack.TheirStackProvider())
    monkeypatch.setenv("LIVE_ACCESS_CODE", "owner-code")
    client = TestClient(app)
    owner = client.get("/api/config", headers={"x-access-code": "owner-code"})
    body = owner.text
    assert secret_t not in body and secret_s not in body
    got = owner.json()["providers"]
    assert got["tavily"]["configured"] is True and got["theirstack"] == {
        **got["theirstack"], "configured": False, "reason": "no THEIRSTACK_API_KEY", "ready": False}
    assert got["mode"] == config.PAID_LOOKUPS
    assert client.get("/api/config").json()["providers"] is None  # a visitor learns nothing about them


def test_on_a_host_without_the_shared_database_paid_lookups_say_why_not(monkeypatch, tmp_path):
    from prospect.store import Store
    monkeypatch.setenv("VERCEL", "1")
    got = sources.status(Store(tmp_path / "x.db"))
    assert got["caps_shared"] is False and "Postgres" in got["why_not"]
    assert got["tavily"]["ready"] is False and got["theirstack"]["ready"] is False
