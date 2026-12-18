"""The single research agent: policy, tools, the tool loop and /api/chat. The model is
faked (a script of tool calls and replies); the tools run the real pipeline against fake
websites and a fake search. No network."""

import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import api
from prospect import access, config, limits, state, toolkit
from prospect.contacts import ContactResearcher
from prospect.limits import MESSAGE, SEARCH
from prospect.policy import LimitReached, Policy
from prospect.research import Researcher, run_view
from prospect.research_agent import run_turn
from prospect.scraper import ScrapeResult
from prospect.store import Store
from prospect.toolkit import ToolContext, specs
from tests.helpers import PAGES, fake_scrape
from tests.test_discovery import RoutingClient, cand, fetchers

CRITERIA = [{"label": "Financial advisory firm", "description": "Gives financial advice", "weight": 40,
             "required": True, "basis": "fit"},
            {"label": "Independent firm", "description": "Independently owned", "weight": 30,
             "required": False, "basis": "fit"},
            {"label": "Serves HNW individuals and families", "description": "Wealthy clients", "weight": 30,
             "required": False, "basis": "need"}]
TARGET = {"seller": None, "segment": "wealth managers for affluent families", "location": None, "exclude": None,
          "why": "they need planning software", "criteria": CRITERIA, "assumptions": ["Location anywhere"]}


@pytest.fixture(autouse=True)
def no_delay(monkeypatch):
    monkeypatch.setattr("prospect.config.DELAY_BETWEEN_REQUESTS", 0)


class Allowances:
    """Fake visitor allowances: counts what was taken and given back."""

    def __init__(self, search=3, message=10):
        self.left = {SEARCH: search, MESSAGE: message}
        self.taken = []

    def __call__(self, kind):
        if self.left[kind] <= 0:
            return None
        self.left[kind] -= 1
        self.taken.append(kind)

        def refund():
            self.left[kind] += 1
            self.taken.remove(kind)
        return refund


def make(tmp_path, said=("I sell planning software",), allowance=None, spent=0.0, candidates=(), **policy_kw):
    store = Store(tmp_path / "t.db")
    session = state.new_session()
    for text in said:
        state.add_message(session, "user", text)
    policy = Policy(store, session, allowance=allowance, spent=lambda: spent, **policy_kw)
    tools_client = RoutingClient(list(candidates))
    events = []
    ctx = ToolContext(store=store, session=session, policy=policy, client=tools_client,
                      researcher=Researcher(store, scrape=fake_scrape),
                      contacts=ContactResearcher(store, fetcher_factory=fetchers()),
                      emit=events.append, fetcher_factory=fetchers(), url_check=lambda u: None, scrape=fake_scrape)
    return ctx, events


# ---------------------------------------------------------------------------
# Policy
# ---------------------------------------------------------------------------

def test_a_turn_costs_a_message_and_the_first_paid_tool_turns_it_into_one_search(tmp_path):
    allow = Allowances()
    ctx, _ = make(tmp_path, allowance=allow)
    ctx.session["icp"], ctx.session["target"] = {"criteria": []}, {"segment": "x"}
    ctx.policy.begin()
    assert allow.taken == [MESSAGE]
    assert ctx.policy.check("discover_companies", {}) is None
    assert allow.taken == [SEARCH]  # the message was given back
    assert ctx.policy.check("research_companies", {}) is None
    assert allow.taken == [SEARCH] and ctx.policy.charged == SEARCH  # one request, one search


def test_out_of_messages_or_searches(tmp_path):
    ctx, _ = make(tmp_path, allowance=Allowances(message=0))
    with pytest.raises(LimitReached, match="free messages"):
        ctx.policy.begin()
    allow = Allowances(search=0)
    ctx, _ = make(tmp_path, allowance=allow)
    ctx.session["icp"], ctx.session["target"] = {"criteria": []}, {"segment": "x"}
    ctx.policy.begin()
    assert "free searches" in ctx.policy.check("discover_companies", {})
    assert allow.taken == [MESSAGE]  # still charged as a message


def test_code_holders_are_not_limited_but_the_daily_cap_applies_to_everyone(tmp_path):
    ctx, _ = make(tmp_path, allowance=None, spent=config.MAX_DAILY_SPEND_USD)
    ctx.session["icp"], ctx.session["target"] = {"criteria": []}, {"segment": "x"}
    ctx.policy.begin()
    assert ctx.policy.check("discover_companies", {}) == access.OVER_BUDGET
    assert ctx.policy.check("set_target", {"segment": "x", "criteria": [1]}) is None  # free tools still work


def test_a_failed_turn_gives_the_message_back(tmp_path):
    allow = Allowances()
    ctx, _ = make(tmp_path, allowance=allow)
    ctx.policy.begin()
    ctx.policy.failed()
    assert allow.taken == []


def test_reads_only_the_sellers_site(tmp_path):
    ctx, _ = make(tmp_path, said=["I work at Northwind. Find customers", "also see docs.contoso.io"])
    check = lambda url: ctx.policy.check("read_website", {"url": url})  # noqa: E731
    assert check("northwind.ai") is None          # the name they wrote
    assert check("https://contoso.io/pricing") is None  # a site they wrote (its parent domain)
    assert "Only the seller's own website" in check("randomprospect.com")
    ctx.session["seller"] = {"company": "Northwind", "website": "https://platform.northwind.ai"}
    assert check("northwind.ai/blog") is None


def test_the_seller_must_be_a_company_the_user_named(tmp_path):
    ctx, _ = make(tmp_path, said=["I work at Northwind Labs. Find me potential customers."])
    assert ctx.policy.check("save_seller", {"company": "Northwind", "website": None}) is None
    assert "company the user named" in ctx.policy.check("save_seller", {"company": "Fabrikam", "website": None})


def test_a_named_seller_is_researched_before_targeting(tmp_path):
    ctx, _ = make(tmp_path, said=["I work at Northwind. Find me potential customers."])
    args = {"seller": "Northwind", "segment": "x", "criteria": [1]}
    assert "Call save_seller now" in ctx.policy.check("set_target", args)
    ctx.session["seller"] = {"company": "Northwind Labs", "website": None}
    assert ctx.policy.check("set_target", args) is None
    assert ctx.policy.check("set_target", {**args, "seller": None}) is None  # no seller named: describe-only


def test_contacts_only_when_the_user_asked(tmp_path):
    ctx, _ = make(tmp_path, said=["Find advisory firms and their CEOs"])
    ctx.session["run_id"] = "r1"
    assert "only when the user asks" in ctx.policy.check("find_contacts", {"requested_by_user": "find decision makers"})
    assert ctx.policy.check("find_contacts", {"requested_by_user": "their CEOs"}) is None
    # One contact search per turn: a second is refused, so a turn can't multiply the cost.
    assert "already searched" in ctx.policy.check("find_contacts", {"requested_by_user": "find the CEOs of advisory firms"})


def test_per_turn_caps_and_time_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "AGENT_MAX_DISCOVERIES", 1)
    clock = iter([0, 0, 0, 1e6, 1e6]).__next__
    ctx, _ = make(tmp_path, clock=clock)
    ctx.session["icp"], ctx.session["target"] = {"criteria": []}, {"segment": "x"}
    assert ctx.policy.check("discover_companies", {}) is None
    assert "No more discovery" in ctx.policy.check("discover_companies", {})
    assert "Out of time" in ctx.policy.check("set_target", {"segment": "x", "criteria": [1]})


def test_the_agents_own_web_search_is_only_for_the_seller(tmp_path):
    ctx, _ = make(tmp_path)
    assert ctx.policy.may_search_web()
    ctx.policy.check("set_target", {"segment": "x", "criteria": [1]})
    assert not ctx.policy.may_search_web()  # prospects come from discover_companies
    ctx, _ = make(tmp_path)
    ctx.session["seller"] = {"company": "Seller"}
    assert not ctx.policy.may_search_web()


def test_one_model_call_cant_run_more_searches_than_the_turn_has_left(tmp_path):
    ctx, _ = make(tmp_path, said=())
    ctx.policy.counts["web_searches"] = config.AGENT_MAX_WEB_SEARCHES - 1
    agent = Agent("ok")
    run_turn(ctx.session, "I work at Northwind", ctx, client=agent)
    assert agent.calls[0]["max_tool_calls"] == 1


def test_a_turn_stops_spending_at_its_ceiling(tmp_path):
    ctx, _ = make(tmp_path)
    ctx.session["icp"], ctx.session["target"] = {"criteria": []}, {"segment": "x"}
    ctx.policy.record({"cost_usd": config.AGENT_MAX_TURN_USD})
    assert "budget is used up" in ctx.policy.check("discover_companies", {})
    assert not ctx.policy.may_search_web()
    agent = Agent("Here's what I have.")
    run_turn(ctx.session, "more", ctx, client=agent)
    assert "tools" not in agent.calls[0]  # straight to the reply


def test_agent_calls_count_toward_the_daily_spend(tmp_path):
    ctx, _ = make(tmp_path, spent=None)
    ctx.policy.spent = lambda: access.spent_today(ctx.store)
    before = access.spent_today(ctx.store)
    ctx.policy.model_call({"calls": 1, "cost_usd": 0.25, "web_searches": 1})
    assert access.spent_today(ctx.store) == pytest.approx(before + 0.25)
    assert ctx.policy.counts["web_searches"] == 1 and ctx.session["usage"]["cost_usd"] == 0.25


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------

def test_tool_schemas_are_strict():
    for spec in specs():
        params = spec["parameters"]
        assert spec["strict"] and params["additionalProperties"] is False
        assert set(params["required"]) == set(params["properties"]), spec["name"]


def test_seller_facts_need_a_source_seen_in_this_conversation(tmp_path):
    ctx, _ = make(tmp_path, said=["I work at Acme"])
    toolkit.read_website_tool(ctx, {"url": "acme.com"})
    ctx.session["sources"].append("https://news.example/acme-funding")
    out = toolkit.save_seller(ctx, {"company": "Acme", "website": "acme.com", "summary": "Advisory", "facts": [
        {"text": "Fee-only advisory", "source_url": "https://acme.com", "quote": "fee-only financial advisory firm"},
        {"text": "Raised money", "source_url": "https://news.example/acme-funding", "quote": None},
        {"text": "Made up", "source_url": "https://elsewhere.example", "quote": None}]})
    facts = ctx.session["seller"]["facts"]
    assert [f["verified"] for f in facts] == [True, False]
    assert out["saved"]["verified"] == 1
    assert out["rejected"][0]["text"] == "Made up"


def test_a_site_built_with_javascript_points_to_web_search(tmp_path):
    ctx, _ = make(tmp_path, said=["I work at Acme"])
    ctx.scrape = lambda url: ScrapeResult(url, pages=[PAGES[0].__class__("https://acme.com", "homepage", "Acme", "Acme")])
    out = toolkit.read_website_tool(ctx, {"url": "acme.com"})
    assert "Use web_search" in out["note"]


def test_set_target_normalises_weights_and_new_criteria_start_a_new_table(tmp_path):
    ctx, _ = make(tmp_path)
    out = toolkit.set_target(ctx, {**TARGET, "criteria": [{**c, "weight": 7} for c in CRITERIA]})
    assert sum(c["weight"] for c in out["icp"]["criteria"]) == 100
    ctx.session["run_id"] = "old"
    toolkit.set_target(ctx, {**TARGET, "segment": "hospitals"})
    assert ctx.session["run_id"] is None and ctx.session["target"]["segment"] == "hospitals"


def test_discovery_finds_confirms_and_researches_in_one_call(tmp_path):
    ctx, events = make(tmp_path, candidates=[cand("Acme Wealth", "acme.com"), cand("Gone", "gone.org")])
    ctx.session["seller"] = {"company": "Seller", "website": "https://seller.com"}
    toolkit.set_target(ctx, TARGET)
    out = toolkit.discover_companies(ctx, {"search_query": "advisory firms", "count": 2})
    assert [c["domain"] for c in out["found"]] == ["acme.com"]
    assert out["rejected"][0]["reason"].startswith("Website didn't load")
    meta = ctx.store.get_meta(f"run:{ctx.session['run_id']}")
    assert meta["usage"]["search"]["cost_usd"] > 0  # stored with the run, so the daily cap counts it
    assert "error" in toolkit.research_companies(ctx, {"websites": []})  # nothing left: already researched
    acme = out["results"][0]
    assert acme["fit"] == "High" and acme["evidence"][0]["quote"] and acme["evidence"][0]["evidence"] == "direct"
    assert "Searching the web for wealth managers for affluent families" in events
    assert ctx.policy.counts["researched"] == 1


def test_the_sellers_own_site_and_companies_already_found_are_skipped(tmp_path):
    ctx, _ = make(tmp_path, candidates=[cand("Acme Wealth", "acme.com")])
    ctx.session["seller"] = {"company": "Acme", "website": "https://www.acme.com"}
    toolkit.set_target(ctx, TARGET)
    out = toolkit.discover_companies(ctx, {"search_query": "q", "count": 1})
    assert out["found"] == [] and out["rejected"][0]["reason"] == "This is your own company"


def test_research_websites_the_user_gave(tmp_path):
    ctx, _ = make(tmp_path, said=["Score acme.com for me"])
    toolkit.set_target(ctx, TARGET)
    out = toolkit.research_companies(ctx, {"websites": ["https://acme.com/about"]})
    assert out["results"][0]["domain"] == "acme.com"
    again = toolkit.research_companies(ctx, {"websites": ["acme.com"]})
    assert "Nothing new" in again["error"]


def test_tool_errors_come_back_as_results(tmp_path):
    ctx, _ = make(tmp_path)
    assert "error" in toolkit.run_tool(ctx, "research_companies", {"websites": []})


# ---------------------------------------------------------------------------
# The loop
# ---------------------------------------------------------------------------

def call(name, args, i=0):
    return SimpleNamespace(type="function_call", name=name, call_id=f"{name}{i}", arguments=json.dumps(args))


def searched(query, *urls):
    return SimpleNamespace(type="web_search_call", action=SimpleNamespace(
        query=query, sources=[SimpleNamespace(url=u) for u in urls]))


class Agent:
    """Fake OpenAI client for the agent: each step is a list of output items or a reply."""

    def __init__(self, *script):
        self.script, self.calls = list(script), []
        self.responses = SimpleNamespace(create=self.create)

    def create(self, **kwargs):
        self.calls.append(kwargs)
        step = self.script.pop(0)
        usage = SimpleNamespace(input_tokens=2000, output_tokens=200)
        if isinstance(step, str):
            return SimpleNamespace(output=[], output_text=step, usage=usage, model="gpt-4.1-mini")
        return SimpleNamespace(output=step, output_text="", usage=usage, model="gpt-4.1-mini")


def outputs(kwargs):
    return [json.loads(i["output"]) for i in kwargs["input"] if isinstance(i, dict) and i.get("type") == "function_call_output"]


def test_one_message_end_to_end_with_one_search_charged(tmp_path):
    """'I work at X. Find me potential customers.': the seller is researched, a target set,
    companies found and scored, and the reply written, without a question in between."""
    allow = Allowances()
    ctx, events = make(tmp_path, said=(), allowance=allow, candidates=[cand("Acme Wealth", "acme.com")])
    ctx.scrape = lambda url: ScrapeResult(url, pages=[PAGES[0].__class__(
        "https://seller.ai", "homepage", "Seller", "Seller builds planning software for wealth managers. " * 12)])
    agent = Agent(
        [searched("Seller company", "https://news.example/seller"), call("read_website", {"url": "seller.ai"})],
        [call("save_seller", {"company": "Seller", "website": "seller.ai", "summary": "Planning software",
                              "facts": [{"text": "Planning software for wealth managers", "source_url": "https://seller.ai",
                                         "quote": "planning software for wealth managers"}]})],
        [call("set_target", {**TARGET, "seller": "Seller"})],
        [call("discover_companies", {"search_query": "independent advisory firms", "count": 3})],
        [call("research_companies", {"websites": []})],
        "Seller (seller.ai) builds planning software.\nAcme Wealth: High, 100.")
    ctx.policy.begin()
    reply = run_turn(ctx.session, "I work at Seller. Find me potential customers.", ctx, client=agent)
    assert reply.endswith("High, 100.")
    assert allow.taken == [SEARCH]
    view = run_view(ctx.store.get_run(ctx.session["run_id"]), ctx.store)
    assert [(c["domain"], c["fit"]) for c in view["companies"]] == [("acme.com", "High")]
    assert ctx.session["seller"]["facts"][0]["verified"] is True
    assert events[:2] == ["Searched the web for “Seller company”", "Reading seller.ai"]
    assert [m["role"] for m in ctx.session["messages"]] == ["user", "assistant"]
    assert ctx.policy.usage["calls"] >= 6 and ctx.policy.usage["web_searches"] >= 1
    assert any(t.get("type") == "web_search" for t in agent.calls[0]["tools"])


def test_refusals_go_back_to_the_model_and_it_adapts(tmp_path):
    ctx, _ = make(tmp_path, said=())
    agent = Agent([call("read_website", {"url": "someprospect.com"})], "I can't read that site.")
    run_turn(ctx.session, "I sell CRM software. Find customers.", ctx, client=agent)
    assert "Only the seller's own website" in outputs(agent.calls[1])[0]["refused"]


def test_the_last_step_has_no_tools_so_the_turn_always_ends_with_a_reply(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "AGENT_MAX_STEPS", 3)
    ctx, _ = make(tmp_path, said=())
    agent = Agent([call("query_results", {"fit": None, "min_score": None, "company": None})],
                  [call("query_results", {"fit": None, "min_score": None, "company": None}, 1)],
                  "Here's what I have. \x1b[3m")
    reply = run_turn(ctx.session, "show results", ctx, client=agent)
    assert "tools" not in agent.calls[2] and reply == "Here's what I have."


def test_permission_questions_and_half_finished_turns_are_sent_back_once(tmp_path):
    ctx, _ = make(tmp_path, said=())
    agent = Agent("I can find their CTOs. Would you like me to proceed?",
                  [call("query_results", {"fit": None, "min_score": None, "company": None})],
                  "Done.")
    assert run_turn(ctx.session, "show the results", ctx, client=agent) == "Done."
    nudge = [i["content"] for i in agent.calls[1]["input"] if isinstance(i, dict) and i.get("role") == "developer"]
    assert len(nudge) == 1 and "Don't ask for permission" in nudge[0] and ctx.trace[0] == {"review": nudge[0]}

    ctx, _ = make(tmp_path, said=())
    ctx.policy.used = ["read_website"]
    assert "stopped after researching the seller" in ctx.policy.review("Seller sells software. Next I'll search.")
    assert ctx.policy.review("Still not done.") is not None
    assert ctx.policy.review("Still not done.") is None  # at most twice per turn
    ctx, _ = make(tmp_path, said=())
    ctx.policy.used, ctx.policy.found = ["set_target", "discover_companies"], 0
    ctx.policy.counts["discoveries"] = 1
    assert "Try it once more" in ctx.policy.review("Nothing found.")
    ctx, _ = make(tmp_path, said=())
    ctx.policy.used = ["read_website"]
    assert ctx.policy.review("Which of its products are you selling?") is None  # a real question is fine
    ctx, _ = make(tmp_path, said=())
    ctx.policy.setbacks = 1  # e.g. no High-fit companies to search: asking about the others is fair
    assert ctx.policy.review("None are High fit. Would you like me to search the Medium ones?") is None


def test_later_turns_see_what_earlier_turns_established(tmp_path):
    ctx, _ = make(tmp_path, said=())
    ctx.session["seller"] = {"company": "Seller", "website": "https://seller.ai", "summary": "Planning software",
                             "facts": [{"text": "Planning software", "source_url": "https://seller.ai", "verified": True}]}
    toolkit.set_target(ctx, TARGET)
    agent = Agent("Sure.")
    run_turn(ctx.session, "Try hospitals instead", ctx, client=agent)
    brief = agent.calls[0]["instructions"]
    assert '"company": "Seller"' in brief and "Financial advisory firm (40)" in brief


def test_the_prompt_names_no_company_or_industry():
    from prospect.research_agent import INSTRUCTIONS
    for word in ("StepFun", "Stripe", "Augmentus", "shelter", "voice"):
        assert word.lower() not in INSTRUCTIONS.lower()


# ---------------------------------------------------------------------------
# /api/chat
# ---------------------------------------------------------------------------

http = TestClient(api.app)
_ips = iter(range(1, 250))


@pytest.fixture
def public(monkeypatch):
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.delenv("LIVE_ACCESS_CODE", raising=False)
    monkeypatch.setattr(api.config, "openai_enabled", lambda: True)
    monkeypatch.setattr(api.config, "DATABASE_URL", "postgresql://set")
    monkeypatch.setattr(access, "spent_today", lambda store: 0.0)
    monkeypatch.setattr("prospect.policy.spent_today", lambda store: 0.0)
    monkeypatch.setattr(api, "STREAM_INTERVAL", 0.01)
    monkeypatch.setattr(api, "OpenAI", lambda: None)
    return lambda: {"x-real-ip": f"203.0.113.{next(_ips)}"}


def events(response):
    assert response.status_code == 200, response.text
    return [json.loads(line) for line in response.text.splitlines() if line.strip()]


def used(headers):
    return {k: v["used"] for k, v in http.get("/api/config", headers=headers).json()["limits"].items()}


def test_chat_streams_progress_and_keeps_the_conversation(public, monkeypatch):
    seen = []

    def fake_turn(session, message, ctx):
        seen.append([m["text"] for m in session["messages"]])
        ctx.emit("Reading example.com")
        state.add_message(session, "user", message)
        state.add_message(session, "assistant", f"echo {message}")
        return f"echo {message}"

    monkeypatch.setattr(api, "run_turn", fake_turn)
    me = public()
    first = events(http.post("/api/chat", json={"message": "companies that need cheaper models"}, headers=me))
    sid = first[0]["session_id"]
    assert [e["type"] for e in first] == ["session", "progress", "message", "state", "done"]
    assert first[-1]["charged"] == "message" and used(me) == {"search": 0, "message": 1}
    events(http.post("/api/chat", json={"message": "for my company", "session_id": sid}, headers=me))
    assert seen[1] == ["companies that need cheaper models", "echo companies that need cheaper models"]
    saved = http.get(f"/api/sessions/{sid}").json()
    assert len(saved["messages"]) == 4 and "sources" not in saved


def test_chat_greetings_never_reach_the_agent(public, monkeypatch):
    monkeypatch.setattr(api, "run_turn", lambda *a: pytest.fail("agent called"))
    monkeypatch.setattr(api, "casual_reply", lambda *a, **k: ("Hello! What do you sell?", {"cost_usd": 0.0001}))
    out = events(http.post("/api/chat", json={"message": "hi"}, headers=public()))
    assert out[1] == {"type": "message", "text": "Hello! What do you sell?", "casual": True}


def test_chat_out_of_messages_and_failed_turns(public, monkeypatch):
    me = public()
    monkeypatch.setattr(limits, "limits", lambda: {SEARCH: 3, MESSAGE: 0, "smalltalk": 20})
    r = http.post("/api/chat", json={"message": "find advisory firms"}, headers=me)
    assert r.status_code == 429 and "free messages" in r.json()["detail"]
    monkeypatch.setattr(limits, "limits", lambda: {SEARCH: 3, MESSAGE: 10, "smalltalk": 20})

    def broken(session, message, ctx):
        raise RuntimeError("boom")
    monkeypatch.setattr(api, "run_turn", broken)
    out = events(http.post("/api/chat", json={"message": "find advisory firms"}, headers=me))
    assert out[1]["type"] == "error" and out[1]["status"] == 502
    assert used(me) == {"search": 0, "message": 0}  # nothing came of it


def test_chat_streams_the_table_as_it_fills(public, monkeypatch):
    def turn(session, message, ctx):
        toolkit.set_target(ctx, TARGET)
        toolkit._run(ctx)
        return "done"
    monkeypatch.setattr(api, "run_turn", turn)
    out = events(http.post("/api/chat", json={"message": "find advisory firms"}, headers=public()))
    runs = [e for e in out if e["type"] == "run"]
    assert runs and runs[-1]["view"]["icp"]["criteria"][0]["label"] == "Financial advisory firm"
    assert out[-2]["type"] == "state" and out[-2]["run_id"] == runs[-1]["view"]["id"]


def test_the_session_is_saved_after_every_tool_so_a_cut_off_turn_keeps_its_work(tmp_path):
    ctx, _ = make(tmp_path, said=())
    saves = []
    ctx.checkpoint = lambda: saves.append([m["text"] for m in ctx.session["messages"]])
    agent = Agent([call("set_target", TARGET)], "Stopping.", "Stopping.", "Stopping.")  # sent back twice, then ends
    run_turn(ctx.session, "Find advisory firms", ctx, client=agent)
    assert saves[0] == ["Find advisory firms"] and len(saves) == 2  # the message, then after set_target


def test_chat_pings_while_a_tool_is_slow(public, monkeypatch):
    import time as _time
    monkeypatch.setattr(api, "PING_SECONDS", 0.05)

    def slow(session, message, ctx):
        _time.sleep(0.3)
        return "done"
    monkeypatch.setattr(api, "run_turn", slow)
    out = events(http.post("/api/chat", json={"message": "find advisory firms"}, headers=public()))
    assert any(e["type"] == "ping" for e in out) and out[-1]["type"] == "done"


def _session_with_results():
    """A saved conversation whose table holds one researched company."""
    from prospect.icp import build_icp
    session = state.new_session()
    icp = build_icp("advisory firms", [(c["label"], c["description"], c["weight"]) for c in CRITERIA])
    run_id = api.store.create_run("p", icp, [{**api.new_company("https://acme.com"), "status": "done", "name": "Acme",
                                              "answers": {c.id: {"status": "confirmed", "quote": "q", "source_url": "https://acme.com", "note": None}
                                                          for c in icp.criteria[:1]}}], source="agent")
    api.store.set_run_state(run_id, "done")
    session.update(icp=icp.model_dump(), run_id=run_id, runs=[run_id])
    state.save(api.store, session)
    return session, icp


def test_new_weights_rescore_the_table_for_free(public, monkeypatch):
    session, icp = _session_with_results()
    me = public()
    heavier = icp.model_copy(deep=True)
    heavier.criteria[0].weight, heavier.criteria[1].weight = 70, 0
    views = events(http.post(f"/api/sessions/{session['id']}/criteria", json={"icp": heavier.model_dump()}, headers=me))
    assert views[-1]["id"] == session["run_id"] and views[-1]["companies"][0]["score"] == 70
    assert used(me) == {"search": 0, "message": 0}
    assert http.get(f"/api/sessions/{session['id']}").json()["icp"]["criteria"][0]["weight"] == 70


def test_changed_criteria_research_the_same_companies_again_as_one_search(public, monkeypatch):
    session, icp = _session_with_results()
    me = public()
    researched = []
    monkeypatch.setattr(api.researcher, "run", lambda run_id, icp, companies: (
        researched.append([c["domain"] for c in companies]), api.store.set_run_state(run_id, "done")))
    changed = icp.model_copy(deep=True)
    changed.criteria[0].label = "Registered investment adviser"
    views = events(http.post(f"/api/sessions/{session['id']}/criteria", json={"icp": changed.model_dump()}, headers=me))
    assert researched == [["acme.com"]] and views[-1]["id"] != session["run_id"]
    assert used(me) == {"search": 1, "message": 0}
    saved = http.get(f"/api/sessions/{session['id']}").json()
    assert saved["run_id"] == views[-1]["id"] and saved["runs"][0] == session["run_id"]


def test_criteria_must_be_valid_and_belong_to_results(public):
    session, icp = _session_with_results()
    broken = icp.model_copy(deep=True)
    broken.criteria[0].weight = 5
    r = http.post(f"/api/sessions/{session['id']}/criteria", json={"icp": broken.model_dump()}, headers=public())
    assert r.status_code == 422 and "100" in r.json()["detail"]
    r = http.post("/api/sessions/0123456789abcdef/criteria", json={"icp": icp.model_dump()}, headers=public())
    assert r.status_code == 404


# ---------------------------------------------------------------------------
# Contacts (phase 4)
# ---------------------------------------------------------------------------

TEAM = {
    "https://acme.com": "<title>Acme Wealth</title><a href='/team'>Our Team</a><p>Acme Wealth is independent.</p>",
    "https://acme.com/team": (
        "<div class='card'><h3>Bob Lee</h3><p>Chief Executive Officer</p>"
        "<a href='mailto:bob.lee@acme.com'>Email</a></div>"
        "<div class='card'><h3>Jane Doe</h3><p>Chief Technology Officer</p></div>"
        "<div class='card'><h3>Sam Roe</h3><p>Receptionist</p></div>"),
}


def with_results(tmp_path, said=("Find advisory firms",)):
    """A session whose table has acme.com researched (High fit) and whose team page lists people."""
    from tests.fakes import FakeSession
    from prospect.scraper import PoliteFetcher
    ctx, events = make(tmp_path, said=said)
    site = FakeSession(TEAM)
    ctx.contacts = ContactResearcher(ctx.store, fetcher_factory=lambda base: PoliteFetcher(
        base, session=site, url_check=lambda u: None), ai_enabled=lambda: False)
    toolkit.set_target(ctx, {**TARGET, "buyer_roles": ["CEO", "Managing Partner"]})
    toolkit.research_companies(ctx, {"websites": ["acme.com"]})
    events.clear()
    return ctx, events


def contacts_args(**kw):
    return {"roles": [], "companies": None, "fit": None, "requested_by_user": "find contacts", **kw}


def test_the_target_comes_with_recommended_buyer_roles(tmp_path):
    ctx, _ = make(tmp_path)
    toolkit.set_target(ctx, {**TARGET, "buyer_roles": [" CTO ", "", "VP Engineering"]})
    assert ctx.session["buyer_roles"] == ["CTO", "VP Engineering"]
    assert state.public_view(ctx.session)["buyer_roles"] == ["CTO", "VP Engineering"]
    old = {k: v for k, v in state.new_session().items() if k != "buyer_roles"}  # saved before phase 4
    assert state.public_view(old)["buyer_roles"] == []


def test_find_their_ctos_reports_real_progress_and_never_guesses_an_email(tmp_path):
    ctx, events = with_results(tmp_path)
    out = toolkit.find_contacts(ctx, contacts_args(roles=["CTO"]))
    jane = next(c for c in out["contacts"] if c["name"] == "Jane Doe")
    assert jane["title"] == "Chief Technology Officer"
    assert jane["email"] is None and jane["email_status"] == "Unavailable"  # nothing published: nothing guessed
    assert out["chosen_by"] == "fit High" and out["roles"] == ["CTO"]
    assert events[0] == "Finding CTO at 1 company"
    assert "Reading Acme Wealth’s team pages" in events and any(e.endswith("at Acme Wealth") for e in events[1:])
    assert "none is set up" in out["note"]
    assert ctx.policy.counts["contacts"] == 0  # counted by the policy check, not the tool


def test_without_roles_the_recommended_buyers_are_found_with_published_emails(tmp_path):
    ctx, _ = with_results(tmp_path)
    out = toolkit.find_contacts(ctx, contacts_args())
    assert out["roles"] == ["CEO", "Managing Partner"]
    bob = next(c for c in out["contacts"] if c["name"] == "Bob Lee")
    assert bob["email"] == "bob.lee@acme.com" and bob["email_status"] == "Published"
    assert out["email_status_counts"]["Published"] >= 1
    stored = next(c for c in ctx.store.contacts(ctx.session["run_id"]) if c["name"] == "Bob Lee")
    assert stored["email_source_url"] == "https://acme.com/team" and stored["source_url"] == "https://acme.com/team"
    assert all(c["name"] != "Sam Roe" for c in out["contacts"])  # not a buying role


def test_which_companies_named_then_ticked_then_fit():
    view = {"companies": [{"domain": d, "name": n, "status": "done", "fit": f} for d, n, f in
                          [("a.com", "Alpha Wealth", "High"), ("b.com", "Beta Advisors", "Medium"),
                           ("c.com", "Gamma", "Low")]] + [{"domain": "d.com", "name": "D", "status": "failed", "fit": None}]}
    ctx = SimpleNamespace(selected=["b.com", "c.com", "d.com"])
    pick = lambda **a: toolkit.contact_companies(ctx, view, a)  # noqa: E731
    assert pick(companies=["beta advisors", "a.com"]) == (["a.com", "b.com"], "named")
    assert pick(fit=["Low"]) == (["c.com"], "fit Low")
    assert pick() == (["b.com", "c.com"], "selected in the table")  # failed companies are never searched
    ctx.selected = []
    assert pick() == (["a.com"], "fit High")
    view["companies"][0]["fit"] = "Low"
    assert pick() == (["b.com"], "fit Medium")


def test_a_reply_never_contains_an_email_the_tools_didnt_return(tmp_path):
    ctx, _ = with_results(tmp_path)
    toolkit.find_contacts(ctx, contacts_args())
    agent = Agent("Bob Lee: bob.lee@acme.com (Published). Jane Doe: jane.doe@acme.com. You: me@mine.org")
    reply = run_turn(ctx.session, "Find their CEOs. I'm me@mine.org", ctx, client=agent)
    assert "bob.lee@acme.com" in reply and "me@mine.org" in reply
    assert "jane.doe@acme.com" not in reply and "[no published email]" in reply


def test_the_agent_sees_contacts_found_with_the_button_and_whats_ticked(tmp_path):
    ctx, _ = with_results(tmp_path)
    run = run_view(ctx.store.get_run(ctx.session["run_id"]), ctx.store)
    _, work = ctx.contacts.begin(run, "CEO", ["acme.com"])  # what POST /api/runs/{id}/contacts does
    work()
    ctx.selected = ["acme.com"]
    agent = Agent("Sure.")
    run_turn(ctx.session, "Which of them have emails?", ctx, client=agent)
    brief = agent.calls[0]["instructions"]
    assert '"roles_searched": "CEO"' in brief and '"email": "bob.lee@acme.com"' in brief
    assert '"ticked_in_table": [\n  "Acme Wealth"' in brief and '"buyer_roles"' in brief


def test_chat_passes_the_ticked_companies_to_the_agent(public, monkeypatch):
    seen = []

    def fake_turn(session, message, ctx):
        seen.append(ctx.selected)
        return "ok"
    monkeypatch.setattr(api, "run_turn", fake_turn)
    events(http.post("/api/chat", json={"message": "find their CTOs", "selected": ["a.com", "b.com"]}, headers=public()))
    assert seen == [["a.com", "b.com"]]


# ---------------------------------------------------------------------------
# Spending controls (pre-production fixes)
# ---------------------------------------------------------------------------

def test_a_free_message_turn_has_a_small_budget_and_then_must_reach_paid_work(tmp_path):
    ctx, _ = make(tmp_path, said=["I work at Northwind. Find me potential customers."])
    p = ctx.policy
    p.begin()
    assert p.budget() == config.AGENT_MAX_MESSAGE_TURN_USD
    assert p.searches_left() == 3  # $0.05 covers three searches at ~$0.013
    p.record({"cost_usd": 0.03})
    assert p.searches_left() == 1  # the money left covers one more, whatever the count says
    p.record({"cost_usd": 0.02})
    assert p.paid_only() and not p.may_search_web()
    assert "budget for reading and planning" in p.check("read_website", {"url": "northwind.ai"})
    assert "budget for reading and planning" in p.check("query_results", {})
    ctx.session["seller"] = {"company": "Northwind"}
    assert p.check("set_target", {"seller": "Northwind", "segment": "x", "criteria": [1]}) is None  # leads to paid work
    ctx.session["icp"], ctx.session["target"] = {"criteria": []}, {"segment": "x"}
    assert p.check("discover_companies", {}) is None  # charges a search...
    assert p.charged == SEARCH and p.budget() == config.AGENT_MAX_TURN_USD and not p.paid_only()  # ...and lifts it


def test_after_the_message_budget_only_paid_work_is_offered_then_the_reply(tmp_path):
    ctx, _ = make(tmp_path, said=())
    ctx.policy.begin()
    ctx.policy.record({"cost_usd": config.AGENT_MAX_MESSAGE_TURN_USD})
    agent = Agent([call("query_results", {"fit": None, "min_score": None, "company": None})],
                  [call("query_results", {"fit": None, "min_score": None, "company": None}, 1)],
                  [call("query_results", {"fit": None, "min_score": None, "company": None}, 2)], "Done.")
    assert run_turn(ctx.session, "Tell me about the results", ctx, client=agent) == "Done."
    offered = {t["name"] for t in agent.calls[0]["tools"]}
    assert offered == {"discover_companies", "research_companies", "find_contacts", "save_seller", "set_target"}
    assert all(t.get("type") != "web_search" for t in agent.calls[0]["tools"])
    assert len(agent.calls) == 4 and "tools" not in agent.calls[3]  # three steps, then the reply
    assert "budget for reading and planning" in outputs(agent.calls[1])[0]["refused"]


def test_paid_tools_reserve_their_worst_case_and_shrink_to_fit(tmp_path, monkeypatch):
    ctx, _ = make(tmp_path, said=["Score these"])
    toolkit.set_target(ctx, TARGET)
    p = ctx.policy
    p.charged = SEARCH
    p.record({"cost_usd": config.AGENT_MAX_TURN_USD - config.RESERVE_FOR_REPLY_USD - 0.04})  # $0.04 of room
    assert toolkit._affordable(ctx, config.RESERVE_PER_RESEARCHED_USD) == 6
    assert toolkit._affordable(ctx, config.RESERVE_PER_CONTACT_COMPANY_USD) == 1
    assert "Not enough" in p.check("discover_companies", {})  # $0.045 needed
    p.record({"cost_usd": 0.035})  # $0.005 left: not even one company
    ctx.session["run_id"] = "r1"
    assert "Not enough" in p.check("research_companies", {"websites": ["a.com"]})


def test_research_covers_only_the_companies_the_budget_allows(tmp_path):
    ctx, _ = make(tmp_path, said=["Score a.com, b.com, c.com"])
    toolkit.set_target(ctx, TARGET)
    ctx.policy.record({"cost_usd": config.AGENT_MAX_TURN_USD - config.RESERVE_FOR_REPLY_USD
                                   - 2.5 * config.RESERVE_PER_RESEARCHED_USD})  # room for 2
    out = toolkit.research_companies(ctx, {"websites": ["acme.com", "beta.org", "gamma.net"]})
    assert len(out["results"]) == 2
    assert sum(c["status"] == "queued" for c in ctx.store.get_run(ctx.session["run_id"])["companies"]) == 1


def test_discovery_searches_a_second_time_only_when_the_budget_covers_it(tmp_path):
    from prospect import discovery
    from tests.test_discovery import PLAN
    from prospect.icp import DEFAULT_ICP
    client = RoutingClient([])  # finds nobody, so a second search would normally follow
    discovery.search_companies({**PLAN, "count": 1}, DEFAULT_ICP.criteria, client, second=False)
    assert len(client.calls) == 1
    discovery.search_companies({**PLAN, "count": 1}, DEFAULT_ICP.criteria, client)
    assert len(client.calls) == 3


def test_find_contacts_covers_only_what_the_budget_allows(tmp_path):
    ctx, _ = with_results(tmp_path)
    ctx.policy.record({"cost_usd": config.AGENT_MAX_TURN_USD})  # nothing left
    assert "Not enough" in toolkit.find_contacts(ctx, contacts_args())["error"]


def test_the_find_contacts_button_covers_the_six_best_companies(public, monkeypatch):
    run_id = api.store.create_run("p", api.ICP.model_validate({"summary": "s", "criteria": [
        {"id": "a", "label": "A", "description": "a", "weight": 100}]}), [], source="agent")
    companies = [{"domain": f"c{i}.com", "url": f"https://c{i}.com", "status": "done"} for i in range(9)]
    view = {"id": run_id, "companies": [{**c, "fit": "High", "score": i * 10, "name": c["domain"]}
                                        for i, c in enumerate(companies)], "prompt": "p"}
    monkeypatch.setattr(api, "_get_view", lambda rid: view)
    seen = {}

    def begin(v, persona, domains, per_company=None, search_web=False):
        seen["domains"] = domains
        return {}, lambda: None
    monkeypatch.setattr(api.contact_researcher, "begin", begin)
    monkeypatch.setattr(api.contact_researcher, "running", lambda rid: False)
    monkeypatch.setattr(api, "stream_run", lambda rid, work=None: {"ok": True})
    r = http.post(f"/api/runs/{run_id}/contacts", json={"persona": "CEO", "scope": "all", "search_web": True},
                  headers=public())
    assert r.status_code == 200, r.text
    assert seen["domains"] == ["c8.com", "c7.com", "c6.com", "c5.com", "c4.com", "c3.com"]


def test_the_openai_sdk_supports_the_per_call_search_cap():
    """requirements.txt must allow only SDKs with max_tool_calls: without it every search would fail."""
    import inspect
    from openai.resources.responses import Responses
    assert "max_tool_calls" in inspect.signature(Responses.create).parameters
    assert "max_tool_calls" in inspect.signature(Responses.parse).parameters
