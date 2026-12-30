"""Phase 2.4: seller relevance of company events, timing without fit, correlated events, and the order."""

import os

import pytest

from prospect.signals import assess, events, prioritize, relevance
from prospect.store import TABLES, Store

PG_URL = os.environ.get("TEST_DATABASE_URL")
NOW = 1_798_502_400.0  # 2026-12-29T00:00:00Z
DAY = 86400.0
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


# Three generic sellers: one sells to marketing teams, one staffs hourly shifts, one equips service counters.
CAMPAIGNS = relevance.lens({"summary": "B2B companies with an in-house demand generation team",
                            "workflow": "planning and optimizing demand generation campaigns across email and ads",
                            "seller_offering": "a campaign automation system for demand generation",
                            "offering_terms": ["campaign automation system"],
                            "workflow_technologies": ["marketing_automation"]},
                           buyer_roles=["VP of Marketing", "Head of Demand Generation"], seller={"company": "Seller A"})
SHIFTS = relevance.lens({"summary": "Event operators with recurring hourly staffing needs",
                         "workflow": "They run events and operations that require hourly labor across shifts",
                         "seller_offering": "a staffing platform for hourly workers",
                         "offering_terms": ["staffing platform"], "workflow_technologies": ["workforce_scheduling"]},
                        buyer_roles=["Director of Operations", "General Manager"], seller={"company": "Seller B"})
COUNTERS = relevance.lens({"summary": "Operators with beverage service",
                           "workflow": "Operating bars and lounges that serve cocktails to guests",
                           "seller_offering": "an automated cocktail system", "offering_terms": ["automated cocktail system"],
                           "workflow_technologies": ["reservations"]},
                          buyer_roles=["Food and Beverage Director"], seller={"company": "Seller C"})


def ev(type_, subtype, title, facts=None, days=10, credibility="first_party", strength=20, eid=None):
    return {"id": eid or f"{type_}:{title}", "company_id": CID, "type": type_, "subtype": subtype, "title": title,
            "occurred_at": None, "published_at": NOW - days * DAY, "first_observed_at": NOW, "credibility": credibility,
            "strength": strength, "facts": facts or {}}


def posting(title, days=10, **facts):
    return ev("hiring", "leadership_role" if facts.get("level") in ("executive", "management") else "role_posted",
              f"Posted “{title}”", {"role_title": title, "level": "individual_contributor", **facts}, days=days)


def grade(event, lz):
    return relevance.assess(event, lz, NOW)["relevance"]


# --- the same event, different sellers ------------------------------------------------------------------
@pytest.mark.parametrize("event, want", [
    (posting("Head of Growth Marketing", level="management"), ("direct", "irrelevant", "irrelevant")),
    (posting("Event Staff - Part Time"), ("irrelevant", "direct", "irrelevant")),
    (posting("Bartender - $15/hr + Tips"), ("irrelevant", "direct", "direct")),
    (posting("Account Executive"), ("indirect", "irrelevant", "irrelevant")),
    (posting("Senior Software Engineer"), ("irrelevant", "irrelevant", "irrelevant")),
    (ev("product_launch", "launch", "Acme launches a new analytics product", {"product": "analytics"}),
     ("indirect", "irrelevant", "irrelevant")),
    (ev("new_location", "opening", "Acme opens a new location downtown", {"place": "downtown"}),
     ("irrelevant", "indirect", "indirect")),
    (ev("technology", "in_use_stated", "A posting says its team works in a marketing automation tool",
        {"tool": "Automator", "category": "marketing_automation"}), ("direct", "irrelevant", "irrelevant")),
])
def test_the_same_event_gets_each_seller_s_own_grade(event, want):
    assert tuple(grade(event, lz) for lz in (CAMPAIGNS, SHIFTS, COUNTERS)) == want


def test_a_company_launching_the_seller_s_own_kind_of_offering_is_a_competitor_never_a_signal():
    a = relevance.assess(ev("product_launch", "launch", "Acme launches its campaign automation system"), CAMPAIGNS, NOW)
    assert a["relevance"] == "irrelevant" and a["competitor"] and "competitor" in a["reasoning"]


def test_appointments_a_board_seat_is_not_a_buyer_a_chief_executive_is_indirect_a_buying_leader_direct():
    board = ev("leadership", "appointment", "Acme names Jo Park to its board", {"role": "board of directors",
                                                                               "level": "board", "person": "Jo Park"})
    ceo = ev("leadership", "appointment", "Acme names Sam Lee CEO", {"role": "Chief Executive Officer",
                                                                     "level": "executive", "person": "Sam Lee"})
    cmo = ev("leadership", "appointment", "Acme names Ana Ruiz VP of Marketing", {"role": "VP of Marketing",
                                                                                  "level": "executive", "person": "Ana Ruiz"})
    assert [grade(e, CAMPAIGNS) for e in (board, ceo, cmo)] == ["irrelevant", "indirect", "direct"]
    assert grade(cmo, SHIFTS) == "irrelevant"  # a marketing leader is not a buyer of hourly staffing
    assert relevance.assess(cmo, CAMPAIGNS, NOW)["dimensions"]["buyer_role"]["match"]


def test_a_department_is_not_the_role_s_function_and_the_title_s_head_phrase_decides():
    assert grade(posting("Deal Strategy Manager", function="operations"), SHIFTS) == "irrelevant"
    assert relevance.role_function("Enterprise Account Executive, Growth") == "sales"
    assert relevance.role_function("People Operations Manager") == "people"
    assert relevance.role_function("Director, Growth Sales") == "sales"


def test_every_assessment_answers_the_five_questions_and_says_it_is_inferred():
    a = relevance.assess(posting("Head of Demand Generation", level="management"), CAMPAIGNS, NOW)
    assert set(a["dimensions"]) == {"offering", "segment", "workflow", "operational_need", "buyer_role"}
    assert a["basis"] == relevance.INFERRED and "inferred" in a["reasoning"]
    assert "Head of Demand Generation" in a["reasoning"] and "demand generation" in a["reasoning"].lower()


# --- what kind of fact, and timing ----------------------------------------------------------------------
def test_current_historical_planned_and_technology_indicators_are_told_apart():
    assert relevance.temporal(posting("Account Executive"), NOW) == "current"
    assert relevance.temporal(posting("Account Executive", active=False), NOW) == "historical"
    assert relevance.temporal(posting("Account Executive", days=120), NOW) == "historical"
    assert relevance.temporal(ev("business_expansion", "acquisition", "Acme Announces Intent to Acquire Beta"), NOW) == "planned"
    assert relevance.temporal(ev("technology", "in_use_stated", "x", {"tool": "T"}), NOW) == "technology_indicator"


def test_the_timing_score_has_no_fit_points_and_credibility_caps_the_tier():
    e = posting("Head of Demand Generation", days=3, level="management")
    e["strength"] = 30
    a = relevance.assess(e, CAMPAIGNS, NOW)
    t = prioritize.timing(e, a, ["https://acme.com/jobs/1", "https://jobs.example-board.com/acme/1"], NOW)
    assert t["parts"] == {"strength": 30, "relevance": 30, "recency": 10, "corroboration": 5}
    assert "fit" not in t["parts"] and t["score"] == 75 and t["tier"] == "act_now"
    third = {**e, "credibility": "third_party"}
    assert prioritize.timing(third, a, [], NOW)["tier"] == "this_week"
    old = posting("Head of Demand Generation", days=3, level="management", active=False)
    old["strength"] = 30
    assert prioritize.timing(old, relevance.assess(old, CAMPAIGNS, NOW), [], NOW)["tier"] == "watch"
    tool = ev("technology", "in_use_stated", "uses a tool", {"tool": "Automator", "category": "marketing_automation"},
              strength=35)
    assert prioritize.timing(tool, relevance.assess(tool, CAMPAIGNS, NOW), ["https://a.com", "https://b.com"],
                             NOW)["tier"] == "this_week"
    eng = posting("Senior Software Engineer")
    assert prioritize.timing(eng, relevance.assess(eng, CAMPAIGNS, NOW), [], NOW) is None


def _scored(events_, lz):
    out = []
    for e in events_:
        a = relevance.assess(e, lz, NOW)
        out.append((e, a, prioritize.timing(e, a, [], NOW)))
    return out


def test_correlated_postings_are_one_signal_and_the_account_takes_its_best_cluster_never_a_sum():
    many = [posting(f"Marketing Manager {i}", days=2 + i, function="marketing") for i in range(8)]
    launch = ev("product_launch", "launch", "Acme launches X", {"product": "X"}, days=2, strength=10)
    acct = prioritize.account(_scored([*many, launch], CAMPAIGNS), "High", NOW)
    assert acct["independent_signals"] == 2
    assert acct["clusters"][0]["events"] == 8 and acct["timing_score"] == max(c["score"] for c in acct["clusters"])
    assert acct["timing_score"] <= 80


def test_strong_signals_never_lift_needs_review_and_low_gets_no_timing():
    hot = [posting("VP of Marketing", days=1, level="executive", function="marketing")]
    hot[0]["strength"] = 35
    nr = prioritize.account(_scored(hot, CAMPAIGNS), "Needs review", NOW)
    assert nr["tier"] == "watch" and nr["caps"] and not nr["outreach_allowed"]
    assert prioritize.account(_scored(hot, CAMPAIGNS), "High", NOW)["tier"] == "act_now"
    low = prioritize.account(_scored(hot, CAMPAIGNS), "Low", NOW)
    assert low["tier"] is None and low["best"] is None


def test_the_order_is_fit_tier_then_signal_state_then_timing_then_fit_score_and_low_never_ranks():
    hot = _scored([posting("VP of Marketing", days=1, level="executive", function="marketing")], CAMPAIGNS)
    rows = [{"domain": "medium-hot.com", "fit": "Medium", "fit_score": 60, "timing": prioritize.account(hot, "Medium", NOW)},
            {"domain": "high-quiet.com", "fit": "High", "fit_score": 81, "timing": prioritize.account([], "High", NOW)},
            {"domain": "high-quiet2.com", "fit": "High", "fit_score": 90, "timing": prioritize.account([], "High", NOW)},
            {"domain": "high-hot.com", "fit": "High", "fit_score": 80, "timing": prioritize.account(hot, "High", NOW)},
            {"domain": "low-hot.com", "fit": "Low", "fit_score": 10, "timing": prioritize.account(hot, "Low", NOW)},
            {"domain": "review-hot.com", "fit": "Needs review", "fit_score": 40,
             "timing": prioritize.account(hot, "Needs review", NOW)}]
    o = prioritize.order(rows)
    assert [r["domain"] for r in o["ranked"]] == ["high-hot.com", "high-quiet2.com", "high-quiet.com", "medium-hot.com"]
    assert [r["domain"] for r in o["needs_review"]] == ["review-hot.com"]
    assert [r["domain"] for r in o["not_ranked"]] == ["low-hot.com"]
    # Without signals the order is fit tier then fit score, and companies without signals keep their order.
    bare = prioritize.order([{**r, "timing": None} for r in rows])
    assert [r["domain"] for r in bare["ranked"]] == ["high-quiet2.com", "high-quiet.com", "high-hot.com", "medium-hot.com"]


# --- storage: assessments apart from events -------------------------------------------------------------
def test_assessments_are_stored_once_per_event_and_segment_and_never_change_the_event(store):
    eid, _ = events.record(store, company_id=CID, type="hiring", subtype="leadership_role",
                           title="Posted “VP of Marketing”", key="vp", occurred_at=None, published_at=NOW - 2 * DAY,
                           date_meaning="posted", strength=30, credibility="first_party",
                           facts={"role_title": "VP of Marketing", "function": "marketing", "level": "executive"},
                           evidence=[{"observation_id": "o1", "source_url": "https://acme.com/jobs/1",
                                      "quote": "VP of Marketing"}], is_baseline=True, method="test", now=NOW)
    before = store.rows("events", id=eid)
    one = assess.company(store, CID, CAMPAIGNS, "run-1", "High", now=NOW)
    assess.company(store, CID, CAMPAIGNS, "run-1", "High", now=NOW)
    other = assess.company(store, CID, SHIFTS, "run-2", "High", now=NOW)
    assert one["events"][eid]["relevance"] == "direct" and other["events"][eid]["relevance"] == "irrelevant"
    rows = store.rows("signal_assessments", company_id=CID)
    assert len(rows) == 2 and {r["segment_key"] for r in rows} == {"run-1", "run-2"}
    assert rows[0]["dimensions"]["buyer_role"]["match"] in (True, False) and rows[0]["version"] == relevance.VERSION
    assert store.rows("events", id=eid) == before


def test_relevance_rules_name_no_company_industry_or_seller():
    import pathlib
    folder = pathlib.Path(relevance.__file__).parent
    for name in ("relevance.py", "prioritize.py", "assess.py"):
        text = (folder / name).read_text().lower()
        for term in ("nooks", "different.ai", "instawork", "artly", "barista", "stadium", "carnival", "venue",
                     "restaurant", "hotel", "hospitality", "coffee"):
            assert term not in text, (name, term)


def test_the_2_4_evaluation_is_reproducible_offline():
    import json

    from evals import relevance_eval
    got = relevance_eval.run()
    saved = json.loads(relevance_eval.OUT.read_text())
    for k in ("events", "grades_by_seller", "temporal", "cross_seller"):
        assert got[k] == saved[k], k
    for k in ("first_sample", "second_sample"):
        assert {x: got[k][x] for x in ("accuracy", "per_grade", "confusion")} == \
               {x: saved[k][x] for x in ("accuracy", "per_grade", "confusion")}
    for s in got["prioritization"]:
        assert got["prioritization"][s]["order_without_signals_unchanged"] is True
        assert got["prioritization"][s]["ranked"] == saved["prioritization"][s]["ranked"]


def test_hourly_postings_are_one_push_to_staff_whatever_the_board_s_department():
    shifts = [posting("Bartender - $15/hr", function="people"), posting("Event Staff - Part Time", function="operations"),
              posting("Concessions Cashier", days=12)]
    manager = posting("Operations Manager", level="management", function="operations")
    keys = {prioritize.cluster_key(e) for e in shifts}
    assert keys == {"hiring:frontline"} and prioritize.cluster_key(manager) == "hiring:operations"
    assert prioritize.account(_scored([*shifts, manager], SHIFTS), "High", NOW)["independent_signals"] == 2


def test_funding_reported_by_the_company_a_provider_and_a_report_is_one_signal():
    rounds = [ev("funding", "series_b", "Acme raises $40M Series B", {"amount": "$40000000"}, credibility=c, eid=c)
              for c in ("first_party", "structured_record", "third_party")]
    acct = prioritize.account(_scored(rounds, CAMPAIGNS), "High", NOW)
    assert acct["independent_signals"] == 1 and acct["clusters"][0]["events"] == 3
