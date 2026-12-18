"""Intent routing: only clear, actionable requests trigger research or paid calls."""

import pytest
from fastapi.testclient import TestClient

import api
from api import app
from prospect import agent
from prospect.icp import DEFAULT_ICP
from tests.helpers import start_run
from prospect.intent import quick_intent, route_followup

client = TestClient(app)
DEMO_PROMPT = client.get("/api/config").json()["demo"]["prompt"]


def turn(action, message="", plan=None, seller=None, segments=()):
    """What prospect.strategist.next_turn returns."""
    return {"action": action, "message": message, "seller": seller, "segments": list(segments),
            "search": None, "plan": plan}


def plan(**fields):
    base = {"product": "AI companion app", "customer_type": None, "location": None, "asked_to_find": True,
            "wants_contacts": False, "target_roles": [], "requested_count": None, "request": "", "search_query": "",
            "segment": "", "count": 3, "exclude_domains": []}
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
    monkeypatch.setattr(api, "next_turn", lambda *a, **k: pytest.fail("strategist called"))
    r = client.post("/api/icp", json={"prompt": text, "discover": True}).json()
    assert r["action"] == "none" and "icp" not in r and paid == []


@pytest.mark.parametrize("text", ["Hi", "Thanks", "asdfgh"])
def test_after_research_casual_messages_change_nothing(paid, demo_run, text):
    before = client.get(f"/api/runs/{demo_run}").json()
    r = client.post(f"/api/runs/{demo_run}/chat", json={"message": text}).json()
    after = client.get(f"/api/runs/{demo_run}").json()
    assert r["intent"] in ("greeting", "invalid") and r["actions"] == [] and r["reply"] == ""
    assert after["messages"] == before["messages"] and after["companies"] == before["companies"] and paid == []


# --- 2. Before research the strategist decides: recommend, ask or search ------------------

@pytest.mark.parametrize("text", ["yes", "sure", "no", "you tell me", "I'm not sure", "ok"])
def test_after_a_question_every_reply_goes_to_the_strategist(text):
    assert quick_intent(text, awaiting_answer=True) is None


def test_a_recommendation_continues_the_conversation(paid, monkeypatch):
    seller = {"company": "Augmentus", "website": "augmentus.tech", "offering": "AI robot programming",
              "use_cases": ["welding"], "sources": ["https://augmentus.tech"]}
    segments = [{"name": "aerospace coating shops", "why": "w", "decision_makers": ["Head of automation"],
                 "buying_signals": ["new lines"]}]
    monkeypatch.setattr(api, "next_turn", lambda *a, **k: (
        turn("recommend", "Augmentus programs robots...\n- Aerospace coating shops", seller=seller, segments=segments),
        {"calls": 2, "cost_usd": 0.003}))
    monkeypatch.setattr(api, "generate_icp", lambda *a, **k: pytest.fail("criteria drafted"))
    r = client.post("/api/icp", json={"prompt": "for company Augmentus.tech", "discover": True}).json()
    assert r["intent"] == "product_exploration" and r["clarify"].startswith("Augmentus programs robots") and "icp" not in r
    assert r["usage"]["cost_usd"] == 0.003  # tracked
    # What was learned about the seller is kept for the rest of the conversation.
    assert api.store.get_meta(f"brief:{r['session_id']}") == {"seller": seller, "segments": segments}


def test_the_conversation_and_what_was_learned_reach_the_next_turn(paid, monkeypatch):
    seen = []

    def fake(message, history, brief, **k):
        seen.append((message, history, brief))
        if len(seen) == 1:
            return turn("recommend", "Try aerospace shops?", seller={"company": "A", "website": "a.tech"},
                        segments=[{"name": "aerospace shops"}]), {"calls": 1, "cost_usd": 0.001}
        return turn("search", "Looking for aerospace shops.", plan=plan(customer_type="aerospace shops",
                    request="Find aerospace shops for A's robot software", exclude_domains=["a.tech"])), {"calls": 1}

    monkeypatch.setattr(api, "next_turn", fake)
    monkeypatch.setattr(api, "generate_icp", lambda text, usage_out=None, **k: DEFAULT_ICP)
    first = client.post("/api/icp", json={"prompt": "for a.tech", "discover": True}).json()
    history = [{"role": "user", "text": "for a.tech"}, {"role": "assistant", "text": first["clarify"]}]
    r = client.post("/api/icp", json={"prompt": "yes", "discover": True, "history": history,
                                      "session_id": first["session_id"]}).json()
    assert seen[1][0] == "yes" and seen[1][1] == history
    assert seen[1][2]["seller"]["website"] == "a.tech" and seen[1][2]["segments"] == [{"name": "aerospace shops"}]
    assert r["intent"] == "company_discovery" and r["plan_id"] and r["prompt"] == "Find aerospace shops for A's robot software"
    assert r["usage"]["calls"] == 2  # both turns counted toward the run's planning cost


# --- 3./4. Actionable requests and results-phase routing --------------------------------

def test_find_chicago_animal_rescues_goes_straight_to_discovery(paid, monkeypatch):
    monkeypatch.setattr(api, "next_turn", lambda *a, **k: (
        turn("search", "Looking.", plan=plan(customer_type="animal rescues", location="Chicago",
                                             request="Find Chicago animal rescues")), {"calls": 1}))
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
    researcher = Researcher(store, client_factory=lambda: c, scrape=lambda url, **kw: scrape_company(
        url, session=FakeSession(SITES), url_check=lambda u: None, **kw))
    disc = Discoverer(store, researcher, ContactResearcher(store, client_factory=lambda: c, fetcher_factory=fetchers()),
                      client_factory=lambda: c, fetcher_factory=fetchers(), url_check=lambda u: None)
    rid = disc.start("p", DEFAULT_ICP, disc.save_plan({**PLAN, "wants_contacts": False}, {}), background=False)
    view = run_view(store.get_run(rid), store)
    assert view["discovery"]["steps"][3]["state"] == "skipped" and view["contacts_job"] is None
