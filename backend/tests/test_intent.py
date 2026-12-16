"""Intent routing: only clear, actionable requests trigger research or paid calls."""

import pytest
from fastapi.testclient import TestClient

import api
from api import app
from prospect import agent
from prospect.icp import DEFAULT_ICP
from tests.helpers import start_run
from prospect.intent import ASK_CUSTOMER, ASK_LOCATION, quick_intent, readiness, route_followup

client = TestClient(app)
DEMO_PROMPT = client.get("/api/config").json()["demo"]["prompt"]


def plan(**fields):
    base = {"product": "AI companion app", "customer_type": None, "location": None, "asked_to_find": False,
            "wants_contacts": False, "target_roles": [], "requested_count": None, "request": "", "search_query": "",
            "segment": "", "count": 3}
    return {**base, **fields}


@pytest.fixture
def paid(monkeypatch):
    """Pretend a key is set, and count every paid call. Nothing reaches OpenAI."""
    calls = []
    monkeypatch.setattr(api.config, "openai_enabled", lambda: True)
    monkeypatch.setattr("prospect.access.has_access", lambda request: True)

    def no_openai(*a, **k):
        calls.append("OpenAI")
        raise AssertionError("no OpenAI client should be created")

    monkeypatch.setattr(api, "OpenAI", no_openai)
    monkeypatch.setattr(agent, "OpenAI", no_openai)
    return calls


@pytest.fixture
def demo_run():
    icp = client.post("/api/icp", json={"prompt": DEMO_PROMPT, "use_demo": True}).json()["icp"]
    return start_run(client, {"prompt": DEMO_PROMPT, "icp": icp, "use_demo": True})


# --- 1. Greetings, acknowledgements, nonsense: no action, $0 ----------------------------

@pytest.mark.parametrize("text, intent", [
    ("Hi", "greeting"), ("hello!", "greeting"), ("Hey there", "greeting"), ("Thanks", "greeting"),
    ("thank you so much", "greeting"), ("OK", "greeting"), ("test", "greeting"), ("asdfgh", "invalid"),
    ("qwerty", "invalid"), ("zzzzzz", "invalid"), ("", "invalid"), ("   ", "invalid"), ("???", "invalid"),
    ("42", "invalid"),
])
def test_casual_and_meaningless_messages_are_caught_locally(text, intent):
    assert quick_intent(text) == intent


@pytest.mark.parametrize("text", ["Chicago", "3", "anywhere", "animal rescues"])
def test_short_replies_count_as_answers_after_a_question(text):
    assert quick_intent(text, awaiting_answer=True) is None


@pytest.mark.parametrize("text", ["Hi", "Thanks", "asdfgh"])
def test_before_research_casual_messages_cost_nothing(paid, monkeypatch, text):
    monkeypatch.setattr(api, "plan_search", lambda *a, **k: pytest.fail("planning call made"))
    r = client.post("/api/icp", json={"prompt": text, "discover": True}).json()
    assert r["action"] == "none" and "icp" not in r and paid == []


@pytest.mark.parametrize("text", ["Hi", "Thanks", "asdfgh"])
def test_after_research_casual_messages_change_nothing(paid, demo_run, text):
    before = client.get(f"/api/runs/{demo_run}").json()
    r = client.post(f"/api/runs/{demo_run}/chat", json={"message": text}).json()
    after = client.get(f"/api/runs/{demo_run}").json()
    assert r["intent"] in ("greeting", "invalid") and r["actions"] == [] and r["reply"] == ""
    assert after["messages"] == before["messages"] and after["companies"] == before["companies"] and paid == []


# --- 2. Incomplete requests: one short question, no search ------------------------------

def test_i_sell_software_asks_who_to_sell_to(paid, monkeypatch):
    monkeypatch.setattr(api, "plan_search", lambda *a, **k: (plan(product="software"), {"calls": 1, "cost_usd": 0.0002}))
    monkeypatch.setattr(api, "generate_icp", lambda *a, **k: pytest.fail("criteria drafted"))
    r = client.post("/api/icp", json={"prompt": "I sell software", "discover": True}).json()
    assert r["intent"] == "product_exploration" and r["clarify"] == ASK_CUSTOMER and "icp" not in r
    assert r["usage"]["cost_usd"] == 0.0002  # the one planning call is tracked


def test_customer_without_place_asks_where_once():
    p = plan(customer_type="animal rescues")
    assert readiness(p, []) == ("research_clarification", ASK_LOCATION)
    answered = [{"role": "user", "text": "I sell to animal rescues"}, {"role": "assistant", "text": ASK_LOCATION}]
    assert readiness(p, answered) == ("company_discovery", None)  # "anywhere" or unclear: don't ask again
    assert readiness(plan(customer_type="animal rescues", asked_to_find=True), []) == ("company_discovery", None)


def test_answer_to_a_question_continues_the_same_request(paid, monkeypatch):
    seen = {}

    def fake_plan(prompt, history=(), **k):
        seen["history"] = history
        return plan(customer_type="animal rescues", location="Chicago",
                    request="Find animal rescues in Chicago"), {"calls": 1, "cost_usd": 0.0002}

    monkeypatch.setattr(api, "plan_search", fake_plan)
    monkeypatch.setattr(api, "generate_icp", lambda text, usage_out=None, **k: (
        usage_out.update(calls=1, cost_usd=0.0003), DEFAULT_ICP)[1] if usage_out is not None else DEFAULT_ICP)
    first = client.post("/api/icp", json={"prompt": "I sell my app to animal rescues", "discover": True,
                                          "session_id": "s1"}).json()
    history = [{"role": "user", "text": "I sell my app to animal rescues"}, {"role": "assistant", "text": ASK_LOCATION}]
    r = client.post("/api/icp", json={"prompt": "Chicago", "discover": True, "history": history,
                                      "session_id": "s1"}).json()
    assert seen["history"] == history and r["intent"] == "company_discovery" and r["plan_id"]
    assert r["prompt"] == "Find animal rescues in Chicago"
    assert r["usage"]["calls"] >= 2 and first.get("icp") is not None  # the fake is ready on the first turn too


# --- 3./4. Actionable requests and results-phase routing --------------------------------

def test_find_chicago_animal_rescues_goes_straight_to_discovery(paid, monkeypatch):
    monkeypatch.setattr(api, "plan_search", lambda *a, **k: (
        plan(customer_type="animal rescues", location="Chicago", asked_to_find=True,
             request="Find Chicago animal rescues"), {"calls": 1}))
    monkeypatch.setattr(api, "generate_icp", lambda *a, **k: DEFAULT_ICP)
    r = client.post("/api/icp", json={"prompt": "Find Chicago animal rescues", "discover": True}).json()
    assert r["intent"] == "company_discovery" and "clarify" not in r and r["plan_id"]
    assert route_followup("Find Chicago animal rescues") == ("company_discovery", {"prompt": "Find Chicago animal rescues"})


def test_find_their_foster_coordinators_is_contact_discovery(paid, demo_run, monkeypatch):
    assert route_followup("Find their foster coordinators") == (
        "contact_discovery", {"persona": "foster coordinators", "scope": "all"})
    r = client.post(f"/api/runs/{demo_run}/chat", json={"message": "Find their foster coordinators"}).json()
    assert r["intent"] == "contact_discovery" and r["mode"] == "local" and paid == []
    action = r["actions"][0]  # the browser then streams POST /contacts with these
    assert action["type"] == "find_contacts" and action["persona"] == "foster coordinators"
    assert len(action["domains"]) == 7 and action["search_web"] is False


def test_show_high_fit_companies_filters_locally(paid, demo_run, monkeypatch):
    monkeypatch.setattr(agent, "chat", lambda *a, **k: pytest.fail("agent called"))
    r = client.post(f"/api/runs/{demo_run}/chat", json={"message": "Show high-fit companies"}).json()
    assert r["intent"] == "filter" and r["actions"][0]["type"] == "filter" and len(r["actions"][0]["domains"]) == 2
    assert r["actions"][0]["label"] == "Fit: High" and paid == []


def test_export_results_returns_a_csv(paid, demo_run, monkeypatch):
    monkeypatch.setattr(agent, "chat", lambda *a, **k: pytest.fail("agent called"))
    r = client.post(f"/api/runs/{demo_run}/chat", json={"message": "Export results"}).json()
    assert r["intent"] == "export" and r["actions"][0]["type"] == "export" and paid == []
    assert client.get(r["actions"][0]["url"]).text.startswith("Company,Website")


@pytest.mark.parametrize("text, intent", [
    ("Show high-fit companies", "filter"), ("only medium fit", "filter"), ("Export results", "export"),
    ("download the contacts as csv", "export"), ("Find decision-makers at all high-fit companies", "contact_discovery"),
    ("Who is the CEO at Plancorp?", "contact_discovery"), ("Find 3 dental clinics in Austin", "company_discovery"),
    ("Why did you rank Plancorp highly?", "follow_up"), ("Which of these mention retirement planning?", "follow_up"),
])
def test_results_phase_routing(text, intent):
    assert route_followup(text)[0] == intent


def test_follow_up_questions_reuse_research_and_track_cost(demo_run, monkeypatch):
    monkeypatch.setattr(agent, "chat", lambda ctx, m, h, **k: {"reply": "Because…", "actions": [], "mode": "agent",
                                                          "usage": {"calls": 1, "input_tokens": 900, "output_tokens": 40,
                                                                    "cost_usd": 0.0004}})
    client.post(f"/api/runs/{demo_run}/chat", json={"message": "Why did you rank Plancorp highly?"})
    costs = client.get(f"/api/runs/{demo_run}").json()["costs"]
    assert costs["parts"]["Follow-up questions"]["calls"] == 1 and costs["total"]["cost_usd"] >= 0.0004


# --- 5. No duplicate runs, no unrequested contact research ------------------------------

def test_a_plan_starts_only_one_run(tmp_path):
    from prospect.contacts import ContactResearcher
    from prospect.discovery import Discoverer
    from prospect.icp import DEFAULT_ICP
    from prospect.research import Researcher
    from prospect.store import Store
    store = Store(tmp_path / "d.db")
    disc = Discoverer(store, Researcher(store), ContactResearcher(store), client_factory=lambda: None)
    disc._run = lambda *a: None  # don't search
    pid = disc.save_plan(plan(customer_type="x"), {})
    assert disc.start("p", DEFAULT_ICP, pid, background=False) == disc.start("p", DEFAULT_ICP, pid, background=False)


def test_contacts_are_only_researched_when_asked(tmp_path):
    from tests.test_discovery import PLAN, RoutingClient, cand, fetchers, SITES, FakeSession
    from prospect.contacts import ContactResearcher
    from prospect.discovery import Discoverer
    from prospect.icp import DEFAULT_ICP
    from prospect.research import Researcher, run_view
    from prospect.scraper import scrape_company
    from prospect.store import Store
    store = Store(tmp_path / "d.db")
    c = RoutingClient([cand("Acme Wealth", "acme.com")])
    researcher = Researcher(store, client_factory=lambda: c, scrape=lambda url: scrape_company(
        url, session=FakeSession(SITES), url_check=lambda u: None))
    disc = Discoverer(store, researcher, ContactResearcher(store, client_factory=lambda: c, fetcher_factory=fetchers()),
                      client_factory=lambda: c, fetcher_factory=fetchers(), url_check=lambda u: None)
    rid = disc.start("p", DEFAULT_ICP, disc.save_plan({**PLAN, "wants_contacts": False}, {}), background=False)
    view = run_view(store.get_run(rid), store)
    assert view["discovery"]["steps"][3]["state"] == "skipped" and view["contacts_job"] is None
