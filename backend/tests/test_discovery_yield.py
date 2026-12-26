"""Discovery yield: an adaptive second search when fewer than 3 companies check out (within the
turn's discoveries, budget and time), competitors told apart from companies that use or integrate
the seller's products, the search's look-alike label only a hint, a www. fallback for sites whose
bare domain doesn't answer, the funnel logged, and links in replies kept to sites the research saw.
Evidence standards are unchanged: every company still loads and names itself on its own site.
No network, no paid calls."""

from types import SimpleNamespace

import pytest
import requests

from prospect import config, discovery, toolkit
from prospect.discovery import KIND_INSTRUCTIONS, SPARE, _Candidate, _Candidates, funnel, verify_candidate
from prospect.policy import ground_links
from prospect.research_agent import known_sites
from prospect.safety import UnsafeURLError
from prospect.scraper import PoliteFetcher
from tests.fakes import FakeResponse, FakeSession
from tests.test_discovery import SITES, RoutingClient, cand
from tests.test_research_agent import TARGET, make

SHOPS = {f"https://shop{i}.com": f"<title>Shop {i}</title><p>Shop {i} is a wealth manager for families.</p>"
         for i in range(1, 15)}


@pytest.fixture(autouse=True)
def no_delay(monkeypatch):
    monkeypatch.setattr("prospect.config.DELAY_BETWEEN_REQUESTS", 0)


class Searches(RoutingClient):
    """The fake search returns a different list each time it's called."""

    def __init__(self, *lists):
        super().__init__([])
        self.lists = list(lists)
        self.requests = []

    def parse(self, **kwargs):
        if kwargs["text_format"] is _Candidates:
            self.requests.append(kwargs["input"])
            self.candidates = self.lists.pop(0) if self.lists else []
        return super().parse(**kwargs)


def sites(pages=None):
    session = FakeSession({**SITES, **SHOPS, **(pages or {})})
    return lambda base: PoliteFetcher(base, session=session, url_check=lambda u: None)


def ready(tmp_path, *lists):
    ctx, events = make(tmp_path, said=[])
    ctx.client = Searches(*lists)
    ctx.fetcher_factory = sites()
    ctx.session["seller"] = {"company": "Seller", "website": None, "summary": "", "facts": []}
    toolkit.set_target(ctx, TARGET)
    ctx.policy.charged = "search"
    return ctx, events


def check_and_run(ctx, args):
    assert ctx.policy.check("discover_companies", args) is None
    return toolkit.discover_companies(ctx, args)


# ---------------------------------------------------------------------------
# Adaptive retry
# ---------------------------------------------------------------------------

FIRST = [cand("Acme Wealth", "acme.com"), cand("Gone", "gone.org"), cand("Wrong Name", "other.org")]
SECOND = [cand("Shop 1", "shop1.com"), cand("Shop 2", "shop2.com"), cand("Acme Wealth", "acme.com")]


def test_too_few_verified_searches_again_with_other_terms(tmp_path):
    ctx, events = ready(tmp_path, FIRST, SECOND)
    out = check_and_run(ctx, {"search_query": "advisory firms", "count": 3})
    assert [c["domain"] for c in out["found"]] == ["acme.com", "shop1.com", "shop2.com"]
    assert len(ctx.client.requests) == 2 and ctx.policy.counts["discoveries"] == 2  # the turn's second discovery
    again = ctx.client.requests[1]
    assert "This is a second search" in again and "Use different search terms" in again
    assert "Already found, don't repeat: Acme Wealth; Gone; Wrong Name" in again
    assert "1 checked out: searching again with other terms" in events
    # The rejected ones are reported with their reasons; nothing was made up to fill the list.
    reasons = {r["name"]: r["reason"] for r in out["rejected"]}
    assert reasons["Gone"].startswith("Website didn't load") and "doesn't show" in reasons["Wrong Name"]
    assert out["funnel"] == {"candidates": 5, "duplicates": 0, "competitors_excluded": 0, "verification_failed": 2,
                             "verified": 3, "spare": 0, "asked": 3, "discovery_passes": 2, "researched": 3,
                             "qualified": 3, "industries": 0, "vendors_to_function": 0,
                             "search_queries": ["advisory firms", "(second search, other terms than) advisory firms"]}
    assert out["next"] == "Reply with these results."


def test_enough_verified_means_one_search(tmp_path):
    ctx, _ = ready(tmp_path, [cand(f"Shop {i}", f"shop{i}.com") for i in range(1, 6)], SECOND)
    out = check_and_run(ctx, {"search_query": "advisory firms", "count": 5})
    assert len(out["found"]) == 5 and len(ctx.client.requests) == 1
    assert out["funnel"]["discovery_passes"] == 1 and ctx.policy.counts["discoveries"] == 1


def test_the_retry_stays_within_the_turns_budget(tmp_path):
    ctx, _ = ready(tmp_path, FIRST, SECOND)
    ctx.policy.usage["cost_usd"] = (config.AGENT_MAX_TURN_USD - config.RESERVE_FOR_REPLY_USD
                                    - config.RESERVE_PER_DISCOVERY_CALL_USD - config.RESERVE_PER_RESEARCHED_USD * 1.5)
    out = check_and_run(ctx, {"search_query": "advisory firms", "count": 3})  # enough for one, not two
    assert len(ctx.client.requests) == 1 and [c["domain"] for c in out["found"]] == ["acme.com"]
    assert out["next"].startswith("1 of the 3 asked for checked out") and "Never add companies" in out["next"]


def test_the_retry_counts_as_one_of_the_turns_discoveries(tmp_path):
    ctx, _ = ready(tmp_path, FIRST, FIRST, SECOND)
    ctx.policy.counts["discoveries"] = config.AGENT_MAX_DISCOVERIES - 1  # one left: this call uses it
    out = check_and_run(ctx, {"search_query": "advisory firms", "count": 3})
    assert len(ctx.client.requests) == 1 and out["funnel"]["discovery_passes"] == 1
    assert ctx.policy.check("discover_companies", {"search_query": "q", "count": 3}).startswith("No more discovery")


def test_no_retry_without_time_or_over_the_daily_cap(tmp_path, monkeypatch):
    ctx, _ = ready(tmp_path, FIRST, SECOND)
    monkeypatch.setattr(ctx.policy, "time_left", lambda: 30)
    assert not ctx.policy.retry_discovery()
    ctx2, _ = ready(tmp_path, FIRST, SECOND)
    ctx2.policy.spent = lambda: config.MAX_DAILY_SPEND_USD
    assert not ctx2.policy.retry_discovery()


def test_research_stays_capped_at_ten_per_turn(tmp_path):
    assert config.MAX_DISCOVERED_COMPANIES == 10 and config.AGENT_MAX_RESEARCHED == 10
    ctx, _ = ready(tmp_path, [cand(f"Shop {i}", f"shop{i}.com") for i in range(1, 13)])
    ctx.policy.counts["researched"] = 8
    out = check_and_run(ctx, {"search_query": "advisory firms", "count": None})
    assert len(out["found"]) == 2 and ctx.policy.counts["researched"] == 10  # count shrinks to what's left


def test_ten_per_segment_by_default_over_two_searches(tmp_path):
    first = [cand(f"Shop {i}", f"shop{i}.com") for i in range(1, 7)] + [cand("Gone", "gone.org")]
    second = [cand(f"Shop {i}", f"shop{i}.com") for i in range(5, 13)]  # 5 and 6 were tried already
    ctx, _ = ready(tmp_path, first, second)
    out = check_and_run(ctx, {"search_query": "advisory firms", "count": None})
    assert [c["domain"] for c in out["found"]] == [f"shop{i}.com" for i in range(1, 11)]
    assert out["funnel"]["asked"] == 10 and out["funnel"]["researched"] == 10 and out["funnel"]["discovery_passes"] == 2
    assert len({c["domain"] for c in ctx.store.get_run(ctx.session["run_id"])["companies"]}) == 10  # no duplicates
    assert ctx.policy.spent_usd() <= config.AGENT_MAX_TURN_USD and ctx.policy.held == 0


def test_the_first_results_are_in_the_table_and_researched_while_the_second_search_runs(tmp_path):
    ctx, _ = ready(tmp_path, [cand("Shop 1", "shop1.com"), cand("Shop 2", "shop2.com")],
                   [cand("Shop 3", "shop3.com")])
    seen = {}
    search = ctx.client.parse

    def parse(**kwargs):
        if kwargs["text_format"] is _Candidates and ctx.client.requests:  # the second search
            run = ctx.store.get_run(ctx.session["run_id"])
            seen["table"] = [c["domain"] for c in run["companies"]]
            seen["held"] = ctx.policy.held
        return search(**kwargs)

    ctx.client.responses = SimpleNamespace(parse=parse)
    out = check_and_run(ctx, {"search_query": "advisory firms", "count": 3})
    assert seen["table"] == ["shop1.com", "shop2.com"]                       # shown before the retry
    assert seen["held"] == pytest.approx(2 * config.RESERVE_PER_RESEARCHED_USD)  # their research under way
    assert [r["domain"] for r in out["results"]] == ["shop1.com", "shop2.com", "shop3.com"]


def test_research_under_way_holds_its_budget_from_the_retry(tmp_path, monkeypatch):
    # A pricey worst case per company: 3 companies' research held (0.12) leaves less than a retry
    # needs (0.045 + 0.04), though the turn had room for it before (0.19 less the first search).
    monkeypatch.setattr(config, "RESERVE_PER_RESEARCHED_USD", 0.04)
    first = [cand(f"Shop {i}", f"shop{i}.com") for i in range(1, 4)]
    ctx, _ = ready(tmp_path, first, [cand("Shop 9", "shop9.com")])
    out = check_and_run(ctx, {"search_query": "advisory firms", "count": 10})
    assert len(ctx.client.requests) == 1 and out["funnel"]["discovery_passes"] == 1
    assert len(out["results"]) == 3 and ctx.policy.held == 0


def test_fewer_are_researched_when_the_budget_runs_out(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "RESERVE_PER_RESEARCHED_USD", 0.04)
    ctx, _ = ready(tmp_path, [cand(f"Shop {i}", f"shop{i}.com") for i in range(1, 7)])
    # Room for the discovery and a couple of companies at a time, not all six.
    ctx.policy.usage["cost_usd"] = config.AGENT_MAX_TURN_USD - config.RESERVE_FOR_REPLY_USD - 0.115
    out = check_and_run(ctx, {"search_query": "advisory firms", "count": 6})
    assert len(out["found"]) == 6 and 0 < len(out["results"]) < 6
    assert "weren't researched" in out["not_researched"]
    assert ctx.policy.spent_usd() <= config.AGENT_MAX_TURN_USD


def test_the_second_search_never_returns_a_company_already_tried(tmp_path):
    ctx, _ = ready(tmp_path, [cand("Shop 1", "shop1.com"), cand("Gone", "gone.org")],
                   [cand("Shop 1", "https://www.shop1.com"), cand("Gone", "gone.org"), cand("Shop 2", "shop2.com")])
    out = check_and_run(ctx, {"search_query": "advisory firms", "count": 3})
    assert [c["domain"] for c in out["found"]] == ["shop1.com", "shop2.com"]
    assert out["funnel"]["candidates"] == 3  # the repeats were dropped before any website was fetched


# ---------------------------------------------------------------------------
# Competitors vs. companies that use or integrate the seller's products
# ---------------------------------------------------------------------------

def test_only_sellers_and_resellers_are_competitors():
    assert "selling or reselling such products" in KIND_INSTRUCTIONS
    assert "uses them, builds its own product on them or integrates" in KIND_INSTRUCTIONS
    assert "it may be a buyer" in KIND_INSTRUCTIONS and "When unsure, don't exclude" in KIND_INSTRUCTIONS
    assert "uses, builds on or integrates" in _Candidate.model_fields["excluded"].description


def test_the_search_is_told_integrators_are_buyers(tmp_path):
    client = Searches([])
    discovery.search_companies({"segment": "agent startups", "search_query": "q", "count": 3,
                                "exclude": "AI model providers"}, [], client, second=False)
    assert "Organisations that use or integrate them in their own products are buyers" in client.requests[0]


def test_search_flagged_candidates_are_checked_last_on_their_homepage():
    client = RoutingClient([])
    seen = []

    def parse(**kwargs):
        seen.append(kwargs["input"])
        n = kwargs["input"].count("\n[")
        items = [{"index": i, "kind": "wealth manager", "excluded": False} for i in range(n)]
        return SimpleNamespace(output=[], usage=SimpleNamespace(input_tokens=500, output_tokens=20),
                               output_parsed=discovery._Kinds.model_validate({"items": items}))

    client.responses = SimpleNamespace(parse=parse)
    flagged = {**cand("Shop 1", "shop1.com"), "excluded": True, "kind": "model provider"}
    companies, log, _ = discovery.confirm_candidates(
        [flagged, cand("Shop 2", "shop2.com"), cand("Shop 3", "shop3.com")],
        {"count": 3, "exclude": "AI model providers"}, client, sites(), url_check=lambda u: None)
    assert [c["domain"] for c in companies] == ["shop2.com", "shop3.com", "shop1.com"]  # kept: its homepage decides
    assert log[2]["search_hint"] == "The search took it for: model provider" and log[2]["result"] == "Verified"
    assert len(seen) == 1  # one batched check for all of them


# ---------------------------------------------------------------------------
# www. fallback, with security checks and robots.txt intact
# ---------------------------------------------------------------------------

class Flaky(FakeSession):
    """Some addresses don't answer at all."""

    def __init__(self, pages, down=(), robots=None):
        super().__init__(pages, robots_txt=robots)
        self.down = set(down)

    def get(self, url, timeout=None):
        if any(url.startswith(d) for d in self.down):
            self.requested.append(url)
            raise requests.ConnectionError(f"no answer from {url}")
        return super().get(url, timeout)


WWW = {"https://www.acme2.com": "<title>Acme Two</title><p>Acme Two, wealth managers.</p>"}


def fetch_with(session):
    return lambda base: PoliteFetcher(base, session=session, url_check=lambda u: None)


def test_a_bare_domain_that_doesnt_answer_falls_back_to_www():
    session = Flaky(WWW, down=["https://acme2.com"])
    company, reason = verify_candidate(cand("Acme Two", "acme2.com"), fetch_with(session), lambda u: None)
    assert reason == "Verified" and company["domain"] == "acme2.com"
    assert "https://www.acme2.com" in session.requested


def test_a_site_that_refuses_is_not_retried_on_www():
    session = Flaky({**WWW, "https://acme2.com": ""}, down=[])
    session.get = lambda url, timeout=None: (session.requested.append(url), FakeResponse(url, status_code=403))[1] \
        if not url.endswith("robots.txt") else FakeResponse(url, status_code=404)
    company, reason = verify_candidate(cand("Acme Two", "acme2.com"), fetch_with(session), lambda u: None)
    assert company is None and reason == "Website didn't load (HTTP 403)"
    assert not any("www." in u for u in session.requested)


def test_robots_txt_still_applies_to_the_fallback():
    session = Flaky(WWW, down=["https://acme2.com"], robots="User-agent: *\nDisallow: /")
    company, reason = verify_candidate(cand("Acme Two", "acme2.com"), fetch_with(session), lambda u: None)
    assert company is None and "robots.txt" in reason


def test_security_checks_apply_to_each_address():
    def check(url):
        if url == "https://acme2.com":
            raise UnsafeURLError("Domain does not exist")
        if url == "https://www.acme2.com":
            raise UnsafeURLError("Domain does not point to a public website")
        return url
    company, reason = verify_candidate(cand("Acme Two", "acme2.com"), fetch_with(Flaky(WWW)), check)
    assert company is None and reason == "Website didn't load (Domain does not point to a public website)"

    def private(url):
        raise UnsafeURLError("Domain does not point to a public website")
    session = Flaky(WWW)
    company, reason = verify_candidate(cand("Acme Two", "acme2.com"), fetch_with(session), private)
    assert company is None and session.requested == []  # a non-public address is never tried on www.


def test_the_name_must_still_be_on_the_page():
    pages = {"https://www.acme2.com": "<title>Something Else</title><p>Welcome</p>"}
    company, reason = verify_candidate(cand("Acme Two", "acme2.com"),
                                       fetch_with(Flaky(pages, down=["https://acme2.com"])), lambda u: None)
    assert company is None and reason == "The website doesn't show the organisation's name"


# ---------------------------------------------------------------------------
# The funnel, logged
# ---------------------------------------------------------------------------

def test_the_funnel_counts_each_outcome():
    log = [{"result": r} for r in ("Verified", "Verified", "Duplicate", "Already found", "This is your own company",
                                   "Excluded: model provider", "Website didn't load (HTTP 403)",
                                   "The website doesn't show the organisation's name",
                                   "x.com is a directory or social site, not the organisation's own", SPARE)]
    assert funnel(log) == {"candidates": 10, "duplicates": 3, "competitors_excluded": 1, "verification_failed": 3,
                           "verified": 2, "spare": 1}


def test_the_funnel_is_logged_with_the_turn_and_the_run(tmp_path):
    ctx, _ = ready(tmp_path, FIRST, SECOND)
    check_and_run(ctx, {"search_query": "advisory firms", "count": 3})
    logged = ctx.calls.summary()["discovery"]
    assert logged[0]["segment"] and logged[0]["candidates"] == 5 and logged[0]["qualified"] == 3
    meta = ctx.store.get_meta(f"run:{ctx.session['run_id']}")
    assert meta["funnel"][0]["verified"] == 3


# ---------------------------------------------------------------------------
# Links in replies
# ---------------------------------------------------------------------------

def test_reply_links_are_kept_only_to_sites_the_research_saw():
    known = {"acme.com", "news.example"}
    text = ("- [Acme](https://www.acme.com/about): **High**\n- [Fake](https://made-up.example/x)\n"
            "Source: https://news.example/story. Also https://invented.example/page, see [bad](javascript:alert(1)).")
    out = ground_links(text, known)
    assert "[Acme](https://www.acme.com/about)" in out and "**High**" in out
    assert "[Fake]" not in out and "- Fake" in out
    assert "https://news.example/story." in out  # sentence punctuation kept outside the address
    assert "https://invented.example" not in out and "invented.example," in out
    assert "[bad](javascript:alert(1))" in out  # never a link: the page only links http(s)


def test_known_sites_cover_the_conversations_research(tmp_path):
    ctx, _ = ready(tmp_path, FIRST, SECOND)
    ctx.session["messages"].append({"role": "user", "text": "Also look at example.org"})
    ctx.session["sources"] = ["https://news.example/list"]
    check_and_run(ctx, {"search_query": "advisory firms", "count": 3})
    sites_ = known_sites(ctx.session, ctx.store)
    assert {"acme.com", "shop1.com", "news.example", "example.org"} <= sites_
