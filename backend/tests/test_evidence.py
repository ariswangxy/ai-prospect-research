"""Evidence collection: pages chosen for the criteria, cached page by page, and a follow-up for
"Needs review" companies within the turn's budget and time. Scoring itself is unchanged.
No network, no paid calls: websites are faked and the model is the offline extractor."""

import pytest

from evals.qualification_eval import OfflineExtractor, _evidence, evaluate
from evals.qualification_fixtures import AGENTS, CASINOS, ROBOTICS, SEGMENTS
from prospect import config, toolkit
from prospect.evidence import criterion_terms, follow_up_links, page_key, rank_links
from prospect.policy import Policy
from prospect.research import Researcher, new_company
from prospect.scoring import score_company
from prospect.scraper import PoliteFetcher, page_links, scrape_company
from prospect.store import Store
from prospect.website import page_texts
from tests.fakes import FakeSession
from tests.test_research_agent import make


@pytest.fixture(autouse=True)
def no_delay(monkeypatch):
    monkeypatch.setattr("prospect.config.DELAY_BETWEEN_REQUESTS", 0)


def _prospect(segment, domain):
    return next(p for p in segment["prospects"] if p["domain"] == domain)


def _links(site, home):
    return page_links(site[home], home)


def _researcher(store, segment, session=None):
    pages = {}
    for p in segment["prospects"]:
        pages.update(p["site"])
    session = session or FakeSession(pages)
    no_check = lambda url: None  # noqa: E731
    return Researcher(store, scrape=lambda url, **kw: scrape_company(url, session=session, url_check=no_check, **kw),
                      fetcher_factory=lambda origin: PoliteFetcher(origin, session=session, url_check=no_check)), session


def _research(store, segment, domain, follow_up=None, session=None, extractor=None):
    researcher, session = _researcher(store, segment, session)
    extractor = extractor or OfflineExtractor(_evidence(segment))
    p = _prospect(segment, domain)
    company = new_company(p.get("url") or f"https://{domain}")
    run_id = store.create_run("p", segment["icp"], [company], source="live")
    researcher._research_one(run_id, company, segment["icp"], extractor, follow_up=follow_up)
    return store.get_run(run_id)["companies"][0], extractor, session


# ---------------------------------------------------------------------------
# Choosing pages for the criteria
# ---------------------------------------------------------------------------

def test_pages_are_chosen_for_the_criteria_not_by_fixed_keywords():
    # Artly AI's homepage has none of the old about / services / team links, so research used to
    # read the homepage alone. Its Robot School page is where natural-language control is described.
    artly = _prospect(ROBOTICS, "artly.ai")
    links = _links(artly["site"], artly["url"])
    picked = [url for url, _, _ in rank_links(links, ROBOTICS["icp"].criteria, 3)]
    assert picked[0] == "https://www.artly.ai/robot-school"
    assert "https://www.artly.ai/research" in picked
    assert not any(p.endswith(("contact-us", "customizations", "blogs")) for p in picked)


def test_a_casino_gets_its_bars_and_shows_pages_not_its_meetings_page():
    # The old "team" keyword list matched "meet", so a casino's Meetings page was read as its team.
    mesa = _prospect(CASINOS, "silvermesa.example")
    picked = [url.rsplit("/", 1)[1] for url, _, _ in
              rank_links(_links(mesa["site"], "https://silvermesa.example"), CASINOS["icp"].criteria, 3)]
    assert set(picked) == {"dining", "entertainment", "hotel"}


def test_picks_spread_over_criteria_and_sections():
    links = [[f"https://acme.com/solutions/{x}", x] for x in ("banking", "retail", "telecom")]
    links += [["https://acme.com/pricing", "Pricing"], ["https://acme.com/docs", "API docs"]]
    picked = [u for u, _, _ in rank_links(links, AGENTS["icp"].criteria, 3)]
    assert sum("/solutions/" in u for u in picked) == 1  # not three variants of one section
    assert {"https://acme.com/pricing", "https://acme.com/docs"} <= set(picked)


def test_low_value_pages_come_last_and_a_small_site_still_gets_its_pages():
    links = [["https://acme.com/careers", "Careers"], ["https://acme.com/contact", "Contact"],
             ["https://acme.com/blog/2024/our-new-office", "Our new office"], ["https://acme.com/hardware", "Hardware"]]
    picked = [u for u, _, _ in rank_links(links, ROBOTICS["icp"].criteria, 3)]
    assert picked == ["https://acme.com/hardware"]  # careers, contact and old posts aren't worth a read


def test_criterion_terms_skip_filler_and_words_every_criterion_shares():
    terms = criterion_terms(CASINOS["icp"].criteria)
    bars = terms["several_bars_and_lounges"][1]
    assert {"bar", "lounge", "cockta", "dining"} <= bars
    assert not bars & {"page", "list", "the", "or"}
    assert "show" in terms["live_entertainment_venue"][1]  # "shows" is a venue's word, not filler


def test_the_owners_docs_subdomain_is_a_candidate_but_other_sites_are_not():
    html = ('<a href="https://docs.acme.com/api">API</a><a href="https://acme.github.io">Fork</a>'
            '<a href="https://app.acme.com/login">Log in</a><a href="https://other.com/docs">Docs</a>'
            '<a href="/pricing">Pricing</a><a href="/privacy">Privacy</a>')
    urls = [u for u, _ in page_links(html, "https://acme.com")]
    assert urls == ["https://docs.acme.com/api", "https://acme.com/pricing"]


def test_the_docs_subdomain_is_read_with_its_own_robots_rules():
    lumen = _prospect(AGENTS, "lumenagents.example")

    class Blocking(FakeSession):
        def get(self, url, timeout=None):
            if url == "https://docs.lumenagents.example/robots.txt":
                self.requested.append(url)
                from tests.fakes import FakeResponse
                return FakeResponse(url, "User-agent: *\nDisallow: /", content_type="text/plain")
            return super().get(url, timeout)

    from prospect.evidence import pick_pages
    for session, read in ((FakeSession(lumen["site"]), True), (Blocking(lumen["site"]), False)):
        result = scrape_company("https://lumenagents.example", session=session, url_check=lambda u: None,
                                pick=pick_pages(AGENTS["icp"].criteria))
        assert ("https://docs.lumenagents.example" in [p.url for p in result.pages]) is read


def test_without_a_pick_the_scraper_reads_the_same_pages_as_before():
    lumen = _prospect(AGENTS, "lumenagents.example")
    result = scrape_company("https://lumenagents.example", session=FakeSession(lumen["site"]), url_check=lambda u: None)
    assert [p.kind for p in result.pages] == ["homepage", "about", "team"]  # the agent's read_website is unchanged
    assert result.link_texts and result.link_texts[0] == ["https://lumenagents.example/about", "About"]


# ---------------------------------------------------------------------------
# Page-level cache
# ---------------------------------------------------------------------------

def test_pages_are_cached_one_by_one_and_shared_between_segments(tmp_path):
    store = Store(tmp_path / "c.db")
    first, _, session = _research(store, CASINOS, "harborcrown.example")
    fetched = len(session.requested)
    assert first["status"] == "done"
    for p in first["pages"][1:]:
        assert store.get_scrape(page_key(p["url"]))["pages"][0]["url"] == p["url"]
        assert page_texts(p["url"], store)  # the agent's quote checks see research's pages too

    # Another segment's criteria for the same site: the homepage and pages already read come from
    # the cache, and only pages not read yet are fetched.
    other = {**CASINOS, "criteria": CASINOS["criteria"][2:],
             "icp": CASINOS["icp"].model_copy(update={"criteria": CASINOS["icp"].criteria[2:]})}
    second, _, _ = _research(store, other, "harborcrown.example", session=session)
    new = session.requested[fetched:]
    assert "https://harborcrown.example" not in new
    assert all(u not in new for u in (p["url"] for p in first["pages"]))
    assert {p["url"] for p in second["pages"]} - {p["url"] for p in first["pages"]} == {
        u for u in new if not u.endswith("robots.txt")}


def test_a_retry_reads_the_pages_again(tmp_path):
    store = Store(tmp_path / "c.db")
    researcher, session = _researcher(store, CASINOS)
    company = new_company("https://silvermesa.example")
    run_id = store.create_run("p", CASINOS["icp"], [company], source="live")
    extractor = OfflineExtractor(_evidence(CASINOS))
    researcher._research_one(run_id, company, CASINOS["icp"], extractor)
    before = len(session.requested)
    researcher._research_one(run_id, company, CASINOS["icp"], extractor, fresh=True)
    assert "https://silvermesa.example" in session.requested[before:]


# ---------------------------------------------------------------------------
# Follow-up research
# ---------------------------------------------------------------------------

def test_a_needs_review_company_gets_a_follow_up_on_its_unknown_criteria(tmp_path):
    # Quill's usage pricing is on its 4th-best page: the first pass leaves it unknown and the
    # company "Needs review"; the follow-up reads that page for that criterion only.
    company, extractor, _ = _research(Store(tmp_path / "f.db"), AGENTS, "quillagents.example", follow_up=lambda: True)
    assert [c["format"] for c in extractor.calls] == ["CompanyResearch", "FollowUpResearch"]
    assert extractor.calls[1]["criteria"] == ["usage_based_ai_pricing"]
    assert extractor.calls[1]["pages"] == ["https://quillagents.example/enterprise"]
    assert company["follow_up"]["resolved"] == ["usage_based_ai_pricing"]
    assert company["answers"]["usage_based_ai_pricing"]["note"].startswith("Found on a page read in a follow-up")
    assert score_company(company, AGENTS["icp"])["fit"] == "High"
    assert company["pages"][-1]["url"] == "https://quillagents.example/enterprise"  # listed with its sources


def test_no_follow_up_without_the_budget_or_a_page_worth_reading(tmp_path):
    refused, extractor, _ = _research(Store(tmp_path / "a.db"), AGENTS, "quillagents.example", follow_up=lambda: False)
    assert [c["format"] for c in extractor.calls] == ["CompanyResearch"]
    assert refused["follow_up"]["skipped"] == "Not enough budget or time left this turn"
    assert score_company(refused, AGENTS["icp"])["fit"] == "Needs review"  # stays honest

    asked = []
    nothing, extractor, _ = _research(Store(tmp_path / "b.db"), CASINOS, "pinehollow.example",
                                      follow_up=lambda: asked.append(1) or True)
    assert nothing["follow_up"]["skipped"].startswith("No unread page") and not asked  # no budget taken
    assert len(extractor.calls) == 1

    settled, extractor, _ = _research(Store(tmp_path / "c.db"), AGENTS, "lumenagents.example", follow_up=lambda: True)
    assert settled["follow_up"] is None and len(extractor.calls) == 1  # a settled fit needs no second look


def test_a_follow_up_never_overturns_an_answer_and_its_quotes_are_checked(tmp_path):
    class Contrary(OfflineExtractor):
        """Its follow-up answers every criterion, two of them with quotes not on the pages."""

        def _parse(self, model, instructions, input, text_format, **kw):
            response = super()._parse(model, instructions, input, text_format, **kw)
            if text_format.__name__ == "FollowUpResearch":
                from prospect.enrichment import CriterionAnswer, Evidence
                response.output_parsed.answers += [
                    CriterionAnswer(criterion_id="builds_llm_powered_agents", status="rejected",
                                    evidence=Evidence(quote="Enterprise plans", source_url="https://quillagents.example/enterprise")),
                    CriterionAnswer(criterion_id="multilingual_support", status="confirmed",
                                    evidence=Evidence(quote="Speaks 90 languages", source_url="https://quillagents.example/enterprise"))]
            return response

    company, _, _ = _research(Store(tmp_path / "o.db"), AGENTS, "quillagents.example", follow_up=lambda: True,
                              extractor=Contrary(_evidence(AGENTS)))
    answers = company["answers"]
    assert answers["builds_llm_powered_agents"]["status"] == "confirmed"  # the first pass's answer stands
    assert answers["multilingual_support"]["status"] == "rejected"        # not asked again, and its quote is made up
    assert company["follow_up"]["resolved"] == ["usage_based_ai_pricing"]


def test_follow_up_links_need_a_real_match_to_an_unknown_criterion():
    site = {"link_texts": [["https://acme.com/about", "About"], ["https://acme.com/blog", "Blog"],
                           ["https://acme.com/plans", "Usage plans"]]}
    criteria = [c for c in AGENTS["icp"].criteria if c.id == "usage_based_ai_pricing"]
    assert [u for u, _, _ in follow_up_links(site, criteria, read=[])] == ["https://acme.com/plans"]
    assert follow_up_links(site, criteria, read=["https://acme.com/plans"]) == []


# ---------------------------------------------------------------------------
# Budget and time: finding and researching companies come first
# ---------------------------------------------------------------------------

def _policy(tmp_path, spent=0.0):
    store = Store(tmp_path / "p.db")
    policy = Policy(store, {"messages": []}, spent=lambda: 0.0)
    policy.usage["cost_usd"] = spent
    return policy


def test_a_follow_up_takes_its_reserve_only_from_what_the_turn_can_spare(tmp_path):
    room = config.AGENT_MAX_TURN_USD - config.RESERVE_FOR_REPLY_USD
    policy = _policy(tmp_path, spent=room - config.RESERVE_PER_FOLLOW_UP_USD * 1.5)
    assert policy.take_follow_up() is True
    assert policy.held == pytest.approx(config.RESERVE_PER_FOLLOW_UP_USD)
    assert policy.take_follow_up() is False  # the second would go over the turn's budget

    policy = _policy(tmp_path, spent=room - config.RESERVE_PER_RESEARCHED_USD * 2)
    assert policy.take_follow_up(waiting=2) is False  # two companies still to research come first
    assert policy.take_follow_up(waiting=0) is True

    policy = _policy(tmp_path, spent=room - config.RESERVE_PER_DISCOVERY_CALL_USD)
    policy.searching = 1
    assert policy.take_follow_up() is False  # a search under way keeps its share
    policy.searching = 0
    assert policy.take_follow_up() is True


def test_no_follow_up_near_the_time_limit_or_over_the_daily_cap(tmp_path, monkeypatch):
    policy = _policy(tmp_path)
    policy.started -= config.AGENT_TURN_SECONDS - config.FOLLOW_UP_SECONDS + 1
    assert policy.take_follow_up() is False
    store = Store(tmp_path / "d.db")
    capped = Policy(store, {"messages": []}, spent=lambda: config.MAX_DAILY_SPEND_USD)
    assert capped.take_follow_up() is False


def test_the_agents_research_holds_and_releases_follow_up_budget(tmp_path):
    ctx, events = make(tmp_path)
    ctx.researcher, _ = _researcher(ctx.store, AGENTS)
    ctx.client = OfflineExtractor(_evidence(AGENTS))
    icp = AGENTS["icp"]
    ctx.session["icp"], ctx.session["target"] = icp.model_dump(), {"segment": icp.summary}
    run_id = toolkit._run(ctx)
    ctx.store.add_companies(run_id, [new_company(f"https://{d}") for d in ("quillagents.example", "lumenagents.example")])
    queued, held = toolkit._queue_research(ctx, run_id)
    seen = {}
    take = ctx.policy.take_follow_up

    def spy(waiting=0):
        ok = take(waiting)
        seen["held"] = ctx.policy.held
        return ok
    ctx.policy.take_follow_up = spy
    out = toolkit._run_research(ctx, run_id, icp, queued, held)
    assert seen["held"] == pytest.approx(held + config.RESERVE_PER_FOLLOW_UP_USD)  # held while it ran
    assert ctx.policy.held == 0  # all released once the real cost is recorded
    assert ctx.policy.counts["follow_ups"] == 1
    assert "Following up on missing evidence" in events
    assert {r["domain"]: r["fit"] for r in out["results"]} == {"quillagents.example": "High",
                                                               "lumenagents.example": "High"}
    assert ctx.policy.usage["calls"] == 3  # two first passes and one follow-up, all counted


# ---------------------------------------------------------------------------
# Before and after, on the StepFun and Artly AI fixtures
# ---------------------------------------------------------------------------

def test_every_fixture_evidence_sentence_is_on_its_site():
    for segment in SEGMENTS:
        for p in segment["prospects"]:
            text = " ".join(p["site"].values()).lower()
            for key, (status, sentence) in p["evidence"].items():
                assert sentence.lower() in text, (p["domain"], key)


def test_evidence_collection_finds_more_without_changing_scoring(monkeypatch):
    result = evaluate()
    before, after = result["before"]["overall"], result["after"]["overall"]
    assert after["coverage_mean"] >= before["coverage_mean"] + 40
    assert after["needs_review_pct"] <= before["needs_review_pct"] - 50
    assert after["agreement_pct"] >= before["agreement_pct"] + 50
    assert after["tied_pct"] < before["tied_pct"]
    assert after["est_cost_usd"] <= before["est_cost_usd"] * 1.5  # a few follow-ups, not a second pass each
    rows = {r["domain"]: r for r in result["after"]["rows"]}
    assert rows["artly.ai"]["fit"] == "High" and rows["harborcrown.example"]["fit"] == "High"
    # What evidence alone can't fix: without required criteria a rejected must-have scores
    # Medium, and a hard-to-find page stays "Needs review" rather than a guess. With them
    # (evals/scoring_eval.py, tests/test_qualification_scoring.py) Forgebots is Low.
    assert rows["forgebots.example"]["fit"] == "Medium" and rows["bayview.example"]["fit"] == "Needs review"


def test_a_broken_or_repeated_page_gives_its_place_to_the_next_best():
    from prospect.evidence import pick_pages
    lumen = _prospect(AGENTS, "lumenagents.example")
    site = {u: h for u, h in lumen["site"].items() if not u.endswith("/pricing")}  # its pricing page is gone
    result = scrape_company("https://lumenagents.example", session=FakeSession(site), url_check=lambda u: None,
                            pick=pick_pages(AGENTS["icp"].criteria))
    urls = [p.url for p in result.pages]
    assert len(urls) == config.MAX_PAGES and len(set(urls)) == len(urls)
    assert "https://lumenagents.example/pricing" not in urls


def test_follow_up_can_be_turned_off(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "FOLLOW_UP_PAGES", 0)
    asked = []
    company, extractor, _ = _research(Store(tmp_path / "z.db"), AGENTS, "quillagents.example",
                                      follow_up=lambda: asked.append(1) or True)
    assert company["follow_up"] is None and not asked and len(extractor.calls) == 1
