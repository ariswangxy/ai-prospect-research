"""Performance work: observability, one segment per message with discovery and research in one
call, parallel candidate checks and tool calls, fewer tokens, and the verified seller cache.
No network, no paid calls: every model and website is faked."""

import json
import threading
import time
from types import SimpleNamespace

import pytest

from prospect import config, seller_cache, state, toolkit
from prospect.discovery import SPARE, _Kinds, confirm_candidates
from prospect.policy import asks_for_segment
from prospect.research_agent import DROPPED, briefing, drop_page_texts, model_options, run_group, run_turn
from prospect.scraper import PoliteFetcher
from prospect.telemetry import CallLog
from tests.fakes import FakeResponse, FakeSession
from tests.test_discovery import SITES, RoutingClient, cand, fetchers
from tests.test_pricing import SOL, SolAgent
from tests.test_research_agent import TARGET, call, make
from tests.test_segments import AGENTS, CONTACT, DEVICES, targets
from tests.test_seller_research import NEWS, profiled


@pytest.fixture(autouse=True)
def no_delay(monkeypatch):
    monkeypatch.setattr("prospect.config.DELAY_BETWEEN_REQUESTS", 0)


# ---------------------------------------------------------------------------
# 1. Observability
# ---------------------------------------------------------------------------

def test_every_model_call_is_logged_with_its_model_stage_tokens_and_time(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "AGENT_MODEL", SOL)
    ctx, _ = make(tmp_path, said=[], candidates=[cand("Acme Wealth", "acme.com")])
    ctx.session["seller"] = {"company": "Seller", "website": "https://seller.com", "summary": "", "facts": []}
    agent = SolAgent([call("set_target", TARGET)],
                     [call("discover_companies", {"search_query": "advisory firms", "count": 1})],
                     "Acme Wealth: High, 100.")
    ctx.policy.begin()
    run_turn(ctx.session, "I sell planning software. Find wealth managers.", ctx, client=agent)
    log = ctx.session["turn_logs"][-1]

    # The counter counts every call: the agent's, discovery's search and each company's research.
    assert log["calls"] == len(agent.calls) + len(ctx.client.calls) == ctx.policy.usage["calls"]
    assert set(log["by_model"]) == {SOL, config.OPENAI_MODEL}
    assert log["by_model"][SOL]["calls"] == len(agent.calls)
    assert {"agent", "discovery_search", "enrichment"} <= set(log["by_stage"])
    assert log["by_stage"]["agent"]["reasoning_tokens"] == 250 * len(agent.calls)
    assert log["by_stage"]["agent"]["cached_tokens"] == 8_000 * len(agent.calls)
    assert abs(log["cost_usd"] - ctx.policy.usage["cost_usd"]) < 1e-6
    for entry in log["log"]:
        assert {"stage", "tool", "model", "ms", "input_tokens", "cached_tokens", "output_tokens",
                "reasoning_tokens", "cost_usd"} <= set(entry)
    discover = next(t for t in log["tools"] if t["tool"] == "discover_companies")
    assert discover["model_calls"] == len(ctx.client.calls) and abs(discover["model_ms"] + discover["other_ms"] - discover["ms"]) <= 1
    assert all(e["tool"] == "discover_companies" for e in log["log"] if e["stage"] != "agent")
    assert "turn_logs" not in state.public_view(ctx.session)  # internal


def test_tool_time_is_split_into_model_time_and_the_rest():
    now = [0.0]
    calls = CallLog(clock=lambda: now[0])
    for start, end in ((1.0, 3.0), (2.0, 4.0), (6.0, 7.0)):  # two overlap: counted once
        calls.model_call({"call_id": "t1", "start": start, "end": end})
    entry = calls.tool("discover_companies", "t1", 0.0, 10.0)
    assert (entry["ms"], entry["model_ms"], entry["other_ms"], entry["model_calls"]) == (10_000, 4_000, 6_000, 3)


# ---------------------------------------------------------------------------
# 2. One segment per message; discovery researches what it finds
# ---------------------------------------------------------------------------

@pytest.fixture
def three(tmp_path):
    ctx, _ = profiled(tmp_path)
    ctx.client = RoutingClient([cand("Acme Wealth", "acme.com")])
    ctx.fetcher_factory = fetchers()
    toolkit.set_target(ctx, targets(AGENTS, DEVICES, CONTACT))
    ctx.policy.check("discover_companies", {"search_query": "q", "count": 1, "segment": None})
    return ctx


def test_only_the_first_segment_is_researched_unless_the_user_asks(three):
    devices = {"search_query": "q", "count": 1, "segment": DEVICES["segment"]}
    assert three.policy.check("discover_companies", devices).startswith("One customer segment is researched")
    assert three.policy.check("research_companies", {"websites": ["beta.com"], "segment": DEVICES["segment"]})
    # The same segment again is fine (e.g. a second search for it).
    assert three.policy.check("discover_companies", {"search_query": "q2", "count": 1, "segment": None}) is None
    # The other segments stay in place, with their own (empty) tables, ready to search.
    assert len(three.session["segments"]) == 3 and briefing(three.session, three.store).count('"in_use"') == 3


@pytest.mark.parametrize("message", ["Search all three segments", "Find customers in both segments",
                                     "Now the second segment", "Also look at smart home device makers"])
def test_asking_for_more_segments_allows_them(three, message):
    state.add_message(three.session, "user", message)
    assert three.policy.check("discover_companies",
                              {"search_query": "q", "count": 1, "segment": DEVICES["segment"]}) is None


def test_what_counts_as_asking_for_a_segment():
    segments = [{"target": {"segment": g["segment"]}} for g in (AGENTS, DEVICES, CONTACT)]
    assert not asks_for_segment("I work at StepFun. Find me potential customers.", segments, 1)
    assert asks_for_segment("the third one please", segments, 2)
    assert not asks_for_segment("the third one please", segments, 1)
    assert asks_for_segment("contact center software vendors", segments, 2)
    assert asks_for_segment("research the remaining segments", segments, 2)


def test_discovery_reserves_enough_to_research_what_it_finds(tmp_path):
    ctx, _ = make(tmp_path)
    toolkit.set_target(ctx, TARGET)
    ctx.policy.usage["cost_usd"] = (config.AGENT_MAX_TURN_USD - config.RESERVE_FOR_REPLY_USD
                                    - config.RESERVE_PER_DISCOVERY_CALL_USD - config.RESERVE_PER_RESEARCHED_USD / 2)
    ctx.policy.charged = "search"
    assert "Not enough" in ctx.policy.check("discover_companies", {"search_query": "q", "count": 1})


# ---------------------------------------------------------------------------
# 3. Parallel work
# ---------------------------------------------------------------------------

class SlowSession(FakeSession):
    """Each page takes `delay` seconds; records how many requests were in flight at once."""

    def __init__(self, pages, delay=0.15):
        super().__init__(pages)
        self.delay, self.now, self.most, self.lock = delay, 0, 0, threading.Lock()

    def get(self, url, timeout=None):
        if url.endswith("/robots.txt"):
            return FakeResponse(url, status_code=404)
        with self.lock:
            self.now += 1
            self.most = max(self.most, self.now)
        time.sleep(self.delay)
        with self.lock:
            self.now -= 1
        return super().get(url, timeout)


SHOPS = {f"https://shop{i}.com": f"<title>Shop {i}</title><p>Shop {i} is an advisory firm.</p>" for i in range(5)}


def test_candidate_homepages_are_fetched_at_once(monkeypatch):
    session = SlowSession(SHOPS)
    plan = {"count": 4, "exclude": None}
    started = time.monotonic()
    companies, log, _ = confirm_candidates([cand(f"Shop {i}", f"shop{i}.com") for i in range(5)], plan, None,
                                           lambda base: PoliteFetcher(base, session=session, url_check=lambda u: None),
                                           url_check=lambda u: None)
    assert [c["domain"] for c in companies] == ["shop0.com", "shop1.com", "shop2.com", "shop3.com"]
    assert session.most >= 4 and time.monotonic() - started < 3 * session.delay
    assert log[-1]["result"] == SPARE  # checked in the same wave, not researched


def test_one_look_alike_check_covers_every_candidate():
    client = RoutingClient([])
    seen = []

    def parse(**kwargs):
        seen.append(kwargs)
        items = [{"index": 1, "kind": "advisory software vendor", "excluded": True}]
        return SimpleNamespace(output=[], usage=SimpleNamespace(input_tokens=900, output_tokens=30),
                               output_parsed=_Kinds.model_validate({"items": items}))

    client.responses = SimpleNamespace(parse=parse)
    session = FakeSession({**SITES, **SHOPS})
    candidates = [cand("Acme Wealth", "acme.com"), cand("Shop 1", "shop1.com"), cand("Shop 2", "shop2.com")]
    companies, log, usage = confirm_candidates(
        candidates, {"count": 2, "exclude": "advisory software vendors"}, client,
        lambda base: PoliteFetcher(base, session=session, url_check=lambda u: None), url_check=lambda u: None)
    assert len(seen) == 1 and all(c["name"] in seen[0]["input"] for c in candidates)
    assert [c["domain"] for c in companies] == ["acme.com", "shop2.com"]
    assert log[1]["result"] == "Excluded: advisory software vendor" and usage["cost_usd"] > 0


def test_independent_reads_run_together_and_reads_of_one_site_wait(tmp_path, monkeypatch):
    ctx, _ = make(tmp_path, said=["I work at Acme. Our sites: acme.com and beta.com"])
    spans, lock = {}, threading.Lock()

    def slow_read(ctx, args):
        start = time.monotonic()
        time.sleep(0.15)
        with lock:
            spans[args["url"]] = (start, time.monotonic())
        return {"url": args["url"], "text": "x"}

    monkeypatch.setitem(toolkit.TOOLS, "read_website", (slow_read, *toolkit.TOOLS["read_website"][1:]))
    group = [call("read_website", {"url": u}, i) for i, u in enumerate(("acme.com", "beta.com", "acme.com/about"))]
    done = run_group(ctx, group)
    assert [r["url"] for _, _, r in done] == ["acme.com", "beta.com", "acme.com/about"]  # in the calls' order
    overlap = lambda a, b: spans[a][0] < spans[b][1] and spans[b][0] < spans[a][1]  # noqa: E731
    assert overlap("acme.com", "beta.com")
    assert not overlap("acme.com", "acme.com/about")  # one site, one request at a time
    assert ctx.policy.counts["reads"] == 3


def test_paid_and_stateful_tools_never_run_together():
    from prospect.research_agent import _groups
    calls = [call(n, {}, i) for i, n in enumerate(
        ("read_website", "read_website", "save_seller", "set_target", "discover_companies", "query_results"))]
    assert [[c.name for c in g] for g in _groups(calls)] == [
        ["read_website", "read_website"], ["save_seller"], ["set_target"], ["discover_companies"], ["query_results"]]


def test_budget_checks_are_atomic_under_concurrency(tmp_path):
    ctx, _ = make(tmp_path, said=["See acme.com"])
    results = []
    threads = [threading.Thread(target=lambda: results.append(ctx.policy.check("read_website", {"url": "acme.com"})))
               for _ in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results.count(None) == config.AGENT_MAX_SITE_READS == ctx.policy.counts["reads"]


# ---------------------------------------------------------------------------
# 4. Fewer tokens
# ---------------------------------------------------------------------------

def test_page_text_leaves_the_conversation_once_the_seller_is_saved():
    page = {"domain": "acme.com", "pages": [{"url": "https://acme.com", "title": "Acme", "text": "long " * 500}]}
    inputs = [{"role": "user", "content": "hi"},
              call("read_website", {"url": "acme.com"}),
              {"type": "function_call_output", "call_id": "read_website0", "output": json.dumps(page)},
              call("save_seller", {}, 1),
              {"type": "function_call_output", "call_id": "save_seller1", "output": json.dumps({"saved": {}})}]
    drop_page_texts(inputs)
    stub = json.loads(inputs[2]["output"])
    assert stub["pages"] == [{"url": "https://acme.com", "title": "Acme"}] and stub["note"] == DROPPED
    assert "long" not in inputs[2]["output"] and len(inputs[2]["output"]) < 300
    assert json.loads(inputs[4]["output"]) == {"saved": {}}  # other tools' results are kept


def test_the_seller_is_saved_again_only_after_reading_more(tmp_path):
    ctx, _ = make(tmp_path, said=["I work at Northwind Labs. See northwind.com"])
    args = {"company": "Northwind", "website": "northwind.com"}
    assert ctx.policy.check("save_seller", args) is None
    assert "already saved" in ctx.policy.check("save_seller", args)
    assert ctx.policy.check("read_website", {"url": "northwind.com/pricing"}) is None
    assert ctx.policy.check("save_seller", args) is None


def test_reasoning_effort_goes_only_to_reasoning_models(monkeypatch):
    assert model_options(SOL) == {"reasoning": {"effort": "low"}}
    assert model_options("gpt-4.1-mini") == {"temperature": 0.2}
    monkeypatch.setattr(config, "AGENT_REASONING_EFFORT", "")
    assert model_options(SOL) == {}


def test_sol_turns_send_the_reasoning_effort(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "AGENT_MODEL", SOL)
    ctx, _ = make(tmp_path)
    agent = SolAgent("Hello.")
    ctx.policy.begin()
    run_turn(ctx.session, "hi", ctx, client=agent)
    assert agent.calls[0]["reasoning"] == {"effort": "low"} and "temperature" not in agent.calls[0]


# ---------------------------------------------------------------------------
# 5. The verified seller cache
# ---------------------------------------------------------------------------

def test_only_verified_public_facts_are_cached(tmp_path):
    ctx, _ = make(tmp_path, said=["I work at StepFun. Private plan: target Hooli first."])
    seller_ctx, _ = profiled(tmp_path)
    entry = seller_cache.get(seller_ctx.store, website="stepfun.com")
    assert entry and entry["company"] == "StepFun" and entry["facts"]
    assert all(f["verified"] for f in entry["facts"]) and NEWS not in {f["source_url"] for f in entry["facts"]}
    stored = json.dumps(entry)
    assert "summary" not in entry and "opportunities" not in entry and "Hooli" not in stored
    assert seller_cache.get(seller_ctx.store, company="StepFun") == entry


def test_a_later_session_reuses_the_profile_without_reading_the_site(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "AGENT_MODEL", SOL)
    profiled(tmp_path)  # an earlier session researched StepFun
    ctx, events = make(tmp_path, said=[], candidates=[cand("Acme Wealth", "acme.com")])
    agent = SolAgent([call("set_target", targets(AGENTS, DEVICES))],
                     [call("discover_companies", {"search_query": "agent startups", "count": 1, "segment": None})],
                     "Developer tool startups: Acme Wealth. Profile from today; ask to refresh it.")
    ctx.policy.begin()
    run_turn(ctx.session, "I work at StepFun. Find me potential customers.", ctx, client=agent)
    assert "saved_seller_profile" in agent.calls[0]["instructions"]
    assert [t["tool"] for t in ctx.trace if "tool" in t] == ["set_target", "discover_companies"]
    assert [t.get("refused") or t.get("error") for t in ctx.trace if "tool" in t] == [None, None]
    assert ctx.session["seller"]["company"] == "StepFun" and ctx.session["seller"]["cached_at"]
    assert "Using the saved profile of StepFun" in events and len(agent.calls) == 3
    assert "seller_offer" not in ctx.session and "seller_offer" not in state.public_view(ctx.session)


def test_the_cache_expires_after_seven_days(tmp_path):
    ctx, _ = profiled(tmp_path)
    week = time.time() + 8 * 86400
    assert seller_cache.get(ctx.store, website="stepfun.com", now=week) is None
    session = state.new_session()
    state.add_message(session, "user", "I work at StepFun.")
    assert seller_cache.prepare(session, "I work at StepFun.", ctx.store, now=week) is None


def test_an_explicit_refresh_researches_the_seller_again(tmp_path):
    ctx, _ = profiled(tmp_path)
    session = state.new_session()
    state.add_message(session, "user", "I work at StepFun. Refresh the seller profile from the website.")
    assert seller_cache.prepare(session, session["messages"][-1]["text"], ctx.store) == "refresh"
    assert "seller_offer" not in session
    ctx.session["messages"].append({"role": "user", "text": "please re-research our company"})
    events = []
    assert seller_cache.prepare(ctx.session, "please re-research our company", ctx.store, events.append) == "refresh"
    assert ctx.session["seller"] is None and events


def test_a_different_company_is_not_handed_the_cached_profile(tmp_path):
    ctx, _ = profiled(tmp_path)
    other, _ = make(tmp_path, said=["I work at Northwind. Find me customers."])
    assert seller_cache.prepare(other.session, "I work at Northwind. Find me customers.", other.store) is None
    other.session["seller_offer"] = seller_cache.get(ctx.store, website="stepfun.com")
    assert not seller_cache.take_offer(other.session, "Northwind")
