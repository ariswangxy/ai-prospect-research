"""Phase 2.3: technology signals, provider records as events, targeted web news, the owner-only check."""

import os

import pytest

from prospect import config, observations
from prospect.signals import events, lookback, news, paid, provider, tech, view, web_news
from prospect.sources import budget, theirstack
from prospect.store import TABLES, Store

PG_URL = os.environ.get("TEST_DATABASE_URL")
NOW = 1_798_502_400.0  # 2026-12-29T00:00:00Z
DAY = 86400.0
CID = "acme.com"
NAMES = news.names  # (store, company_id, extra) -> names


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
    """The date n days before NOW, as YYYY-MM-DD."""
    from datetime import datetime, timezone
    return datetime.fromtimestamp(NOW - n * DAY, timezone.utc).strftime("%Y-%m-%d")


def board_tech(tool, statements, attribute="marketing_automation"):
    return {"category": "technology", "attribute": attribute, "key": f"posting:{tool}:mentioned_in_posting".lower(),
            "value": {"tool": tool, "level": "mentioned_in_posting", "postings": len(statements), "first_party": True,
                      "statements": statements},
            "source_url": "https://jobs.example-board.com/acme", "evidence": {"quote": statements[0]["quote"]},
            "verification": "verified_quote", "method": "rule:job_boards:1"}


def stmt(cls, posted, quote="Own the platform day to day."):
    return {"posted": posted, "class": cls, "quote": quote, "posting_url": "https://jobs.example-board.com/acme/1",
            "posting_title": "Marketing Operations Manager"}


def text_read(store, with_text=5):
    observations.record(store, CID, [{"category": "hiring", "attribute": "posting_text_classes", "key": "ashby",
                                      "value": {"classes": {"unclear": 3}, "postings": with_text, "with_text": with_text,
                                                "first_party": True},
                                      "source_url": "https://jobs.example-board.com/acme",
                                      "evidence": {"quote": "read"}, "verification": "verified_quote",
                                      "method": "rule:job_boards:1"}], now=NOW)


# --- technology from postings ----------------------------------------------------------------------------
def test_a_posting_that_says_the_team_runs_a_tool_is_dated_by_the_posting_never_as_adoption(store):
    observations.record(store, CID, [board_tech("Toolio", [stmt("existing_practice", day(20),
                                                                "Administer our Toolio instance and its workflows.")]),
                                     board_tech("Plannr", [stmt("planned_capability", day(10),
                                                                "Implement Plannr across the support team.")],
                                                attribute="help_desk"),
                                     board_tech("Skillz", [stmt("skill_requirement", day(5), "3+ years with Skillz.")],
                                                attribute="analytics")], now=NOW)
    text_read(store)
    out = lookback.snapshot(store, CID, now=NOW)
    found = {e["facts"]["tool"]: e for e in events.for_company(store, CID) if e["type"] == "technology"}
    assert set(found) == {"Toolio", "Plannr"}  # a skill requirement is never an event
    toolio = found["Toolio"]
    assert toolio["subtype"] == "in_use_stated" and toolio["credibility"] == "first_party"
    assert toolio["published_at"] == pytest.approx(NOW - 20 * DAY) and toolio["occurred_at"] is None
    assert "posting date" in toolio["date_meaning"] and "adopted is not known" in toolio["date_meaning"]
    assert found["Plannr"]["subtype"] == "planned"
    assert out["technology"]["state"] == "signals_found"


def test_without_posting_text_technology_is_insufficient_and_with_it_can_be_no_signals(store):
    out = lookback.snapshot(store, CID, now=NOW)
    assert out["technology"]["state"] == "insufficient_coverage"
    observations.record(store, CID, [board_tech("Skillz", [stmt("skill_requirement", day(5))])], now=NOW)
    text_read(store)
    observations.record(store, CID, [{"category": "hiring", "attribute": "job_posting", "key": "ashby:1",
                                      "value": {"title": "Analyst", "posted": day(120), "board": "ashby",
                                                "first_party": True, "open": True},
                                      "source_url": "https://jobs.example-board.com/acme",
                                      "evidence": {"quote": "Analyst"}, "verification": "verified_quote",
                                      "method": "rule:job_boards:1"}], now=NOW)
    out = lookback.snapshot(store, CID, now=NOW)
    assert out["technology"]["state"] == "no_signals_found" and "only mention or ask" in out["technology"]["reason"]


def test_theirstack_first_found_is_a_supporting_event_only_at_medium_or_high_confidence(store):
    rows = [{"category": "technology", "attribute": cat, "key": tool.lower(),
             "value": {"tool": tool, "level": "posting_mentions", "confidence": conf, "jobs": 4,
                       "first_found": day(30), "last_found": day(2), "provider": "theirstack"},
             "source_url": "https://api.theirstack.com/v1/companies/search#x",
             "evidence": {"provider": "theirstack", "provider_ids": ["p"], "field": "technologies_found"},
             "verification": "structured_record", "method": "provider:theirstack:companies_search"}
            for cat, tool, conf in (("analytics", "Graphy", "high"), ("help_desk", "Ticketo", "low"))]
    observations.record(store, CID, rows, now=NOW)
    lookback.snapshot(store, CID, now=NOW)
    (e,) = [e for e in events.for_company(store, CID) if e["type"] == "technology"]
    assert e["facts"]["tool"] == "Graphy" and e["credibility"] == "structured_record"
    assert "provider record" in e["date_meaning"] and "adopted is not known" in e["date_meaning"]


# --- technology on the site over time ----------------------------------------------------------------------
PAGE = "https://acme.com"


def site_read(store, tools, at):
    """One read of the homepage with its assets, recorded as fact research does."""
    obs = [{"category": "technology", "attribute": "analytics", "key": t.lower(), "value": {"tool": t, "level": "adopted"},
            "source_url": PAGE, "evidence": {"asset": f"https://cdn.{t.lower()}.test/x.js"},
            "verification": "observed_on_site", "method": "rule:site_facts:1"} for t in tools]
    observations.record(store, CID, obs, source_id="web", pages_read=[PAGE], categories_checked=["technology"], now=at)
    tech.note_read(store, CID, [{"url": PAGE, "assets": []}], at, fetched_at=lambda url: at)


def test_a_tool_newly_detected_is_an_event_only_once_a_later_read_confirms_it(store):
    site_read(store, ["Alpha"], NOW - 80 * DAY)
    site_read(store, ["Alpha", "Beta"], NOW - 50 * DAY)
    out = lookback.snapshot(store, CID, now=NOW - 50 * DAY + 60)
    assert out["technology_change"]["state"] == "insufficient_coverage" and "confirm" in out["technology_change"]["reason"]
    site_read(store, ["Alpha", "Beta"], NOW - 20 * DAY)
    out = lookback.snapshot(store, CID, now=NOW)
    (e,) = [e for e in events.for_company(store, CID) if e["type"] == "technology_change"]
    assert e["facts"]["tool"] == "Beta" and e["published_at"] is None and e["occurred_at"] is None
    assert events.when(e) == pytest.approx(NOW - 50 * DAY)  # first detected: an observation date
    assert day(50) in e["date_meaning"] and day(80) in e["date_meaning"] and "not when it was adopted" in e["date_meaning"]
    assert out["technology_change"]["state"] == "signals_found"


def test_a_tool_no_longer_detected_is_an_indicator_never_an_event_or_a_signal(store):
    site_read(store, ["Alpha", "Gamma"], NOW - 80 * DAY)
    site_read(store, ["Alpha"], NOW - 50 * DAY)
    site_read(store, ["Alpha"], NOW - 10 * DAY)
    out = lookback.snapshot(store, CID, now=NOW)
    assert not [e for e in events.for_company(store, CID) if e["type"] == "technology_change"]
    assert out["technology_change"]["state"] == "no_signals_found"
    assert "an indicator, not evidence of removal" in out["technology_change"]["reason"]
    (ind,) = [i for i in tech.indicators(store, CID, NOW) if i["tool"] == "Gamma"]
    assert ind["kind"] == "no_longer_detected" and "not evidence the company stopped using" in ind["meaning"]


def test_one_absent_read_is_only_not_detected_on_the_last_read_and_a_replacement_is_an_indicator(store):
    site_read(store, ["Gamma"], NOW - 80 * DAY)
    site_read(store, ["Delta"], NOW - 50 * DAY)
    kinds = {i["kind"] for i in tech.indicators(store, CID, NOW)}
    assert kinds == {"not_detected_on_last_read"}
    site_read(store, ["Delta"], NOW - 10 * DAY)
    kinds = {i["kind"]: i for i in tech.indicators(store, CID, NOW)}
    assert kinds["possible_replacement"]["replaced_by"] == "Delta" and "not evidence of one" in \
        kinds["possible_replacement"]["meaning"]


def test_a_page_served_from_the_cache_is_the_earlier_read_again(store):
    site_read(store, ["Alpha"], NOW - 80 * DAY)
    tech.note_read(store, CID, [{"url": PAGE, "assets": []}], NOW, fetched_at=lambda url: NOW - 80 * DAY)
    assert len(tech.reads(store, CID)) == 1
    tech.note_read(store, CID, [{"url": PAGE, "assets": None}], NOW)  # technology not checked: not a read
    assert len(tech.reads(store, CID)) == 1
    out = lookback.snapshot(store, CID, now=NOW)
    assert out["technology_change"]["state"] == "insufficient_coverage" and "a change needs reads" in \
        out["technology_change"]["reason"]


# --- TheirStack postings, series and funding ---------------------------------------------------------------
def ts_job(title, first, last=None, open_=True, closed=None, location="Austin, TX"):
    return {"category": "hiring", "attribute": "job_posting", "key": f"theirstack:{title}",
            "value": {"title": title, "work_types": [], "open": open_, "first_posted": first, "last_posted": last or first,
                      "closed_at": closed, "location": location, "postings": 1, "sources": ["example-jobs.test"],
                      "syndicated": False, "first_party": False, "own_site_urls": []},
            "source_url": "https://api.theirstack.com/v1/jobs/search#acme.com",
            "evidence": {"provider": "theirstack", "provider_ids": [title], "field": "job_title"},
            "verification": "structured_record", "method": "provider:theirstack:jobs_search"}


def board_job(title, posted):
    return {"category": "hiring", "attribute": "job_posting", "key": f"ashby:{title}",
            "value": {"title": title, "posted": posted, "board": "ashby", "first_party": True, "open": True,
                      "location": "Austin, TX", "url": "https://jobs.example-board.com/acme/2"},
            "source_url": "https://jobs.example-board.com/acme", "evidence": {"quote": title},
            "verification": "verified_quote", "method": "rule:job_boards:1"}


def test_provider_postings_corroborate_the_board_and_keep_active_and_historical_apart(store):
    observations.record(store, CID, [board_job("Sales Manager", day(20))], now=NOW)
    observations.record(store, CID, [ts_job("Sales Manager", day(18)),                       # the board's role
                                     ts_job("Head of Finance", day(30)),                     # new, active
                                     ts_job("Support Agent", day(60), open_=False, closed=day(40)),
                                     ts_job("Engineer", day(200), last=day(10))], now=NOW)   # a repost
    out = lookback.snapshot(store, CID, now=NOW)
    hiring = {e["facts"]["role_title"]: e for e in events.for_company(store, CID) if e["type"] == "hiring"}
    assert set(hiring) == {"Sales Manager", "Head of Finance", "Support Agent"}
    assert hiring["Sales Manager"]["credibility"] == "first_party"
    assert len(events.evidence_of(store, [hiring["Sales Manager"]["id"]])[hiring["Sales Manager"]["id"]]) == 2
    head = hiring["Head of Finance"]
    assert head["credibility"] == "structured_record" and head["subtype"] == "leadership_role" and head["facts"]["active"]
    assert "an active vacancy" in head["date_meaning"] and "not a hiring date" in head["date_meaning"]
    support = hiring["Support Agent"]
    assert support["facts"]["active"] is False and f"closed {day(40)}" in support["date_meaning"]
    c = out["hiring"]["counts"]["provider_postings"]
    assert (c["reposts"], c["corroborated"], c["events"], c["active"], c["historical"]) == (1, 1, 2, 3, 1)


def trend(store, segment, counts):
    """A monthly series ending with the month before NOW (Nov 2026 back)."""
    rows = []
    for i, n in enumerate(reversed(counts)):
        y, m = 2026, 11 - i
        while m < 1:
            y, m = y - 1, m + 12
        rows.append({"category": "hiring", "attribute": "posting_trend", "key": f"theirstack:month:{segment}:{y}-{m:02d}-01",
                     "value": {"period": f"{y}-{m:02d}-01", "period_end": f"{y}-{m:02d}-28", "interval": "month",
                               "segment": segment, "postings": n, "provider": "theirstack"},
                     "source_url": "https://api.theirstack.com/v2/jobs/analytics#x",
                     "evidence": {"provider": "theirstack", "provider_ids": [], "field": "jobs_posted"},
                     "verification": "structured_record", "method": "provider:theirstack:jobs_analytics"})
    observations.record(store, CID, rows, now=NOW)


def test_growth_in_theirstack_s_own_series_is_a_supporting_event_and_no_growth_is_never_no_signals(store):
    trend(store, "all", [10, 10, 10, 11, 10, 12])
    out = lookback.snapshot(store, CID, now=NOW)
    assert out["hiring_change"]["state"] == "insufficient_coverage"
    assert "never counted as no signals" in out["hiring_change"]["reason"]
    trend(store, "sales", [2, 3, 2, 8, 9, 10])
    out = lookback.snapshot(store, CID, now=NOW)
    (e,) = [e for e in events.for_company(store, CID) if e["type"] == "hiring_change"]
    assert e["facts"]["segment"] == "sales" and (e["facts"]["recent"], e["facts"]["before"]) == (27, 7)
    assert e["credibility"] == "structured_record" and "not distinct roles" in e["date_meaning"]
    assert out["hiring_change"]["state"] == "signals_found"


def ts_funding(store, when):
    observations.record(store, CID, [{"category": "funding", "attribute": "summary", "key": None,
                                      "value": {"total_usd": 3e7, "stage": "series_b", "last_round_date": when,
                                                "last_round_amount": "$20M", "provider": "theirstack"},
                                      "source_url": "https://api.theirstack.com/v1/companies/search#funding",
                                      "evidence": {"provider": "theirstack", "provider_ids": ["p"], "field": "funding"},
                                      "verification": "structured_record",
                                      "method": "provider:theirstack:companies_search"}], now=NOW)


def test_a_provider_round_is_a_supporting_event_and_an_older_one_never_makes_no_signals(store):
    ts_funding(store, day(400))
    out = lookback.snapshot(store, CID, now=NOW)
    assert out["funding"]["state"] == "insufficient_coverage" and "can lag" in out["funding"]["reason"]
    ts_funding(store, day(30))
    out = lookback.snapshot(store, CID, now=NOW)
    (e,) = [e for e in events.for_company(store, CID) if e["type"] == "funding"]
    assert e["credibility"] == "structured_record" and e["occurred_at"] == pytest.approx(NOW - 30 * DAY)
    assert e["published_at"] is None and "provider record" in e["date_meaning"]
    assert out["funding"]["state"] == "signals_found"


def test_a_provider_round_corroborates_the_newsroom_s_announcement(store):
    item = {"title": "Acme Raises $20M Series B", "published": day(25), "url": "https://acme.com/news/b"}
    from prospect.signals import announcements
    observations.record(store, CID, announcements.observations_for([item], news.names(store, CID, ["Acme"])), now=NOW)
    ts_funding(store, day(30))
    lookback.snapshot(store, CID, now=NOW)
    (e,) = [e for e in events.for_company(store, CID) if e["type"] == "funding"]
    assert e["credibility"] == "first_party" and len(events.evidence_of(store, [e["id"]])[e["id"]]) == 2


def test_analytics_asks_again_without_segments_when_refused(store, monkeypatch):
    monkeypatch.setattr(config, "THEIRSTACK_CREDITS_PER_COMPANY", 6.0)
    asked = []

    def opener(method, url, body, key):
        asked.append(body)
        if "segments" in body:
            return 422, {}, {"detail": "bad segment"}
        return 200, {"X-Credits-Charged": "1"}, {"data": [{"series": [
            {"period": {"gte": "2026-11-01", "lte": "2026-11-30"}, "jobs_posted": 4}]}]}
    got = theirstack.TheirStackProvider(theirstack.TheirStack(10, api_key="k", opener=opener, store=store)).lookup(
        CID, ("hiring",), {"store": store, "purposes": {"analytics": True}})
    assert len(asked) == 2 and "segments" not in asked[1] and asked[1]["interval"] == "month"
    (o,) = got.observations
    assert o["value"]["segment"] == "all" and o["value"]["postings"] == 4 and got.credits == 1


# --- web news (Tavily) ---------------------------------------------------------------------------------
class FakeFetchers:
    def __init__(self, pages):
        self.pages, self.asked = pages, []

    def get(self, url):
        self.asked.append(url)
        if url not in self.pages:
            raise OSError("not found")
        return self.pages[url], url


class FakeTavily:
    def __init__(self, results):
        self.results, self.calls, self.store, self.queries = results, [], None, []

    def search(self, query, company_id="", purpose="", **options):
        self.queries.append((purpose, query))
        self.calls.append({"credits": 1})
        group = purpose.split(":")[1]
        return {"results": self.results.get(group, []), "cached": False}


def article(title, published=None, body="", links=()):
    meta = f'<meta property="article:published_time" content="{published}">' if published else ""
    anchors = "".join(f'<a href="{u}">the release</a>' for u in links)
    para = body or "This paragraph has more than eight words so that it counts as the body text."
    return f"<html><head><title>{title}</title>{meta}</head><body><h1>{title}</h1><p>{para}</p>{anchors}</body></html>"


def run_search(store, results, pages, types=("funding",)):
    client, fetchers = FakeTavily(results), FakeFetchers(pages)
    meta = web_news.search(store, CID, news.names(store, CID, ["Acme"]), "Acme", list(types), fetchers, client, now=NOW)
    out = lookback.snapshot(store, CID, now=NOW)
    return meta, out, client, fetchers


def res(url, title="x", hint=None):
    return {"url": url, "title": title, "content": "", "published_hint": hint}


def test_a_company_page_or_its_newswire_release_found_by_search_becomes_an_event(store):
    pages = {"https://acme.com/news/b": article("Acme Raises $20M Series B", day(20)),
             "https://www.businesswire.com/news/acme-c": article("Acme Opens New Office in Denver", day(15))}
    meta, out, *_ = run_search(store, {"funding": [res("https://acme.com/news/b")],
                                       "expansion": [res("https://www.businesswire.com/news/acme-c")]},
                               pages, types=("funding", "new_location"))
    found = {e["type"]: e for e in events.for_company(store, CID)}
    assert found["funding"]["credibility"] == "first_party"
    assert found["new_location"]["credibility"] == "company_release"
    assert "businesswire.com" in found["new_location"]["date_meaning"]
    assert out["funding"]["state"] == out["new_location"]["state"] == "signals_found"


def test_one_third_party_report_stays_an_unverified_observation(store):
    pages = {"https://news.example.test/acme-funding": article("Acme Raises $20M Series B", day(20))}
    meta, out, *_ = run_search(store, {"funding": [res("https://news.example.test/acme-funding")]}, pages)
    assert not events.for_company(store, CID)
    (o,) = [o for o in store.rows("observations", attribute="announcement")]
    assert o["verification"] == "unverified" and "one third-party report" in o["value"]["reason"]
    assert out["funding"]["state"] == "insufficient_coverage"


def test_a_report_s_link_to_the_company_s_own_release_makes_the_original_lead(store):
    pages = {"https://news.example.test/acme": article("Acme lands $20M", day(19), links=["https://acme.com/press/series-b"]),
             "https://acme.com/press/series-b": article("Acme Raises $20M Series B", day(20))}
    _, out, _, fetchers = run_search(store, {"funding": [res("https://news.example.test/acme")]}, pages)
    (e,) = events.for_company(store, CID)
    assert e["credibility"] == "first_party" and e["facts"]["reported_by"] == ["example.test"]
    assert "https://acme.com/press/series-b" in fetchers.asked


def test_two_publishers_reporting_the_same_event_make_a_third_party_event(store):
    pages = {"https://one.example.test/a": article("Acme Raises $20M in Series B Round", day(20)),
             "https://two.example.org/b": article("Acme raises $20M Series B to grow", day(19))}
    run_search(store, {"funding": [res("https://one.example.test/a"), res("https://two.example.org/b")]}, pages)
    (e,) = events.for_company(store, CID)
    assert e["credibility"] == "third_party" and sorted(e["facts"]["reported_by"]) == ["example.org", "example.test"]
    assert "third-party reports" in e["date_meaning"]


def test_a_report_about_a_customer_or_without_the_company_s_name_is_not_its_event(store):
    pages = {"https://news.example.test/a": article("Beta Raises $20M Led by Acme Ventures", day(20)),
             "https://news.example.test/b": article("Raises $20M Series B for the platform", day(20)),
             "https://acme.com/news/undated": article("Acme Raises $20M Series B")}
    run_search(store, {"funding": [res("https://news.example.test/a"), res("https://news.example.test/b"),
                                   res("https://acme.com/news/undated", hint="Mon, 07 Dec 2026 10:00:00 GMT")]}, pages)
    assert not events.for_company(store, CID)  # Tavily's date hint is never the date
    owners = {o["value"]["headline"]: o["value"]["owner"] for o in store.rows("observations", attribute="announcement")}
    assert owners["Beta Raises $20M Led by Acme Ventures"] != "own"
    assert owners["Raises $20M Series B for the platform"] == "unclear"


def test_a_web_copy_of_an_event_already_on_the_newsroom_corroborates_it(store):
    from prospect.signals import announcements
    item = {"title": "Acme Raises $20M Series B", "published": day(20), "url": "https://acme.com/news/b"}
    observations.record(store, CID, announcements.observations_for([item], news.names(store, CID, ["Acme"])), now=NOW)
    pages = {"https://www.prnewswire.com/news/acme": article("Acme Raises $20M Series B", day(20))}
    run_search(store, {"funding": [res("https://www.prnewswire.com/news/acme")]}, pages)
    (e,) = events.for_company(store, CID)
    assert e["credibility"] == "first_party" and len(events.evidence_of(store, [e["id"]])[e["id"]]) == 2


def test_searches_cover_only_the_open_types_strongest_first_within_the_cap():
    groups = [g for g, *_ in web_news.plan(["product_launch", "funding", "new_location", "leadership"], 3)]
    assert groups == ["leadership", "funding", "expansion"]
    assert web_news.plan(["technology"], 3) == []


# --- the owner-only paid check -------------------------------------------------------------------------------
def test_the_paid_check_is_for_the_owner_only_and_never_runs_when_off(store, monkeypatch):
    client = FakeTavily({})
    with pytest.raises(paid.NotAllowed):
        paid.check(store, CID, owner=False, name="Acme", fetchers=FakeFetchers({}), tavily=client)
    monkeypatch.setattr(config, "PAID_LOOKUPS", "off")
    with pytest.raises(paid.NotAllowed):
        paid.check(store, CID, owner=True, name="Acme", fetchers=FakeFetchers({}), tavily=client)
    assert client.queries == [] and budget.calls(store) == []


def test_the_owner_s_check_asks_only_for_open_types_within_the_caps(store, monkeypatch):
    monkeypatch.setattr(config, "PAID_LOOKUPS", "on_demand")
    monkeypatch.setattr(config, "THEIRSTACK_CREDITS_PER_COMPANY", 6.0)
    monkeypatch.setattr(config, "THEIRSTACK_MONTHLY_CREDITS", 50.0)
    asked = []

    def opener(method, url, body, key):
        asked.append(url.rsplit("/", 2)[-2] + "/" + url.rsplit("/", 1)[-1])
        if url.endswith("/companies/search"):
            return 200, {"X-Credits-Charged": "3"}, {"data": [{"id": "p", "funding_stage": "series_b",
                                                               "last_funding_round_date": day(30)}]}
        if url.endswith("/jobs/analytics"):
            return 200, {"X-Credits-Charged": "1"}, {"data": []}
        return 200, {"X-Credits-Charged": "2"}, {"data": [], "metadata": {"total_results": 0}}
    ts = theirstack.TheirStack(float("inf"), api_key="k", opener=opener, store=store)
    pages = {"https://acme.com/news/x": article("Acme Names Jordan Smith Chief Executive Officer", day(10))}
    client = FakeTavily({"leadership": [res("https://acme.com/news/x")]})
    out = paid.check(store, CID, owner=True, name="Acme", fetchers=FakeFetchers(pages), theirstack=ts, tavily=client,
                     now=NOW)
    assert sorted(asked) == ["companies/search", "jobs/analytics", "jobs/search"]
    assert out["providers"]["theirstack"]["credits"] == 6
    assert [p for p, _ in client.queries][:1] == ["signals:leadership"] and len(client.queries) <= 3
    assert out["states"]["leadership"] == "signals_found" and out["states"]["funding"] == "signals_found"
    assert budget.company_spent(store, "theirstack", CID, budget.period(time.time())) <= 6


def test_a_visitor_can_t_start_a_paid_check():
    from fastapi.testclient import TestClient

    from api import app
    from prospect.icp import DEFAULT_ICP
    from tests.helpers import start_run
    client = TestClient(app)
    run_id = start_run(client, {"prompt": "p", "icp": DEFAULT_ICP.model_dump(), "use_demo": True})
    assert client.post(f"/api/runs/{run_id}/companies/nope.com/signals/check").status_code == 404
    r = client.post(f"/api/runs/{run_id}/companies/savantwealth.com/signals/check")
    assert r.status_code == 403


def test_the_view_shows_technology_history_with_indicators_never_as_removal(store):
    site_read(store, ["Gamma"], NOW - 80 * DAY)
    site_read(store, ["Delta"], NOW - 50 * DAY)
    lookback.snapshot(store, CID, now=NOW)
    got = view.for_companies(store, [{"domain": CID, "facts": {"company_id": CID}}], {CID: "Medium"}, now=NOW)[CID]
    hist = got["technology_history"]
    assert {h["tool"]: h["status"] for h in hist["site"]} == {"Gamma": "not_detected_on_last_read", "Delta": "detected"}
    assert all("not evidence" in i["meaning"] for i in hist["indicators"])
    assert set(got["states"]) >= {"technology", "technology_change"}


import time  # noqa: E402  (used by the paid check test)


def test_a_type_the_free_sources_answered_is_never_searched_with_paid_credits(store, monkeypatch):
    monkeypatch.setattr(config, "PAID_LOOKUPS", "on_demand")
    from prospect.signals import announcements
    items = [{"title": "Acme Names Jordan Smith Chief Executive Officer", "published": day(10), "url": "https://acme.com/n/1"},
             {"title": "Acme Opened Its First Office", "published": day(300), "url": "https://acme.com/n/2"}]
    got = {"items": items, "read": ["https://acme.com/news"], "feeds": ["https://acme.com/feed"], "newsrooms": [],
           "requests": 1, "seconds": 0.1, "notes": [], "timed_out": False, "dated": 2, "oldest": day(300),
           "newest": day(10)}
    news.record(store, CID, got, news.names(store, CID, ["Acme"]), NOW)
    lookback.snapshot(store, CID, now=NOW)
    client = FakeTavily({})
    out = paid.check(store, CID, owner=True, name="Acme", fetchers=FakeFetchers({}), providers=("tavily",),
                     tavily=client, now=NOW)
    assert out["open_before"] and "leadership" not in out["open_before"] and "funding" not in out["open_before"]
    assert client.queries == []  # every announcement type was answered by the newsroom


@pytest.mark.parametrize("tool,quote,category,ok", [
    ("Drift / Salesloft", "Minimize drift away from the defined design system.", "conversational_marketing", False),
    ("Qualified", "Create qualified meetings with decision makers.", "conversational_marketing", False),
    ("hr payroll", "Own HR compliance and payroll documentation.", "hr_payroll", False),
    ("Toolio", "Administer our Toolio instance.", "analytics", True),
    ("Drift / Salesloft", "Run our Salesloft cadences day to day.", "conversational_marketing", True),
])
def test_a_tool_counts_only_when_named_as_written(tool, quote, category, ok):
    assert tech.named(tool, quote, category) is ok


# --- the evaluation and the held-out set ---------------------------------------------------------------------
def test_phase_2_6_s_held_out_companies_stay_out_of_every_phase_2_evaluation_file():
    import json
    import pathlib
    data = pathlib.Path(__file__).parent.parent / "evals" / "data" / "phase_2"
    held = json.loads((data / "holdout_2_6.json").read_text())
    domains = [d["domain"].lower() for d in held["companies"]["domains"]]
    assert len(domains) >= 25
    for path in data.glob("*.json"):
        if path.name == "holdout_2_6.json":
            continue
        text = path.read_text().lower()
        assert not [d for d in domains if d in text], path.name


def test_the_2_3_evaluation_is_reproducible_offline():
    import json

    from evals import provider_signal_eval
    got = provider_signal_eval.run()
    saved = json.loads(provider_signal_eval.OUT.read_text())
    for k in ("coverage", "companies_newly_answered", "new_events_by_type_and_source", "states_after", "accuracy",
              "business_events_recall_2_2_labels", "technology_recall", "theirstack_postings", "cost"):
        assert got[k] == saved[k], k
    assert got["site_tag_stability"]["missing_on_second_read"] == saved["site_tag_stability"]["missing_on_second_read"]
    assert got["accuracy"]["free_technology"]["unlabelled"] == [] == got["accuracy"]["theirstack_recorded"]["unlabelled"]


# --- found by the provider validation (2026-12-29) ----------------------------------------------------------
def test_one_amount_written_two_ways_is_the_same_event_from_two_publishers(store):
    pages = {"https://one.example.test/a": article("Acme Raises $65 Million to Build Agents", day(20)),
             "https://two.example.org/b": article("Startup Acme raises $ 65 m in Series C funding", day(22))}
    run_search(store, {"funding": [res("https://one.example.test/a"), res("https://two.example.org/b")]}, pages)
    (e,) = events.for_company(store, CID)
    assert sorted(e["facts"]["reported_by"]) == ["example.org", "example.test"]
    assert web_news._amount("$65M") == web_news._amount("$ 65 million") == "$65000000"
    assert web_news._amount("$1.2 billion") == "$1200000000" and web_news._amount("$20M") != web_news._amount("$25M")


def test_a_provider_listing_weeks_after_the_board_published_the_role_is_never_a_second_event(store):
    observations.record(store, CID, [board_job("Transformation Manager", day(53)),    # published on the board
                                     board_job("Growth Lead", day(120))], now=NOW)     # before the window
    observations.record(store, CID, [ts_job("Transformation Manager", day(9)),        # listed 44 days later
                                     ts_job("Growth Lead", day(30))], now=NOW)
    out = lookback.snapshot(store, CID, now=NOW)
    hiring = [e for e in events.for_company(store, CID) if e["type"] == "hiring"]
    assert [e["facts"]["role_title"] for e in hiring] == ["Transformation Manager"]
    assert hiring[0]["credibility"] == "first_party" and hiring[0]["facts"]["posted"] == day(53)
    c = out["hiring"]["counts"]["provider_postings"]
    assert (c["corroborated"], c["listed_after_the_board"], c["events"]) == (1, 1, 0)


def test_the_leadership_search_asks_for_board_appointments_too():
    assert '"board of directors"' in dict((g, v) for g, _, v in web_news.GROUPS)["leadership"]
