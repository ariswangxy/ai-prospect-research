"""Every Store method on SQLite and, when TEST_DATABASE_URL is set, on Postgres."""

import os

import pytest

from prospect.icp import DEFAULT_ICP
from prospect.store import TABLES, Store

PG_URL = os.environ.get("TEST_DATABASE_URL")


@pytest.fixture(params=["sqlite", "postgres"])
def store(request, tmp_path):
    if request.param == "sqlite":
        return Store(tmp_path / "s.db")
    if not PG_URL:
        pytest.skip("set TEST_DATABASE_URL to run against Postgres")
    s = Store(url=PG_URL)
    with s._db() as db:
        for table in TABLES:
            db.execute(f"DELETE FROM {table}")
    return s


def test_runs_companies_and_usage(store):
    rid = store.create_run("p", DEFAULT_ICP, [{"domain": "b.com", "status": "queued"}, {"domain": "a.com", "status": "queued"}])
    store.update_company(rid, "a.com", status="done", score=80)
    store.add_usage(rid, {"calls": 1, "cost_usd": 0.25, "web_searches": 1})
    store.add_usage(rid, {"calls": 2, "cost_usd": 0.25})
    store.set_run_state(rid, "done")
    run = store.get_run(rid)
    assert [c["domain"] for c in run["companies"]] == ["b.com", "a.com"]  # kept in position order
    assert run["companies"][1] == {"domain": "a.com", "status": "done", "score": 80}
    assert run["usage"]["calls"] == 3 and run["usage"]["cost_usd"] == 0.5 and run["usage"]["web_searches"] == 1
    assert run["state"] == "done" and store.get_run("missing") is None
    assert [r["id"] for r in store.runs_since(0)] == [rid]

    store.add_companies(rid, [{"domain": "c.com"}, {"domain": "a.com"}])  # a.com already there: ignored
    assert [c["domain"] for c in store.get_run(rid)["companies"]] == ["b.com", "a.com", "c.com"]


def test_messages_keep_their_order(store):
    rid = store.create_run("p", DEFAULT_ICP, [])
    for i in range(3):
        store.add_message(rid, "user" if i % 2 == 0 else "assistant", {"text": f"m{i}"})
    assert [m["text"] for m in store.messages(rid)] == ["m0", "m1", "m2"]


def test_upserts_replace_rows(store):
    store.put_scrape("a.com", {"v": 1})
    store.put_scrape("a.com", {"v": 2})
    assert store.get_scrape("a.com") == {"v": 2}
    store.put_scrape("old.com", {"v": 1}, fetched_at=1)
    assert store.get_scrape("old.com") is None and store.get_scrape("old.com", allow_stale=True) == {"v": 1}

    store.put_research("a.com", "h1", {"r": 1})
    store.put_research("a.com", "h1", {"r": 2})
    store.put_research("a.com", "h2", {"r": 3})
    assert store.get_research("a.com", "h1") == {"r": 2} and store.get_research("a.com", "h2") == {"r": 3}

    store.put_meta("k", {"a": 1})
    store.put_meta("k", {"a": 2})
    assert store.get_meta("k") == {"a": 2} and store.get_meta("none") is None

    store.put_team("a.com", {"people": [1]})
    store.put_team("a.com", {"people": [2]})
    assert store.get_team("a.com") == {"people": [2]}

    store.put_contact_job("r1", {"state": "running"})
    store.put_contact_job("r1", {"state": "done"})
    assert store.get_contact_job("r1") == {"state": "done"} and store.get_contact_job("r2") is None


def test_contacts_are_replaced_per_company_and_keep_insertion_order(store):
    store.replace_contacts("r", "b.com", [{"id": "b1"}, {"id": "b2"}])
    store.replace_contacts("r", "a.com", [{"id": "a1"}])
    store.replace_contacts("r", "b.com", [{"id": "b3"}])  # b.com found again: old rows go
    assert [c["id"] for c in store.contacts("r")] == ["a1", "b3"]
    store.replace_contacts("r", "a.com", [])
    assert [c["id"] for c in store.contacts("r")] == ["b3"]


def test_reopening_the_database_keeps_data(store, tmp_path):
    store.put_meta("persist", {"ok": True})
    again = Store(url=store.url) if store.dialect == "postgres" else Store(tmp_path / "s.db")
    assert again.get_meta("persist") == {"ok": True}


@pytest.mark.skipif(not PG_URL, reason="needs TEST_DATABASE_URL")
def test_postgres_reconnects_after_the_connection_drops():
    s = Store(url=PG_URL)
    s.put_meta("before", {"ok": 1})
    s._conn.close()  # e.g. Neon closing an idle connection
    s.put_meta("after", {"ok": 2})
    assert s.get_meta("after") == {"ok": 2}


def test_visitor_allowances_are_atomic(store):
    import threading
    results = []
    threads = [threading.Thread(target=lambda: results.append(store.take_allowance("2026-12-17", "v", "search", 3)))
               for _ in range(10)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results.count(True) == 3 and store.allowances_used("2026-12-17", "v") == {"search": 3}
    store.refund_allowance("2026-12-17", "v", "search")
    assert store.take_allowance("2026-12-17", "v", "search", 3) is True
    assert store.take_allowance("2026-12-18", "v", "search", 3) is True  # a new day clears the old one
    assert store.allowances_used("2026-12-17", "v") == {}
