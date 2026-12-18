"""Model prices and which model does what: gpt-6.2-sol as AGENT_MODEL, gpt-4.1-mini as
OPENAI_MODEL. Prices are OpenAI's Standard rates (developers.openai.com/api/docs/pricing,
checked 2026-12-17). No network: the models are faked."""

import logging
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import api
from prospect import access, config, pricing
from prospect.discovery import usage_of
from prospect.research_agent import run_turn
from tests.test_research_agent import TARGET, Agent, call, cand, make, searched

SOL = "gpt-6.2-sol"


def usage(input_tokens, output_tokens, cached=0, reasoning=0):
    return SimpleNamespace(input_tokens=input_tokens, output_tokens=output_tokens,
                           input_tokens_details=SimpleNamespace(cached_tokens=cached),
                           output_tokens_details=SimpleNamespace(reasoning_tokens=reasoning))


# ---------------------------------------------------------------------------
# Prices
# ---------------------------------------------------------------------------

def test_sol_and_mini_have_their_published_prices():
    assert pricing.price_of(SOL) == (2.00, 0.10, 10.00)
    assert pricing.price_of("gpt-4.1-mini") == (0.40, 0.10, 1.60)
    assert pricing.price_of(f"{SOL}-2026-12-01") == pricing.price_of(SOL)  # a dated snapshot


def test_cached_input_is_cheaper_and_reasoning_is_priced_as_output():
    # 10,000 input of which 4,000 cached; 1,000 output of which 600 reasoning.
    out = usage_of(SimpleNamespace(usage=usage(10_000, 1_000, cached=4_000, reasoning=600), model=SOL))
    assert out["cost_usd"] == pytest.approx((6_000 * 2.00 + 4_000 * 0.10 + 1_000 * 10.00) / 1e6)
    assert out["cached_tokens"] == 4_000 and out["reasoning_tokens"] == 600


def test_web_search_calls_are_charged_on_top():
    out = usage_of(SimpleNamespace(usage=usage(8_000, 0), model=SOL), searches=2)
    assert out["cost_usd"] == pytest.approx(8_000 * 2.00 / 1e6 + 2 * config.WEB_SEARCH_PRICE_PER_CALL)
    assert config.WEB_SEARCH_PRICE_PER_CALL == 0.01  # $10 per 1,000 calls


def test_a_long_prompt_is_priced_at_long_context_rates_for_the_whole_request():
    short = pricing.estimate_cost(272_000, 1_000, SOL)
    long = pricing.estimate_cost(272_001, 1_000, SOL)
    assert short == pytest.approx((272_000 * 2.00 + 1_000 * 10.00) / 1e6)
    assert long == pytest.approx((272_001 * 4.00 + 1_000 * 15.00) / 1e6)
    assert pricing.estimate_cost(300_000, 0, "gpt-4.1-mini") == pytest.approx(300_000 * 0.40 / 1e6)  # no such rule


def test_an_unknown_model_is_never_priced_lower_than_any_known_one(caplog):
    with caplog.at_level(logging.WARNING):
        cost = pricing.estimate_cost(10_000, 1_000, "gpt-9-unknown")
        pricing.estimate_cost(10_000, 1_000, "gpt-9-unknown")
    assert cost >= max(pricing.estimate_cost(10_000, 1_000, m) for m in config.MODEL_PRICES)
    assert sum("gpt-9-unknown" in r.message for r in caplog.records) == 1  # logged once


def test_a_response_without_a_model_is_priced_as_the_model_requested():
    response = SimpleNamespace(usage=usage(1_000, 100))
    assert usage_of(response, model=SOL)["cost_usd"] == pytest.approx((1_000 * 2.00 + 100 * 10.00) / 1e6)
    assert usage_of(response)["cost_usd"] == pytest.approx((1_000 * 0.40 + 100 * 1.60) / 1e6)  # OPENAI_MODEL


# ---------------------------------------------------------------------------
# Unknown models: live research stays off
# ---------------------------------------------------------------------------

@pytest.fixture
def live(monkeypatch):
    monkeypatch.setattr(config, "openai_enabled", lambda: True)
    monkeypatch.setattr(access, "has_access", lambda request: True)
    monkeypatch.setattr(access, "spent_today", lambda store: 0.0)


def test_live_research_is_off_while_a_configured_model_has_no_price(monkeypatch, live):
    monkeypatch.setattr(config, "AGENT_MODEL", "gpt-9-unknown")
    assert pricing.missing_prices() == ["gpt-9-unknown"]
    assert access.live_status(None, None) == (False, access.NO_PRICE)
    body = TestClient(api.app).get("/api/config").json()
    assert body["live"] is False and body["live_blocked"] == access.NO_PRICE
    assert body["models"]["unpriced"] == ["gpt-9-unknown"]


def test_sol_as_the_agent_model_is_fully_priced(monkeypatch, live):
    monkeypatch.setattr(config, "AGENT_MODEL", SOL)
    assert pricing.missing_prices() == []
    assert access.live_status(None, None) == (True, None)
    body = TestClient(api.app).get("/api/config").json()
    assert body["models"] == {"agent": SOL, "extraction": config.OPENAI_MODEL, "unpriced": []}


# ---------------------------------------------------------------------------
# gpt-6.2-sol as the agent; extraction stays on OPENAI_MODEL
# ---------------------------------------------------------------------------

class SolAgent(Agent):
    """The fake agent, answering as gpt-6.2-sol: a reasoning item before each tool call,
    and cached and reasoning tokens in its usage."""

    def create(self, **kwargs):
        response = super().create(**kwargs)
        if response.output:
            response.output = [SimpleNamespace(type="reasoning", id=f"rs_{len(self.calls)}", summary=[])] + response.output
        response.model, response.usage = SOL, usage(12_000, 400, cached=8_000, reasoning=250)
        return response


def test_a_turn_with_sol_orchestrating_and_mini_extracting(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "AGENT_MODEL", SOL)
    ctx, _ = make(tmp_path, said=(), candidates=[cand("Acme Wealth", "acme.com")])
    ctx.session["seller"] = {"company": "Seller", "website": "https://seller.com", "summary": "", "facts": []}
    agent = SolAgent(
        [searched("Seller planning software", "https://news.example/seller"), call("set_target", TARGET)],
        [call("discover_companies", {"search_query": "advisory firms", "count": 1})],
        [call("research_companies", {"websites": []})],
        "Acme Wealth: High, 100.")
    ctx.session["seller"] = None  # the agent's own web search is for an unsaved seller
    ctx.policy.begin()
    reply = run_turn(ctx.session, "I sell planning software. Find wealth managers.", ctx, client=agent)
    assert reply == "Acme Wealth: High, 100."

    # Orchestration: every agent call went to gpt-6.2-sol, with no temperature (not documented for
    # it), function tools and the web search tool capped by max_tool_calls.
    assert {c["model"] for c in agent.calls} == {SOL}
    assert not any("temperature" in c for c in agent.calls)
    first = agent.calls[0]
    assert {t["type"] for t in first["tools"]} == {"function", "web_search"} and first["max_tool_calls"] >= 1
    assert all(t["parameters"]["additionalProperties"] is False for t in first["tools"] if t["type"] == "function")
    # Its reasoning items go back with its tool calls, as the Responses API needs.
    assert any(getattr(i, "type", None) == "reasoning" for i in agent.calls[1]["input"])

    # Extraction and enrichment (discovery's search, research) stayed on OPENAI_MODEL.
    assert ctx.client.calls and {c["model"] for c in ctx.client.calls} == {config.OPENAI_MODEL}

    # Each agent call is priced at Sol's rates, cached input included; searches on top.
    per_call = (4_000 * 2.00 + 8_000 * 0.10 + 400 * 10.00) / 1e6
    agent_cost = len(agent.calls) * per_call + ctx.policy.counts["web_searches"] * config.WEB_SEARCH_PRICE_PER_CALL
    assert ctx.policy.usage["reasoning_tokens"] == 250 * len(agent.calls)
    assert ctx.policy.usage["cost_usd"] >= agent_cost
    assert ctx.policy.spent_usd() <= config.AGENT_MAX_TURN_USD


def test_the_agents_search_budget_uses_sol_prices(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "AGENT_MODEL", SOL)
    ctx, _ = make(tmp_path, said=())
    per_search = config.WEB_SEARCH_PRICE_PER_CALL + 8_000 * 2.00 / 1e6  # its search content at Sol's input rate
    ctx.policy.record({"cost_usd": ctx.policy.budget() - 2.5 * per_search})
    assert ctx.policy.searches_left() == 2
