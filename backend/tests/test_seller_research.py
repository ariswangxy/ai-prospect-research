"""Seller research: reading past a JavaScript-only homepage, and a seller profile that covers
every offering with sources, kept apart from inferred opportunities.

The StepFun case is an offline snapshot of public pages (tests/fixtures/seller_site_stepfun.json):
its main site shows only the company name, while its products are described on same-name
platform sites. In an earlier live run the agent fell back to news search results and saw
the company as a supplier to phone and car makers only. No network: pages come from the
snapshot, DNS from a fake resolver.
"""

import json
import pathlib
import re

import pytest

from prospect import toolkit
from prospect.research_agent import INSTRUCTIONS, briefing, seller_brief
from prospect.scraper import PoliteFetcher, scrape_company
from prospect.website import page_texts, rank_pages, related_hosts
from tests.fakes import FakeResponse, FakeSession
from tests.test_research_agent import make

FIXTURE = pathlib.Path(__file__).parent / "fixtures" / "seller_site_stepfun.json"
PAGES = json.loads(FIXTURE.read_text())["pages"]
EN = "https://platform.stepfun.ai"
NEWS = "https://news.example/stepfun-device-partners"  # a search result, never read


@pytest.fixture(autouse=True)
def no_delay(monkeypatch):
    monkeypatch.setattr("prospect.config.DELAY_BETWEEN_REQUESTS", 0)


class Site(FakeSession):
    """The snapshot, with the real site's redirects: stepfun.com -> www, stepfun.ai -> platform."""

    REDIRECTS = {"https://stepfun.com": "https://www.stepfun.com", "https://stepfun.ai": EN}

    def get(self, url, timeout=None):
        target = self.REDIRECTS.get(url.rstrip("/"))
        if target:
            self.requested.append(url)
            return FakeResponse(target, self.pages[target])
        return super().get(url, timeout)


def stepfun_ctx(tmp_path, exists=("platform.stepfun.com", "stepfun.ai")):
    ctx, _ = make(tmp_path, said=["I work at StepFun. Find me potential customers."])
    site = Site(PAGES)
    allow = lambda url: None  # noqa: E731
    ctx.scrape = lambda url: scrape_company(url, session=site, url_check=allow)
    ctx.fetcher_factory = lambda base: PoliteFetcher(base, session=site, url_check=allow)
    ctx.resolve = lambda host: host in exists
    return ctx, site


def read(ctx, url):
    out = toolkit.read_website_tool(ctx, {"url": url})
    assert "error" not in out, out
    return out


# ---------------------------------------------------------------------------
# Reading past a thin homepage
# ---------------------------------------------------------------------------

def test_a_thin_homepage_leads_to_the_same_name_product_site(tmp_path):
    ctx, _ = stepfun_ctx(tmp_path)
    out = read(ctx, "stepfun.com")
    assert out["domain"] == "platform.stepfun.com"
    assert "same name" in out["note"] and "web_search" not in out["note"]
    assert "同一套 API 接入" in out["pages"][0]["text"]  # one API for language, speech and image models
    assert out["related_sites"] == ["stepfun.ai"]      # the English site, not yet read
    assert "https://platform.stepfun.com" in ctx.session["pages_read"]


def test_with_no_readable_same_name_site_it_still_points_to_web_search(tmp_path):
    ctx, _ = stepfun_ctx(tmp_path, exists=())
    out = read(ctx, "stepfun.com")
    assert "Use web_search" in out["note"]


def test_a_redirected_site_can_be_quoted_under_either_name(tmp_path):
    ctx, _ = stepfun_ctx(tmp_path)
    out = read(ctx, "stepfun.ai")
    assert out["pages"][0]["url"] == EN
    assert page_texts(EN, ctx.store) and page_texts("https://stepfun.ai", ctx.store)


def test_pages_about_the_offering_are_listed_first(tmp_path):
    ctx, _ = stepfun_ctx(tmp_path)
    others = read(ctx, "stepfun.ai")["other_pages"]
    assert others[0].startswith(EN + "/docs/en/guides/models/")
    assert others.index(EN + "/ticket") > others.index(EN + "/step-plan")
    assert rank_pages(["https://a.com/careers", "https://a.com/x", "https://a.com/pricing"]) == \
        ["https://a.com/pricing", "https://a.com/x", "https://a.com/careers"]


def test_same_name_sites_never_name_another_organisation():
    assert related_hosts("acme.com")[:2] == ["platform.acme.com", "developers.acme.com"]
    assert "acme.ai" in related_hosts("acme.com") and "acme.com" not in related_hosts("acme.com")
    assert "platform.acme.co.uk" in related_hosts("acme.co.uk") and "acme.ai" in related_hosts("acme.co.uk")
    assert all(re.search(r"(^|\.)acme\.", h) for h in related_hosts("www.acme.io"))


def test_the_policy_lets_the_agent_read_the_sellers_same_name_sites(tmp_path):
    ctx, _ = stepfun_ctx(tmp_path)
    for url in ("stepfun.com", "platform.stepfun.ai", EN + "/step-plan", "stepfun.ai"):
        assert ctx.policy.check("read_website", {"url": url}) is None, url
    assert ctx.policy.check("read_website", {"url": "someprospect.com"})


# ---------------------------------------------------------------------------
# The seller profile
# ---------------------------------------------------------------------------

def F(category, text, url, quote=None, offering=None):  # noqa: N802
    return {"category": category, "text": text, "offering": offering, "source_url": url, "quote": quote}


DOCS = EN + "/docs/en/guides/models/"

# What a model that read the snapshot could save: every quote is on the page it cites.
PROFILE = [
    F("offering", "Step 5 flagship model, sold through an API", EN, "Our frontier model for complex work and agentic tasks", "Step 5"),
    F("offering", "One API for language, speech and image models", "https://platform.stepfun.com", "语言、语音、图像模型", "Open platform API"),
    F("capability", "Takes text, image and video input with a 1M-token context", DOCS + "step-5",
      "Step 5 accepts text, image, and video input", "Step 5"),
    F("offering", "StepAudio 3 speech models: recognition, real-time voice, synthesis, voice and music generation", EN,
      "A family of models for speech recognition, real-time interaction, voice and music generation", "StepAudio 3"),
    F("capability", "Speech recognition across 20+ vertical domains", DOCS + "stepaudio-3-asr",
      "across 20+ vertical scenarios such as sports, pharmaceuticals, chemicals, automotive, legal, finance", "StepAudio 3 ASR"),
    F("offering", "Step Code, a coding agent", EN + "/step-code", "Purpose-built for long-horizon coding tasks", "Step Code"),
    F("use_case", "In-vehicle voice interfaces", DOCS + "stepaudio-3-realtime",
      "a natural voice interface for in-vehicle systems", "StepAudio 3 Realtime"),
    F("use_case", "Voice interaction for IoT hardware", DOCS + "stepaudio-3-realtime",
      "real-time voice interaction for IoT hardware", "StepAudio 3 Realtime"),
    F("use_case", "Customer service", DOCS + "stepaudio-3-realtime", "Smart customer service", "StepAudio 3 Realtime"),
    F("business_model", "Pay as you go API usage", EN, "Pay as you go"),
    F("business_model", "Step Plan monthly, quarterly or yearly subscription; enterprise volume pricing on request",
      EN + "/step-plan", "Monthly subscription plan with built-in multi-model smart routing", "Step Plan"),
    F("business_model", "Speech recognition billed per audio hour", DOCS + "stepaudio-3-asr", "$0.60 / audio hour",
      "StepAudio 3 ASR"),
    F("value_proposition", "Fewer tokens and lower cost on complex tasks", DOCS + "step-5",
      "completes complex tasks with fewer tokens and at lower cost", "Step 5"),
    F("market", "Speech models support Chinese, English, Japanese, Korean, French and Spanish", DOCS + "audio",
      "Chinese, English, Japanese, Korean, French, Spanish"),
    F("partner", "Works with phone makers", NEWS),  # from a search result: kept, but not verified
]

OPPORTUNITIES = [
    {"application": "Developer tools and agent platforms that need a cheaper coding model",
     "rationale": "Step Code and a low-cost flagship model", "based_on": ["Step Code", "Step 5"]},
    {"application": "Device makers adding voice", "rationale": "real-time voice for IoT hardware",
     "based_on": ["Voice interaction for IoT hardware"]},
    {"application": "Hospitals", "rationale": "they are big", "based_on": ["Telemedicine suite"]},  # no such fact
]


def profiled(tmp_path):
    ctx, _ = stepfun_ctx(tmp_path)
    for url in ("stepfun.com", "stepfun.ai", EN + "/step-plan", EN + "/step-code", DOCS + "step-5",
                DOCS + "stepaudio-3-asr", DOCS + "audio", DOCS + "stepaudio-3-realtime"):
        read(ctx, url)
    ctx.session["sources"].append(NEWS)
    out = toolkit.save_seller(ctx, {"company": "StepFun", "website": "stepfun.com",
                                    "summary": "Model API, speech models and a coding agent, sold by usage and subscription",
                                    "facts": PROFILE, "opportunities": OPPORTUNITIES})
    return ctx, out


def test_the_profile_covers_every_offering_the_pages_show(tmp_path):
    ctx, out = profiled(tmp_path)
    seller = ctx.session["seller"]
    text = " ".join(f["text"] + " " + (f["offering"] or "") for f in seller["facts"]).lower()
    for evidence in ("api", "speech", "image and video", "coding", "iot hardware", "in-vehicle",
                     "subscription", "pay as you go"):
        assert evidence in text, evidence
    assert {"Step 5", "StepAudio 3", "Step Code", "Open platform API"} <= set(out["offerings"])
    assert out["rejected"][0]["opportunity"] == "Hospitals"
    assert "gaps" not in out or out["gaps"] == ["customer"]


def test_facts_from_pages_are_verified_and_search_results_are_not(tmp_path):
    ctx, out = profiled(tmp_path)
    facts = {f["text"]: f for f in ctx.session["seller"]["facts"]}
    assert all(f["verified"] for t, f in facts.items() if f["source_url"] != NEWS), \
        [t for t, f in facts.items() if not f["verified"] and f["source_url"] != NEWS]
    news = facts["Works with phone makers"]
    assert news["verified"] is False and news["quote"] is None and news["category"] == "partner"
    assert facts["Customer service"]["quote"] == "Smart customer service"  # the evidence is kept
    assert out["saved"]["verified"] == len(PROFILE) - 1


def test_a_quote_not_on_the_page_or_a_source_never_seen_is_not_evidence(tmp_path):
    ctx, out = profiled(tmp_path)
    toolkit.save_seller(ctx, {"company": "StepFun", "website": None, "summary": "", "opportunities": [], "facts": [
        F("customer", "Serves 500 banks", EN, "trusted by 500 banks"),          # not on the page
        F("customer", "Used by every carmaker", "https://elsewhere.example")]})  # never seen
    facts = {f["text"]: f for f in ctx.session["seller"]["facts"]}
    assert facts["Serves 500 banks"]["verified"] is False
    assert "Used by every carmaker" not in facts


def test_opportunities_are_inferences_built_on_saved_facts(tmp_path):
    ctx, _ = profiled(tmp_path)
    opps = ctx.session["seller"]["opportunities"]
    assert [o["application"] for o in opps] == [OPPORTUNITIES[0]["application"], OPPORTUNITIES[1]["application"]]
    assert all(o["inferred"] for o in opps)
    assert not any(o["application"] in {f["text"] for f in ctx.session["seller"]["facts"]} for o in opps)


def test_saving_the_seller_again_adds_to_the_profile(tmp_path):
    ctx, first = profiled(tmp_path)
    n = first["saved"]["facts"]
    out = toolkit.save_seller(ctx, {"company": "StepFun", "website": None, "summary": "", "opportunities": [], "facts": [
        PROFILE[0],  # again: not duplicated
        F("offering", "Builder Program: tokens and support for independent developers and early-stage teams", EN,
          "Tokens and technical support for independent developers and early-stage teams", "Builder Program")]})
    seller = ctx.session["seller"]
    assert out["saved"]["facts"] == n + 1 and out["saved"]["added"] == 1
    assert seller["summary"].startswith("Model API") and seller["website"] == "https://stepfun.com"
    assert len(seller["opportunities"]) == 2


def test_a_different_seller_starts_a_new_profile(tmp_path):
    ctx, _ = profiled(tmp_path)
    ctx.session["messages"].append({"role": "user", "content": "Actually I work at Northwind"})
    ctx.session["sources"].append("https://northwind.example")
    toolkit.save_seller(ctx, {"company": "Northwind", "website": None, "summary": "x", "opportunities": [],
                              "facts": [F("offering", "Logistics software", "https://northwind.example")]})
    assert [f["text"] for f in ctx.session["seller"]["facts"]] == ["Logistics software"]


def test_gaps_are_reported_so_the_agent_can_fill_them(tmp_path):
    ctx, _ = stepfun_ctx(tmp_path)
    read(ctx, "stepfun.ai")
    out = toolkit.save_seller(ctx, {"company": "StepFun", "website": "stepfun.ai", "summary": "", "opportunities": [],
                                    "facts": [PROFILE[0]]})
    assert {"business_model", "customer", "market"} <= set(out["gaps"])
    assert "Never fill a gap from memory" in out["next"]


def test_the_briefing_groups_facts_and_marks_opportunities_as_inferred(tmp_path):
    ctx, _ = profiled(tmp_path)
    brief = seller_brief(ctx.session["seller"])
    assert set(brief["facts"]) >= {"offering", "capability", "use_case", "business_model", "value_proposition",
                                   "market", "partner"}
    assert any("search result " + NEWS in f for f in brief["facts"]["partner"])
    assert all("quoted from" in f for f in brief["facts"]["offering"])
    assert len(brief["opportunities_inferred"]) == 2
    assert "opportunities_inferred" in briefing(ctx.session, ctx.store)


def test_the_schema_asks_for_every_kind_of_fact_and_separate_opportunities():
    spec = next(s for s in toolkit.specs() if s["name"] == "save_seller")
    props = spec["parameters"]["properties"]
    assert set(props["facts"]["items"]["properties"]["category"]["enum"]) == set(toolkit.CATEGORIES)
    assert "opportunities" in props and "every distinct product or service" in spec["description"]
    assert "Opportunities are separate" in INSTRUCTIONS


def test_no_company_or_industry_is_hardcoded():
    source = " ".join(p.read_text() for p in (pathlib.Path(__file__).parents[1] / "prospect").glob("*.py"))
    assert not re.search(r"stepfun|阶跃", source, re.I)
