"""The Q2 fix (D-014, D-015): negative verdicts need a contradiction, competitors are found from
seller-derived offering terms, technology on a company's site is supporting evidence only, identity
is checked, and the qualification questions are answered separately. The cases are the ones iteration
E recorded (docs/evals/ITERATION_E_REPORT.md), rewritten with invented names: no company from them is
written into the code (test_buyer_accuracy.py checks it)."""

import importlib
import pathlib
import re
import tempfile

import pytest

from evals import seller_eval
from evals.seller_fixtures import DIFFERENT
from prospect import config, qualification, technology, toolkit
from prospect.discovery import placeholder_name
from prospect.enrichment import CompanyResearch, CriterionAnswer, Evidence, SegmentAnswer, verify_research, verify_segment
from prospect.icp import build_icp
from prospect.scoring import score_company
from prospect.scraper import Page, page_assets

TERMS = ["marketing automation", "demand generation", "ai marketing system"]
PAGE = Page("https://vaultly.example", "homepage", "Vaultly",
            "Vaultly employees are our No. 1 asset. Vaultly is trusted by thousands of customers. "
            "Aurora AI: leverage the power of scale and AI expertise. We run webinars every month.")


def icp(terms=TERMS, tech=("marketing_automation",), workflow="runs its own demand-generation campaigns"):
    out = build_icp("B2B software companies", [("Runs campaigns", "x", 50, True, "need"), ("Team", "y", 50)])
    out.workflow, out.seller_offering = workflow, "Seller: AI marketing system for demand generation"
    out.offering_terms, out.workflow_technologies = list(terms), list(tech)
    return out


def fit(ic, technology_obs=(), **membership):
    answers = {c.id: {"status": "confirmed", "strength": "direct", "quote": "q"} for c in ic.criteria}
    return score_company({"status": "done", "answers": answers, "technology": list(technology_obs),
                          "membership": {"status": "in_segment", "quote": "k", **membership}}, ic)


HUBSPOT = {"category": "technology", "attribute": "marketing_automation", "value": "HubSpot",
           "source_url": "https://vaultly.example", "evidence": "https://js.hs-scripts.com/1.js",
           "verification": "observed_on_site", "level": "observed"}


# --- 1. negative verdicts need a contradiction ---------------------------------------------------

def test_outside_on_an_irrelevant_passage_is_unclear_never_low():
    # "employees are our No. 1 asset" doesn't show another kind of organisation: no kind named.
    staff = verify_segment(SegmentAnswer(evidence=Evidence(quote="Vaultly employees are our No. 1 asset",
                                                           source_url=PAGE.url), reading="staff", status="outside"),
                           [PAGE])
    assert staff["status"] == "unclear"
    named = verify_segment(SegmentAnswer(evidence=Evidence(quote="Vaultly is trusted by thousands of customers",
                                                           source_url=PAGE.url), reading="vendor", status="outside",
                                         other_kind="a backup vendor"), [PAGE])
    assert named["status"] == "outside" and named["other_kind"] == "a backup vendor"


def test_a_rejection_from_a_passage_about_something_else_is_set_aside():
    # "Aurora AI ..." is product text, not a statement that it doesn't use AI in its marketing.
    research = CompanyResearch(company_name=None, industry=None, overview=None, products_and_services=[],
                               target_customers=None, employee_count=None, employee_count_text=None,
                               employee_evidence=None, answers=[
                                   CriterionAnswer(criterion_id="runs_campaigns", status="rejected", strength="none",
                                                   evidence=Evidence(quote="Aurora AI: leverage the power of scale",
                                                                     source_url=PAGE.url))])
    answers = verify_research(research, [PAGE], icp())
    assert answers["runs_campaigns"]["status"] == "unknown"
    assert answers["runs_campaigns"]["set_aside"]["reason"] == "doesn't contradict it"


# --- 2. evidence levels --------------------------------------------------------------------------

def test_every_criterion_and_answer_carries_an_evidence_level():
    ic = icp()
    answers = {ic.criteria[0].id: {"status": "confirmed", "strength": "indirect", "quote": "q"},
               ic.criteria[1].id: {"status": "unknown", "quote": None, "set_aside": {"quote": "p"}}}
    out = score_company({"status": "done", "answers": answers, "membership": {"status": "in_segment", "quote": "k"}},
                        ic)
    assert [b["level"] for b in out["breakdown"]] == ["strong", "weak"]
    q = out["qualification"]
    assert set(q) >= {"identity", "sells", "workflow", "need", "criteria", "role", "unknowns"}
    assert all(q[k]["level"] in qualification.LEVELS for k in ("identity", "sells", "workflow", "need", "role"))
    rejected = {ic.criteria[0].id: {"status": "rejected", "strength": "direct", "quote": "we only sell to consumers"}}
    low = score_company({"status": "done", "answers": rejected}, ic)
    assert low["breakdown"][0]["level"] == "contradictory" and low["fit"] == "Low"


def test_evidence_references_have_the_phase_1a_observation_shape():
    q = fit(icp(), [HUBSPOT], workflow_quote="We run webinars every month", workflow_source=PAGE.url)["qualification"]
    for ref in q["workflow"]["evidence"]:
        assert {"kind", "category", "attribute", "value", "quote", "source_url", "verification", "level"} <= set(ref)
    assert [r["kind"] for r in q["workflow"]["evidence"]] == ["quote", "observation"]


# --- 3. technology is supporting evidence, never proof ------------------------------------------

def test_technology_alone_never_qualifies_a_company():
    # Medium on the criteria, the need not confirmed: the technology alone is weak support.
    ic = build_icp("B2B software companies", [("Team", "y", 60, True, "fit"), ("Runs campaigns", "x", 40, False, "need")])
    ic.workflow, ic.offering_terms, ic.workflow_technologies = "runs its own campaigns", TERMS, ["marketing_automation"]
    answers = {ic.criteria[0].id: {"status": "confirmed", "strength": "direct", "quote": "q"}}
    out = score_company({"status": "done", "answers": answers, "technology": [HUBSPOT],
                         "membership": {"status": "in_segment", "quote": "k"}}, ic)
    assert out["fit"] == "Needs review" and "supporting evidence of the activity, not proof" in out["explanation"]
    assert out["qualification"]["workflow"]["level"] == "weak"


def test_technology_and_a_direct_need_allow_medium_never_high():
    out = fit(icp(), [HUBSPOT])  # High on the criteria, the need criterion confirmed directly
    assert out["qualification"]["need"]["level"] == "direct"
    assert out["qualification"]["workflow"]["level"] == "strong"
    assert out["fit"] == "Medium" and "can't be High" in out["explanation"]
    shown = fit(icp(), [HUBSPOT], workflow_quote="We run webinars every month")
    assert shown["fit"] == "High"  # a passage showing the work: direct

    # An adjacent vendor's tags show its own marketing, not this work (the replay's sales-enablement case).
    vendor = fit(icp(), [HUBSPOT], overlap="adjacent", overlap_quote="We sell to marketing teams")
    assert vendor["qualification"]["workflow"]["level"] == "strong"
    assert vendor["fit"] == "Needs review"


def test_technology_outside_the_segments_categories_is_ignored():
    out = fit(icp(tech=("online_ordering",)), [HUBSPOT])
    assert out["qualification"]["workflow"]["level"] == "unknown"


def test_assets_are_read_from_scripts_frames_forms_and_inline_scripts():
    html = ("<html><head><script src='https://js.hs-scripts.com/123.js'></script>"
            "<script>window.x='https://munchkin.marketo.net/munchkin.js'</script></head>"
            "<body><iframe src='//boards.greenhouse.io/acme'></iframe><form action='/subscribe'></form>"
            "<a href='https://jobs.lever.co/acme'>Jobs</a><a href='/about'>About</a></body></html>")
    assets = page_assets(html, "https://acme.example")
    assert "https://js.hs-scripts.com/123.js" in assets and "https://boards.greenhouse.io/acme" in assets
    assert "https://acme.example/subscribe" in assets and "https://jobs.lever.co/acme" in assets
    assert "https://acme.example/about" not in assets  # links within the site aren't assets
    found = {o["value"] for o in technology.observe([Page("https://acme.example", "homepage", "", "", assets=assets)])}
    assert {"HubSpot", "Marketo", "Greenhouse", "Lever"} <= found
    obs = technology.observe([Page("https://acme.example", "homepage", "", "", assets=assets)])[0]
    assert obs["verification"] == "observed_on_site" and obs["level"] == "observed" and obs["refresh_policy"]
    assert technology.checked([Page("u", "homepage", "", "")]) is False  # read before assets were kept


# --- 4. competitors from seller-derived terms ----------------------------------------------------

def test_offering_terms_are_kept_only_when_the_sellers_profile_supports_them():
    profile = "An AI marketing system that automates demand generation campaigns for B2B marketing teams."
    kept, dropped = qualification.ground_terms(
        ["Marketing automation", "demand generation", "AI marketing system", "software", "sales engagement",
         "demand generation"], profile)
    assert kept == ["marketing automation", "demand generation", "ai marketing system"]
    assert dict(dropped) == {"software": "too general on its own", "sales engagement": "not in the seller's saved profile"}


def test_a_company_whose_own_text_names_the_sellers_offering_is_a_competitor():
    # Judged "adjacent" by the model, but it sells marketing automation: a competitor (the Zoho case).
    out = fit(icp(), overlap="adjacent", sells="Marketing automation and CRM software",
              overlap_quote="Marketing Automation for growing teams")
    assert out["fit"] == "Low" and out["qualification"]["role"]["answer"] == "competitor"
    assert "marketing automation" in out["explanation"].lower()


def test_same_without_an_offering_term_goes_to_review_not_low():
    # Judged "same" on "trusted by thousands of customers" (the Keepit case): no term appears.
    out = fit(icp(), overlap="same", sells="SaaS data backup",
              overlap_quote="Vaultly is trusted by thousands of customers")
    assert out["fit"] == "Needs review" and out["qualification"]["role"]["answer"] == "possible_competitor"


def test_without_offering_terms_the_models_same_is_still_a_competitor():
    out = fit(icp(terms=()), overlap="same", sells="Marketing automation", overlap_quote="We sell automation")
    assert out["fit"] == "Low" and out["qualification"]["role"]["answer"] == "competitor"


def test_an_adjacent_vendor_that_does_the_work_itself_is_not_excluded():
    out = fit(icp(), overlap="adjacent", sells="Analytics for marketers", overlap_quote="Analytics for marketers",
              workflow_quote="We run webinars every month", workflow_source=PAGE.url)
    assert out["fit"] == "High" and out["qualification"]["role"]["answer"] == "adjacent_vendor_doing_work"
    other = fit(icp(), status="outside", other_kind="an agency serving such companies",
                workflow_quote="We run webinars every month")
    assert other["fit"] == "Needs review" and "does this work itself" in other["explanation"]


def test_another_kind_named_with_no_work_of_its_own_is_low():
    out = fit(icp(), status="outside", other_kind="a rug maker", quote="hand-crafted area rugs")
    assert out["fit"] == "Low" and "another kind: a rug maker" in out["explanation"]


# --- 5. identity ---------------------------------------------------------------------------------

@pytest.mark.parametrize("name,placeholder", [("Company C", True), ("companyk", True), ("Client X", True),
                                              ("Example Inc", True), ("Company C Rugs", False), ("Bar Louie", False),
                                              ("Test Kitchen", False), ("Shop 1", False), ("Acme Brick Company", False)])
def test_placeholder_names_are_recognised(name, placeholder):
    assert placeholder_name(name) is placeholder


def test_a_placeholder_name_is_low_and_a_name_mismatch_is_reported():
    ic = icp()
    answers = {c.id: {"status": "confirmed", "strength": "direct", "quote": "q"} for c in ic.criteria}
    out = score_company({"status": "done", "name": "Company C", "answers": answers,
                         "membership": {"status": "in_segment", "quote": "k"}}, ic)
    assert out["fit"] == "Low" and out["qualification"]["identity"]["answer"] == "placeholder"
    mismatch = qualification.identity({"discovery": {"name": "Northwind Labs"}, "profile": {"company_name": "Bluebird"}})
    assert mismatch["answer"] == "mismatch"


# --- 6. the agent's segment carries the seller-derived inputs ------------------------------------

def test_set_target_grounds_offering_terms_and_keeps_known_technology_categories():
    with tempfile.TemporaryDirectory() as tmp:
        ctx, _, _ = seller_eval.context(DIFFERENT, tmp)
        shown, _ = seller_eval.read_like_an_agent(ctx, DIFFERENT)
        seller_eval.save_profile(ctx, DIFFERENT, shown)
        first = {**DIFFERENT["truth"]["evidence"][0], "offering_terms": ["AI marketing system", "telepathy", "software"],
                 "workflow_technologies": ["marketing_automation", "not_a_category"]}
        out = toolkit.set_target(ctx, {**first, "seller": DIFFERENT["company"], "location": None,
                                       "other_segments": [], "assumptions": []})
        assert "error" not in out
        assert out["icp"]["offering_terms"] == ["ai marketing system"]
        assert out["icp"]["workflow_technologies"] == ["marketing_automation"]
        assert "telepathy" in out["offering_terms_dropped"]


def test_the_segment_schema_offers_only_catalogue_categories():
    spec = toolkit._SEGMENT["workflow_technologies"]["items"]["enum"]
    assert spec == list(technology.categories()) and "offering_terms" in toolkit._SEGMENT


# --- 7. models and code stay seller-independent ---------------------------------------------------

def test_the_agent_model_defaults_to_gpt_5_4_mini_and_switches_without_code(monkeypatch):
    assert config.DEFAULT_AGENT_MODEL == "gpt-5.4-mini" and config.MODEL_PRICES["gpt-5.4-mini"] == (0.75, 0.075, 4.50)
    try:
        monkeypatch.setenv("AGENT_MODEL", "gpt-4.1-mini")   # set: used as given
        assert importlib.reload(config).AGENT_MODEL == "gpt-4.1-mini"
        monkeypatch.setenv("AGENT_MODEL", "")               # unset or empty: the default
        assert importlib.reload(config).AGENT_MODEL == "gpt-5.4-mini"
    finally:
        monkeypatch.undo()
        importlib.reload(config)


def test_no_tool_name_from_the_catalogue_or_seller_term_is_written_into_the_code():
    # The modules this change wrote or changed: tool names live in the catalogue, terms come from sellers.
    names = ("qualification.py", "technology.py", "scoring.py", "scraper.py", "research.py", "icp.py")
    source = " ".join((pathlib.Path(__file__).parents[1] / "prospect" / n).read_text() for n in names)
    common = {"Segment", "Qualified", "Lever", "Deputy", "Fountain", "Toast", "Tock", "Olo"}  # also plain words
    for cat in technology.catalogue().values():
        for name in set(cat["tools"]) - common:
            assert not re.search(r"\b" + re.escape(name) + r"\b", source, re.I), name
    for term in ("demand generation", "marketing automation", "staffing", "barista", "robotic"):
        assert term not in source.lower(), term


def test_outside_naming_the_segments_own_kind_is_set_aside():
    # Live Q2 check: "B2B software vendor" said not to be one of "B2B software companies ...".
    page = Page("https://ringline.example", "homepage", "Ringline", "Join 600,000 businesses using Ringline's voice platform.")
    answer = SegmentAnswer(evidence=Evidence(quote="Join 600,000 businesses using Ringline's voice platform",
                                             source_url=page.url), reading="vendor", status="outside",
                           other_kind="B2B software vendor")
    same = verify_segment(answer, [page], "B2B software companies with an in-house demand-generation team")
    assert same["status"] == "unclear" and "the segment's own kind" in same["note"]
    other = verify_segment(answer.model_copy(update={"other_kind": "an estate planning law firm"}), [page],
                           "independent wealth management firms")
    assert other["status"] == "outside"
