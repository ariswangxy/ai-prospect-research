"""Who can spend OpenAI credit; the cached demo stays free for everyone. Visitor
allowances are in test_limits.py."""

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import api
from prospect import access, agent
from tests.helpers import start_run

client = TestClient(app := api.app)
DEMO_PROMPT = client.get("/api/config").json()["demo"]["prompt"]


def req(host="203.0.113.9", code=None, forwarded=None):
    headers = {"x-access-code": code} if code else {}
    if forwarded:
        headers["x-forwarded-for"] = forwarded
    return SimpleNamespace(client=SimpleNamespace(host=host), headers=headers)


@pytest.fixture
def key(monkeypatch):
    monkeypatch.setattr(api.config, "openai_enabled", lambda: True)
    monkeypatch.setattr(api, "plan_search", lambda *a, **k: pytest.fail("OpenAI called"))
    monkeypatch.setattr(api, "generate_icp", lambda *a, **k: pytest.fail("OpenAI called"))
    monkeypatch.setattr(agent, "OpenAI", lambda *a, **k: pytest.fail("OpenAI called"))


def test_without_a_code_only_this_machine_has_access(monkeypatch):
    monkeypatch.delenv("LIVE_ACCESS_CODE", raising=False)
    assert access.has_access(req("127.0.0.1")) and access.has_access(req("::1"))
    assert not access.has_access(req("203.0.113.9")) and not access.has_access(req("10.0.0.5"))
    assert access.has_access(req("127.0.0.1", forwarded="::1"))  # the local Next dev proxy
    assert not access.has_access(req("127.0.0.1", forwarded="203.0.113.9, 127.0.0.1"))  # came from outside


def test_on_vercel_a_code_is_always_required(monkeypatch):
    monkeypatch.delenv("LIVE_ACCESS_CODE", raising=False)
    monkeypatch.setenv("VERCEL", "1")
    assert not access.has_access(req("127.0.0.1"))
    monkeypatch.setenv("LIVE_ACCESS_CODE", "open-sesame")
    assert access.has_access(req("127.0.0.1", code="open-sesame"))


def test_with_a_code_everyone_needs_it(monkeypatch):
    monkeypatch.setenv("LIVE_ACCESS_CODE", "open-sesame")
    assert access.has_access(req(code="open-sesame"))
    assert not access.has_access(req(code="wrong")) and not access.has_access(req("127.0.0.1"))


def close_to_public(monkeypatch):
    for name in ("PUBLIC_DAILY_SEARCHES", "PUBLIC_DAILY_MESSAGES", "PUBLIC_DAILY_SMALLTALK"):
        monkeypatch.setattr(api.config, name, 0)


def test_closed_to_the_public_the_demo_works_and_live_routes_refuse_strangers(key, monkeypatch):
    monkeypatch.setenv("LIVE_ACCESS_CODE", "open-sesame")
    close_to_public(monkeypatch)
    cfg = client.get("/api/config").json()
    assert cfg["live"] is False and cfg["access_required"] is True

    # The whole demo works without a code.
    icp = client.post("/api/icp", json={"prompt": DEMO_PROMPT, "use_demo": True}).json()
    run_id = start_run(client, {"prompt": DEMO_PROMPT, "icp": icp["icp"], "use_demo": True})
    assert client.get(f"/api/runs/{run_id}").json()["state"] == "done"
    r = client.post(f"/api/runs/{run_id}/chat", json={"message": "Why did you rank Plancorp highly?"}).json()
    assert r["mode"] == "offline"  # answered without the agent
    assert client.post(f"/api/runs/{run_id}/chat", json={"message": "Show high-fit companies"}).json()["intent"] == "filter"
    assert client.get(f"/api/runs/{run_id}/export.csv").status_code == 200

    # Anything that spends is refused, with a plain reason.
    r = client.post("/api/icp", json={"prompt": "Find dental clinics in Austin", "discover": True})
    assert r.status_code == 403 and "access code" in r.json()["detail"]
    assert client.post(f"/api/runs/{run_id}/companies/plancorp.com/retry").status_code == 403
    assert client.post(f"/api/runs/{run_id}/contacts", json={"persona": "CEO", "scope": "all"}).status_code == 403
    r = client.post(f"/api/runs/{run_id}/chat", json={"message": "Find their CEOs"}).json()
    assert "live research" in r["reply"]
    changed = {**icp["icp"], "criteria": [{**icp["icp"]["criteria"][0], "description": "Something else"},
                                          *icp["icp"]["criteria"][1:]]}
    assert client.post("/api/runs", json={"prompt": DEMO_PROMPT, "icp": changed, "use_demo": True}).status_code == 400


def test_right_code_unlocks_live(key, monkeypatch):
    monkeypatch.setenv("LIVE_ACCESS_CODE", "open-sesame")
    assert client.get("/api/config", headers={"X-Access-Code": "open-sesame"}).json()["live"] is True


def test_daily_budget_stops_live_research(key, monkeypatch):
    monkeypatch.setenv("LIVE_ACCESS_CODE", "open-sesame")
    monkeypatch.setattr(access, "spent_today", lambda store: 2.5)
    r = client.post("/api/icp", json={"prompt": "Find dental clinics in Austin", "discover": True},
                    headers={"X-Access-Code": "open-sesame"})
    assert r.status_code == 429 and "budget" in r.json()["detail"]


def test_spent_today_adds_up_todays_runs(tmp_path):
    from prospect.icp import DEFAULT_ICP
    from prospect.store import Store
    store = Store(tmp_path / "s.db")
    rid = store.create_run("p", DEFAULT_ICP, [])
    store.add_usage(rid, {"calls": 1, "input_tokens": 10, "output_tokens": 5, "cost_usd": 0.4})
    store.put_meta(f"chat:{rid}", {"calls": 1, "cost_usd": 0.1})
    assert access.spent_today(store) == 0.5


def test_openai_spend_limit_refusals_become_plain_messages(monkeypatch):
    class LimitError(Exception):
        code = "project_spend_limit_exceeded"

    assert access.openai_refusal(LimitError("429")) == access.SPEND_LIMIT
    assert access.openai_refusal(type("E", (Exception,), {"body": {"code": "insufficient_quota"}})()) == access.SPEND_LIMIT
    assert access.openai_refusal(ValueError("boom")) is None

    monkeypatch.setattr(api.config, "openai_enabled", lambda: True)
    monkeypatch.setattr("prospect.access.has_access", lambda request: True)
    monkeypatch.setattr(api, "plan_search", lambda *a, **k: (_ for _ in ()).throw(LimitError("429")))
    r = client.post("/api/icp", json={"prompt": "Find dental clinics in Austin", "discover": True})
    assert r.status_code == 429 and "spending limit" in r.json()["detail"]


def test_health_is_cheap_and_public():
    assert client.get("/api/health").json() == {"ok": True}


def test_repeated_contact_searches_all_count_toward_spending(tmp_path):
    from prospect.contacts import ContactResearcher
    from prospect.icp import DEFAULT_ICP
    from prospect.research import run_view
    from prospect.store import Store
    store = Store(tmp_path / "c.db")
    rid = store.create_run("p", DEFAULT_ICP, [{"domain": "a.com", "url": "https://a.com", "status": "done"}])
    store.set_run_state(rid, "done")
    contacts = ContactResearcher(store, ai_enabled=lambda: False)
    view = run_view(store.get_run(rid), store)
    for spend in (0.3, 0.2):
        job, _ = contacts.begin(view, "CEO", ["a.com"])
        stored = store.get_contact_job(rid)
        stored["usage"]["cost_usd"] = spend
        stored["state"] = "done"
        store.put_contact_job(rid, stored)
    assert run_view(store.get_run(rid), store)["costs"]["parts"]["Contacts"]["cost_usd"] == 0.5
    assert access.spent_today(store) == 0.5
