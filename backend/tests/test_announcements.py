"""PR 2.2, newsroom and announcements (docs/phase2/PHASE2_PLAN.md): the first-party newsroom and feed
reader, the announcement rules (type, owner, publication and event dates, verified or not), the
events and the signal states. No network: fixtures and fake fetchers."""

import os

import pytest

from prospect import observations
from prospect.scraper import Page
from prospect.signals import announcements as A
from prospect.signals import events, lookback, news, titles, view
from prospect.sources import newsroom
from prospect.store import TABLES, Store

PG_URL = os.environ.get("TEST_DATABASE_URL")
NOW = 1_798_502_400.0  # 2026-12-29T00:00:00Z
CID = "acme.com"
NAMES = A.names_of("Acme Inc.", CID)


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


def item(title, published="2026-12-01", **kw):
    return {"title": title, "published": published, "url": f"https://acme.com/news/{abs(hash(title))}", **kw}


def c(title, **kw):
    return A.classify(item(title, **kw), NAMES)


# --- titles (refinement 1) -------------------------------------------------------------------------------
@pytest.mark.parametrize("title,level", [
    ("Chief Financial Officer", "executive"), ("VP of Sales", "executive"), ("President and COO", "executive"),
    ("Chairman and CEO", "executive"), ("Head of Operations", "management"), ("Director of Sales", "management"),
    ("Director, Field Engineering", "management"), ("Board of Directors", "board"),
    ("Account Director", "individual_contributor"), ("Key Account Director, Japan", "individual_contributor"),
    ("Strategic Account Director", "individual_contributor"), ("Area Sales Director", "individual_contributor"),
    ("Client Director", "individual_contributor"), ("Executive Assistant to the CEO", "individual_contributor"),
    ("Senior Account Executive", "individual_contributor"), ("Team Lead", "individual_contributor"),
])
def test_executive_and_management_titles_are_told_from_individual_contributor_titles(title, level):
    assert titles.level(title) == level


def test_an_account_director_posting_is_a_role_not_leadership():
    assert titles.seniority("Account Director") == "IC" and titles.seniority("Director of Accounts") == "Head or Director"


# --- types and appointments (refinement 2) --------------------------------------------------------------
def test_appointments_openings_and_hiring_plans_are_three_different_things():
    appointed = c("Acme Appoints Jane Doe as Chief Financial Officer")
    assert (appointed["type"], appointed["status"], appointed["person"], appointed["level"]) == \
        ("leadership", "verified", "Jane Doe", "executive")
    opening = c("Acme Is Hiring a VP of Marketing")
    assert (opening["type"], opening["subtype"], opening["status"]) == ("hiring", "job_opening", "unverified")
    plan = c("Acme to Hire 200 Workers in Ohio")
    assert (plan["type"], plan["subtype"], plan["status"], plan["count"]) == ("hiring", "hiring_plan", "verified", "200")
    ic = c("Acme Welcomes John Smith as Account Director")
    assert ic["status"] == "unverified" and "not an executive, management or board role" in ic["reason"]
    unnamed = c("Acme Names New CEO")
    assert unnamed["status"] == "unverified" and "no named person" in unnamed["reason"]
    board = c("Acme Appoints Mary Ann Lee to Its Board of Directors")
    assert (board["level"], board["status"]) == ("board", "verified")


@pytest.mark.parametrize("title,kind", [
    ("Acme Raises $20M Series B to Expand Its Platform", "funding"),
    ("Acme Opens New Office in Austin", "new_location"),
    ("Acme Breaks Ground on New Distribution Center", "new_location"),
    ("Acme Expands to Canada", "geographic_expansion"),
    ("Acme Launches Acme Flow, an AI Assistant for Teams", "product_launch"),
    ("Introducing Acme Flow 2.0", "product_launch"),
    ("Acme Acquires Beta to Strengthen Its Platform", "business_expansion"),
    ("Acme Doubles Its Workforce", "business_expansion"),
])
def test_the_six_types_from_the_company_s_own_headlines(title, kind):
    got = c(title)
    assert (got["type"], got["owner"], got["status"]) == (kind, "own", "verified")


@pytest.mark.parametrize("title", [
    "Acme Reports Q3 Revenue of $40 Million", "Acme Wins $5M Contract With City", "How to Launch a Product in 2026",
    "Acme Launches New Podcast Series", "Acme Announces $3M Donation to Food Bank", "Acme Expands Partnership with Beta",
    "Acme Announces Location Intelligence Product",
])
def test_things_that_look_like_events_but_are_not(title):
    got = c(title)
    assert got is None or got["type"] == "product_launch" and "Location" in title


# --- whose event (refinement 4) -----------------------------------------------------------------------
@pytest.mark.parametrize("title,owner", [
    ("Beta Raises $10M Led by Acme Ventures", "other_party"),            # an investee's round
    ("Acme Customer Beta Opens 20 New Stores", "other_party"),           # a customer's opening
    ("Jane Doe Joins Beta Corp as CFO", "other_party"),                  # someone else's hire
    ("Acme Helps Beta Open 20 New Stores", "unclear"),                   # the customer's stores
    ("Acme Partners with Beta to Open New Hub", "unclear"),
])
def test_an_event_of_a_customer_partner_or_investee_is_not_the_company_s(title, owner):
    got = c(title)
    assert got["owner"] == owner and got["status"] == "unverified"


def test_the_company_investing_in_another_is_not_its_funding():
    got = c("Acme Ventures Leads $10M Series A in Beta")
    assert got["status"] == "unverified" and "the round is the other company's" in got["reason"]


def test_being_acquired_is_not_expansion():
    got = c("Acme to Be Acquired by Gamma")
    assert got["status"] == "unverified" and "ownership change" in got["reason"]


def test_a_descriptor_after_the_name_is_still_the_company():
    assert c("Acme, the Leading Workforce Platform, Raises $50 Million")["status"] == "verified"


# --- dates (refinement 3) -------------------------------------------------------------------------------
def test_publication_and_event_dates_are_kept_apart():
    stated = A.classify(item("Acme Appoints Jane Doe as Chief Operating Officer", published="2026-12-01",
                             summary="The appointment is effective January 5, 2027."), NAMES)
    assert stated["published"] == "2026-12-01" and stated["event_date"] == "2027-01-05"
    assert stated["event_date_precision"] == "day" and "effective" in stated["event_date_quote"]
    plain = c("Acme Opens New Office in Austin")
    assert plain["published"] == "2026-12-01" and plain["event_date"] is None
    month = A.classify(item("Acme Breaks Ground on New Plant", summary="The plant is expected to open in March 2028."), NAMES)
    assert (month["event_date"], month["event_date_precision"]) == ("2028-03", "month")


def test_an_undated_item_is_never_verified():
    got = c("Acme Raises $20M Series B", published=None)
    assert got["status"] == "unverified" and got["reason"] == "no publication date"


# --- the reader -----------------------------------------------------------------------------------------
RSS = """<?xml version="1.0"?><rss version="2.0"><channel><title>Acme News</title>
<item><title>Acme Raises $20M Series B</title><link>https://acme.com/news/series-b</link>
<pubDate>Tue, 01 Dec 2026 14:00:00 GMT</pubDate><description>&lt;p&gt;Acme today announced...&lt;/p&gt;</description></item>
<item><title>Acme Opens New Office in Austin</title><link>https://acme.com/news/austin</link>
<pubDate>Mon, 01 Jun 2026 09:00:00 -0500</pubDate></item>
</channel></rss>"""
ATOM = """<?xml version="1.0" encoding="utf-8"?><feed xmlns="http://www.w3.org/2005/Atom"><title>Acme</title>
<entry><title>Introducing Acme Flow</title><link href="https://acme.com/blog/flow"/><published>2026-11-20T10:00:00Z</published>
<updated>2026-12-20T10:00:00Z</updated><summary>Our new assistant.</summary></entry>
<entry><title>Acme Expands to Canada</title><link href="https://acme.com/blog/canada"/><updated>2026-12-10T10:00:00Z</updated></entry>
</feed>"""
LISTING = """<html><head><link rel="alternate" type="application/rss+xml" href="/news/feed"></head><body>
<nav><a href="/about">About Acme and our mission and values</a></nav>
<ul><li class="item"><a href="/news/flow">Acme Launches Acme Flow for Teams</a><span>December 3, 2026</span></li>
<li class="item"><a href="/news/ceo">Acme Appoints Jane Doe as Chief Executive Officer</a><time datetime="2026-10-02">Oct 2</time></li>
<li class="item"><a href="/news/undated">Acme Opens New Office in Denver</a></li></ul></body></html>"""
ARTICLE = """<html><head><meta property="article:published_time" content="2026-12-02T08:00:00Z"></head><body>
<h1>Acme Launches Acme Flow for Teams</h1><p>AUSTIN, Texas, Dec. 2, 2026 -- Acme, the workforce platform, today launched Acme Flow,
available in the United States starting January 10, 2027.</p></body></html>"""


def test_feeds_give_publication_dates_and_an_atom_update_is_not_one():
    rss = newsroom.parse_feed(RSS, "https://acme.com/news/feed")
    assert [(i["title"], i["published"]) for i in rss] == [("Acme Raises $20M Series B", "2026-12-01"),
                                                          ("Acme Opens New Office in Austin", "2026-06-01")]
    assert rss[0]["summary"] == "Acme today announced..."
    atom = newsroom.parse_feed(ATOM, "https://acme.com/blog/feed")
    assert atom[0]["published"] == "2026-11-20" and atom[0]["published_field"] == "published"
    assert atom[1]["published"] is None and atom[1]["published_field"].startswith("updated")


def test_a_listing_dates_an_item_only_from_its_own_block():
    got = {i["title"]: i for i in newsroom.parse_listing(LISTING, "https://acme.com/news", CID)}
    assert got["Acme Launches Acme Flow for Teams"]["published"] == "2026-12-03"
    assert got["Acme Appoints Jane Doe as Chief Executive Officer"]["published"] == "2026-10-02"
    assert got["Acme Opens New Office in Denver"]["published"] is None
    assert newsroom.feed_links(LISTING, "https://acme.com/news") == ["https://acme.com/news/feed"]


def test_an_article_s_own_date_wins_over_the_listing_s():
    art = newsroom.parse_article(ARTICLE, "https://acme.com/news/flow")
    assert art["published"] == "2026-12-02" and art["published_field"] == "article:published_time"
    assert "today launched Acme Flow" in art["body"]
    no_meta = newsroom.parse_article(ARTICLE.replace('<meta property="article:published_time" content="2026-12-02T08:00:00Z">', ""),
                                     "https://acme.com/news/flow")
    assert no_meta["published"] == "2026-12-02" and no_meta["published_field"] == "dateline"


def test_discovery_uses_what_fit_research_read():
    home = Page("https://acme.com", "homepage", "Acme", "Acme.", assets=["https://acme.com/feed", "https://news.acme.com",
                                                                     "https://acme.com/comments/feed", "https://other.com/feed"])
    found = newsroom.candidates(CID, [["https://acme.com/press", "Press"], ["https://acme.com/blog", "Blog"],
                                      ["https://acme.com/company/newsroom", "Newsroom"]], [home])
    assert found["feeds"] == ["https://acme.com/feed"]
    assert found["newsrooms"][:2] == ["https://acme.com/press", "https://acme.com/company/newsroom"]
    assert "https://news.acme.com" in found["newsrooms"] and found["blogs"] == ["https://acme.com/blog"]


class FakeFetchers:
    def __init__(self, pages):
        self.pages, self.asked = pages, []

    def get_kind(self, url, kinds):
        self.asked.append(url)
        if url not in self.pages:
            raise RuntimeError("404")
        return self.pages[url], url


def test_the_reader_prefers_the_newsroom_s_feed_and_reads_the_items_that_could_be_events():
    f = FakeFetchers({"https://acme.com/news": LISTING, "https://acme.com/news/feed": RSS,
                      "https://acme.com/news/series-b": ARTICLE.replace("Acme Flow", "the round")})
    got = newsroom.read(CID, "https://acme.com", [["https://acme.com/news", "News"]], [], f,
                        pick=lambda items: A.worth_reading(items, NAMES, NOW))
    assert got["feeds"] == ["https://acme.com/news/feed"] and got["dated"] == 2
    assert f.asked[:2] == ["https://acme.com/news", "https://acme.com/news/feed"]
    assert "https://acme.com/news/series-b" in f.asked and got["requests"] <= 6


def test_the_reader_stays_within_its_request_cap():
    f = FakeFetchers({})
    got = newsroom.read(CID, "https://acme.com", [], [], f, requests=1)
    assert got["requests"] == 1 and got["items"] == [] and "tried the common paths" in got["notes"][0]


# --- storage, events and states (refinements 5 and 6) ----------------------------------------------------
def record(store, items, now=NOW):
    got = {"items": items, "read": ["https://acme.com/news"], "feeds": ["https://acme.com/news/feed"],
           "newsrooms": ["https://acme.com/news"], "requests": 2, "seconds": 1.0, "notes": [], "timed_out": False,
           "dated": sum(1 for i in items if i.get("published")),
           "oldest": min((i["published"] for i in items if i.get("published")), default=None),
           "newest": max((i["published"] for i in items if i.get("published")), default=None)}
    return news.record(store, CID, got, NAMES, now)


def test_verified_announcements_become_events_and_uncertain_ones_stay_observations(store):
    record(store, [item("Acme Raises $20M Series B"), item("Beta Raises $10M Led by Acme Ventures"),
                   item("Acme Helps Beta Open 20 New Stores"), item("Acme Opened Its First Office", published="2025-01-01"),
                   item("Acme Opens New Office in Austin", published="2026-11-01",
                        summary="The office opens on January 4, 2027.")])
    out = lookback.snapshot(store, CID, now=NOW)
    found = {e["type"]: e for e in events.for_company(store, CID)}
    assert set(found) == {"funding", "new_location"}
    office = found["new_location"]
    assert office["published_at"] == pytest.approx(1_793_491_200.0) and office["occurred_at"] == pytest.approx(1_799_020_800.0)
    assert "gives the event's own date as 2027-01-04" in office["date_meaning"]
    assert found["funding"]["occurred_at"] is None and "own date is not stated" in found["funding"]["date_meaning"]
    kept = [o for o in store.rows("observations", attribute="announcement") if o["verification"] == "unverified"]
    assert {o["value"]["owner"] for o in kept} == {"other_party", "unclear"}
    assert out["funding"]["state"] == "signals_found"
    assert out["new_location"]["state"] == "signals_found"
    assert out["leadership"]["state"] == "no_signals_found" and "none is a leadership appointment" in out["leadership"]["reason"]


def test_an_unverified_candidate_makes_its_type_insufficient_never_no_signals(store):
    record(store, [item("Acme Names New CEO"), item("Acme Opened Its First Office", published="2025-01-01")])
    out = lookback.snapshot(store, CID, now=NOW)
    assert out["leadership"]["state"] == "insufficient_coverage" and "couldn't be verified" in out["leadership"]["reason"]
    assert not events.for_company(store, CID)


def test_a_newsroom_that_doesn_t_reach_across_the_window_is_insufficient(store):
    record(store, [item("Acme Hosts Annual Customer Day", published="2026-12-20")])
    out = lookback.snapshot(store, CID, now=NOW)
    assert out["funding"]["state"] == "insufficient_coverage" and "reach back to 2026-12-20 only" in out["funding"]["reason"]


def test_no_newsroom_found_is_insufficient_and_never_read_is_not_researched(store):
    assert "funding" not in lookback.snapshot(store, CID, now=NOW)  # not read: no row, not researched
    news.record(store, CID, {"items": [], "read": [], "feeds": [], "newsrooms": [], "requests": 2, "seconds": 1.0,
                             "notes": [], "timed_out": False, "dated": 0, "oldest": None, "newest": None}, NAMES, NOW)
    out = lookback.snapshot(store, CID, now=NOW)
    assert out["funding"]["state"] == "insufficient_coverage" and "no newsroom" in out["funding"]["reason"]


def test_a_second_read_and_look_back_add_no_duplicates(store):
    items = [item("Acme Raises $20M Series B"), item("Acme Opened Its First Office", published="2025-01-01")]
    record(store, items)
    lookback.snapshot(store, CID, now=NOW)
    record(store, items, now=NOW + 3600)
    lookback.snapshot(store, CID, now=NOW + 3600)
    assert len(store.rows("events", type="funding")) == 1


def test_an_announced_hiring_plan_counts_for_hiring_without_a_job_board(store):
    record(store, [item("Acme to Hire 200 Workers in Ohio"), item("Acme Opened Its First Office", published="2025-01-01")])
    out = lookback.snapshot(store, CID, now=NOW)
    assert out["hiring"]["state"] == "signals_found" and "announced hiring plan" in out["hiring"]["reason"]


def test_events_stay_company_facts_and_the_view_shows_both_dates(store):
    record(store, [item("Acme Raises $20M Series B"), item("Acme Opened Its First Office", published="2025-01-01")])
    lookback.snapshot(store, CID, now=NOW)
    v = view.for_companies(store, [{"domain": CID, "facts": {"company_id": CID}}], {CID: "Needs review"})[CID]
    e = v["events"][0]
    assert e["kind"] == "observed_fact" and e["published_at"] and e["occurred_at"] is None and not v["outreach_allowed"]
    assert {"funding", "leadership", "new_location", "geographic_expansion", "product_launch",
            "business_expansion"} <= set(v["states"])
    for column in ("seller", "segment", "fit", "relevance", "angle"):
        assert column not in TABLES["events"][0]


def test_a_fresh_newsroom_read_is_reused_without_requests(store):
    f = FakeFetchers({"https://acme.com/news": LISTING})
    news.read(store, CID, "https://acme.com", [["https://acme.com/news", "News"]], [], f, now=NOW)
    n = len(f.asked)
    again = news.read(store, CID, "https://acme.com", [["https://acme.com/news", "News"]], [], f, now=NOW + 86400)
    assert again["reused"] and len(f.asked) == n


def test_research_reads_the_newsroom_only_after_fit_and_only_when_on(store, monkeypatch):
    from prospect import config, research
    r = research.Researcher.__new__(research.Researcher)
    r.store, r.fetcher_factory = store, object
    calls = []
    monkeypatch.setattr(research.signal_news, "read", lambda *a, **k: calls.append(a[1]))
    monkeypatch.setattr(research, "score_company", lambda *a, **k: {"fit": "Low"})
    r._signals({"company_id": CID, "observation_ids": []}, {}, None, site={"pages": [{"url": "https://acme.com"}]})
    assert calls == []
    monkeypatch.setattr(research, "score_company", lambda *a, **k: {"fit": "Medium"})
    monkeypatch.setattr(config, "NEWSROOM", True)
    r._signals({"company_id": CID, "observation_ids": []}, {}, None, site={"pages": [{"url": "https://acme.com"}]})
    assert calls == [CID]
    monkeypatch.setattr(config, "NEWSROOM", False)
    r._signals({"company_id": CID, "observation_ids": []}, {}, None, site={"pages": [{"url": "https://acme.com"}]})
    assert calls == [CID]


def test_a_listing_item_can_be_dated_by_its_own_url_path_but_never_by_a_month_alone():
    html = """<ul><li><a href="/2026/12/03/acme-raises-series-b">Acme Raises $20M Series B Round</a></li>
    <li><a href="/2026/11/acme-opens-new-office">Acme Opens New Office in Austin Today</a></li></ul>"""
    got = {i["title"]: i for i in newsroom.parse_listing(html, "https://acme.com/news", CID)}
    assert got["Acme Raises $20M Series B Round"]["published"] == "2026-12-03"
    assert got["Acme Raises $20M Series B Round"]["published_field"] == "the item's URL path"
    assert got["Acme Opens New Office in Austin Today"]["published"] is None


def test_discovery_finds_newsroom_subdomains_with_a_path_and_news_and_events_links():
    home = Page("https://acme.com", "homepage", "Acme", "Acme.",
                assets=["https://newsroom.acme.com/press-releases", "https://investors.acme.com/static/app.js"])
    found = newsroom.candidates(CID, [["https://acme.com/news-and-events", "News & Events"]], [home])
    assert "https://newsroom.acme.com/press-releases" in found["newsrooms"]
    assert "https://acme.com/news-and-events" in found["newsrooms"]
    assert not any(u.endswith(".js") for u in found["newsrooms"])


# --- the fixes found by the labelled cohort (v2) ---------------------------------------------------------
@pytest.mark.parametrize("title,kind", [
    ("Acme Announces Acme Everywhere, Bringing Its Platform to Customers' Data Centers", "product_launch"),
    ("Announcement Acme Studio Arrives for Every Team", None),  # the label goes, and there's still no launch verb
    ("Image Press Release 4 min read Acme Launches Acme Studio", "product_launch"),
    ("Acme Launches Acme Studio | Acme Newsroom", "product_launch"),
    ("Acme Expands Payroll to Seven New Markets", "geographic_expansion"),
    ("The Acme agent is now available in Slides", "product_launch"),  # "now available in" is not a market
])
def test_labels_launches_and_new_markets(title, kind):
    got = c(title)
    assert (got or {}).get("type") == kind


@pytest.mark.parametrize("title", [
    "Acme Announces Third Quarter Results", "Acme Announces Partnership With Beta",
    "Acme Releases Jordan Smith",  # a roster move, not a product
    "Acme Expands Cargo Capabilities Through Assessments Press release",  # the trailing label is no "release"
])
def test_things_announced_that_are_not_products(title):
    assert (c(title) or {}).get("type") != "product_launch"


def test_and_after_the_company_name_makes_it_a_joint_event():
    got = c("Acme and Beta Bring Studio to General Availability")
    assert got is None or got["owner"] != "own"


def test_the_person_is_read_from_the_opening_sentence_when_the_headline_has_none():
    got = c("ACME NAMES FIRST CHIEF TECHNOLOGY OFFICER",
            summary="DENVER, Dec. 1, 2026 – Acme today named Jordan Smith its first Chief Technology Officer.")
    assert got["type"] == "leadership" and got["person"] == "Jordan Smith" and got["status"] == "verified"


def test_a_release_s_dateline_wins_over_the_page_s_metadata():
    got = newsroom.settle({"title": "Acme Opens New Headquarters", "published": "2026-11-13",
                           "published_field": "article:published_time",
                           "body": "Ribbon cutting. STAMFORD, Conn. – November 12, 2026 – Acme today opened its new headquarters."})
    assert got["published"] == "2026-11-12" and "dateline" in got["published_field"]
    assert got["other_date"]["date"] == "2026-11-13"
    assert newsroom.dateline("No dateline here, just text from 2026.") is None


def test_the_best_dated_copy_of_a_release_leads_its_event(store):
    a = item("Acme Opens New Headquarters in Stamford", published="2026-11-13", published_field="pubdate")
    b = dict(a, url="https://acme.com/news/hq", published="2026-11-12", published_field="the release's dateline")
    record(store, [a, b])
    lookback.snapshot(store, CID, now=NOW)
    (e,) = [e for e in events.for_company(store, CID) if e["type"] == "new_location"]
    assert e["published_at"] == pytest.approx(1_794_441_600.0)  # 2026-11-12
    assert len(events.evidence_of(store, [e["id"]])[e["id"]]) == 2  # the other copy corroborates


def test_the_2_2_evaluation_is_reproducible_offline():
    import json

    from evals import announcement_eval
    got = announcement_eval.run()
    saved = json.loads(announcement_eval.OUT.read_text())
    for k in ("verified_events", "totals", "accuracy", "requests", "items", "dated_items"):
        assert got[k] == saved[k], k
    for seller, v in got["sellers"].items():
        assert v == saved["sellers"][seller], seller
    assert got["latency"]["per_batch_of_10_max_s"] < 20 and got["cost_usd"] == 0
    assert got["accuracy"]["all"]["verified_unlabelled"] == []  # every verified event has a label
