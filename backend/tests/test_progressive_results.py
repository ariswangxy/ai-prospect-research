"""Progressive results: latency milestones from the message, segments and criteria streamed as
soon as they're set, up to 10 companies researched at once, preliminary scores while a follow-up
looks for more evidence, slow websites that hold only themselves, and the verification's homepage
and robots.txt reused by research. Evidence standards, budgets and robots.txt are unchanged.
No network, no paid calls."""

import threading
import time

import pytest

from evals.qualification_eval import OfflineExtractor, _evidence
from evals.qualification_fixtures import AGENTS
from prospect import config, state, toolkit
from prospect.discovery import SPARE, confirm_candidates
from prospect.icp import ICP, criteria_hash
from prospect.evidence import verified_key
from prospect.research import EXTRACTION_VERSION, Researcher, expire_unfinished, new_company, run_view
from prospect.scoring import score_company
from prospect.scraper import PoliteFetcher, ScrapeResult, scrape_company
from prospect.store import Store
from prospect.telemetry import CallLog
from tests.fakes import FakeSession
from tests.helpers import PAGES, fake_scrape
from tests.test_discovery import SITES, cand
from tests.test_discovery_yield import FIRST, SECOND, ready
from tests.test_evidence import _prospect, _researcher
from tests.test_research_agent import TARGET, events, http, make, public  # noqa: F401  (public: a fixture)

NO_CHECK = lambda url: None  # noqa: E731


@pytest.fixture(autouse=True)
def no_delay(monkeypatch):
    monkeypatch.setattr("prospect.config.DELAY_BETWEEN_REQUESTS", 0)


def searching(ctx):
    ctx.session["seller"] = {"company": "Seller", "website": None, "summary": "", "facts": []}
    toolkit.set_target(ctx, TARGET)
    ctx.policy.charged = "search"  # a paid tool was approved: the turn's full budget applies


# ---------------------------------------------------------------------------
# 0. Milestones
# ---------------------------------------------------------------------------

def test_milestones_count_from_the_message_and_add_first_and_all():
    now = [100.0]
    log = CallLog(clock=lambda: now[0], started=99.0)  # the message arrived a second before
    now[0] = 101
    log.mark("criteria_ready")
    now[0] = 102
    log.mark("criteria_ready")  # the first time is kept
    log.company("a.com", "visible")
    log.company("b.com", "visible")
    now[0] = 103
    log.company("a.com", "scraping")
    log.company("b.com", "scraping")
    now[0] = 105
    log.company("a.com", "scored")
    log.company("a.com", "refining")
    now[0] = 106
    log.company("b.com", "scored")
    log.company("b.com", "final")
    now[0] = 109
    log.company("a.com", "final")
    m = log.milestones()["milestones"]
    assert m == {"criteria_ready": 2.0, "first_company_visible": 3.0, "first_scored": 6.0, "all_scored": 7.0,
                 "first_final": 7.0, "all_done": 10.0, "companies_researched": 2, "refined": 1}
    assert log.summary()["milestones"] == m and log.summary()["companies"]["a.com"]["refining"] == 6.0


def test_a_discovery_turn_records_its_milestones_in_order(tmp_path):
    ctx, _ = make(tmp_path, candidates=[cand("Acme Wealth", "acme.com")])
    searching(ctx)
    toolkit.discover_companies(ctx, {"search_query": "advisory firms", "count": 1})
    m = ctx.calls.milestones()["milestones"]
    order = ["criteria_ready", "search_started", "candidates_found", "first_company_visible", "research_started",
             "first_scored", "all_scored", "all_done"]
    assert all(k in m for k in order), m
    assert [m[k] for k in order] == sorted(m[k] for k in order)
    assert list(ctx.calls.companies["acme.com"]) == ["visible", "scraping", "extracting", "scored", "final"]


# ---------------------------------------------------------------------------
# 3. Segments and criteria streamed as soon as they're set
# ---------------------------------------------------------------------------

def test_set_target_and_save_seller_publish_the_state_at_once(tmp_path):
    ctx, _ = make(tmp_path)
    shown = []
    ctx.publish = lambda: shown.append(dict(ctx.session))
    searching(ctx)
    assert len(shown) == 1 and [c["label"] for c in shown[0]["icp"]["criteria"]][0] == "Financial advisory firm"


def test_the_chat_stream_sends_the_criteria_before_the_reply(public, monkeypatch):  # noqa: F811
    import api

    def fake_turn(session, message, ctx):
        state.add_message(session, "user", message)
        session["seller"] = {"company": "Seller", "website": None, "summary": "", "facts": []}
        toolkit.set_target(ctx, TARGET)
        time.sleep(0.05)  # the stream sends what's queued while the turn goes on
        state.add_message(session, "assistant", "done")
        return "done"

    monkeypatch.setattr(api, "run_turn", fake_turn)
    out = events(http.post("/api/chat", json={"message": "find wealth managers"}, headers=public()))
    kinds = [e["type"] for e in out]
    first_state = kinds.index("state")
    assert first_state < kinds.index("message")
    assert out[first_state]["target"]["segment"] == TARGET["segment"]
    assert [c["label"] for c in out[first_state]["icp"]["criteria"]][1] == "Independent firm"
    m = out[-1]["milestones"]
    assert out[-1]["type"] == "done" and m["first_progress"] <= m["criteria_ready"] < out[-1]["seconds"] + 0.1


# ---------------------------------------------------------------------------
# 1. Up to 10 companies at once, bounded
# ---------------------------------------------------------------------------

class Overlap:
    """A fake scrape that takes a while and counts how many run at once."""

    def __init__(self, seconds=0.2, slow=()):
        self.seconds, self.slow, self.now, self.most = seconds, slow, 0, 0
        self.lock = threading.Lock()

    def __call__(self, url, **_):
        with self.lock:
            self.now += 1
            self.most = max(self.most, self.now)
        time.sleep(self.seconds * (4 if any(s in url for s in self.slow) else 1))
        with self.lock:
            self.now -= 1
        return fake_scrape(url)


def _ten(tmp_path, scrape):
    ctx, _ = make(tmp_path)
    searching(ctx)
    ctx.researcher = Researcher(ctx.store, scrape=scrape)
    run_id = toolkit._run(ctx)
    ctx.store.add_companies(run_id, [new_company(f"https://firm{i}.com") for i in range(10)])
    queued, held = toolkit._queue_research(ctx, run_id)
    return ctx, run_id, queued, held


def test_ten_companies_are_researched_at_once(tmp_path):
    scrape = Overlap()
    ctx, run_id, queued, held = _ten(tmp_path, scrape)
    assert len(queued) == 10  # the turn's budget covers them, as before
    started = time.monotonic()
    out = toolkit._run_research(ctx, run_id, ICP.model_validate(ctx.session["icp"]), queued, held)
    assert scrape.most == 10 and time.monotonic() - started < 3 * scrape.seconds
    assert len(out["results"]) == 10 and ctx.policy.held == 0


def test_research_concurrency_is_bounded(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "PARALLEL_RESEARCH", 3)
    scrape = Overlap(seconds=0.05)
    ctx, run_id, queued, held = _ten(tmp_path, scrape)
    toolkit._run_research(ctx, run_id, ICP.model_validate(ctx.session["icp"]), queued, held)
    assert scrape.most == 3


def test_a_slow_site_in_the_first_search_doesnt_hold_the_retrys_companies(tmp_path):
    ctx, _ = ready(tmp_path, FIRST, SECOND)
    ctx.researcher = Researcher(ctx.store, scrape=Overlap(seconds=0.15, slow=("acme",)))
    out = toolkit.discover_companies(ctx, {"search_query": "advisory firms", "count": 3})
    assert sorted(c["domain"] for c in out["found"]) == ["acme.com", "shop1.com", "shop2.com"]
    stages = ctx.calls.companies
    assert stages["shop1.com"]["final"] < stages["acme.com"]["final"]  # started without waiting for acme
    assert ctx.policy.counts["researched"] == 3 and len(out["results"]) == 3  # each researched once
    assert ctx.store.get_run(ctx.session["run_id"])["state"] == "done" and ctx.policy.held == pytest.approx(0)


# ---------------------------------------------------------------------------
# 2. Preliminary scores while a follow-up runs
# ---------------------------------------------------------------------------

def test_the_first_score_shows_while_the_follow_up_looks_for_more(tmp_path):
    store = Store(tmp_path / "p.db")
    researcher, session = _researcher(store, AGENTS)
    p = _prospect(AGENTS, "quillagents.example")
    company = new_company(f"https://{p['domain']}")
    run_id = store.create_run("p", AGENTS["icp"], [company], source="live")
    during = {}
    get = session.get

    def watching(url, timeout=None):
        if url.endswith("/enterprise"):  # the follow-up's page: what does the table show meanwhile?
            during.update(store.get_run(run_id)["companies"][0])
        return get(url, timeout)
    session.get = watching
    stages = []
    researcher._research_one(run_id, company, AGENTS["icp"], OfflineExtractor(_evidence(AGENTS)),
                             follow_up=lambda: True, on_stage=lambda d, s: stages.append(s))
    assert during["status"] == "done" and during["refining"] is True
    assert score_company(during, AGENTS["icp"])["fit"] == "Needs review"  # preliminary, scored as it stood
    final = store.get_run(run_id)["companies"][0]
    assert final["refining"] is False and score_company(final, AGENTS["icp"])["fit"] == "High"
    assert list(dict.fromkeys(stages)) == ["scraping", "extracting", "scored", "refining", "final"]
    cached = store.get_research(p["domain"], criteria_hash(AGENTS["icp"]) + EXTRACTION_VERSION)
    assert cached["follow_up"]["resolved"] == ["usage_based_ai_pricing"]  # only the final answers are cached
    assert run_view(store.get_run(run_id), store)["companies"][0]["refining"] is False


def test_no_preliminary_score_when_no_follow_up_runs(tmp_path):
    store = Store(tmp_path / "n.db")
    researcher, _ = _researcher(store, AGENTS)
    company = new_company("https://quillagents.example")
    run_id = store.create_run("p", AGENTS["icp"], [company], source="live")
    stages = []
    researcher._research_one(run_id, company, AGENTS["icp"], OfflineExtractor(_evidence(AGENTS)),
                             follow_up=lambda: False, on_stage=lambda d, s: stages.append(s))
    assert "refining" not in stages and store.get_run(run_id)["companies"][0]["refining"] is False


def test_a_cut_off_follow_up_keeps_the_preliminary_score(tmp_path):
    store = Store(tmp_path / "e.db")
    c = {**new_company("https://acme.com"), "status": "done", "refining": True, "answers": {}}
    run_id = store.create_run("p", AGENTS["icp"], [c], source="agent")
    store.set_run_state(run_id, "running")
    store.put_meta(f"run:{run_id}", {"active_since": 1, "steps": [], "finished_at": None})
    run = expire_unfinished(store.get_run(run_id), store, now=time.time() + 10_000)
    saved = store.get_run(run_id)["companies"][0]
    assert run["companies"][0]["refining"] is False and saved["refining"] is False and saved["status"] == "done"


# ---------------------------------------------------------------------------
# 5. Slow candidate websites don't hold the others
# ---------------------------------------------------------------------------

class SlowSite(FakeSession):
    def get(self, url, timeout=None):
        if "slowpoke" in url and not url.endswith("robots.txt"):
            time.sleep(0.8)
        return super().get(url, timeout)


NAMED = {f"https://{n.lower()}.org": f"<title>{n} Labs</title><p>{n} Labs advises families.</p>"
         for n in ("Slowpoke", "Alpha", "Bravo", "Charlie")}


def _check(candidates, count):
    session = SlowSite(NAMED)
    return confirm_candidates(candidates, {"count": count, "segment": "advisers"}, client=None,
                              fetcher_factory=lambda b: PoliteFetcher(b, session=session, url_check=NO_CHECK),
                              url_check=NO_CHECK, wave_seconds=0.2)


def test_a_slow_candidate_doesnt_hold_its_wave():
    started = time.monotonic()
    companies, log, _ = _check([cand(f"{n} Labs", f"{n.lower()}.org") for n in ("Slowpoke", "Alpha", "Bravo")], 2)
    assert time.monotonic() - started < 0.6
    assert [c["domain"] for c in companies] == ["alpha.org", "bravo.org"]
    assert {e["name"]: e["result"] for e in log}["Slowpoke Labs"] == SPARE  # not needed: enough checked out


def test_a_slow_candidate_is_still_decided_when_it_is_needed():
    companies, log, _ = _check([cand(f"{n} Labs", f"{n.lower()}.org") for n in ("Slowpoke", "Alpha", "Bravo")], 3)
    assert [c["domain"] for c in companies] == ["alpha.org", "bravo.org", "slowpoke.org"]
    assert [e["result"] for e in log] == ["Verified"] * 3


# ---------------------------------------------------------------------------
# 6. The verification's homepage and robots.txt, reused
# ---------------------------------------------------------------------------

def test_research_starts_from_the_homepage_verification_read(tmp_path):
    ctx, _ = make(tmp_path, candidates=[cand("Acme Wealth", "acme.com")])
    session = FakeSession(SITES, robots_txt="User-agent: *\nAllow: /")
    ctx.fetcher_factory = lambda base: PoliteFetcher(base, session=session, url_check=NO_CHECK)
    ctx.researcher = Researcher(ctx.store, fetcher_factory=ctx.fetcher_factory,
                                scrape=lambda url, **kw: scrape_company(url, session=session, url_check=NO_CHECK, **kw))
    searching(ctx)
    out = toolkit.discover_companies(ctx, {"search_query": "advisory firms", "count": 1})
    assert out["results"][0]["domain"] == "acme.com"
    assert session.requested.count("https://acme.com") == 1  # verified once, never fetched again
    assert session.requested.count("https://acme.com/robots.txt") == 1
    row = ctx.store.get_run(ctx.session["run_id"])["companies"][0]
    assert "homepage" not in row and row["pages"][0]["url"] == "https://acme.com" and len(row["pages"]) > 1
    assert ctx.store.get_scrape(verified_key("acme.com"))["pages"][0]["url"] == "https://acme.com"
    assert ctx.store.get_scrape("acme.com")["link_texts"]  # the usual site record, for later reads


def test_a_retry_reads_the_homepage_again(tmp_path):
    store = Store(tmp_path / "r.db")
    store.put_scrape(verified_key("acme.com"), {"favicon": None, "links": [], "hosts": [], "link_texts": [],
                                                "pages": [{"url": "https://acme.com", "kind": "homepage",
                                                           "title": "Old", "text": "Old text"}]})
    seen = []
    researcher = Researcher(store, scrape=lambda url, **kw: seen.append(kw) or ScrapeResult(url, pages=PAGES))
    company = new_company("https://acme.com")
    run_id = store.create_run("p", AGENTS["icp"], [company], source="live")
    researcher._research_one(run_id, company, AGENTS["icp"], OfflineExtractor({}))
    assert seen[0]["home"]["pages"][0]["title"] == "Old"  # research starts from it
    researcher._research_one(run_id, company, AGENTS["icp"], OfflineExtractor({}), fresh=True)
    assert "home" not in seen[1]  # a retry (fresh) reads everything again


def test_fetchers_of_one_site_share_its_robots_txt_and_its_delay(monkeypatch):
    monkeypatch.setattr(config, "DELAY_BETWEEN_REQUESTS", 0.2)
    session = FakeSession({"https://x.com/a": "a", "https://x.com/b": "b"}, robots_txt="User-agent: *\nAllow: /")
    first = PoliteFetcher("https://x.com", session=session, url_check=NO_CHECK)
    second = PoliteFetcher("https://x.com", session=session, url_check=NO_CHECK)
    assert session.requested.count("https://x.com/robots.txt") == 1
    started = time.time()
    first.get("https://x.com/a")
    second.get("https://x.com/b")
    assert time.time() - started >= 0.19  # the delay holds across fetchers

    monkeypatch.setattr(config, "ROBOTS_CACHE_SECONDS", 0)
    PoliteFetcher("https://x.com", session=session, url_check=NO_CHECK)
    assert session.requested.count("https://x.com/robots.txt") == 2  # read again once it's old


def test_a_cached_robots_txt_still_refuses(monkeypatch):
    session = FakeSession({"https://y.com/private": "p"}, robots_txt="User-agent: *\nDisallow: /private")
    PoliteFetcher("https://y.com", session=session, url_check=NO_CHECK)
    with pytest.raises(PermissionError):
        PoliteFetcher("https://y.com", session=session, url_check=NO_CHECK).get("https://y.com/private")
    assert session.requested.count("https://y.com/robots.txt") == 1
