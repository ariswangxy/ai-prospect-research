"""A visitor who has used today's free searches: no research starts (it couldn't finish), so a
research request costs one short agent call instead of a seller profile that leads nowhere.
Questions about existing results still work, owners are unaffected, and the $0.05 / $0.20
turn budgets are unchanged. No network, no paid calls."""

import pytest

import api
from prospect import config, limits, state, toolkit
from prospect.limits import MESSAGE, SEARCH
from prospect.policy import RESEARCH_PREP
from prospect.research_agent import NO_SEARCH_LEFT, run_turn
from tests.test_research_agent import (TARGET, Agent, Allowances, call, cand, events, http, make,  # noqa: F401
                                       public, used)

RESEARCH_TOOLS = ["read_website", "save_seller", "set_target", "discover_companies", "research_companies",
                  "find_contacts"]


def visitor(tmp_path, searches, said=(), **kw):
    allow = Allowances(search=searches)
    ctx, events_ = make(tmp_path, said=said, allowance=allow, search_left=lambda: allow.left[SEARCH] > 0, **kw)
    return ctx, allow


def offered(call_kwargs):
    return sorted(t.get("name") or t["type"] for t in call_kwargs.get("tools") or [])


def test_a_research_request_without_searches_left_costs_one_short_call(tmp_path):
    ctx, allow = visitor(tmp_path, searches=0)
    agent = Agent("You've used today's free searches. New research is available again tomorrow, or try the sample.")
    ctx.policy.begin()
    reply = run_turn(ctx.session, "I work at StepFun. Find me potential customers.", ctx, client=agent)
    assert "free searches" in reply
    assert len(agent.calls) == 1                                  # no seller research, no grace steps
    assert offered(agent.calls[0]) == ["query_results", "set_aside_evidence"]  # no research tools, no web search
    assert NO_SEARCH_LEFT in agent.calls[0]["instructions"]
    assert allow.taken == [MESSAGE] and ctx.policy.charged == MESSAGE  # one message, as before
    assert ctx.client.calls == []                                 # discovery's models never ran


def test_research_tools_are_refused_before_anything_is_spent(tmp_path):
    ctx, allow = visitor(tmp_path, searches=0, said=["I work at StepFun. See stepfun.com"],
                         candidates=[cand("Acme Wealth", "acme.com")])
    ctx.policy.begin()
    args = {"read_website": {"url": "stepfun.com"}, "save_seller": {"company": "StepFun", "website": "stepfun.com"},
            "set_target": TARGET, "discover_companies": {"search_query": "q", "count": 1},
            "research_companies": {"websites": ["acme.com"]}, "find_contacts": {"requested_by_user": "their CEOs"}}
    for tool in RESEARCH_TOOLS:
        reason = ctx.policy.check(tool, args[tool])
        assert reason and "free searches" in reason and "tomorrow" in reason, tool
    assert not ctx.policy.may_search_web() and ctx.policy.counts["reads"] == 0
    assert allow.taken == [MESSAGE]


def test_an_agent_that_tries_anyway_is_refused_and_replies(tmp_path):
    ctx, allow = visitor(tmp_path, searches=0, candidates=[cand("Acme Wealth", "acme.com")])
    ctx.session["seller"] = {"company": "Seller", "website": None, "summary": "", "facts": []}
    toolkit.set_target(ctx, TARGET)  # an earlier message set a target
    agent = Agent([call("discover_companies", {"search_query": "advisory firms", "count": 1})],
                  "Today's free searches are used up.")
    ctx.policy.begin()
    run_turn(ctx.session, "Find more advisory firms", ctx, client=agent)
    assert ctx.trace[0]["tool"] == "discover_companies" and "free searches" in ctx.trace[0]["refused"]
    assert len(agent.calls) == 2 and ctx.client.calls == [] and allow.taken == [MESSAGE]


def test_questions_about_existing_results_still_work(tmp_path):
    ctx, allow = visitor(tmp_path, searches=1, candidates=[cand("Acme Wealth", "acme.com")])
    ctx.session["seller"] = {"company": "Seller", "website": None, "summary": "", "facts": []}
    toolkit.set_target(ctx, TARGET)
    ctx.policy.begin()
    toolkit.discover_companies(ctx, {"search_query": "advisory firms", "count": 1})  # the visitor's last search
    allow.left[SEARCH] = 0
    ctx.policy = type(ctx.policy)(ctx.store, ctx.session, allowance=allow, spent=lambda: 0.0,
                                  search_left=lambda: allow.left[SEARCH] > 0)
    agent = Agent([call("query_results", {"company": "Acme Wealth", "fit": None, "min_score": None})],
                  "Acme Wealth scored 100: it is an independent advisory firm serving wealthy families.")
    ctx.policy.begin()
    reply = run_turn(ctx.session, "Why is Acme Wealth ranked first?", ctx, client=agent)
    assert reply.startswith("Acme Wealth scored 100")
    assert [t.get("refused") or t.get("error") for t in ctx.trace if "tool" in t] == [None]


def test_with_a_search_left_nothing_changes(tmp_path):
    ctx, allow = visitor(tmp_path, searches=1, said=["I work at StepFun. See stepfun.com"])
    ctx.policy.begin()
    assert not ctx.policy.no_search and ctx.policy.tool_names() is None
    assert ctx.policy.check("read_website", {"url": "stepfun.com"}) is None


def test_owners_are_never_treated_as_out_of_searches(tmp_path):
    ctx, _ = make(tmp_path, said=["I work at StepFun. See stepfun.com"], search_left=lambda: False)
    ctx.policy.begin()  # allowance=None: a code holder
    assert not ctx.policy.no_search and ctx.policy.tool_names() is None
    assert ctx.policy.check("read_website", {"url": "stepfun.com"}) is None


def test_the_turn_budgets_are_unchanged(tmp_path, monkeypatch):
    assert (config.AGENT_MAX_MESSAGE_TURN_USD, config.AGENT_MAX_TURN_USD) == (0.05, 0.20)
    ctx, _ = visitor(tmp_path, searches=3)
    ctx.policy.begin()
    ctx.policy.usage["cost_usd"] = 0.06  # past the message budget, no search charged yet
    assert ctx.policy.paid_only() and not ctx.policy.must_reply()  # grace steps toward a search, as before
    out, _ = visitor(tmp_path, searches=0)
    out.policy.begin()
    out.policy.usage["cost_usd"] = 0.06
    assert out.policy.must_reply()  # no search can pay for them: straight to the reply
    assert RESEARCH_PREP <= set(RESEARCH_TOOLS)


def test_the_api_checks_the_visitors_searches_without_using_one(public, monkeypatch):
    seen = []

    def fake_turn(session, message, ctx):
        seen.append(ctx.policy.no_search)
        state.add_message(session, "assistant", "ok")
        return "ok"

    monkeypatch.setattr(api, "run_turn", fake_turn)
    me = public()
    events(http.post("/api/chat", json={"message": "find advisory firms"}, headers=me))
    monkeypatch.setattr(limits, "limits", lambda: {SEARCH: 0, MESSAGE: 10, "smalltalk": 20})
    events(http.post("/api/chat", json={"message": "find advisory firms"}, headers=me))
    assert seen == [False, True]
    assert used(me)["search"] == 0 and used(me)["message"] == 2  # peeking used no search


def test_the_owner_code_skips_the_check(public, monkeypatch):
    seen = []
    monkeypatch.setattr(api, "run_turn", lambda s, m, ctx: seen.append((ctx.policy.no_search,
                                                                         ctx.policy.search_left)) or "ok")
    monkeypatch.setenv("LIVE_ACCESS_CODE", "open-sesame")
    monkeypatch.setattr(limits, "limits", lambda: {SEARCH: 0, MESSAGE: 10, "smalltalk": 20})
    events(http.post("/api/chat", json={"message": "find advisory firms"},
                     headers={**public(), "x-access-code": "open-sesame"}))
    assert seen == [(False, None)]


@pytest.mark.parametrize("message", ["hi", "thanks!"])
def test_greetings_still_skip_the_agent(public, monkeypatch, message):
    monkeypatch.setattr(api, "run_turn", lambda *a: pytest.fail("agent called"))
    monkeypatch.setattr(api, "casual_reply", lambda *a, **k: ("Hello!", {"cost_usd": 0.0001}))
    monkeypatch.setattr(limits, "limits", lambda: {SEARCH: 0, MESSAGE: 10, "smalltalk": 20})
    out = events(http.post("/api/chat", json={"message": message}, headers=public()))
    assert out[1]["text"] == "Hello!"
