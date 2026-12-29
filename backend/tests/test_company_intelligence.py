"""Phase 1a: the company intelligence layer. Identity, observations with history, the provider
contract, website facts, facts as criterion evidence, and research reusing them.

Store-backed tests run on SQLite and, when TEST_DATABASE_URL is set, on Postgres."""

import json
import os
import pathlib
import re
import sqlite3

import pytest

from prospect import companies, fact_checks, intelligence, observations, site_facts, sources
from prospect.icp import ICP, Criterion
from prospect.scoring import score_company
from prospect.scraper import Page
from prospect.store import MIGRATIONS, SCHEMA_VERSION, TABLES, Store

PG_URL = os.environ.get("TEST_DATABASE_URL")
DAY = 86400
T0 = 1_800_000_000.0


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
    clear()  # the database is shared with other tests (runs and spending among them)


def obs(attribute="employee_count", value=None, category="headcount", key=None, url="https://acme.com/about",
        quote="Acme has 1,200 employees.", verification="verified_quote"):
    return {"category": category, "attribute": attribute, "value": value or {"min": 1200, "max": 1200, "self": True},
            "key": key, "source_url": url, "evidence": {"quote": quote}, "verification": verification,
            "method": "rule:test"}


# --- storage and migrations -------------------------------------------------------------------------
def test_a_database_from_before_phase_1a_gains_the_new_tables_and_keeps_its_data(tmp_path):
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)  # the tables as they were before Phase 1a, with data
    conn.execute("CREATE TABLE research_cache (domain TEXT, criteria_hash TEXT, created_at REAL, data TEXT, "
                 "PRIMARY KEY (domain, criteria_hash))")
    conn.execute("CREATE TABLE meta (key TEXT, data TEXT, PRIMARY KEY (key))")
    conn.execute("INSERT INTO research_cache VALUES ('acme.com', 'h', 1.0, '{\"answers\": {}}')")
    conn.commit()
    conn.close()
    s = Store(path)
    assert s.get_meta("schema_version") == SCHEMA_VERSION
    with s._db() as db:
        assert db.execute("SELECT data FROM research_cache").fetchone()["data"] == '{"answers": {}}'
        names = {r["name"] for r in db.execute("SELECT name FROM sqlite_master WHERE type IN ('table', 'index')")}
    assert {"companies", "company_aliases", "identity_matches", "sources", "observations", "coverage_checks",
            "observations_company"} <= names
    assert Store(path).migrate() == SCHEMA_VERSION  # applied once: opening again changes nothing


def test_migrations_run_once_and_in_order(store):
    store.put_meta("schema_version", 0)  # as a database from before them
    assert store.migrate() == SCHEMA_VERSION == MIGRATIONS[-1][0]  # CREATE INDEX IF NOT EXISTS: safe again
    assert store.get_meta("schema_version") == SCHEMA_VERSION and store.migrate() == SCHEMA_VERSION


def test_company_tables_name_no_seller():
    for table in ("companies", "company_aliases", "identity_matches", "sources", "observations", "coverage_checks"):
        assert not re.search(r"seller|segment|fit|icp", TABLES[table][0], re.I), table


# --- identity ---------------------------------------------------------------------------------------
def test_one_company_per_domain_whatever_the_spelling(store):
    a = companies.resolve(store, "https://WWW.Acme.com/about", name="Acme", name_verified=True, now=T0)
    b = companies.resolve(store, "acme.com", name="Acme Inc.", now=T0)
    c = companies.resolve(store, "http://acme.com/", now=T0)
    assert a == b == c == "acme.com" and len(store.rows("companies")) == 1
    assert store.row("companies", id="acme.com")["domain_verified"] == 1


def test_a_redirect_makes_the_asked_domain_an_alias(store):
    cid = companies.resolve(store, "acme-old.com", final_url="https://www.acme.com/", now=T0)
    assert cid == "acme.com"
    assert companies.lookup(store, "acme-old.com")["id"] == "acme.com"
    assert companies.resolve(store, "acme-old.com", now=T0) == "acme.com" and len(store.rows("companies")) == 1


def test_names_alone_never_merge_and_uncertain_matches_stay_apart(store):
    companies.resolve(store, "acme.com", name="Acme Corp", name_verified=True, now=T0)
    other = companies.resolve(store, "acme.co.uk", name="Acme", name_verified=True, now=T0)
    assert other == "acme.co.uk" and len(store.rows("companies")) == 2
    m = companies.matches(store, "acme.co.uk")
    assert [x["kind"] for x in m] == ["same_name_other_domain"] and m[0]["candidate"] == "acme.com"
    sub = companies.resolve(store, "shop.acme.com", now=T0)
    assert sub == "shop.acme.com" and [x["kind"] for x in companies.matches(store, sub)] == ["subdomain_of_known"]
    companies.reject_match(store, m[0]["id"], now=T0)
    assert companies.matches(store, "acme.co.uk") == []


def test_an_unverified_name_is_shown_but_isnt_an_alias(store):
    companies.resolve(store, "acme.com", name="Acme", now=T0)
    assert store.row("companies", id="acme.com")["name"] == "Acme"
    assert store.rows("company_aliases", kind="name") == []


def test_confirming_a_match_merges_without_losing_history(store):
    companies.resolve(store, "acme.com", name="Acme", name_verified=True, now=T0)
    companies.resolve(store, "acme.co.uk", name="Acme", name_verified=True, now=T0)
    observations.record(store, "acme.co.uk", [obs()], now=T0)
    match = companies.matches(store, "acme.co.uk")[0]
    companies.confirm_match(store, match["id"], now=T0 + 1)
    gone = store.row("companies", id="acme.co.uk")
    assert gone["status"] == "merged" and gone["merged_into"] == "acme.com"  # kept, pointing at the survivor
    assert companies.lookup(store, "acme.co.uk")["id"] == "acme.com"
    assert [o["company_id"] for o in observations.current(store, "acme.com")] == ["acme.com"]


def test_a_subsidiary_stays_its_own_company_and_links_its_parent_only_when_the_page_links_it(store):
    companies.resolve(store, "widgets.com", now=T0)
    assert companies.note_parent(store, "widgets.com", "Acme Holdings", ["https://www.acme.com/"],
                                 "Widgets is a subsidiary of Acme Holdings.", "https://widgets.com/about", now=T0) == "acme.com"
    assert store.row("companies", id="widgets.com")["parent_id"] == "acme.com"
    assert len(store.rows("companies")) == 2
    companies.resolve(store, "gadgets.com", now=T0)
    assert companies.note_parent(store, "gadgets.com", "Mega Group", [], "Gadgets is part of the Mega Group family.",
                                 "https://gadgets.com/about", now=T0) is None
    assert [m["kind"] for m in companies.matches(store, "gadgets.com")] == ["parent_named"]
    assert companies.note_parent(store, "sedgwick-like.com", "Sedgwick Like", [], "q", "u", now=T0) is None  # itself


# --- observations and history -------------------------------------------------------------------------
def test_every_observation_carries_value_source_evidence_dates_verification_and_policy(store):
    out = observations.record(store, "acme.com", [obs()], source_id="s1", now=T0)
    o = observations.by_ids(store, out["ids"], as_of=T0)[0]
    assert o["value"]["min"] == 1200 and o["source_url"] == "https://acme.com/about" and o["source_id"] == "s1"
    assert o["evidence"]["quote"] and o["verification"] == "verified_quote"
    assert o["observed_at"] == o["first_seen_at"] == o["last_checked_at"] == T0
    assert o["refresh_policy"] == "monthly" and o["stale"] is False


def test_bad_observations_are_refused():
    for bad in ({**obs(), "category": "gossip"}, {**obs(), "verification": "guessed"},
                {**obs(), "evidence": {}}, {**obs(), "refresh_policy": "never"}):
        with pytest.raises(ValueError):
            observations.validate(bad)


def test_the_same_fact_seen_again_is_one_row_with_later_dates(store):
    first = observations.record(store, "acme.com", [obs()], now=T0)
    again = observations.record(store, "acme.com", [obs()], now=T0 + 5 * DAY)
    assert first["ids"] == again["ids"] and again["confirmed"] == 1 and again["new"] == 0
    o = observations.by_ids(store, first["ids"])[0]
    assert o["first_seen_at"] == T0 and o["last_checked_at"] == T0 + 5 * DAY


def test_a_changed_value_supersedes_the_old_and_keeps_headcount_history(store):
    observations.record(store, "acme.com", [obs(value={"min": 1200, "max": 1200})], now=T0)
    observations.record(store, "acme.com", [obs(value={"min": 1500, "max": 1500}, quote="Acme has 1,500 employees.")],
                        now=T0 + 40 * DAY)
    hist = observations.history(store, "acme.com", "headcount", "employee_count")
    assert [h["value"]["min"] for h in hist] == [1200, 1500]
    assert hist[0]["valid_until"] == T0 + 40 * DAY and hist[0]["superseded_by"] == hist[1]["id"]
    assert [o["value"]["min"] for o in observations.current(store, "acme.com")] == [1500]


def test_a_fact_gone_from_a_reread_page_is_closed_not_deleted_and_can_come_back(store):
    post = obs("job_posting", {"title": "Line Cook", "function": "other", "work_types": []}, "hiring", key="line cook",
               url="https://acme.com/careers", quote="Line Cook")
    observations.record(store, "acme.com", [post], source_id="w", now=T0)
    out = observations.record(store, "acme.com", [], source_id="w", pages_read=["https://acme.com/careers"],
                              categories_checked=["hiring"], now=T0 + DAY)
    assert out["removed"] == 1 and observations.current(store, "acme.com") == []
    assert len(observations.history(store, "acme.com", "hiring", "job_posting")) == 1  # kept
    observations.record(store, "acme.com", [], source_id="w", pages_read=["https://acme.com/other"],
                        categories_checked=["hiring"], now=T0 + 2 * DAY)  # another page: nothing closed
    back = observations.record(store, "acme.com", [post], source_id="w", now=T0 + 3 * DAY)
    assert back["confirmed"] == 1 and observations.current(store, "acme.com")[0]["evidence"]["reappeared_at"] == T0 + 3 * DAY


def test_stale_facts_are_kept_and_marked(store):
    post = obs("work_type", {"type": "hourly"}, "hiring", key="hourly", quote="Hourly, $18/hr")
    out = observations.record(store, "acme.com", [post], now=T0)  # hiring: page_7d
    assert observations.by_ids(store, out["ids"], as_of=T0 + 6 * DAY)[0]["stale"] is False
    assert observations.by_ids(store, out["ids"], as_of=T0 + 8 * DAY)[0]["stale"] is True
    assert observations.current(store, "acme.com", as_of=T0 + 8 * DAY)[0]["stale"] is True


def test_first_party_usage_is_never_mixed_with_public_facts(store):
    usage = {"category": "first_party_usage", "attribute": "product_usage", "value": {"metric": "seats", "n": 4},
             "source_url": None, "evidence": {"record": "crm:1"}, "verification": "structured_record",
             "method": "connector:test"}
    observations.record(store, "acme.com", [usage, obs()], now=T0)
    assert [o["category"] for o in observations.current(store, "acme.com")] == ["headcount"]
    assert len(observations.current(store, "acme.com", include_private=True)) == 2


# --- providers ----------------------------------------------------------------------------------------
class KeyedProvider:
    key, categories, verification, refresh_policy = "keyed_test", ("hiring", "funding"), "structured_record", "monthly"

    def available(self):
        return False, "no KEYED_TEST_KEY"

    def lookup(self, company_id, categories, context):  # pragma: no cover - never called without a key
        raise AssertionError("called without a key")


def test_a_provider_without_a_key_is_reported_not_available_never_an_error(store):
    sources.register(KeyedProvider())
    try:
        results, states = sources.gather("acme.com", ["funding", "hiring"], {"pages": [], "site": {}})
        assert ("keyed_test", "not available: no KEYED_TEST_KEY") in states["funding"]
        # Paid providers are never run by research's own pass: they say so (prospect/retrieval.py asks them).
        assert {k: v for k, v in states["funding"] if k != "keyed_test"} == {
            "theirstack": "not requested: paid, used only for open criteria",
            "tavily": "not requested: paid, used only for open criteria"}
        assert ("website", "checked") in states["hiring"]
        intelligence.refresh(store, "https://acme.com", pages=[Page("https://acme.com", "homepage", "Acme", "Acme.")],
                             now=T0)
        cov = observations.coverage(store, "acme.com")
        assert cov["funding"]["state"] == "not_available"  # insufficient coverage, never "nothing found"
        assert cov["hiring"]["state"] == "not_found" and "website: checked" in cov["hiring"]["sources_used"]
    finally:
        sources.unregister("keyed_test")


# --- website facts by rules -------------------------------------------------------------------------
def page(text, kind="about", url="https://acme.com/about", assets=None):
    return Page(url, kind, "Acme", text, assets=assets)


def facts(*pages_):
    return site_facts.extract(list(pages_))


def test_stated_headcount_is_read_and_pricing_or_customer_numbers_are_not():
    got = facts(page("We are a team of 240 people.\nOver 1,200 employees worldwide.\n"
                     "The first 50 employees are on us.\nTrusted by 10,000 customers and 5,000 people use it daily."))
    counts = [(o["value"]["min"], o["value"]["self"]) for o in got if o["attribute"] == "employee_count"]
    assert sorted(counts) == [(240, True), (1200, False)]
    assert {o["value"]["phrase"] for o in got if o["attribute"] == "employee_count"} == {"240 people",
                                                                                          "Over 1,200 employees"}
    others = facts(page("Built for businesses with 50 employees or more."))
    assert [o for o in others if o["attribute"] == "employee_count"] == []


def test_locations_headquarters_and_addresses_but_not_customers_sites():
    got = facts(page("Headquartered in Austin, Texas.\nWe run 14 locations across the region.\n"
                     "Now servicing 10,000 locations for our customers.\n500 Main St, Denver, CO 80202"))
    by = {(o["attribute"], json.dumps(o["value"], sort_keys=True)) for o in got}
    assert any(a == "headquarters" and "Austin" in v for a, v in by)
    assert [o["value"]["min"] for o in got if o["attribute"] == "location_count"] == [14]
    assert [o["value"]["place"] for o in got if o["attribute"] == "location"] == ["Denver, CO"]


def test_job_postings_and_kinds_of_work_come_from_careers_pages_only():
    careers = page("Join our team\nNow hiring!\nLine Cook - Part Time\nSenior Marketing Manager\nPartners\n"
                   "Analyst Reports\nEvent Server\n$18 per hour plus tips\nFlexible schedules and great perks",
                   kind="careers", url="https://acme.com/careers")
    got = facts(careers)
    titles = [o["value"]["title"] for o in got if o["attribute"] == "job_posting"]
    assert titles == ["Line Cook - Part Time", "Senior Marketing Manager", "Event Server"]
    assert {o["value"]["function"] for o in got if o["attribute"] == "job_posting"} == {"other", "marketing"}
    assert {o["value"]["type"] for o in got if o["attribute"] == "work_type"} == {"part_time", "hourly"}
    vendor = page("Our servers and bartenders work hourly shifts.", kind="homepage", url="https://acme.com")
    assert [o for o in facts(vendor) if o["category"] == "hiring"] == []  # the work it sells, not its own jobs


def test_no_events_and_earnings_calls_arent_activities_and_a_domain_isnt_a_careers_page():
    none = facts(page("There are no upcoming events at this time.\nQ2 results conference call on May 3"))
    assert [o for o in none if o["category"] == "business_activity"] == []
    about = Page("https://jobsy.example/about", "about", "Jobsy", "We fill hourly shifts for venues.")
    assert [o for o in facts(about) if o["category"] == "hiring"] == []


def test_business_activities_and_parent_company():
    got = facts(page("Watch our upcoming webinars on growth.\nDownload the 2026 benchmark report\n"
                     "Host your next event in our private event spaces.\nWe welcome 2 million visitors a year.\n"
                     "Acme is a subsidiary of Mega Holdings.\nRead case study"))
    attrs = {o["attribute"] for o in got}
    assert {"webinars", "gated_content", "hosts_events", "volume", "parent_company"} <= attrs
    assert next(o for o in got if o["attribute"] == "volume")["value"] == {"count": 2_000_000, "unit": "visitors",
                                                                           "period": "year"}


def test_technology_is_observed_on_site_never_quoted():
    got = facts(page("Hi", kind="homepage", url="https://acme.com", assets=["https://js.hs-scripts.com/1.js"]))
    tech = [o for o in got if o["category"] == "technology"]
    assert tech and tech[0]["verification"] == "observed_on_site" and tech[0]["evidence"]["asset"]


def test_fact_pages_are_chosen_one_per_kind_and_skip_pages_read():
    links = [("https://acme.com/about-us", "About"), ("https://acme.com/careers", "Careers"),
             ("https://acme.com/jobs", "Jobs"), ("https://acme.com/blog/post", "Post"),
             ("https://acme.com/events", "Events"), ("https://acme.com/pricing", "Pricing"),
             ("https://boards.greenhouse.io/acme", "Open roles")]
    got = site_facts.fact_links(links, read=["https://acme.com/about-us"])
    assert got == [("https://acme.com/jobs", "careers"), ("https://boards.greenhouse.io/acme", "job_board"),
                   ("https://acme.com/events", "events")]


def test_the_rules_name_no_company_industry_or_seller():
    source = " ".join((pathlib.Path(__file__).parents[1] / "prospect" / n).read_text()
                      for n in ("site_facts.py", "fact_checks.py", "companies.py", "observations.py", "intelligence.py"))
    for term in ("demand generation platform", "robotic", "barista", "instawork", "artly", "different.ai"):
        assert term not in source.lower(), term


# --- facts as criterion evidence ---------------------------------------------------------------------
def crit(cid, label, required=True, basis="fit", weight=50, description=""):
    return Criterion(id=cid, label=label, description=description or label, weight=weight, required=required,
                     basis=basis)


def stored(*items, as_of=T0):
    return [{**o, "id": f"o{i}", "valid_until": None, "stale": False, "last_checked_at": as_of}
            for i, o in enumerate(items)]


HOURLY = obs("work_type", {"type": "hourly"}, "hiring", key="hourly", quote="Servers: $18 per hour plus tips",
             url="https://acme.com/careers")
POST = obs("job_posting", {"title": "Demand Generation Manager", "function": "marketing", "work_types": []}, "hiring",
           key="dgm", quote="Demand Generation Manager", url="https://acme.com/careers")
TECH = {"category": "technology", "attribute": "marketing_automation", "value": {"tool": "HubSpot", "level": "adopted"},
        "source_url": "https://acme.com", "evidence": {"asset": "https://js.hs-scripts.com/1.js"},
        "verification": "observed_on_site", "method": "rule:test"}


def test_each_fact_kind_gets_its_level_and_technology_is_never_direct():
    o = stored(obs(), HOURLY, POST, TECH,
               obs("webinars", {"mentions": 3}, "business_activity", key="webinars", quote="Upcoming webinars"),
               obs("location_count", {"min": 14, "max": 14, "noun": "locations", "phrase": "14 locations"},
                   "firmographic", quote="We run 14 locations"))
    cases = {"Mid-market or enterprise size": ("confirmed", "direct", "size"),
             "Hourly workforce": ("confirmed", "direct", "hourly_work"),
             "In-house marketing team": ("confirmed", "direct", "function"),
             "Hosts webinars": ("confirmed", "direct", "activity"),
             "Multiple locations": ("confirmed", "direct", "locations"),
             "Uses marketing automation": ("confirmed", "indirect", "technology"),
             "Multi-channel campaigns": ("confirmed", "indirect", "campaign_channels"),
             "B2B marketing focus": None}
    for label, want in cases.items():
        got = fact_checks.evaluate(crit("c", label), o)
        assert (got and (got["status"], got["strength"], got["check"])) == want, label
    tech_only = fact_checks.evaluate(crit("c", "Multi-channel campaigns"), stored(TECH, {**TECH, "attribute":
                                                                                         "advertising_tracking"}))
    assert tech_only is None  # technology alone never establishes the work
    # Account targeting needs an account-based tool on the site; webinars and marketing automation don't show it.
    assert fact_checks.evaluate(crit("c", "Target account marketing"), o) is None
    abm = {**TECH, "attribute": "account_based_marketing", "value": {"tool": "6sense", "level": "adopted"}}
    got = fact_checks.evaluate(crit("c", "Target account marketing"), o + stored(abm))
    assert (got["status"], got["strength"], got["check"]) == ("confirmed", "indirect", "campaign_channels")


def test_only_the_companys_own_statement_of_its_size_contradicts():
    small_self = obs(value={"min": 40, "max": 40, "self": True, "phrase": "we are 40 people"}, quote="We are 40 people")
    small_other = obs(value={"min": 40, "max": 40, "self": False, "page_kind": "homepage", "phrase": "40 employees"},
                      quote="40 employees")
    c = crit("c", "Mid-market or enterprise size")
    assert fact_checks.evaluate(c, stored(small_self))["status"] == "rejected"
    assert fact_checks.evaluate(c, stored(small_other)) is None  # not stated as its own: never against it
    assert fact_checks.evaluate(c, [{**stored(small_self)[0], "stale": True}]) is None


def icp(*criteria, workflow=None):
    return ICP(summary="Event venues", criteria=list(criteria), workflow=workflow, seller_offering="x" if workflow else None)


def test_facts_fill_open_answers_and_never_override_a_direct_reading_or_a_rejection():
    ic = icp(crit("hourly", "Hourly workforce"), crit("size", "Mid-market or enterprise size", required=False))
    o = stored(HOURLY, obs())
    unknown = {"hourly": {"status": "unknown"}, "size": {"status": "unknown"}}
    before = score_company({"status": "done", "answers": unknown}, ic)
    after = score_company({"status": "done", "answers": unknown, "observations": o}, ic)
    assert before["fit"] == "Needs review" and after["fit"] == "High"
    assert all(b["from_facts"] and b["observation_ids"] for b in after["breakdown"])
    assert "Company facts used: Hourly workforce" in after["explanation"]
    rejected = {"hourly": {"status": "rejected", "strength": "direct", "quote": "We use no hourly staff"},
                "size": {"status": "unknown"}}
    assert score_company({"status": "done", "answers": rejected, "observations": o}, ic)["fit"] == "Low"


def test_research_from_before_phase_1a_scores_exactly_as_it_did():
    ic = icp(crit("hourly", "Hourly workforce"))
    company = {"status": "done", "answers": {"hourly": {"status": "unknown"}}}
    assert score_company(company, ic) == score_company({**company, "observations": []}, ic)


def test_a_stored_fact_never_rescues_a_competitor():
    ic = icp(crit("hourly", "Hourly workforce"), workflow="staffs hourly shifts for its events")
    ic.offering_terms = ["staffing app"]
    m = {"status": "in_segment", "quote": "Shiftly is a staffing app for venues", "source_url": "https://x",
         "sells": "a staffing app", "overlap": "same", "overlap_quote": "Shiftly is a staffing app for venues"}
    out = score_company({"status": "done", "answers": {"hourly": {"status": "unknown"}}, "membership": m,
                         "observations": stored(HOURLY)}, ic)
    assert out["fit"] == "Low" and out["qualification"]["role"]["answer"] == "competitor"


def test_facts_can_show_the_workflow_for_a_buyer_and_technology_cannot():
    ic = icp(crit("hourly", "Hourly workforce", weight=100), workflow="staffs hourly shifts at its venues")
    m = {"status": "in_segment", "quote": "Acme runs three venues", "source_url": "https://x", "overlap": "none"}
    base = {"status": "done", "answers": {"hourly": {"status": "unknown"}}, "membership": m}
    with_fact = score_company({**base, "observations": stored(HOURLY)}, ic)
    assert with_fact["qualification"]["workflow"]["level"] == "direct" and with_fact["fit"] == "High"
    tech_only = score_company({**base, "observations": stored({**TECH, "attribute": "workforce_scheduling"})}, ic)
    assert tech_only["qualification"]["workflow"]["level"] in ("weak", "unknown") and tech_only["fit"] == "Needs review"


# --- research: facts refreshed alongside, reused across sellers, cited by the run --------------------
class SiteFetcher:
    """Serves a small website; counts requests."""
    pages = {"https://acme.com/careers": "<html><title>Careers</title><body><p>Join our team</p><p>Banquet Server</p>"
                                         "<p>Part-time, $18 per hour</p></body></html>",
             "https://acme.com/about": "<html><title>About</title><body><p>We are a team of 300 people.</p></body></html>"}
    requests = []

    def __init__(self, origin):
        self.origin = origin

    def get(self, url, kinds=("html",)):
        SiteFetcher.requests.append(url)
        if url not in self.pages:
            raise RuntimeError("404")
        return self.pages[url], url


def acme_site():
    home = Page("https://acme.com", "homepage", "Acme Events", "Acme Events runs three venues.", assets=[])
    site = {"favicon": None, "links": [], "hosts": [], "pages": [{"url": home.url, "kind": "homepage", "title": home.title,
                                                                    "text": home.text, "assets": []}],
            "link_texts": [["https://acme.com/careers", "Careers"], ["https://acme.com/about", "About"]]}
    return home, site


def test_a_second_seller_reuses_fresh_facts_without_fetching(store):
    from prospect.evidence import Fetchers
    SiteFetcher.requests = []
    home, site = acme_site()
    first = intelligence.refresh(store, "https://acme.com", name="Acme Events", site=site, pages=[home],
                                 fetchers=Fetchers(SiteFetcher), now=T0)
    assert first["requests"] == 2 and not first["reused"] and len(first["observation_ids"]) >= 3
    n = len(SiteFetcher.requests)
    second = intelligence.refresh(store, "https://acme.com", name="Acme Events", site=site, pages=[home],
                                  fetchers=Fetchers(SiteFetcher), now=T0 + DAY)
    assert second["reused"] and second["requests"] == 0 and len(SiteFetcher.requests) == n
    assert sorted(second["observation_ids"]) == sorted(first["observation_ids"])
    stale = intelligence.refresh(store, "https://acme.com", site=site, pages=[home], fetchers=Fetchers(SiteFetcher),
                                 now=T0 + 8 * DAY)  # past the website's 7-day policy: read again
    assert not stale["reused"]


def test_research_cites_company_facts_and_the_run_scores_with_them(store, monkeypatch):
    from prospect import research
    from prospect.evidence import site_record
    from prospect.scraper import ScrapeResult
    from tests.helpers import FakeClient

    SiteFetcher.requests = []
    home, site = acme_site()

    def scrape(url, **_):
        r = ScrapeResult(url, pages=[home], favicon=None)
        r.link_texts = site["link_texts"]
        return r

    ic = icp(crit("hourly", "Hourly workforce"), crit("venues", "Event venues", required=False))
    from tests.helpers import acme_research
    parsed = acme_research(company_name="Acme Events", answers=[])
    client = FakeClient(parsed)
    r = research.Researcher(store, client_factory=lambda: client, scrape=scrape, fetcher_factory=SiteFetcher)
    run_id = r.create("p", ic, research.prepare_companies(["https://acme.com"], url_check=lambda u: None))
    r.run(run_id, ic, store.get_run(run_id)["companies"])
    company = store.get_run(run_id)["companies"][0]
    assert company["status"] == "done", company.get("error")
    assert company["facts"]["observation_ids"] and company["facts"]["company_id"] == "acme.com"
    view = research.run_view(store.get_run(run_id), store)
    hourly = next(b for b in view["companies"][0]["breakdown"] if b["criterion_id"] == "hourly")
    assert hourly["from_facts"] and hourly["evidence"] == "direct"
    # The research cache holds the seller's reading only: company facts live apart.
    cached = [json.loads(row["data"]) for row in store.rows("research_cache")]
    assert cached and all("facts" not in c and "observations" not in c for c in cached)
