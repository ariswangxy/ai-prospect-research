"""Company discovery: web search candidates -> verified websites -> research -> contacts. No network."""

from types import SimpleNamespace

import pytest

from prospect.contacts import ContactResearcher
from prospect.discovery import Discoverer, _Candidate, _Candidates, cost_report, name_on_page, verify_candidate
from prospect.enrichment import CompanyResearch
from prospect.icp import DEFAULT_ICP
from prospect.research import Researcher, run_view
from prospect.scraper import PoliteFetcher
from prospect.store import Store
from tests.fakes import FakeSession
from tests.helpers import acme_research

SITES = {
    "https://acme.com": "<title>Acme Wealth</title><a href='/team'>Our Team</a><p>Acme Wealth is an independent, "
                        "fee-only financial advisory firm.\nWe help high-net-worth families plan.</p>",
    "https://acme.com/team": "<div><h3>Jane Doe</h3><p>Foster Coordinator</p></div><div><h3>Bob Lee</h3><p>CEO</p></div>",
    "https://other.org": "<title>Something Else Entirely</title><p>Welcome</p>",
}
PLAN = {"product": "Pet foster app", "segment": "advisory firms", "location": None, "search_query": "advisory firms",
        "target_roles": ["Foster Coordinator"], "requested_count": 3, "count": 2}


@pytest.fixture(autouse=True)
def no_delay(monkeypatch):
    monkeypatch.setattr("prospect.config.DELAY_BETWEEN_REQUESTS", 0)


def fetchers():
    session = FakeSession(SITES)
    return lambda base: PoliteFetcher(base, session=session, url_check=lambda u: None)


def cand(name, site, found="https://example.org/list", excluded=False):
    return {"name": name, "official_website": site, "city": "Chicago", "why_it_matches": "Runs a foster program",
            "found_on": found, "kind": "robotics software vendor" if excluded else "advisory firm", "excluded": excluded}


class RoutingClient:
    """Fake OpenAI client: web search returns candidates, extraction returns Acme research."""

    def __init__(self, candidates):
        self.candidates = candidates
        self.calls = []
        self.responses = SimpleNamespace(parse=self.parse)

    def parse(self, **kwargs):
        self.calls.append(kwargs)
        usage = SimpleNamespace(input_tokens=8000, output_tokens=100)
        fmt = kwargs["text_format"]
        if fmt is _Candidates:
            search = SimpleNamespace(type="web_search_call", action=SimpleNamespace(
                sources=[SimpleNamespace(url="https://example.org/list")]))
            return SimpleNamespace(output=[search], usage=usage,
                                   output_parsed=_Candidates(candidates=[_Candidate(**c) for c in self.candidates]))
        if fmt is CompanyResearch:
            return SimpleNamespace(output=[], usage=usage, output_parsed=acme_research())
        return SimpleNamespace(output=[], usage=usage, output_parsed=SimpleNamespace(people=[]))


def test_name_check():
    assert name_on_page("Acme Wealth", "Acme Wealth", "")
    assert name_on_page("PAWS Chicago", "Home", "Welcome to PAWS Chicago, a no-kill shelter")
    assert not name_on_page("Acme Wealth", "Something Else Entirely", "Welcome")


def test_directories_and_social_sites_are_not_official_websites():
    company, reason = verify_candidate(cand("Acme", "https://www.facebook.com/acme"), fetchers(), lambda u: None)
    assert company is None and "directory" in reason


def test_website_must_load_and_show_the_name():
    ok, _ = verify_candidate(cand("Acme Wealth", "acme.com"), fetchers(), lambda u: None)
    assert ok["domain"] == "acme.com" and ok["discovery"]["found_on"] == "https://example.org/list"
    bad, reason = verify_candidate(cand("Acme Wealth", "other.org"), fetchers(), lambda u: None)
    assert bad is None and "name" in reason
    down, reason = verify_candidate(cand("Gone", "gone.org"), fetchers(), lambda u: None)
    assert down is None and "didn't load" in reason


def test_end_to_end_discovery_research_and_contacts(tmp_path):
    store = Store(tmp_path / "d.db")
    client = RoutingClient([cand("Facebook Page", "facebook.com/acme"), cand("Acme Wealth", "https://acme.com"),
                            cand("Acme Again", "acme.com"), cand("Other", "other.org")])
    researcher = Researcher(store, client_factory=lambda: client,
                            scrape=lambda url, **kw: __import__("prospect.scraper", fromlist=["scrape_company"]).scrape_company(
                                url, session=FakeSession(SITES), url_check=lambda u: None, **kw))
    contacts = ContactResearcher(store, client_factory=lambda: client, fetcher_factory=fetchers(), ai_enabled=lambda: False)
    disc = Discoverer(store, researcher, contacts, client_factory=lambda: client, fetcher_factory=fetchers(),
                      url_check=lambda u: None)
    plan_id = disc.save_plan(PLAN, {"calls": 2, "input_tokens": 500, "output_tokens": 200, "cost_usd": 0.0005})
    run_id = disc.start("Find advisory firms", DEFAULT_ICP, plan_id, background=False)

    view = run_view(store.get_run(run_id), store)
    assert view["source"] == "discovered" and view["state"] == "done"
    assert [c["domain"] for c in view["companies"]] == ["acme.com"]  # one verified, the rest rejected
    assert [c["result"].split(" ")[0] for c in view["discovery"]["candidates"]] == ["facebook.com", "Verified", "Duplicate", "The"]
    assert view["companies"][0]["score"] == 85 and view["companies"][0]["discovery"]["via"] == "web search"
    assert [s["state"] for s in view["discovery"]["steps"]] == ["done"] * 4
    assert [c["name"] for c in view["contacts"]][0] == "Jane Doe"

    costs = view["costs"]
    assert costs["parts"]["Web search"]["web_searches"] == 2  # 4 results for 5 wanted: searched again
    assert costs["total"]["calls"] == 2 + 2 + 1  # planning + two searches + one company extraction
    assert costs["total"]["cost_usd"] > 0.01 and costs["seconds"] is not None


def test_failure_is_reported_not_hidden(tmp_path):
    store = Store(tmp_path / "d.db")
    client = RoutingClient([cand("Other", "other.org")])
    disc = Discoverer(store, Researcher(store), ContactResearcher(store), client_factory=lambda: client,
                      fetcher_factory=fetchers(), url_check=lambda u: None)
    run_id = disc.start("x", DEFAULT_ICP, disc.save_plan(PLAN, {}), background=False)
    view = run_view(store.get_run(run_id), store)
    assert view["state"] == "done" and "No company websites could be confirmed" in view["discovery"]["error"]
    assert view["discovery"]["steps"][1]["state"] == "failed"


def test_cost_report_without_discovery():
    report = cost_report({"usage": {"calls": 2, "input_tokens": 10, "output_tokens": 5, "cost_usd": 0.01}}, None, None)
    assert report["total"]["calls"] == 2 and report["seconds"] is None


# --- second search, nested team pages, people found on the web ----------------------------

def test_searches_again_when_too_few_results():
    from prospect.discovery import search_companies
    from prospect.icp import DEFAULT_ICP

    class Short(RoutingClient):
        def parse(self, **kwargs):
            r = super().parse(**kwargs)
            if len(self.calls) == 2:  # second search: one new, one repeat
                r.output_parsed = _Candidates(candidates=[_Candidate(**cand("Other", "other.org")),
                                                          _Candidate(**cand("Acme again", "acme.com"))])
            return r

    client = Short([cand("Acme Wealth", "acme.com")])
    found, sources, usage = search_companies(PLAN, DEFAULT_ICP.criteria, client)
    assert [c["name"] for c in found] == ["Acme Wealth", "Other"]
    assert "Already found" in client.calls[1]["input"] and usage["web_searches"] == 2


def test_nested_team_links_suggest_their_parent_page():
    from prospect.team import candidate_team_urls
    html = '<a href="/about-us/leadership/board-of-directors">Board</a><a href="/how-to-help/foster/a/b">x</a>'
    assert candidate_team_urls(html, "https://x.org")[0] == "https://x.org/about-us/leadership"


def test_people_from_web_search_must_appear_on_their_source_page():
    from prospect.discovery import _WebPeople, _WebPerson, find_people_on_web
    pages = {"https://acme.com/team": SITES["https://acme.com/team"],
             "https://news.org/story": "<p>Mary Major, Foster Coordinator at Acme, said hello.</p>"}
    session = FakeSession(pages)

    class People:
        def __init__(self):
            self.responses = SimpleNamespace(parse=self.parse)

        def parse(self, **kwargs):
            people = [_WebPerson(name="Jane Doe", title="Foster Coordinator", source_url="https://acme.com/team"),
                      _WebPerson(name="Mary Major", title="Foster Coordinator", source_url="https://news.org/story?utm_source=openai"),
                      _WebPerson(name="Invented Person", title="Foster Coordinator", source_url="https://acme.com/team"),
                      _WebPerson(name="Lin Kedin", title="Foster Coordinator", source_url="https://www.linkedin.com/in/x")]
            return SimpleNamespace(output=[SimpleNamespace(type="web_search_call")], output_parsed=_WebPeople(people=people),
                                   usage=SimpleNamespace(input_tokens=8000, output_tokens=50))

    people, usage, log = find_people_on_web({"domain": "acme.com", "name": "Acme"}, ["Foster Coordinator"], People(),
                                            lambda base: PoliteFetcher(base, session=session, url_check=lambda u: None),
                                            url_check=lambda u: None)
    assert [(p["name"], p["evidence"]["third_party"]) for p in people] == [("Jane Doe", False), ("Mary Major", True)]
    assert [r["result"].split(" ")[0] for r in log] == ["Verified", "Verified", "Source", "Not"]
    assert usage["web_searches"] == 1 and people[0]["method"] == "web search"


def test_each_web_search_call_is_capped(monkeypatch):
    """One model call with web search can run many billed searches: every call sets max_tool_calls."""
    from prospect import config, discovery, strategist
    client = RoutingClient([cand("Acme Wealth", "acme.com")])
    discovery.search_companies({**PLAN, "count": 1}, DEFAULT_ICP.criteria, client)
    assert client.calls and all(c["max_tool_calls"] == config.DISCOVERY_MAX_SEARCHES for c in client.calls)

    seen = []

    class Strategist:
        responses = SimpleNamespace(parse=lambda **k: seen.append(k) or SimpleNamespace(
            output=[], usage=SimpleNamespace(input_tokens=1, output_tokens=1),
            output_parsed=strategist.Turn.model_validate({
                "action": "ask", "message": "Who do you sell for?", "seller": None, "segments": [], "search": None})))
    strategist.next_turn("find customers", client=Strategist())
    assert seen[0]["max_tool_calls"] == config.STRATEGIST_MAX_SEARCHES

    people = []
    web = SimpleNamespace(responses=SimpleNamespace(parse=lambda **k: people.append(k) or SimpleNamespace(
        output=[], usage=SimpleNamespace(input_tokens=1, output_tokens=1), output_parsed=SimpleNamespace(people=[]))))
    discovery.find_people_on_web({"domain": "acme.com", "name": "Acme"}, ["CEO"], web, fetchers())
    assert people[0]["max_tool_calls"] == config.PEOPLE_MAX_SEARCHES
