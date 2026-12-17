"""Casual messages: the model answers when live access is available, nothing otherwise."""

from types import SimpleNamespace

from fastapi.testclient import TestClient

import api
from prospect import access, smalltalk
from prospect.smalltalk import casual_reply

client = TestClient(api.app)


class FakeClient:
    def __init__(self):
        self.calls = []
        self.responses = SimpleNamespace(create=self.create)

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(output_text=" Hi! Tell me who you sell to. ",
                               usage=SimpleNamespace(input_tokens=120, output_tokens=15))


def test_reply_is_short_and_has_no_tools():
    fake = FakeClient()
    reply, usage = casual_reply("hi", after_research=True, client=fake)
    call = fake.calls[0]
    assert reply == "Hi! Tell me who you sell to." and usage["calls"] == 1 and usage["cost_usd"] > 0
    assert "tools" not in call and call["max_output_tokens"] <= 100 and "filter them" in call["instructions"]


def test_without_live_access_nothing_is_called(monkeypatch):
    monkeypatch.setattr(smalltalk, "OpenAI", lambda *a, **k: (_ for _ in ()).throw(AssertionError("called")))
    r = client.post("/api/smalltalk", json={"message": "Hi"}).json()
    assert r == {"reply": None, "mode": "local"}


def test_with_live_access_the_model_answers_and_it_counts_toward_spending(monkeypatch):
    monkeypatch.setattr(api.config, "openai_enabled", lambda: True)
    monkeypatch.setattr("prospect.access.has_access", lambda request: True)
    monkeypatch.setattr(smalltalk, "OpenAI", FakeClient)
    before = access.spent_today(api.store)
    r = client.post("/api/smalltalk", json={"message": "Hi", "after_research": False}).json()
    assert r["mode"] == "agent" and r["reply"].startswith("Hi!")
    assert access.spent_today(api.store) > before


def test_model_errors_fall_back_to_the_built_in_reply(monkeypatch):
    monkeypatch.setattr(api.config, "openai_enabled", lambda: True)
    monkeypatch.setattr("prospect.access.has_access", lambda request: True)
    monkeypatch.setattr(smalltalk, "OpenAI", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("down")))
    assert client.post("/api/smalltalk", json={"message": "Hi"}).json() == {"reply": None, "mode": "local"}


def test_the_model_is_told_what_kind_of_message_it_got(monkeypatch):
    """'HI' once got 'Hi! I didn't catch that': greeting and noise at once. The server
    decides which it is, so the model doesn't guess."""
    monkeypatch.setattr(api.config, "openai_enabled", lambda: True)
    monkeypatch.setattr("prospect.access.has_access", lambda request: True)
    fake = FakeClient()
    monkeypatch.setattr(smalltalk, "OpenAI", lambda *a, **k: fake)
    for message in ("HI", "asdfgh"):
        client.post("/api/smalltalk", json={"message": message})
    greeting, noise = (c["instructions"] for c in fake.calls)
    assert "sent a greeting" in greeting and "never say you didn't catch it" in greeting
    assert "can't be understood" in noise and "Don't greet them" in noise
