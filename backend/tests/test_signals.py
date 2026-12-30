"""PR 2.1, events and hiring (docs/phase2/PHASE2_PLAN.md): event storage, the 90-day look-back, posting
dates, deduplication, baselines and the four signal states. No network, no model calls."""

import os
import pathlib
import re
import sqlite3

import pytest

from prospect import observations
from prospect.signals import events, hiring, lookback, view
from prospect.sources import job_boards
from prospect.store import SCHEMA_VERSION, TABLES, Store

PG_URL = os.environ.get("TEST_DATABASE_URL")
DAY = 86400
NOW = 1_798_502_400.0  # 2026-12-29T00:00:00Z
CID = "acme.com"


@pytest.fixture(params=["sqlite", "postgres"])
def store(request, tmp_path):
    if request.param == "sqlite":
        yield Store(tmp_path / "s.db")
        return
    if not PG_URL:
        pytest.skip("set TEST_DATABASE_URL to run against Postgres")
    s = Store(url=PG_URL)

    def clear():
        with s._db() as db:
            for table in TABLES:
                db.execute(f"DELETE FROM {table}")
    clear()
    yield s
    clear()


def day(n):
    """The date n days before NOW, as a board writes it."""
    from datetime import datetime, timezone
    return datetime.fromtimestamp(NOW - n * DAY, timezone.utc).strftime("%Y-%m-%d")


def post(i, title, posted=None, location="Austin"):
    return {"id": str(i), "title": title, "url": f"https://boards.example/acme/{i}", "posted": posted or "",
            "date_field": "first_published" if posted else None, "location": location, "department": None,
            "employment": "Full-time", "text": ""}


def read(store, posts, at, board=None):
    """One read of the company's job board, as fit research records it (prospect/intelligence.refresh)."""
    board = board or job_boards.Greenhouse()
    found = job_boards.observe(board, "acme", "https://acme.com/careers", posts)
    url = board.public_url("acme")
    sid = observations.touch_source(store, CID, "job_boards", CID, meta={"pages_read": [url]}, now=at)
    observations.record(store, CID, [o for o in found if o["category"] == "hiring"], source_id=sid,
                        pages_read=[url], categories_checked=["hiring"], now=at)


# --- posting dates ------------------------------------------------------------------------------------
def test_lever_postings_get_their_created_date():
    lever = job_boards.Lever()
    posts, _ = lever.fetch("acme", lambda url: [{"id": "x", "text": "Analyst", "hostedUrl": "https://jobs.lever.co/acme/x",
                                                  "createdAt": 1766448000000, "categories": {}, "lists": []}], None)
    assert posts[0]["posted"] == "2025-12-23" and posts[0]["date_field"] == "createdAt"
    bad, _ = lever.fetch("acme", lambda url: [{"id": "y", "text": "Analyst", "createdAt": "soon", "categories": {}}], None)
    assert bad[0]["posted"] == ""


def test_greenhouse_uses_only_the_first_published_date_never_the_last_edit():
    gh = job_boards.Greenhouse()
    data = {"jobs": [{"id": 1, "title": "Analyst", "updated_at": "2026-12-20T00:00:00Z", "location": {"name": "X"}},
                     {"id": 2, "title": "Analyst", "first_published": "2026-10-01T00:00:00Z",
                      "updated_at": "2026-12-20T00:00:00Z", "location": {"name": "X"}}]}
    posts, _ = gh.fetch("acme", lambda url: data, None)
    assert [p["posted"] for p in posts] == ["", "2026-10-01"]


def test_a_posting_records_which_board_field_its_date_came_from():
    obs = job_boards.observe(job_boards.Ashby(), "acme", "https://acme.com/careers",
                             [{**post(1, "Analyst", "2026-12-01"), "date_field": "publishedAt"}, post(2, "Analyst II")])
    values = [o["value"] for o in obs if o["attribute"] == "job_posting"]
    assert [(v["posted"], v["date_field"]) for v in values] == [("2026-12-01", "publishedAt"), (None, None)]


# --- events -------------------------------------------------------------------------------------------
def test_postings_within_90_days_become_role_events_with_their_posting_date(store):
    read(store, [post(1, "Head of Operations", day(10)), post(2, "Account Coordinator", day(40)),
                 post(3, "Analyst", day(120)), post(4, "Analyst", day(-30))], NOW)
    out = lookback.snapshot(store, CID, now=NOW)
    found = events.for_company(store, CID)
    assert [(e["subtype"], e["facts"]["role_title"]) for e in found] == [
        ("leadership_role", "Head of Operations"), ("role_posted", "Account Coordinator")]
    assert found[0]["published_at"] == pytest.approx(NOW - 10 * DAY) and found[0]["occurred_at"] is None
    assert "not a hiring date" in found[0]["date_meaning"] and found[0]["credibility"] == "first_party"
    assert all("hired" not in e["title"].lower() and e["title"].startswith("Posted") for e in found)
    assert out["hiring"]["state"] == "signals_found" and out["hiring"]["counts"]["future"] == 1
    assert out["seconds"] < 0.5


def test_an_undated_posting_is_never_an_event_and_makes_coverage_insufficient(store):
    read(store, [post(1, "Analyst"), post(2, "Coordinator")], NOW, board=job_boards.Lever())
    out = lookback.snapshot(store, CID, now=NOW)
    assert events.for_company(store, CID) == []
    assert out["hiring"]["state"] == "insufficient_coverage"
    assert "2 of 2 open postings have no posting date" in out["hiring"]["reason"] and "lever: 2" in out["hiring"]["reason"]


def test_dated_postings_all_older_than_the_window_are_no_signals_found(store):
    read(store, [post(1, "Analyst", day(200))], NOW)
    out = lookback.snapshot(store, CID, now=NOW)
    assert out["hiring"]["state"] == "no_signals_found" and "none posted in the last 90 days" in out["hiring"]["reason"]


def test_no_board_is_insufficient_coverage_never_no_signals(store):
    out = lookback.snapshot(store, CID, now=NOW)
    assert out["hiring"]["state"] == "insufficient_coverage" and "no job board" in out["hiring"]["reason"]
    assert out["hiring_change"]["state"] == "insufficient_coverage"


def test_the_same_role_on_two_boards_is_one_event_with_corroborating_evidence(store):
    read(store, [post(1, "Senior Analyst", day(5))], NOW)
    read(store, [post(9, "Senior  Analyst!", day(5))], NOW, board=job_boards.Ashby())
    lookback.snapshot(store, CID, now=NOW)
    found = events.for_company(store, CID)
    assert len(found) == 1 and found[0]["facts"]["boards"] == ["ashby", "greenhouse"]
    roles = [r["role"] for r in events.evidence_of(store, [found[0]["id"]])[found[0]["id"]]]
    assert roles == ["primary", "corroborating"]


def test_a_second_look_back_creates_no_duplicates_and_keeps_the_baseline(store):
    read(store, [post(1, "Analyst", day(5))], NOW - 2 * DAY)
    lookback.snapshot(store, CID, now=NOW - 2 * DAY)
    read(store, [post(1, "Analyst", day(5)), post(2, "Designer", day(1))], NOW)
    lookback.snapshot(store, CID, now=NOW)
    lookback.snapshot(store, CID, now=NOW)
    found = {e["facts"]["role_title"]: e for e in events.for_company(store, CID)}
    assert len(store.rows("events")) == 2 and len(store.rows("event_evidence")) == 2
    assert found["Analyst"]["is_baseline"] == 1 and found["Analyst"]["observed_via"] == "lookback"
    assert found["Designer"]["is_baseline"] == 0 and found["Designer"]["observed_via"] == "monitor"
    assert found["Analyst"]["last_checked_at"] == NOW and found["Analyst"]["first_observed_at"] == NOW - 2 * DAY


def test_a_closed_posting_keeps_its_event(store):
    read(store, [post(1, "Analyst", day(5))], NOW - DAY)
    lookback.snapshot(store, CID, now=NOW - DAY)
    read(store, [], NOW)
    lookback.snapshot(store, CID, now=NOW)
    (e,) = events.for_company(store, CID)
    assert e["facts"]["open"] is True  # what it was when recorded: an event is never rewritten or deleted


def test_a_repost_is_not_a_new_event(store):
    read(store, [post(1, "Analyst", day(40))], NOW - 30 * DAY)
    read(store, [], NOW - 20 * DAY)  # removed
    read(store, [post(2, "Analyst", day(3))], NOW)  # the same title again, 20 days later
    out = lookback.snapshot(store, CID, now=NOW)
    assert [e["facts"]["posted"] for e in events.for_company(store, CID)] == [day(40)]
    assert out["hiring"]["counts"]["reposts"] == 1


# --- hiring change (surge) -----------------------------------------------------------------------------
def test_a_surge_needs_four_weeks_of_reads_of_the_same_board(store):
    read(store, [post(i, f"Analyst {i}", day(2)) for i in range(8)], NOW)
    out = lookback.snapshot(store, CID, now=NOW)
    assert out["hiring_change"]["state"] == "insufficient_coverage"
    assert "28 days of repeated reads of the same job board" in out["hiring_change"]["reason"]
    assert not store.rows("events", subtype="hiring_surge")


def test_a_surge_is_found_only_against_comparable_history(store):
    base = [post(100, "Engineer Platform", day(60))]
    read(store, base, NOW - 50 * DAY)
    read(store, base + [post(101, "Software Engineer I", day(30))], NOW - 30 * DAY)
    new = [post(200 + i, f"Software Engineer {n}", day(3)) for i, n in enumerate(("II", "III", "IV", "V"))]
    read(store, base + [post(101, "Software Engineer I", day(30))] + new, NOW - DAY)
    out = lookback.snapshot(store, CID, now=NOW)
    (surge,) = store.rows("events", subtype="hiring_surge")
    assert surge["facts"]["count"] == 4 and surge["facts"]["board"] == "greenhouse" and surge["is_baseline"] == 0
    assert out["hiring_change"]["state"] == "signals_found"
    lookback.snapshot(store, CID, now=NOW)
    assert len(store.rows("events", subtype="hiring_surge")) == 1


def test_steady_hiring_is_no_surge(store):
    base = [post(100, "Engineer Platform", day(60))]
    read(store, base, NOW - 50 * DAY)
    read(store, base, NOW - DAY)
    out = lookback.snapshot(store, CID, now=NOW)
    assert out["hiring_change"]["state"] == "no_signals_found" and not store.rows("events", subtype="hiring_surge")


# --- view and eligibility --------------------------------------------------------------------------------
def test_low_fit_is_excluded_and_needs_review_shows_signals_without_outreach(store):
    read(store, [post(1, "Analyst", day(5))], NOW)
    lookback.snapshot(store, CID, now=NOW)
    rows = [{"domain": "acme.com", "facts": {"company_id": CID}}]
    assert view.for_companies(store, rows, {"acme.com": "Low"}) == {}
    assert not lookback.eligible("Low") and not lookback.eligible(None) and not lookback.eligible("Failed")
    nr = view.for_companies(store, rows, {"acme.com": "Needs review"})[CID]
    assert nr["outreach_allowed"] is False and nr["events"][0]["kind"] == "observed_fact"
    high = view.for_companies(store, rows, {"acme.com": "High"})[CID]
    assert high["outreach_allowed"] is True and high["states"]["hiring"]["state"] == "signals_found"
    e = high["events"][0]
    assert e["source_url"] == "https://boards.example/acme/1" and e["quote"] == "Analyst" and e["date_meaning"]


def test_a_company_never_looked_back_is_not_researched(store):
    rows = [{"domain": "acme.com", "facts": {"company_id": CID}}]
    v = view.for_companies(store, rows, {"acme.com": "Medium"})[CID]
    assert {s["state"] for s in v["states"].values()} == {"not_researched"} and v["events"] == []


def test_research_runs_the_look_back_only_for_companies_that_are_not_low(store, monkeypatch):
    from prospect import research
    r = research.Researcher.__new__(research.Researcher)
    r.store = store
    read(store, [post(1, "Analyst", day(5))], NOW)
    for fit, ran in (("Low", False), ("Needs review", True)):
        monkeypatch.setattr(research, "score_company", lambda *a, fit=fit, **k: {"fit": fit})
        assert (r._signals({"company_id": CID, "observation_ids": []}, {}, None) is not None) is ran
    monkeypatch.setattr(research, "score_company", lambda *a, **k: 1 / 0)
    assert r._signals({"company_id": CID, "observation_ids": []}, {}, None) is None  # never fails research


# --- storage ---------------------------------------------------------------------------------------------
def test_an_existing_database_gains_the_signal_tables_and_keeps_its_data(tmp_path):
    path = tmp_path / "old.db"
    Store(path).put_meta("keep", {"a": 1})
    conn = sqlite3.connect(path)
    for t in ("events", "event_evidence", "signal_coverage"):
        conn.execute(f"DROP TABLE {t}")
    conn.execute("UPDATE meta SET data = '1' WHERE key = 'schema_version'")
    conn.commit()
    conn.close()
    s = Store(path)
    assert s.get_meta("keep") == {"a": 1} and s.get_meta("schema_version") == SCHEMA_VERSION == 3
    with s._db() as db:
        names = {r["name"] for r in db.execute("SELECT name FROM sqlite_master")}
    assert {"events", "event_evidence", "signal_coverage", "events_company", "observations_slot"} <= names


def test_an_events_table_from_pr_2_1_gains_published_at_and_keeps_its_events(tmp_path):
    path = tmp_path / "pr21.db"
    Store(path)
    conn = sqlite3.connect(path)
    conn.execute("ALTER TABLE events DROP COLUMN published_at")  # as PR 2.1 made it
    conn.execute("INSERT INTO events (id, company_id, type, occurred_at) VALUES ('e1', 'acme.com', 'hiring', 1.0)")
    conn.execute("UPDATE meta SET data = '2' WHERE key = 'schema_version'")
    conn.commit()
    conn.close()
    s = Store(path)
    assert s.get_meta("schema_version") == SCHEMA_VERSION
    (e,) = s.rows("events", company_id="acme.com")
    assert e["occurred_at"] == 1.0 and e["published_at"] is None
    s.put_meta("schema_version", 0)
    assert s.migrate() == SCHEMA_VERSION  # safe to apply again


def test_events_are_seller_independent():
    for table in ("events", "event_evidence", "signal_coverage"):
        assert not re.search(r"seller|segment|fit|icp|relevance|angle", TABLES[table][0], re.I), table


def test_signal_rules_name_no_company_industry_or_seller():
    folder = pathlib.Path(lookback.__file__).parent
    for path in [*folder.glob("*.py"), folder.parent / "sources" / "newsroom.py"]:
        text = path.read_text().lower()
        for term in ("nooks", "different.ai", "instawork", "artly", "barista", "stadium", "carnival", "venue",
                     "salesloft", "salesforce", "hubspot", "crm", "sales engagement"):
            assert not re.search(rf"\b{re.escape(term)}\b", text), (path.name, term)  # "revenue" is no venue


def test_hiring_seniority_levels():
    assert [hiring.seniority(t) for t in ("Chief Operating Officer", "VP, Finance", "Head of People",
                                         "Director of Ops", "Team Lead", "Analyst")] == \
        ["C-level", "VP", "Head or Director", "Head or Director", "Manager", "IC"]


def test_roles_listed_on_the_careers_page_say_why_coverage_is_insufficient(store):
    sid = observations.touch_source(store, CID, "website", "", now=NOW)
    observations.record(store, CID, [{"category": "hiring", "attribute": "job_posting", "key": "Analyst",
                                      "value": {"title": "Analyst", "function": None, "work_types": []},
                                      "source_url": "https://acme.com/careers", "evidence": {"quote": "Analyst"},
                                      "verification": "verified_quote", "method": "rule:site_facts:1"}],
                        source_id=sid, now=NOW)
    out = lookback.snapshot(store, CID, now=NOW)
    assert out["hiring"]["state"] == "insufficient_coverage" and "1 roles listed" in out["hiring"]["reason"]
    assert events.for_company(store, CID) == []


def test_a_cut_board_read_keeps_the_newest_postings_and_never_reads_as_no_signals(store):
    old = [post(i, f"Analyst {i}", day(200 + i)) for i in range(job_boards.MAX_POSTINGS)]
    recent = [post(500 + i, f"Designer {i}", day(3)) for i in range(5)]
    found = job_boards.observe(job_boards.Lever(), "acme", "linked", old + recent)  # board order: oldest first
    titles = [o["value"]["title"] for o in found if o["attribute"] == "job_posting"]
    assert len(titles) == job_boards.MAX_POSTINGS and all(f"Designer {i}" in titles for i in range(5))
    counts = job_boards.read_counts(old + recent + [post(900, "Undated role")])
    assert counts == {"postings": 86, "recorded": 80, "undated": 1, "undated_recorded": 0}


def _read_cut(store, posts, total, undated, at=NOW):
    read(store, posts, at)
    url = job_boards.Greenhouse().public_url("acme")
    observations.touch_source(store, CID, "job_boards", CID, now=at, meta={
        "pages_read": [url], "boards": {url: {"board": "greenhouse", "postings": total, "recorded": len(posts),
                                              "undated": undated, "undated_recorded": 0}}})


def test_coverage_says_when_a_cut_read_could_hide_a_recent_posting(store):
    _read_cut(store, [post(1, "Analyst", day(30))], total=300, undated=0)  # the oldest kept is in the window
    out = lookback.snapshot(store, CID, now=NOW)
    assert out["hiring"]["state"] == "signals_found" and "newest 1 of 300" in out["hiring"]["reason"]


def test_a_cut_read_with_every_kept_posting_older_than_the_window_is_no_signals_only_if_nothing_undated_was_cut(store):
    _read_cut(store, [post(1, "Analyst", day(100))], total=300, undated=0)
    assert lookback.snapshot(store, CID, now=NOW)["hiring"]["state"] == "no_signals_found"
    _read_cut(store, [post(1, "Analyst", day(100))], total=300, undated=4)
    out = lookback.snapshot(store, CID, now=NOW)
    assert out["hiring"]["state"] == "insufficient_coverage" and "could be in the window" in out["hiring"]["reason"]


def test_board_counts_reach_the_source_row_through_fit_research(store, monkeypatch):
    from prospect import intelligence
    from prospect.scraper import Page
    from prospect.sources import job_boards as jb
    url = jb.Greenhouse().public_url("acme")
    data = {"jobs": [{"id": i, "title": f"Analyst {i}", "absolute_url": f"{url}/jobs/{i}",
                      "first_published": f"2026-12-{10 + i:02d}T00:00:00Z", "location": {"name": "X"}} for i in range(3)]}
    from prospect import config, sources
    monkeypatch.setattr(config, "JOB_BOARDS", True)
    monkeypatch.setattr(sources, "_REGISTRY", [])  # a fresh registry, with the boards, for this test only
    monkeypatch.setattr(jb, "json_fetch", lambda fetchers: (lambda u: data, None, None))
    home = Page("https://acme.com", "homepage", "Acme", "Acme. Careers at https://job-boards.greenhouse.io/acme")
    intelligence.refresh(store, "https://acme.com", name="Acme", pages=[home],
                         site={"link_texts": [[url, "Careers"]]}, fetchers=object(), now=NOW)
    meta = store.row("sources", company_id=CID, kind="job_boards")["meta"]
    assert meta["boards"][url] == {"board": "greenhouse", "postings": 3, "recorded": 3, "undated": 0, "undated_recorded": 0}
    out = lookback.snapshot(store, CID, now=NOW)
    assert out["hiring"]["state"] == "signals_found" and out["hiring"]["counts"]["events"] == 3


def test_the_2_1_evaluation_is_reproducible_offline():
    import json

    from evals import signal_eval
    got = signal_eval.run()
    saved = json.loads(signal_eval.OUT.read_text())
    for k in ("companies_looked_back", "events_total", "event_evidence_total", "second_run_new_events", "boards_at_the_cap"):
        assert got[k] == saved[k], k
    assert got["second_run_new_events"] == 0 and got["latency"]["per_batch_of_10_max_seconds"] < 20
    for seller, v in got["sellers"].items():
        assert v["states"] == saved["sellers"][seller]["states"] and v["events"] == saved["sellers"][seller]["events"]
        assert v["looked_back"] + v["excluded_low"] <= v["companies"]


def test_a_posting_whose_value_changes_keeps_its_first_seen_baseline_and_is_no_repost_or_surge(store):
    """An upgrade that adds a field to every posting supersedes each observation: the posting is not new."""
    roles = [post(i, f"Engineer {i}", day(40)) for i in range(6)]
    read(store, roles, NOW - 40 * DAY)
    read(store, roles, NOW - 20 * DAY)
    changed = [{**p, "employment": "Part-time"} for p in roles]  # the value changes: work types differ
    read(store, changed, NOW - DAY)
    assert len(store.rows("observations", attribute="job_posting")) == 12  # six superseded, six current
    out = lookback.snapshot(store, CID, now=NOW)
    found = events.for_company(store, CID)
    assert len(found) == 6 and all(e["is_baseline"] == 1 and e["facts"]["openings"] == 1 for e in found)
    assert out["hiring"]["counts"]["reposts"] == 0 and out["hiring"]["counts"]["open"] == 6
    assert out["hiring_change"]["state"] == "no_signals_found" and not store.rows("events", subtype="hiring_surge")
