"""Buyer accuracy: a prospect is a company that does the work the seller's offering supports, not
one that resembles the seller's customers, sells the same thing, or sells to the people who do it.

  - segments: logo-only names are never the basis of a segment or its rank; while the seller
    confirms customers, a segment cites them; every segment names the workflow and buyer roles;
  - relationships: investors and press are told apart from partners and customers, and "Partners"
    in an organisation's own name isn't a partnership;
  - scoring: a company that sells the seller's kind of offering is Low (a competitor) unless its
    site shows it also does the work; High and Medium need a quoted passage showing the work;
  - discovery: the request separates having a function from selling to it and asks for a spread
    of industries; vendors to the function are checked after the others (the production case
    "B2B software companies with enterprise sales teams");
  - replies: results come best first, and a reply presenting a Needs review company as strong or
    calling a logo-only name a customer is sent back.

The sellers and prospects come from evals/seller_fixtures.py (invented except the sellers' own names).
"""

import tempfile
from types import SimpleNamespace

import pytest

from evals import seller_eval
from evals.seller_fixtures import ARTLY, DIFFERENT, SELLERS
from prospect import claims, customers, discovery, state, toolkit
from prospect.enrichment import Evidence, SegmentAnswer, verify_segment
from prospect.icp import build_icp
from prospect.policy import Policy
from prospect.scoring import score_company
from prospect.scraper import Page


@pytest.fixture(autouse=True)
def no_delay(monkeypatch):
    monkeypatch.setattr("prospect.config.DELAY_BETWEEN_REQUESTS", 0)


@pytest.fixture
def tmp():
    with tempfile.TemporaryDirectory() as d:
        yield d


def saved(seller, tmp):
    ctx, _, _ = seller_eval.context(seller, tmp)
    shown, _ = seller_eval.read_like_an_agent(ctx, seller)
    seller_eval.save_profile(ctx, seller, shown)
    return ctx


def target(seller, *drafts):
    return {**drafts[0], "seller": seller["company"], "location": None, "other_segments": list(drafts[1:]),
            "assumptions": []}


# ---------------------------------------------------------------------------
# Segments
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("seller", [ARTLY, DIFFERENT], ids=["artly", "different"])
def test_a_segment_built_on_logo_only_names_is_refused(seller, tmp):
    ctx = saved(seller, tmp)
    logo = seller["truth"]["logo_draft"]
    error = toolkit.set_target(ctx, target(seller, logo))["error"]
    assert f"'{logo['segment']}' rests only on names the seller's site shows without a relationship" in error
    assert "a logo says nothing about who buys or why" in error
    # Offered beside a supported segment, it is still refused: the agent drops it and goes on.
    assert "rests only on names" in toolkit.set_target(ctx, target(seller, logo, seller["truth"]["evidence"][0]))["error"]


def test_logos_earn_no_rank_so_they_never_lift_a_segment_above_a_supported_one(tmp):
    ctx = saved(ARTLY, tmp)
    seller = ctx.session["seller"]
    logo = {**ARTLY["truth"]["logo_draft"], "fact_evidence": ["Barista Bot"]}  # one fact: no longer logo-only
    campuses = ARTLY["truth"]["evidence"][0]
    # The logo segment claims high accessibility and lists its logos first; the campus one is gated by a need.
    ranked = toolkit.rank_segments([logo, campuses], seller)
    assert [d["segment"] for d, _ in ranked] == [campuses["segment"], logo["segment"]]
    assert ranked[1][1]["shown"] == ["Microsoft", "Intel", "Nvidia"]  # kept with the evidence, for the reader
    points = lambda d: toolkit.rank_segments([d], seller)[0][1]["points"]  # noqa: E731
    assert points(logo) == points({**logo, "customer_evidence": []})  # the logos earn nothing


def test_while_the_seller_confirms_customers_a_segment_must_cite_them(tmp):
    ctx = saved(DIFFERENT, tmp)
    first = {**DIFFERENT["truth"]["evidence"][0], "customer_evidence": []}
    error = toolkit.set_target(ctx, target(DIFFERENT, first))["error"]
    assert "no segment cites any in customer_evidence" in error
    assert "the need they bought it for" in error


def test_every_segment_names_its_workflow_and_buyer_roles(tmp):
    ctx = saved(DIFFERENT, tmp)
    first = DIFFERENT["truth"]["evidence"][0]
    no_roles = toolkit.set_target(ctx, target(DIFFERENT, {**first, "buyer_roles": []}))["error"]
    assert "name 1-4 buyer_roles, the people who own that work" in no_roles
    no_work = toolkit.set_target(ctx, target(DIFFERENT, {**first, "workflow": " "}))["error"]
    assert "say in workflow what work these organisations do themselves" in no_work
    ok = toolkit.set_target(ctx, target(DIFFERENT, first))
    assert "error" not in ok
    t = ctx.session["target"]
    assert t["workflow"] == first["workflow"] and ctx.session["buyer_roles"] == list(first["buyer_roles"])
    assert ok["icp"]["workflow"] == first["workflow"] and "AI marketing system" in ok["icp"]["seller_offering"]


def test_a_segment_resting_on_no_fact_or_confirmed_customer_is_refused(tmp):
    ctx = saved(DIFFERENT, tmp)
    arbitrary = {**DIFFERENT["truth"]["arbitrary"], "fact_evidence": [], "customer_evidence": []}
    error = toolkit.set_target(ctx, target(DIFFERENT, arbitrary, DIFFERENT["truth"]["evidence"][0]))["error"]
    assert f"'{arbitrary['segment']}' cites no saved fact or confirmed customer" in error


# ---------------------------------------------------------------------------
# Relationships
# ---------------------------------------------------------------------------

def test_investors_and_press_are_neither_partners_nor_customers():
    assert customers.relation_heading("Backed by the best") == "investor"
    assert customers.relation_heading("Our investors") == "investor"
    assert customers.relation_heading("As featured in") == "press"
    assert customers.relation_heading("Our partners") == "partner"
    assert customers.relation_heading("Trusted by teams at") is None
    # "Partners" in a name isn't a partnership; partner wording outside the name is.
    assert not customers.says_partner("Lightspeed Venture Partners logo", "Lightspeed Venture Partners")
    assert customers.says_partner("Logo of Workday, an Artly partner.", "Workday")
    invested = [{"heading_says": "investor", "says_partner": False, "under_partners": False}]
    assert toolkit._shown_as(invested) == "investor"
    named = [{"says_partner": False, "under_partners": True}]
    assert toolkit._shown_as(named) is None                    # a loose heading never upgrades a logo
    assert toolkit._shown_as(named, heading_partner=True) == "partner"  # but it downgrades a customer claim


def test_a_reply_may_call_only_confirmed_customers_customers():
    seller = {"company": "Acme", "customers": [
        {"name": "Globex", "relationship": "customer", "verified": True},
        {"name": "Initech", "relationship": "mentioned", "verified": True},
        {"name": "Hooli Ventures", "relationship": "investor", "verified": True}]}
    assert not claims.unsupported_relations("Globex is an Acme customer.", seller)
    assert [r["name"] for r, _ in claims.unsupported_relations("Initech uses Acme for its cafes.", seller)] == ["Initech"]
    assert claims.unsupported_relations("Acme's customers include Hooli Ventures.", seller)
    assert not claims.unsupported_relations("Acme's site shows Initech's logo, not a confirmed customer.", seller)
    assert not claims.unsupported_relations("Initech uses robots.", seller)  # not about the seller


# ---------------------------------------------------------------------------
# Scoring: competitors, workflow evidence, benefit
# ---------------------------------------------------------------------------

def _icp(workflow="runs its own demand-generation campaigns"):
    icp = build_icp("B2B software companies", [("Runs campaigns", "x", 50, True, "need"), ("Team", "y", 50)])
    icp.workflow, icp.seller_offering = workflow, "Acme: AI marketing system"
    return icp


def _fit(icp, **membership):
    answers = {c.id: {"status": "confirmed", "strength": "direct", "quote": "q"} for c in icp.criteria}
    return score_company({"status": "done", "answers": answers,
                          "membership": {"status": "in_segment", "quote": "k", **membership}}, icp)


def test_a_competitor_is_low_whatever_the_criteria_score():
    out = _fit(_icp(), overlap="same", overlap_quote="We sell an AI marketing platform.")
    assert out["fit"] == "Low"
    assert out["explanation"].startswith("Low fit: it sells the same kind of offering as the seller (“We sell an AI "
                                         "marketing platform.”): a competitor, not a buyer")


def test_a_competitor_that_also_does_the_work_goes_to_review_never_high():
    out = _fit(_icp(), overlap="same", overlap_quote="We sell an AI marketing platform.",
               workflow_quote="Our marketing team runs webinars.")
    assert out["fit"] == "Needs review" and "Check that it would buy before contacting it" in out["explanation"]


def test_high_and_medium_need_a_quote_showing_the_workflow():
    out = _fit(_icp())
    assert out["fit"] == "Needs review"
    assert "no passage on its site shows it does this work itself (runs its own demand-generation campaigns)" in \
        out["explanation"]
    shown = _fit(_icp(), workflow_quote="Our marketing team runs webinars.",
                 benefit="It could run more campaigns with the same team.")
    assert shown["fit"] == "High"
    assert shown["explanation"].endswith("How it could benefit: It could run more campaigns with the same team.")


def test_an_adjacent_vendor_is_labelled_and_qualifies_only_on_its_own_work():
    vendor = _fit(_icp(), overlap="adjacent", overlap_quote="We sell sales engagement software.")
    assert vendor["fit"] == "Needs review"
    works = _fit(_icp(), overlap="adjacent", overlap_quote="We sell sales engagement software.",
                 workflow_quote="Our marketing team runs webinars.")
    assert works["fit"] == "High" and "a buyer only for its own use of it" in works["explanation"]


def test_research_from_before_the_workflow_scores_as_it_did():
    icp = _icp(workflow=None)
    icp.seller_offering = None
    assert _fit(icp)["fit"] == "High"


def test_what_a_company_sells_and_does_is_kept_only_with_a_quote_on_its_page():
    page = Page("https://x.example", "homepage", "X", "X sells an AI marketing platform. Our team runs webinars.")
    quoted = verify_segment(SegmentAnswer(
        evidence=Evidence(quote="X sells an AI marketing platform.", source_url=page.url), reading="vendor",
        status="in_segment", sells="an AI marketing platform", overlap="same",
        overlap_evidence=Evidence(quote="X sells an AI marketing platform.", source_url=page.url),
        workflow_evidence=Evidence(quote="Our team runs webinars.", source_url=page.url),
        benefit="More campaigns."), [page])
    assert quoted["overlap"] == "same" and quoted["workflow_quote"] == "Our team runs webinars."
    assert quoted["benefit"] == "More campaigns."
    made_up = verify_segment(SegmentAnswer(
        evidence=None, reading="?", status="unclear", overlap="same",
        overlap_evidence=Evidence(quote="X resells ads.", source_url=page.url),
        workflow_evidence=Evidence(quote="We run events.", source_url=page.url), benefit="More."), [page])
    assert made_up["overlap"] == "unclear" and "workflow_quote" not in made_up and "benefit" not in made_up


def test_the_offline_evaluation_keeps_competitors_and_vendors_out_of_high_and_medium():
    for seller in SELLERS:
        r = seller_eval.run_seller(seller)
        for scores in (r["prospects"], r["blind_lookalike"]):
            assert not scores["competitors_at_high_or_medium"], seller["key"]
            assert not scores["adjacent_without_work_qualified"], seller["key"]
        assert r["prospects"]["qualified_with_workflow_quote"] == r["prospects"]["qualified"], seller["key"]
        assert not r["segments"]["no_buyer_roles_accepted"], seller["key"]
        assert not r["segments"].get("logo_alone_accepted"), seller["key"]
        assert r["replies"] == {"low_fit_highlight_caught": True, "logo_called_customer_caught": True}, seller["key"]


# ---------------------------------------------------------------------------
# Discovery: having a function vs selling to it, and a spread of industries
# ---------------------------------------------------------------------------

def test_the_horizontal_case_takes_buyers_across_industries_before_vendors_to_the_function(tmp):
    mix = seller_eval.discovery_mix(saved(DIFFERENT, tmp), DIFFERENT)
    assert mix == {"taken": 5, "vendors": 1, "industries": 5}  # in search order: 5 sales-software vendors


def test_diversify_takes_one_industry_at_a_time_and_vendors_last():
    c = lambda name, industry=None, vendor=False: {"name": name, "industry": industry,  # noqa: E731
                                                   "sells_to_function": vendor}
    order = discovery.diversify([c("a", "Software"), c("b", "software "), c("v", "Software", True), c("d", "Fintech"),
                                 c("e"), c("f", "Health")])
    assert [x["name"] for x in order] == ["a", "d", "e", "f", "b", "v"]
    assert discovery.diversify([]) == []


def test_the_search_request_separates_doing_the_work_from_selling_to_it():
    seen = {}

    def parse(**kw):
        seen["input"] = kw["input"]
        return SimpleNamespace(output=[], output_parsed=None,
                               usage=SimpleNamespace(input_tokens=0, output_tokens=0, input_tokens_details=None))

    client = SimpleNamespace(responses=SimpleNamespace(parse=parse))
    plan = {"segment": "B2B software companies with enterprise sales teams", "search_query": "B2B software",
            "workflow": "runs its own demand-generation campaigns",
            "customer_examples": ["Descope (security software): persona-based campaigns"]}
    icp = build_icp("x", [("Runs campaigns", "x", 50, True, "need"), ("Team", "y", 50)])
    discovery._search_once(plan, icp.criteria, 5, (), client, None)
    text = seen["input"]
    assert "They must do this work themselves, for their own business: runs its own demand-generation campaigns" in text
    assert "is a vendor to them, not evidence of the need: set sells_to_function for it" in text
    assert "examples of the need (not a list to copy or an industry to stay in)" in text
    assert "spread them across industries: no more than a third from any one" in text


def test_discovery_plans_with_the_workflow_and_the_sellers_own_kind_left_out(tmp, monkeypatch):
    ctx = saved(DIFFERENT, tmp)
    assert "error" not in toolkit.set_target(ctx, target(DIFFERENT, DIFFERENT["truth"]["evidence"][0]))
    plans = []
    real = discovery.search_companies
    monkeypatch.setattr(toolkit, "search_companies", lambda plan, *a, **k: plans.append(plan) or real(plan, *a, **k))
    toolkit.discover_companies(ctx, {"search_query": "B2B software marketing teams", "count": 3, "segment": None})
    plan = plans[0]
    assert plan["workflow"] == DIFFERENT["truth"]["evidence"][0]["workflow"]
    assert plan["exclude"] == "the seller's own kind of offering: AI marketing system"  # look-alikes checked
    assert any(e.startswith("Descope") for e in plan["customer_examples"])


# ---------------------------------------------------------------------------
# Replies: what may be presented as strong
# ---------------------------------------------------------------------------

def test_results_come_best_first_and_only_high_or_medium_are_named_as_strong():
    results = [{"name": "Salesloft", "domain": "salesloft.example", "fit": "Needs review", "score": 25},
               {"name": "Quillmetric", "domain": "q.example", "fit": "High", "score": 80},
               {"name": "Tessaract", "domain": "t.example", "fit": "Medium", "score": 60},
               {"name": "Northpeak", "domain": "n.example", "fit": "Low", "score": 40}]
    out = toolkit._standing(results)
    assert [r["name"] for r in out["results"]] == ["Quillmetric", "Tessaract", "Salesloft", "Northpeak"]
    assert out["qualified"] == ["Quillmetric", "Tessaract"] and "none_qualified" not in out
    weak = toolkit._standing([results[0], results[3]])
    assert weak["qualified"] == [] and "present none as strong" in weak["none_qualified"]


def test_a_needs_review_company_presented_as_strong_is_caught():
    companies = [{"name": "Salesloft", "domain": "salesloft.example", "fit": "Needs review", "score": 25},
                 {"name": "Quillmetric", "domain": "q.example", "fit": "High", "score": 80}]
    caught = claims.false_highlights("Salesloft stands out as the strongest prospect.", companies)
    assert [c["name"] for c, _ in caught] == ["Salesloft"]
    assert not claims.false_highlights("Quillmetric is the strongest prospect.", companies)
    assert not claims.false_highlights("Salesloft is Needs review: no quote shows its own campaigns.", companies)


def test_the_reply_check_sends_a_false_highlight_back_once_with_the_reason(tmp):
    ctx = saved(DIFFERENT, tmp)
    seller_eval.qualify(ctx, DIFFERENT)
    reason = claims.reply_problems("Dealbridge is a promising prospect.", ctx.session, ctx.store)
    assert reason.startswith("The reply presents Dealbridge is Needs review (score")
    policy = Policy(ctx.store, state.new_session())
    policy.no_search = True  # the content check runs even when there is nothing left to search with
    check = lambda r: claims.reply_problems(r, ctx.session, ctx.store)  # noqa: E731
    assert policy.review("Dealbridge is a promising prospect.", content=check) == reason
    assert policy.review("Quillmetric is a strong prospect.", content=check) is None


# ---------------------------------------------------------------------------
# Nothing about a seller, prospect or industry is written into the code
# ---------------------------------------------------------------------------

def test_no_company_or_industry_from_the_regression_cases_is_written_into_the_code():
    import pathlib
    import re
    source = " ".join(p.read_text() for p in (pathlib.Path(__file__).parents[1] / "prospect").glob("*.py"))
    for name in ("salesloft", "campaignly", "dealbridge", "pipewise", "lightspeed", "workday", "pantomath",
                 "microsoft", "nvidia", "baristaworks", "barista", "sales engagement", "sales intelligence",
                 r"\bCRM\b", "enterprise sales teams", "marketing platform"):
        assert not re.search(name if name.startswith("\\") else re.escape(name), source, re.I), name
