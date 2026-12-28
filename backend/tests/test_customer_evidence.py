"""Customer evidence, segments built from it, and prospects checked against their segment.

  - reading: logos (with their own wording), testimonial attributions and case-study links are found
    in a page's markup and shown to the agent apart from the text; the main read includes the
    customers page, and story pages are listed first;
  - the seller profile: "customer" only with a quote, testimonial or story on the seller's own site,
    never for a logo alone; partners and names shown are kept, labelled;
  - discovery: confirmed customers are left out; partners and logos are researched and labelled;
  - segments: ranked by the customers and facts they rest on, unsupported picks refused while the
    seller names customers, circular and redundant criteria refused, one offering may serve several;
  - prospects: a company whose site shows it is another kind is Low, one whose kind isn't shown can't
    be High, and research from before scores as it did.

The sellers and their pages come from evals/seller_fixtures.py (invented prospects).
"""

import tempfile

import pytest
from bs4 import BeautifulSoup

from evals import seller_eval
from evals.seller_fixtures import ARTLY, DIFFERENT, INSTAWORK, SELLERS, STEPFUN, WEALTH
from prospect import config, customers, seller_cache, toolkit
from prospect.enrichment import Evidence, SegmentAnswer, verify_segment
from prospect.icp import build_icp
from prospect.research_agent import briefing
from prospect.scoring import score_company
from prospect.scraper import Page
from prospect.website import rank_pages


@pytest.fixture(autouse=True)
def no_delay(monkeypatch):
    monkeypatch.setattr("prospect.config.DELAY_BETWEEN_REQUESTS", 0)


@pytest.fixture
def tmp():
    with tempfile.TemporaryDirectory() as d:
        yield d


def mentions(html, url="https://acme.com"):
    soup = BeautifulSoup(html, "html.parser")
    from prospect.scraper import _text
    return customers.page_mentions(soup, url, _text)[1]


def read(seller, tmp):
    ctx, site, client = seller_eval.context(seller, tmp)
    shown, _ = seller_eval.read_like_an_agent(ctx, seller)
    return ctx, shown


def saved(seller, tmp, overclaim=False):
    ctx, shown = read(seller, tmp)
    out, _ = seller_eval.save_profile(ctx, seller, shown, overclaim=overclaim)
    return ctx, out


def relationships(ctx):
    return {c["name"]: c["relationship"] for c in ctx.session["seller"]["customers"]}


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------

def test_logos_keep_their_own_wording_and_heading_but_not_furniture():
    found = mentions("""<html><head><title>Acme | Robots</title></head><body>
        <header><img alt="Acme logo"></header>
        <h2>Deployed with</h2>
        <img alt="Logo of Initech, an Acme partner."><img alt="Globex logo"><img alt="Partner 3">
        <img alt="Illustration of a robot"><img alt="Yolanda O."><img alt="Short-term temporary workers">
        <footer><img alt="LinkedIn logo"></footer></body></html>""")
    logos = {m["name"]: m for m in found if m["kind"] == "logo"}
    assert set(logos) == {"Initech", "Globex"}  # not the site's own, a placeholder, a picture, a person, a phrase
    assert logos["Initech"]["says_partner"] and not logos["Globex"]["says_partner"]
    assert logos["Globex"]["context"] == "Deployed with"


def test_testimonials_are_attributions_and_a_past_role_is_not_one():
    found = mentions("<main><p>Jane Doe</p><p>Head of Marketing at Straitline</p>"
                     "<p>Previously VP Marketing at Bigco</p><p>Sam Lee, CTO, Orbix</p></main>")
    said = {m["name"]: m["text"] for m in found if m["kind"] == "testimonial"}
    assert said == {"Straitline": "Jane Doe, Head of Marketing at Straitline", "Orbix": "Sam Lee, CTO at Orbix"}


def test_story_links_by_address_by_wording_or_by_a_name_the_page_shows():
    found = mentions("""<main><img alt="Globex"><a href="/blog/globex-doubles-pipeline">Globex doubles pipeline</a>
        <a href="/blog/our-new-office">Our new office</a>
        <a href="/resources/case-studies/how-initech-grew">Read more</a></main>""")
    stories = {m["url"]: m for m in found if m["kind"] == "story"}
    assert set(stories) == {"https://acme.com/blog/globex-doubles-pipeline",
                            "https://acme.com/resources/case-studies/how-initech-grew"}
    assert stories["https://acme.com/blog/globex-doubles-pipeline"]["name"] == "Globex"
    assert stories["https://acme.com/resources/case-studies/how-initech-grew"]["text"] == "how initech grew"


def test_the_agent_sees_logos_the_page_text_loses_and_the_case_studies_first(tmp):
    ctx, site, _ = seller_eval.context(DIFFERENT, tmp)
    out = toolkit.read_website_tool(ctx, {"url": "different.ai"})
    assert list(out)[:2] == ["domain", "customer_evidence"]  # ahead of the pages: never cut off
    evidence = "\n".join(out["customer_evidence"])
    assert "logo “ArmorCode”" in evidence and "logo “Storylane”" in evidence
    assert "ArmorCode" not in " ".join(p["text"] for p in out["pages"])  # the text alone never had it
    assert "testimonial by Head of Marketing at Straiker" in evidence
    # The main read took in a case study; the other story is listed before the product pages.
    assert any("/blog/" in p["url"] for p in out["pages"])
    assert out["other_pages"][0].startswith("https://different.ai/blog/")
    assert rank_pages(["https://a.com/product", "https://a.com/blog/x", "https://a.com/customers"]) == [
        "https://a.com/customers", "https://a.com/product", "https://a.com/blog/x"]


def test_a_two_script_name_matches_either_part():
    known = [{"name": "摩托罗拉 Motorola", "relationship": "mentioned"}]
    assert customers.match("Motorola", "moto.example", known)
    assert customers.match("摩托罗拉", None, known)
    assert not customers.match("Motorolla Labs", "motorolla.example", known)
    assert customers.match("Rox", "rox.com", [{"name": "Rox Inc.", "relationship": "customer"}])


# ---------------------------------------------------------------------------
# The seller profile
# ---------------------------------------------------------------------------

def test_a_logo_alone_never_makes_a_customer(tmp):
    ctx, out = saved(DIFFERENT, tmp, overclaim=True)  # the agent calls every name a customer
    rel = relationships(ctx)
    assert {n for n, r in rel.items() if r == "customer"} == {"Descope", "Motif", "Straiker", "Rox", "Lensing"}
    assert rel["ArmorCode"] == rel["Storylane"] == "mentioned"
    assert any(line.startswith("ArmorCode: Recorded as mentioned, not customer") for line in out["relationships_changed"])
    assert rel.get("Gong") == "mentioned"  # a team member's past employer: named, never a customer


def test_partner_wording_makes_a_partner_and_no_logo_is_a_customer(tmp):
    ctx, _ = saved(ARTLY, tmp, overclaim=True)
    rel = relationships(ctx)
    assert {n for n, r in rel.items() if r == "partner"} == {"Fortune", "Pure Storage", "Skydio", "Workday"}
    assert "customer" not in rel.values()


def test_case_study_titles_and_quotes_naming_the_seller_confirm_customers(tmp):
    ctx, _ = saved(WEALTH, tmp)
    rel = relationships(ctx)
    assert rel["Fiat Wealth"] == rel["PATH Financial Partners"] == rel["Encompass Financial Planning"] == "customer"
    assert rel["Charles Schwab"] == "mentioned"
    assert all(c["verified"] and c["source_url"] for c in ctx.session["seller"]["customers"])


def test_names_not_on_the_page_are_rejected_and_search_results_stay_unverified(tmp):
    ctx, shown = read(INSTAWORK, tmp)
    ctx.session["sources"].append("https://news.example/instawork-signs-acme")
    out = toolkit.save_seller(ctx, {
        "company": "Instawork", "website": "instawork.com", "summary": "staffing", "opportunities": [],
        "facts": [{"category": "offering", "text": "Hourly staffing", "offering": "Instawork",
                   "source_url": "https://instawork.com", "quote": None}],
        "customers": [
            {"name": "Nonesuch Hotels", "relationship": "customer", "evidence": None,
             "source_url": "https://instawork.com", "industry": None, "use_case": None, "problem": None},
            {"name": "Acme Foods", "relationship": "customer", "evidence": "Acme Foods signs with Instawork",
             "source_url": "https://news.example/instawork-signs-acme", "industry": None, "use_case": None,
             "problem": None}]})
    assert {"customer": "Nonesuch Hotels", "reason": "Its name isn't on the page cited"} in out["rejected"]
    acme = next(c for c in ctx.session["seller"]["customers"] if c["name"] == "Acme Foods")
    assert acme["relationship"] == "customer" and not acme["verified"]  # reported, never excluded
    assert "Acme Foods" not in {c["name"] for c in toolkit.customers_of(ctx.session["seller"])}
    # Logos the agent didn't record are kept as names shown, never as customers.
    assert relationships(ctx)["Warby Parker"] == "mentioned"


def test_the_briefing_and_the_cache_carry_the_customers(tmp):
    ctx, _ = saved(DIFFERENT, tmp)
    brief = briefing(ctx.session, ctx.store)
    assert '"confirmed_customers"' in brief and '"logos_or_names_only_not_evidence"' in brief and "Descope" in brief
    entry = seller_cache.get(ctx.store, website="different.ai")
    assert {c["name"] for c in entry["customers"] if c["relationship"] == "customer"} >= {"Descope", "Rox"}
    assert seller_cache.as_seller(entry)["customers"]


# ---------------------------------------------------------------------------
# Segments
# ---------------------------------------------------------------------------

def target(seller, *drafts):
    return {**drafts[0], "seller": seller["company"], "location": None, "other_segments": list(drafts[1:]),
            "assumptions": []}


def test_segments_are_ranked_by_the_customers_and_facts_they_rest_on(tmp):
    ctx, _ = saved(DIFFERENT, tmp)
    truth = DIFFERENT["truth"]
    out = toolkit.set_target(ctx, target(DIFFERENT, truth["arbitrary"], *truth["evidence"]))
    assert "'B2B procurement software vendors' cites no saved fact or confirmed customer" in out["error"]
    out = toolkit.set_target(ctx, target(DIFFERENT, truth["evidence"][1], truth["evidence"][0]))  # without it
    assert "error" not in out, out
    names = [g["target"]["segment"] for g in ctx.session["segments"]]
    assert names == [truth["evidence"][0]["segment"], truth["evidence"][1]["segment"]]
    assert truth["evidence"][1]["segment"] in out["reordered"]
    assert out["priority"].startswith(f"{names[0]} comes first of 2: Descope, Motif and Straiker are confirmed")
    assert ctx.session["target"]["priority_reason"] == out["priority"]


def test_an_unsupported_segment_is_refused_while_the_seller_names_customers(tmp):
    ctx, _ = saved(INSTAWORK, tmp)
    out = toolkit.set_target(ctx, target(INSTAWORK, INSTAWORK["truth"]["arbitrary"]))
    assert "no segment cites any in customer_evidence" in out["error"]


def test_one_offering_may_serve_several_kinds_and_criteria_must_not_be_circular_or_redundant(tmp):
    ctx, _ = saved(STEPFUN, tmp)
    truth = STEPFUN["truth"]
    assert "error" not in toolkit.set_target(ctx, target(STEPFUN, *truth["evidence"]))  # both buy StepAudio 3
    first = truth["evidence"][0]
    circular = {**first, "criteria": first["criteria"][:2] + [
        {"label": "Uses StepAudio 3 Realtime", "description": "Mentions StepAudio 3 Realtime", "weight": 30,
         "required": False, "basis": "need"}]}
    assert "restates the offering" in toolkit.set_target(ctx, target(STEPFUN, circular))["error"]
    named = {**first, "criteria": first["criteria"][:2] + [
        {"label": "StepFun partner", "description": "Lists StepFun as a partner", "weight": 30, "required": False,
         "basis": "need"}]}
    assert "names the seller itself" in toolkit.set_target(ctx, target(STEPFUN, named))["error"]
    twice = {**first, "criteria": first["criteria"][:2] + [
        {"label": "Voice assistant", "description": "Has a voice assistant", "weight": 30, "required": False,
         "basis": "need"}]}
    assert "ask the same thing" in toolkit.set_target(ctx, target(STEPFUN, twice))["error"]


def test_without_named_customers_the_reason_says_the_segment_rests_on_the_offering():
    reason = toolkit.priority_reason("dentists", {"confirmed": [], "shown": [], "facts": [], "accessibility": "high"},
                                     [], {"customers": []})
    assert reason == ("dentists comes first: the seller's sources name no customers, so it rests on the offering "
                      "alone; accessibility is high (inferred).")


# ---------------------------------------------------------------------------
# Prospects
# ---------------------------------------------------------------------------

def test_discovery_leaves_out_confirmed_customers_and_labels_partners_and_logos(tmp):
    ctx, _ = saved(DIFFERENT, tmp)
    rows = {r["name"]: r for r in seller_eval.qualify(ctx, DIFFERENT)}
    assert rows["Rox"]["fit"] is None and rows["Rox"]["excluded"].startswith("Already a customer of the seller")
    assert rows["Storylane"]["fit"] == "High" and rows["Storylane"]["labelled"]
    assert "Storylane's name or logo appears on the seller's site; no relationship is stated." in \
        rows["Storylane"]["explanation"]
    ctx2, _ = saved(ARTLY, tmp)  # its own database in the same folder
    rows = {r["name"]: r for r in seller_eval.qualify(ctx2, ARTLY)}
    assert rows["Workday"]["fit"] == "High" and "names Workday as a partner" in rows["Workday"]["explanation"]


def test_a_look_alike_outside_the_segment_is_low_whatever_its_points(tmp):
    ctx, _ = saved(WEALTH, tmp)
    rows = {r["name"]: r for r in seller_eval.qualify(ctx, WEALTH)}
    law = rows["Kessler Estate Law"]
    assert law["fit"] == "Low" and law["explanation"].startswith(
        "Low fit: its website shows it isn't one of independent wealth management firms (“Kessler Estate Law is an "
        "estate planning law firm.”)")
    assert rows["Larchmont Private Wealth"]["fit"] == "High" and rows["Larchmont Private Wealth"]["membership_quoted"]


def test_segment_membership_needs_a_quote_and_unclear_is_never_high():
    page = Page("https://x.example", "homepage", "X", "X is a marketing agency.")
    ok = verify_segment(SegmentAnswer(evidence=Evidence(quote="a marketing agency", source_url=page.url),
                                      reading="agency", status="outside", other_kind="a marketing agency"), [page])
    assert ok["status"] == "outside" and ok["quote"] == "a marketing agency" and ok["other_kind"] == "a marketing agency"
    # "outside" without the other kind named is set aside: unclear, never Low (D-015).
    unnamed = verify_segment(SegmentAnswer(evidence=Evidence(quote="a marketing agency", source_url=page.url),
                                           reading="agency", status="outside"), [page])
    assert unnamed["status"] == "unclear" and "didn't name" in unnamed["note"]
    made_up = verify_segment(SegmentAnswer(evidence=Evidence(quote="a software company", source_url=page.url),
                                           reading="software", status="in_segment"), [page])
    assert made_up["status"] == "unclear" and "discarded" in made_up["note"]
    icp = build_icp("B2B software companies", [("Runs campaigns", "x", 50, True, "need"), ("Team", "y", 50)])
    answers = {c.id: {"status": "confirmed", "strength": "direct", "quote": "q"} for c in icp.criteria}
    fit = lambda m: score_company({"status": "done", "answers": answers, "membership": m}, icp)["fit"]  # noqa: E731
    assert fit(None) == "High"                      # research from before: scored as it was
    assert fit({"status": "in_segment"}) == "High"
    assert fit({"status": "unclear"}) == "Needs review"
    assert fit({"status": "outside", "quote": "q"}) == "Low"


# ---------------------------------------------------------------------------
# The evaluation itself, as a regression check
# ---------------------------------------------------------------------------

def test_the_offline_evaluation_holds_for_every_seller():
    for seller in SELLERS:
        r = seller_eval.run_seller(seller)
        rd, ov, sg, pr = r["reading"], r["customers_overclaiming"], r["segments"], r["prospects"]
        assert rd["names_visible"] == rd["names"] and rd["facts_visible"] == rd["facts"], seller["key"]
        assert r["customers_truthful"]["relationship_right"] == r["customers_truthful"]["named"], seller["key"]
        assert not ov["taken_for_customers_wrongly"], seller["key"]
        assert sg["supported_first"] and not sg["unsupported_alone_accepted"], seller["key"]
        assert pr["classified_right"] == pr["prospects"], (seller["key"], r["rows"])
        assert not pr["outside_segment_at_high"] and not pr["existing_customers_in_table"], seller["key"]
        assert rd["reads"] <= config.AGENT_MAX_SITE_READS


def test_nothing_about_these_sellers_is_written_into_the_code():
    import pathlib
    import re
    source = " ".join(p.read_text() for p in (pathlib.Path(__file__).parents[1] / "prospect").glob("*.py"))
    for name in ("different.ai", "descope", "armorcode", "storylane", "instawork", "wealth.com", "artly",
                 "stepfun", "snackmagic", "fiat wealth", "skydio"):
        assert not re.search(re.escape(name), source, re.I), name
