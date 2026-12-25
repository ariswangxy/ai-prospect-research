"""Distinct customer segments (Phase 2): set_target proposes 1-3 segments from the seller
profile, each one kind of organisation buying one offering, with its own criteria and its
own results table; the agent and the user switch between them.

The multi-product seller is the offline StepFun profile (tests/test_seller_research.py:
model API, speech models, coding agent). No network, no paid calls: discovery and research
use the fake client and pages of tests/test_research_agent.py.
"""

import json

import pytest
from fastapi.testclient import TestClient

import api
from prospect import config, state, toolkit
from prospect.policy import OVER_BUDGET
from prospect.research_agent import briefing, run_turn
from tests.test_discovery import RoutingClient, cand, fetchers
from tests.test_seller_research import profiled


def C(label, description, weight, required=False, basis="fit"):  # noqa: N802
    return {"label": label, "description": description, "weight": weight, "required": required, "basis": basis}


def segment(name, offering, need, criteria, roles=("CTO",)):
    return {"segment": name, "offering": offering, "need": need, "exclude": None, "why": f"they need {need}",
            "criteria": criteria, "buyer_roles": list(roles)}


AGENTS = segment("developer tool startups building AI agents", "Step 5", "a cheaper frontier model for agentic tasks",
                 [C("Ships an AI agent feature", "Its product includes an AI agent", 40, True, "need"),
                  C("Developer-facing product", "Sells to software developers", 30),
                  C("Publishes API docs", "Has public API documentation", 30)])
DEVICES = segment("smart home device makers", "StepAudio 3 Realtime", "real-time voice control for IoT hardware",
                  [C("Voice-controlled products", "Its devices take voice commands", 40, True, "need"),
                   C("Own companion app", "Ships its own mobile app for its devices", 30),
                   C("Sells in China", "Sells its devices in China", 30)], roles=("VP Product",))
CONTACT = segment("contact center software vendors", "StepAudio 3 ASR", "accurate call transcription",
                  [C("Call transcription feature", "Transcribes customer calls", 40, True, "need"),
                   C("Serves regulated industries", "Names finance, health or legal customers", 30, False, "need"),
                   C("Offers an API", "Has a public API", 30)])


def targets(first=AGENTS, *others, **extra):
    return {"seller": "StepFun", **first, "location": None, "other_segments": list(others),
            "assumptions": ["Location anywhere"], **extra}


@pytest.fixture
def stepfun(tmp_path):
    ctx, _ = profiled(tmp_path)
    ctx.client = RoutingClient([cand("Acme Wealth", "acme.com")])
    ctx.fetcher_factory = fetchers()  # the profile is built: prospects' sites from here on
    return ctx


# ---------------------------------------------------------------------------
# Proposing segments
# ---------------------------------------------------------------------------

def test_a_multi_product_seller_gets_segments_that_differ_in_kind_and_offering(stepfun):
    out = toolkit.set_target(stepfun, targets(AGENTS, DEVICES, CONTACT))
    assert "error" not in out, out
    segments = stepfun.session["segments"]
    assert [g["target"]["segment"] for g in segments] == [AGENTS["segment"], DEVICES["segment"], CONTACT["segment"]]
    assert len({g["target"]["offering"] for g in segments}) == 3          # each buys a different offering
    assert len({g["icp"]["summary"] for g in segments}) == 3              # and is a different kind
    assert [c["label"] for c in segments[1]["icp"]["criteria"]] == ["Voice-controlled products", "Own companion app", "Sells in China"]
    assert segments[1]["buyer_roles"] == ["VP Product"] and segments[1]["target"]["need"].startswith("real-time")
    # The first is the one in use: everything that works on "the target" sees it.
    assert stepfun.session["segment"] == 0 and stepfun.session["target"]["segment"] == AGENTS["segment"]
    assert [o["segment"] for o in out["other_segments"]] == [DEVICES["segment"], CONTACT["segment"]]


def test_no_criterion_may_merely_restate_its_segment(stepfun):
    phones = segment("smartphone brands", "StepAudio 3 Realtime", "on-device voice",
                     [C("Smartphone brand", "Sells smartphones", 60), C("AI integration", "Uses AI", 40)])
    out = toolkit.set_target(stepfun, targets(phones))
    assert "Smartphone brand only restates 'smartphone brands'" in out["error"]
    assert stepfun.session["target"] is None  # nothing was set
    assert toolkit.restates("Smart home device maker", "smart home device makers")
    assert not toolkit.restates("Voice-controlled products", "smart home device makers")


def test_segments_may_buy_the_same_offering_but_must_not_be_the_same_kind(stepfun):
    # A horizontal product sells one offering to several kinds of organisation: that's allowed.
    same_offering = {**DEVICES, "segment": "car infotainment suppliers"}
    assert "error" not in toolkit.set_target(stepfun, targets(DEVICES, same_offering))
    same_kind = {**CONTACT, "segment": "smart home device makers in Europe"}
    assert "same kind of organisation" in toolkit.set_target(stepfun, targets(DEVICES, same_kind))["error"]


def test_each_segment_names_an_offering_the_seller_profile_has(stepfun):
    made_up = {**CONTACT, "offering": "Telemedicine suite"}
    out = toolkit.set_target(stepfun, targets(AGENTS, made_up))
    assert "'Telemedicine suite' isn't among the seller's saved offerings" in out["error"]
    assert "StepAudio 3 ASR" in out["error"]  # the offerings it can choose from
    unnamed = {**CONTACT, "offering": None}
    assert "each names the seller's offering" in toolkit.set_target(stepfun, targets(AGENTS, unnamed))["error"]


def test_one_segment_still_works_as_before(stepfun):
    out = toolkit.set_target(stepfun, targets({**AGENTS, "offering": None}))
    assert "error" not in out and len(stepfun.session["segments"]) == 1 and "other_segments" not in out


def test_the_policy_allows_at_most_three_segments(stepfun):
    four = targets(AGENTS, DEVICES, CONTACT, {**CONTACT, "segment": "law firms", "offering": "Step Code"})
    assert "At most 3 segments" in stepfun.policy.check("set_target", four)


def test_the_schema_and_instructions_ask_for_distinct_segments():
    spec = next(s for s in toolkit.specs() if s["name"] == "set_target")
    props = spec["parameters"]["properties"]
    assert {"offering", "need", "other_segments"} <= set(props)
    assert set(props["other_segments"]["items"]["properties"]) >= {"segment", "offering", "criteria"}
    for tool in ("discover_companies", "research_companies"):
        assert "segment" in next(s for s in toolkit.specs() if s["name"] == tool)["parameters"]["properties"]
    from prospect.research_agent import INSTRUCTIONS
    assert "as many segments as the evidence supports, up to 3" in INSTRUCTIONS
    assert "Never join two industries" in INSTRUCTIONS and "Don't invent segments to" in INSTRUCTIONS
    assert {"customer_evidence", "fact_evidence", "accessibility"} <= set(props)


# ---------------------------------------------------------------------------
# A results table per segment, and switching
# ---------------------------------------------------------------------------

def searched(stepfun):
    """Segment 1 discovered (acme.com), segment 2 given a website to research (beta.com)."""
    toolkit.set_target(stepfun, targets(AGENTS, DEVICES, CONTACT))
    toolkit.discover_companies(stepfun, {"search_query": "agent startups", "count": 1, "segment": None})
    toolkit.research_companies(stepfun, {"websites": ["beta.com"], "segment": "Smart home device makers"})
    return stepfun


def domains(store, run_id):
    return [c["domain"] for c in store.get_run(run_id)["companies"]]


def test_each_segment_fills_its_own_results_table(stepfun):
    ctx = searched(stepfun)
    first, second, third = ctx.session["segments"]
    assert first["run_id"] and second["run_id"] and first["run_id"] != second["run_id"] and third["run_id"] is None
    assert domains(ctx.store, first["run_id"]) == ["acme.com"]
    assert domains(ctx.store, second["run_id"]) == ["beta.com"]
    assert ctx.session["segment"] == 1 and ctx.session["run_id"] == second["run_id"]
    icp = ctx.store.get_run(second["run_id"])["icp"]
    icp = json.loads(icp) if isinstance(icp, str) else icp
    assert [c["label"] for c in icp["criteria"]] == ["Voice-controlled products", "Own companion app", "Sells in China"]
    assert ctx.session["runs"] == [first["run_id"], second["run_id"]]


def test_a_company_already_found_for_one_segment_is_not_found_again_for_another(stepfun):
    ctx = searched(stepfun)
    out = toolkit.discover_companies(ctx, {"search_query": "contact center software", "count": 1,
                                           "segment": CONTACT["segment"]})
    assert out["found"] == [] and ctx.session["segment"] == 2
    assert domains(ctx.store, ctx.session["segments"][2]["run_id"]) == []


def test_setting_the_same_segments_again_keeps_their_tables(stepfun):
    ctx = searched(stepfun)
    runs = [g["run_id"] for g in ctx.session["segments"]]
    changed = {**DEVICES, "criteria": DEVICES["criteria"][:2] + [C("Matter support", "Supports Matter", 30)]}
    toolkit.set_target(ctx, targets(AGENTS, changed, CONTACT))
    assert [g["run_id"] for g in ctx.session["segments"]] == [runs[0], None, None]  # new criteria: a new table
    assert ctx.session["segment"] == 0 and ctx.session["run_id"] == runs[0]


def test_the_user_switches_segments_for_free(stepfun, monkeypatch):
    ctx = searched(stepfun)
    state.save(ctx.store, ctx.session)
    monkeypatch.setattr(api, "store", ctx.store)
    client = TestClient(api.app)
    url = f"/api/sessions/{ctx.session['id']}/segment"
    first = client.post(url, json={"index": 0}).json()
    assert first["target"]["segment"] == AGENTS["segment"] and first["segment"] == 0
    assert [c["domain"] for c in first["run"]["companies"]] == ["acme.com"]
    assert [s["segment"] for s in first["segments"]] == [g["segment"] for g in (AGENTS, DEVICES, CONTACT)]
    assert first["segments"][1]["offering"] == "StepAudio 3 Realtime" and first["segments"][2]["run_id"] is None
    unsearched = client.post(url, json={"index": 2}).json()
    assert unsearched["run"] is None and unsearched["icp"]["criteria"][0]["label"] == "Call transcription feature"
    assert client.post(url, json={"index": 3}).status_code == 422
    saved = ctx.store.get_session(ctx.session["id"])
    assert saved["segment"] == 2 and saved["usage"] == ctx.session["usage"]  # nothing was spent


def test_edited_criteria_stay_with_the_segment_in_use(stepfun):
    ctx = searched(stepfun)
    ctx.session["run_id"] = "edited"  # what /api/sessions/{id}/criteria does to the session
    state.save(ctx.store, ctx.session)
    assert ctx.session["segments"][1]["run_id"] == "edited" and ctx.session["segments"][0]["run_id"] != "edited"


def test_later_turns_see_every_segment_and_its_table(stepfun):
    ctx = searched(stepfun)
    brief = briefing(ctx.session, ctx.store)
    assert '"segments"' in brief and '"in_use": true' in brief
    from prospect.research_agent import segment_brief
    seen = [segment_brief(g, ctx.store, False) for g in ctx.session["segments"]]
    assert [s["companies"] for s in seen] == [1, 1, 0] and seen[2]["offering"] == "StepAudio 3 ASR"


def test_an_unknown_segment_is_refused_before_anything_is_spent(stepfun):
    toolkit.set_target(stepfun, targets(AGENTS, DEVICES))
    reason = stepfun.policy.check("discover_companies", {"search_query": "x", "count": 1, "segment": "Hospitals"})
    assert "No segment is named 'Hospitals'" in reason and stepfun.policy.charged != "search"


# ---------------------------------------------------------------------------
# Budget: extra segments share the turn's caps
# ---------------------------------------------------------------------------

def test_discovery_for_extra_segments_counts_toward_the_turns_discoveries(stepfun):
    ctx = searched(stepfun)
    state.add_message(ctx.session, "user", "Search all three segments.")  # several asked for
    for name in (CONTACT["segment"], DEVICES["segment"]):
        args = {"search_query": "q", "count": 1, "segment": name}
        if ctx.policy.check("discover_companies", args) is None:
            toolkit.discover_companies(ctx, args)
    assert ctx.policy.counts["discoveries"] == config.AGENT_MAX_DISCOVERIES
    reason = ctx.policy.check("discover_companies", {"search_query": "q", "count": 1, "segment": AGENTS["segment"]})
    assert reason.startswith("No more discovery this turn")


def test_discovery_for_another_segment_stops_at_the_turn_budget(stepfun):
    toolkit.set_target(stepfun, targets(AGENTS, DEVICES))
    stepfun.policy.record({"cost_usd": config.AGENT_MAX_TURN_USD - config.RESERVE_PER_DISCOVERY_CALL_USD / 2})
    reason = stepfun.policy.check("discover_companies", {"search_query": "q", "count": 1,
                                                         "segment": DEVICES["segment"]})
    assert reason and "budget" in reason


def test_discovery_for_another_segment_stops_at_the_daily_cap(stepfun):
    toolkit.set_target(stepfun, targets(AGENTS, DEVICES))
    stepfun.policy.spent = lambda: config.MAX_DAILY_SPEND_USD
    assert stepfun.policy.check("discover_companies", {"search_query": "q", "count": 1,
                                                       "segment": DEVICES["segment"]}) == OVER_BUDGET


# ---------------------------------------------------------------------------
# gpt-6.2-sol as the agent model (AGENT_MODEL in production)
# ---------------------------------------------------------------------------

_STRICT_KEYS = {"type", "properties", "required", "additionalProperties", "items", "description", "enum"}
_TYPES = {"string", "integer", "number", "boolean", "array", "object", "null"}


def _strict_problems(schema, path="$"):
    """Where a schema breaks the rules of strict function calling: every object closed and
    every property required (optional ones nullable), and only supported keywords."""
    problems = [f"{path}: unsupported {k}" for k in set(schema) - _STRICT_KEYS]
    types = schema.get("type")
    if not set(types if isinstance(types, list) else [types]) <= _TYPES:
        problems.append(f"{path}: type {types}")
    if "object" in (types if isinstance(types, list) else [types]):
        if schema.get("additionalProperties") is not False:
            problems.append(f"{path}: additionalProperties must be false")
        if set(schema.get("required") or []) != set(schema.get("properties") or {}):
            problems.append(f"{path}: every property must be required")
        for name, sub in (schema.get("properties") or {}).items():
            problems += _strict_problems(sub, f"{path}.{name}")
    if "items" in schema:
        problems += _strict_problems(schema["items"], f"{path}[]")
    return problems


def test_every_tool_schema_meets_strict_function_calling():
    tools = toolkit.specs()
    assert all(t["strict"] is True for t in tools)
    assert [p for t in tools for p in _strict_problems(t["parameters"], t["name"])] == []
    nested = next(t for t in tools if t["name"] == "set_target")["parameters"]["properties"]["other_segments"]
    assert nested["items"]["additionalProperties"] is False  # the segments inside set_target too


def test_sol_runs_a_turn_across_two_segments(tmp_path, monkeypatch):
    from tests.test_pricing import SOL, SolAgent
    from tests.test_research_agent import call, make
    monkeypatch.setattr(config, "AGENT_MODEL", SOL)
    ctx, _ = make(tmp_path, said=[], candidates=[cand("Acme Wealth", "acme.com")])
    ctx.session["seller"] = {"company": "StepFun", "website": "https://stepfun.com", "summary": "", "opportunities": [],
                             "facts": [{"text": t, "category": "offering", "offering": o, "source_url": "https://stepfun.com",
                                        "quote": None, "verified": False}
                                       for t, o in (("Step 5 model API", "Step 5"),
                                                    ("Real-time voice models", "StepAudio 3 Realtime"))]}
    agent = SolAgent(
        [call("set_target", targets(AGENTS, DEVICES))],
        [call("discover_companies", {"search_query": "agent startups", "count": 1, "segment": None})],
        [call("research_companies", {"websites": ["beta.com"], "segment": DEVICES["segment"]})],
        "Two segments: developer tool startups (1 found), smart home device makers (1 researched).")
    ctx.policy.begin()
    reply = run_turn(ctx.session, "I work at StepFun. Find customers in both segments.", ctx, client=agent)
    assert reply.startswith("Two segments")
    assert [t.get("refused") or t.get("error") for t in ctx.trace if "tool" in t] == [None] * 3
    first, second = ctx.session["segments"]
    assert domains(ctx.store, first["run_id"]) == ["acme.com"] and domains(ctx.store, second["run_id"]) == ["beta.com"]
    assert {c["model"] for c in agent.calls} == {SOL} and not any("temperature" in c for c in agent.calls)
    assert {c["model"] for c in ctx.client.calls} == {config.OPENAI_MODEL}  # extraction stays on mini
    assert 0 < ctx.policy.spent_usd() <= config.AGENT_MAX_TURN_USD
