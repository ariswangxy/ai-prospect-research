"""The public demo: visitors without a code get a free daily allowance, counted per
IP address in the database, under a daily spending cap that applies to everyone."""

import threading
import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import api
from prospect import access, agent, limits
from prospect.icp import DEFAULT_ICP
from prospect.research import new_company
from prospect.store import Store
from tests.helpers import run_views

client = TestClient(api.app)
ICP = DEFAULT_ICP.model_dump() if hasattr(DEFAULT_ICP, "model_dump") else DEFAULT_ICP
_ips = iter(range(1, 250))


@pytest.fixture
def public(monkeypatch):
    """A Vercel deployment with a key and a database, no access code; OpenAI faked.
    Returns headers for a fresh visitor each call."""
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.delenv("LIVE_ACCESS_CODE", raising=False)
    monkeypatch.setattr(api.config, "openai_enabled", lambda: True)
    monkeypatch.setattr(api.config, "DATABASE_URL", "postgresql://set")  # the store itself is already open
    monkeypatch.setattr(access, "spent_today", lambda store: 0.0)
    monkeypatch.setattr(api, "STREAM_INTERVAL", 0.01)
    monkeypatch.setattr(api, "prepare_companies", lambda urls: [new_company(u) for u in urls])
    monkeypatch.setattr(api.researcher, "run", lambda *a: None)
    return lambda: {"x-real-ip": f"198.51.100.{next(_ips)}"}


def research(headers, n):
    return client.post("/api/runs", json={"prompt": "p", "icp": ICP, "urls": [f"site{n}-{time.time_ns()}.com"]},
                       headers=headers)


def test_visitors_get_live_access_without_a_code(public):
    cfg = client.get("/api/config", headers=public()).json()
    assert cfg["live"] is True and cfg["access_required"] is False
    assert cfg["limits"] == {"search": {"limit": 3, "used": 0}, "message": {"limit": 10, "used": 0}}


def test_three_searches_a_day_then_a_plain_message(public):
    me, someone_else = public(), public()
    for n in range(3):
        run_views(research(me, n))
    r = research(me, 4)
    assert r.status_code == 429 and r.json()["detail"] == "You've used today's 3 free searches. Try the sample, or come back tomorrow."
    assert client.get("/api/config", headers=me).json()["limits"]["search"] == {"limit": 3, "used": 3}
    run_views(research(someone_else, 5))  # counted per visitor


def test_retries_and_contact_searches_count_as_searches(public, monkeypatch):
    me = public()
    run_id = run_views(research(me, 1))[-1]["id"]
    api.store.set_run_state(run_id, "done")
    domain = api.store.get_run(run_id)["companies"][0]["domain"]
    api.store.update_company(run_id, domain, status="done")
    monkeypatch.setattr(api.researcher, "retry", lambda *a, **k: None)
    monkeypatch.setattr(api.contact_researcher, "begin", lambda *a, **k: ({}, lambda: None))
    assert client.post(f"/api/runs/{run_id}/companies/{domain}/retry", headers=me).status_code == 200
    assert client.post(f"/api/runs/{run_id}/contacts", json={"persona": "CEO", "scope": "all"}, headers=me).status_code == 200
    assert client.post(f"/api/runs/{run_id}/contacts", json={"persona": "CEO", "scope": "all"}, headers=me).status_code == 429


def test_requests_that_fail_validation_dont_count(public):
    me = public()
    r = client.post("/api/runs", json={"prompt": "p", "icp": ICP, "plan_id": "missing"}, headers=me)
    assert r.status_code == 422
    assert client.get("/api/config", headers=me).json()["limits"]["search"]["used"] == 0


def test_ten_ai_messages_a_day(public, monkeypatch):
    me = public()
    calls = []
    monkeypatch.setattr(api, "generate_icp", lambda *a, **k: (calls.append(1), DEFAULT_ICP)[1])
    for _ in range(10):
        assert client.post("/api/icp", json={"prompt": "Research acme.com for me"}, headers=me).status_code == 200
    r = client.post("/api/icp", json={"prompt": "Research acme.com for me"}, headers=me)
    assert r.status_code == 429 and "10 free messages" in r.json()["detail"] and len(calls) == 10

    # Follow-up questions: past the limit, a plain reply and no AI call. Filters still work.
    run_id = run_views(research(public(), 1))[-1]["id"]
    api.store.set_run_state(run_id, "done")
    monkeypatch.setattr(agent, "chat", lambda *a, **k: pytest.fail("AI called past the limit"))
    r = client.post(f"/api/runs/{run_id}/chat", json={"message": "Why is this company a fit?"}, headers=me).json()
    assert "10 free messages" in r["reply"]
    assert client.post(f"/api/runs/{run_id}/chat", json={"message": "Show high-fit companies"}, headers=me).json()["intent"] == "filter"


def test_a_failed_ai_call_gives_the_message_back(public, monkeypatch):
    me = public()
    monkeypatch.setattr(api, "generate_icp", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("down")))
    assert client.post("/api/icp", json={"prompt": "Research acme.com for me"}, headers=me).status_code == 502
    assert client.get("/api/config", headers=me).json()["limits"]["message"]["used"] == 0


def test_greetings_fall_back_to_the_built_in_reply_past_their_limit(public, monkeypatch):
    me = public()
    monkeypatch.setattr(api.config, "PUBLIC_DAILY_SMALLTALK", 2)
    monkeypatch.setattr(api, "casual_reply", lambda *a, **k: ("Hi!", {"calls": 1, "cost_usd": 0.0001}))
    modes = [client.post("/api/smalltalk", json={"message": "hi"}, headers=me).json()["mode"] for _ in range(3)]
    assert modes == ["agent", "agent", "local"]


def test_code_holders_are_not_limited(public, monkeypatch):
    monkeypatch.setenv("LIVE_ACCESS_CODE", "open-sesame")
    me = {**public(), "x-access-code": "open-sesame"}
    assert client.get("/api/config", headers=me).json()["limits"] is None
    for n in range(5):
        run_views(research(me, n))


def test_everyone_stops_at_the_daily_spending_cap(public, monkeypatch):
    monkeypatch.setattr(access, "spent_today", lambda store: 2.0)
    r = research(public(), 1)
    assert r.status_code == 429 and r.json()["detail"] == access.OVER_BUDGET
    assert client.get("/api/config", headers=public()).json()["live"] is False


def test_on_vercel_without_a_database_the_public_gets_the_sample_only(public, monkeypatch):
    monkeypatch.setattr(api.config, "DATABASE_URL", None)
    cfg = client.get("/api/config", headers=public()).json()
    assert cfg["live"] is False and cfg["access_required"] is True


def test_setting_the_allowances_to_zero_closes_live_research(public, monkeypatch):
    for name in ("PUBLIC_DAILY_SEARCHES", "PUBLIC_DAILY_MESSAGES", "PUBLIC_DAILY_SMALLTALK"):
        monkeypatch.setattr(api.config, name, 0)
    assert client.get("/api/config", headers=public()).json()["access_required"] is True


def visitor(ip=None, host="10.0.0.1", **headers):
    if ip:
        headers["x-real-ip"] = ip
    return SimpleNamespace(client=SimpleNamespace(host=host), headers=headers)


def test_visitors_are_told_apart_by_address_and_never_stored_as_one(monkeypatch):
    monkeypatch.setenv("VERCEL", "1")
    a, b = limits.visitor_id(visitor("203.0.113.7")), limits.visitor_id(visitor("203.0.113.8"))
    assert a != b and "203.0.113" not in a
    # One IPv6 /64 (one home or office network) is one visitor.
    assert limits.visitor_id(visitor("2001:db8:1:2::1")) == limits.visitor_id(visitor("2001:db8:1:2:ffff::9"))
    assert limits.visitor_id(visitor("2001:db8:1:2::1")) != limits.visitor_id(visitor("2001:db8:1:3::1"))
    # Behind Vercel the edge's address header counts, not the connecting host.
    assert limits.client_ip(visitor("203.0.113.7", host="127.0.0.1")) == "203.0.113.7"
    assert limits.client_ip(visitor(None, **{"x-forwarded-for": "203.0.113.9, 10.0.0.2"})) == "203.0.113.9"


def test_off_vercel_address_headers_are_ignored(monkeypatch):
    monkeypatch.delenv("VERCEL", raising=False)
    assert limits.client_ip(visitor("203.0.113.7", host="198.51.100.4")) == "198.51.100.4"


def test_allowances_are_taken_atomically(tmp_path):
    store = Store(tmp_path / "a.db")
    results = []
    threads = [threading.Thread(target=lambda: results.append(store.take_allowance("d", "v", "search", 3)))
               for _ in range(12)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results.count(True) == 3
    store.refund_allowance("d", "v", "search")
    assert store.allowances_used("d", "v") == {"search": 2}
    assert store.take_allowance("d", "v", "search", 0) is False


def test_old_days_are_cleared(tmp_path):
    store = Store(tmp_path / "b.db")
    store.take_allowance("2026-01-01", "v", "search", 3)
    store.take_allowance("2026-01-02", "v", "search", 3)
    assert store.allowances_used("2026-01-01", "v") == {}


def test_spending_counts_running_searches_at_their_reserve_and_planning_once(tmp_path, monkeypatch):
    store = Store(tmp_path / "s.db")
    rid = store.create_run("p", DEFAULT_ICP, [])  # just started, nothing recorded yet
    assert access.spent_today(store) == access.config.RESERVE_PER_SEARCH_USD
    store.add_usage(rid, {"calls": 1, "cost_usd": 0.25})
    assert access.spent_today(store) == 0.25  # past the reserve, the real cost
    store.set_run_state(rid, "done")
    store.add_usage(rid, {"calls": 0, "cost_usd": -0.2})
    assert access.spent_today(store) == 0.05  # finished: no reserve

    # Planning is counted when it happens (also for searches never started), not again with the run.
    access.record_spend(store, "planning", {"calls": 2, "cost_usd": 0.01})
    store.put_meta(f"run:{rid}", {"usage": {"planning": {"calls": 2, "cost_usd": 0.01}, "search": {}}})
    assert access.spent_today(store) == 0.06

    # A run left unfinished long ago was interrupted: no reserve.
    old = store.create_run("p", DEFAULT_ICP, [])
    assert access.spent_today(store, now=time.time() + access.config.MAX_RUN_SECONDS + 120) == 0.06
    assert old
