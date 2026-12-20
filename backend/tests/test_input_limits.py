"""User text that reaches the model is capped at the API, whichever endpoint it arrives through."""
import pytest
from fastapi.testclient import TestClient

import api
from prospect.icp import DEFAULT_ICP, ICP, Criterion, validate_icp
from tests.helpers import start_run

client = TestClient(api.app)
DEMO_PROMPT = client.get("/api/config").json()["demo"]["prompt"]
LONG = "Which of these firms serve families with estate planning needs? " * 3000  # ~190K characters


class Stop(Exception):
    pass


def test_follow_up_on_a_run_is_capped(monkeypatch):
    run_id = start_run(client, {"prompt": DEMO_PROMPT, "icp": DEFAULT_ICP.model_dump(), "use_demo": True})
    seen = {}

    def chat(ctx, message, history, live=None):
        seen["message"] = message
        return {"reply": "ok", "actions": [], "mode": "agent"}

    monkeypatch.setattr(api.agent, "chat", chat)
    assert client.post(f"/api/runs/{run_id}/chat", json={"message": LONG}).status_code == 200
    assert len(seen["message"]) == api.MAX_MESSAGE_CHARS
    stored = [m for m in client.get(f"/api/runs/{run_id}").json()["messages"] if m["role"] == "user"]
    assert len(stored[-1]["text"]) == api.MAX_MESSAGE_CHARS  # later turns replay the capped text


@pytest.mark.parametrize("discover", [False, True])
def test_criteria_drafting_is_capped(monkeypatch, discover):
    seen = {}

    def capture(prompt, *args, **kwargs):
        seen["prompt"] = prompt
        seen["history"] = args[0] if args else []
        raise Stop

    monkeypatch.setattr(api, "require_live", lambda request: None)
    monkeypatch.setattr(api, "allowance", lambda request, kind: (lambda: None))
    monkeypatch.setattr(api, "generate_icp", capture)
    monkeypatch.setattr(api, "next_turn", capture)
    history = [{"role": "user", "text": LONG}, {"role": "assistant", "text": LONG}]
    res = client.post("/api/icp", json={"prompt": LONG, "discover": discover, "history": history})
    assert res.status_code == 502  # the stub stops the work after seeing its input
    assert len(seen["prompt"]) == api.MAX_MESSAGE_CHARS
    if discover:
        assert [len(m["text"]) for m in seen["history"]] == [api.MAX_MESSAGE_CHARS] * 2


def test_run_prompt_and_persona_are_capped():
    run = api.RunRequest(prompt=LONG, icp=DEFAULT_ICP)
    assert len(run.prompt) == api.MAX_MESSAGE_CHARS
    assert len(api.ContactsRequest(persona="CEO, " * 1000).persona) == api.MAX_PERSONA_CHARS
    assert api.ContactsRequest(persona="CEO, Managing Partner").persona == "CEO, Managing Partner"


def criteria(n, label="Criterion", description="Says so on its website."):
    weights = [100 // n] * n
    weights[0] += 100 - sum(weights)
    return [Criterion(id=f"c{i}", label=f"{label} {i}", description=description, weight=w)
            for i, w in enumerate(weights)]


def test_criteria_size_is_bounded():
    assert validate_icp(DEFAULT_ICP) == []
    assert validate_icp(ICP(summary="Firms", criteria=criteria(6))) == []  # the editor's most
    assert validate_icp(ICP(summary="Firms", criteria=criteria(10))) == []
    assert validate_icp(ICP(summary="Firms", criteria=criteria(11))) == ["Use at most 10 criteria"]
    for icp in [ICP(summary="Firms", criteria=criteria(3, label="L" * 201)),
                ICP(summary="Firms", criteria=criteria(3, description="D" * 1001)),
                ICP(summary="S" * 1001, criteria=criteria(3))]:
        assert any(p.startswith("Shorten the criteria") for p in validate_icp(icp))


def test_oversized_criteria_are_refused_before_any_work():
    icp = ICP(summary="Firms", criteria=criteria(200, description="D" * 4000)).model_dump()
    res = client.post("/api/runs", json={"prompt": "p", "icp": icp, "urls": ["acme.com"]})
    assert res.status_code == 422 and "at most 10 criteria" in res.json()["detail"]


def test_sample_still_runs():
    run_id = start_run(client, {"prompt": DEMO_PROMPT, "icp": DEFAULT_ICP.model_dump(), "use_demo": True})
    assert client.get(f"/api/runs/{run_id}").json()["state"] == "done"
