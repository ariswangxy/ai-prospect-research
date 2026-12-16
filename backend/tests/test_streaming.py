"""Work runs inside the request that starts it and streams progress (no background jobs)."""

import threading
import time

import pytest
from fastapi.testclient import TestClient

import api
from prospect import config
from prospect.icp import DEFAULT_ICP
from prospect.research import INTERRUPTED, expire_unfinished, new_company, run_view
from prospect.store import Store
from tests.helpers import run_views, start_run

client = TestClient(api.app)
DEMO_PROMPT = client.get("/api/config").json()["demo"]["prompt"]


@pytest.fixture
def live(monkeypatch):
    monkeypatch.setattr(api.config, "openai_enabled", lambda: True)
    monkeypatch.setattr("prospect.access.has_access", lambda request: True)
    monkeypatch.setattr(api, "STREAM_INTERVAL", 0.02)
    monkeypatch.setattr(api, "prepare_companies", lambda urls: [new_company(u) for u in urls])


def slow_research(run_id, icp, companies):
    for status in ("scraping", "extracting", "done"):
        for c in companies:
            api.store.update_company(run_id, c["domain"], status=status, name=c["domain"])
        time.sleep(0.08)
    api.store.set_run_state(run_id, "done")


def test_demo_streams_one_finished_view():
    icp = client.post("/api/icp", json={"prompt": DEMO_PROMPT, "use_demo": True}).json()["icp"]
    views = run_views(client.post("/api/runs", json={"prompt": DEMO_PROMPT, "icp": icp, "use_demo": True}))
    assert len(views) == 1 and views[0]["state"] == "done" and views[0]["source"] == "cached_demo"


def test_live_research_streams_progress_until_done(live, monkeypatch):
    monkeypatch.setattr(api.researcher, "run", slow_research)
    body = {"prompt": "stream test", "icp": DEFAULT_ICP.model_dump(), "urls": ["acme.com", "beta.com"]}
    views = run_views(client.post("/api/runs", json=body))
    statuses = [v["companies"][0]["status"] for v in views]
    assert len(views) >= 3 and statuses[-1] == "done" and "scraping" in statuses
    assert views[0]["state"] == "running" and views[-1]["state"] == "done"
    assert len({v["id"] for v in views}) == 1


def test_a_repeated_request_follows_the_run_under_way(live, monkeypatch):
    monkeypatch.setattr(api.researcher, "run", slow_research)
    body = {"prompt": "follow test", "icp": DEFAULT_ICP.model_dump(), "urls": ["gamma.com"]}
    first = {}
    t = threading.Thread(target=lambda: first.update(views=run_views(client.post("/api/runs", json=body))))
    t.start()
    time.sleep(0.05)
    again = run_views(client.post("/api/runs", json=body))
    t.join()
    assert again[0]["id"] == first["views"][0]["id"] and again[-1]["state"] == "done"


def test_failing_work_still_ends_the_run(live, monkeypatch):
    monkeypatch.setattr(api.researcher, "run", lambda *a: (_ for _ in ()).throw(RuntimeError("boom")))
    views = run_views(client.post("/api/runs", json={"prompt": "fail test", "icp": DEFAULT_ICP.model_dump(),
                                                     "urls": ["delta.com"]}))
    assert views[-1]["state"] == "done"


def test_retry_and_contacts_stream(live, monkeypatch):
    icp = client.post("/api/icp", json={"prompt": DEMO_PROMPT, "use_demo": True}).json()["icp"]
    run_id = start_run(client, {"prompt": DEMO_PROMPT, "icp": icp, "use_demo": True})

    def retry(rid, domain, icp, background=True):
        api.store.update_company(rid, domain, status="scraping")
        time.sleep(0.05)
        api.store.update_company(rid, domain, status="done")

    monkeypatch.setattr(api.researcher, "retry", retry)
    views = run_views(client.post(f"/api/runs/{run_id}/companies/plancorp.com/retry"))
    states = [next(c["status"] for c in v["companies"] if c["domain"] == "plancorp.com") for v in views]
    assert states[-1] == "done" and "scraping" in states

    def begin(view, persona, domains, per_company=None, search_web=False):
        job = {"persona": persona, "targets": [persona], "state": "running", "per_company": 3, "started_at": time.time(),
               "companies": {d: {"name": d, "status": "queued", "error": None, "people_found": 0, "team_pages": [],
                                 "cached": False} for d in domains},
               "usage": {}, "summary": None}
        api.store.put_contact_job(run_id, job)

        def work():
            time.sleep(0.05)
            api.store.put_contact_job(run_id, {**job, "state": "done", "summary": f"search_web={search_web}"})
        return job, work

    monkeypatch.setattr(api.contact_researcher, "begin", begin)
    views = run_views(client.post(f"/api/runs/{run_id}/contacts",
                                  json={"persona": "CEO", "scope": "all", "search_web": True}))
    assert views[0]["contacts_job"]["state"] == "running"
    assert views[-1]["contacts_job"]["state"] == "done" and views[-1]["contacts_job"]["summary"] == "search_web=True"


def test_unfinished_work_past_the_time_limit_is_reported(tmp_path):
    store = Store(tmp_path / "x.db")
    rid = store.create_run("p", DEFAULT_ICP, [{"domain": "a.com", "status": "scraping"},
                                              {"domain": "b.com", "status": "done"}])
    store.put_contact_job(rid, {"persona": "CEO", "targets": ["CEO"], "state": "running", "per_company": 3,
                                "started_at": time.time() - 1000, "usage": {}, "summary": None,
                                "companies": {"a.com": {"name": "a.com", "status": "discovering", "error": None,
                                                        "people_found": 0, "team_pages": [], "cached": False}}})
    run = store.get_run(rid)
    assert expire_unfinished(dict(run), store, now=time.time() + 10)["state"] == "running"  # still within the limit

    later = time.time() + config.MAX_RUN_SECONDS + 60
    expire_unfinished(store.get_run(rid), store, now=later)
    view = run_view(store.get_run(rid), store)
    assert view["state"] == "done"
    assert [c["status"] for c in view["companies"]] == ["failed", "done"] and view["companies"][0]["error"] == INTERRUPTED
    assert view["contacts_job"]["state"] == "done" and "stopped" in view["contacts_job"]["summary"]


def test_a_retry_left_unfinished_is_reported(tmp_path):
    store = Store(tmp_path / "y.db")
    rid = store.create_run("p", DEFAULT_ICP, [{"domain": "a.com", "status": "extracting",
                                               "retry_at": time.time() - config.MAX_RUN_SECONDS - 60}])
    store.set_run_state(rid, "done")
    view = run_view(store.get_run(rid), store)
    assert view["companies"][0]["status"] == "failed"
