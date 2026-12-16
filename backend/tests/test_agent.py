import json
from types import SimpleNamespace

import pytest

from prospect import agent
from prospect.research import Researcher, run_view
from prospect.store import Store
from prospect.tools import explain_score, export_csv, filter_prospects
from tests.helpers import ICP


@pytest.fixture
def demo(tmp_path):
    store = Store(tmp_path / "t.db")
    view = run_view(store.get_run(Researcher(store).start_demo("p", ICP)))
    text = lambda d: " ".join(p["text"] for p in (store.get_scrape(d, allow_stale=True) or {}).get("pages", []))  # noqa: E731
    return view, text


def ctx(demo):
    view, text = demo
    return agent.ChatContext(view["id"], view["companies"], ICP, text)


def test_filter_by_score_and_mentions(demo):
    view, text = demo
    assert filter_prospects(view["companies"], text, min_score=80)["count"] == 2
    estate = filter_prospects(view["companies"], text, mentions="estate planning")
    assert "legalzoom.com" in estate["domains"] and "hubspot.com" not in estate["domains"]


def test_employee_filter_never_guesses(demo):
    view, text = demo
    r = filter_prospects(view["companies"], text, max_employees=199)
    assert r["count"] == 0 and len(r["excluded_unknown_size"]) == 7


def test_explain_and_export(demo):
    view, _ = demo
    r = explain_score(view["companies"], "Ritholtz")
    assert r["score"] == 100 and r["coverage"] == 100 and r["criteria"][0]["quote"]
    csv_text = export_csv(view["companies"], ICP, ["plancorp.com"])
    assert csv_text.count("\n") == 2 and "Plancorp" in csv_text and "Coverage" in csv_text


@pytest.mark.parametrize("message, action", [
    ("Show me companies with fewer than 200 employees.", "filter"),
    ("Which companies mention estate planning?", "filter"),
    ("Why did you rank Ritholtz highly?", "select"),
    ("Change the minimum fit score to 80.", "filter"),
    ("Export the top 10 prospects.", "export"),
])
def test_offline_router_handles_suggested_questions(demo, message, action):
    result = agent.offline_chat(ctx(demo), message)
    assert result["mode"] == "offline"
    assert result["actions"][0]["type"] == action


def test_offline_router_is_honest_about_free_form_questions(demo):
    result = agent.offline_chat(ctx(demo), "Write me a poem")
    assert "API" not in result["reply"] and result["actions"] == []


def test_agent_loop_calls_tools_then_answers(demo):
    call = SimpleNamespace(type="function_call", name="filter_prospects", call_id="c1",
                           arguments=json.dumps({"min_score": 80}))
    responses = iter([SimpleNamespace(output=[call], output_text=""),
                      SimpleNamespace(output=[], output_text="Two companies score 80 or higher.")])
    seen = []

    def create(**kwargs):
        seen.append(kwargs)
        return next(responses)
    client = SimpleNamespace(responses=SimpleNamespace(create=create))
    result = agent.chat(ctx(demo), "Change the minimum fit score to 80.", [], client=client)
    assert result["reply"] == "Two companies score 80 or higher."
    assert result["actions"][0] == {"type": "filter", "domains": result["actions"][0]["domains"], "label": "Score ≥ 80"}
    assert len(result["actions"][0]["domains"]) == 2
    assert seen[1]["input"][-1]["type"] == "function_call_output"
