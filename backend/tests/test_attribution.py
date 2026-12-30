"""Evidence attribution (D-027): a verified quote must also establish its criterion. Offline: the labelled
cases in evals/data/evidence_quality/labelled_cases.json and the offline sellers' fixtures."""

import importlib
import pathlib
import re
from types import SimpleNamespace

import pytest

from evals import evidence_quality_eval as eq
from prospect import attribution
from prospect.enrichment import CompanyResearch, CriterionAnswer, Evidence, verify_research
from prospect.icp import ICP, Criterion
from prospect.scraper import Page

CASES = eq.load()


def _case(domain, criterion, quote_start=""):
    return next(c for c in CASES if c["domain"] == domain and c["criterion"] == criterion
                and c["quote"].startswith(quote_start))


@pytest.mark.parametrize("domain,criterion", [
    ("tendedbar.com", "High-traffic venue"),                       # where its unit is installed
    ("beamery.com", "Use of AI in marketing"),                     # its AI-powered product
    ("hubspot.com", "B2B marketing focus"),                        # a glossary definition
    ("trackstreet.com", "Use of AI or automation in marketing"),   # its product's automation
])
def test_the_known_misreads_no_longer_count_as_direct(domain, criterion):
    case = next(c for c in CASES if c["domain"] == domain and c["criterion"] == criterion and c["graded"] == "direct")
    strength, note, attr = eq.after(case)
    assert strength is None and note.startswith("Set aside")
    assert attr["statement"] in ("product", "educational", "customer", "testimonial")


@pytest.mark.parametrize("domain,criterion", [
    ("coframe.com", "Multi-channel campaign management"),          # work it does for clients
    ("yokaiexpress.com", "Hospitality or venue operation"),        # placements, in Japanese
])
def test_misreads_the_rules_cant_see_are_set_aside_by_the_models_attribution(domain, criterion):
    case = _case(domain, criterion)
    assert eq.after(case)[0] == "direct"  # the rules alone miss these two (reported as a limitation)
    crit = SimpleNamespace(label=case["criterion"], description=case["description"])
    strength, note, attr = attribution.judge({**case, "strength": "direct"}, crit, "", domain, "product_or_service")
    assert strength is None and attr["why"] == "the model's attribution"


@pytest.mark.parametrize("domain,criterion,quote", [
    ("disneyworld.disney.go.com", "On-site bar program", "Tropical cocktails"),
    ("disneyworld.disney.go.com", "Hospitality venue type", "Walt Disney World"),
    ("disneyworld.disney.go.com", "Multiple outlets", "Today's Park Hours"),
    ("taogroup.com", "On-site bar program", "The Fleur Room"),
    ("taogroup.com", "Hospitality venue type", "Tao Group Hospitality delivers"),
    ("taogroup.com", "Multiple outlets", "The company operates"),
])
def test_valid_evidence_for_the_recovered_buyers_stays_direct(domain, criterion, quote):
    assert eq.after(_case(domain, criterion, quote))[0] == "direct"


def test_nooks_quotes_are_graded_for_what_they_are():
    got = {c["criterion"]: eq.after(c)[0] for c in CASES if c["domain"] == "nooks.ai"}
    assert got == {"B2B marketing focus": "indirect",            # "built for revenue teams": the market implied
                   "Mid-market or enterprise size": "indirect",  # its customers' number, not its own size
                   "Multi-channel campaign management": None,    # its product's capability
                   "Use of AI or automation in marketing": None}  # a customer's testimonial


def test_direct_accuracy_holds_on_both_splits_and_valid_evidence_is_kept():
    r = eq.report()
    assert r["dev"]["after"]["direct_accuracy"] >= 0.68 and r["heldout"]["after"]["direct_accuracy"] >= 0.61
    assert r["dev"]["after"]["direct_recall"] >= 0.95 and r["heldout"]["after"]["direct_recall"] >= 0.9
    for split in ("dev", "heldout"):
        assert r[split]["after"]["kept_but_labelled_no"] < r[split]["before"]["kept_but_labelled_no"] / 1.9


def _fixture_answers():
    for name in ("evals.qualification_fixtures", "evals.seller_fixtures", "evals.unseen_fixtures",
                 "evals.scoring_fixtures"):
        for val in vars(importlib.import_module(name)).values():
            if not (isinstance(val, dict) and "prospects" in val and "criteria" in val):
                continue
            crit = {c[0]: SimpleNamespace(label=c[1], description=c[2]) for c in val["criteria"] if isinstance(c, tuple)}
            for pr in val["prospects"]:
                for cid, ev in (pr.get("evidence") or {}).items():
                    if isinstance(ev, tuple) and ev[0] == "confirmed" and cid in crit:
                        yield pr["domain"], crit[cid], ev[1], ev[2] if len(ev) > 2 else "direct"


def test_the_offline_sellers_evidence_is_untouched():
    rows = list(_fixture_answers())
    assert len(rows) > 150
    changed = [(d, c.label, q) for d, c, q, s in rows
               if attribution.judge({"quote": q, "source_url": f"https://{d}/", "strength": s}, c, "", d)[0] != s]
    assert changed == []


@pytest.mark.parametrize("quote,kind", [
    ("Our platform automates your campaigns across every channel.", "product"),
    ("Trusted by 80% of the Fortune 500", "customer"),
    ("Brightline's marketing team lost a week every cycle reconciling spend.", "testimonial"),
    ("Account-based marketing refers to targeting named accounts with tailored campaigns.", "educational"),
    ("We will launch our first webinar series next year.", "planned"),
    ("We are planning to open two more offices next spring.", "planned"),
    ("We use HubSpot for every campaign.", "technology"),
    ("Our 450 employees work from Denver and Austin.", "firmographic"),
    ("We host 40 conferences a year in our own halls.", "operation"),
    ("Our agents speak 30 languages", "offering"),
])
def test_statements_are_told_apart(quote, kind):
    assert attribution.classify(quote, "https://acme.example/", "Acme", "acme.example")["statement"] == kind


def test_a_glossary_page_is_general_content_whatever_it_says():
    got = attribution.classify("Our guide to demand generation.", "https://acme.example/glossary/demand-gen")
    assert got["statement"] == "educational"


@pytest.mark.parametrize("label,description,about", [
    ("B2B marketing focus", "", "market"), ("Usage-based AI pricing", "Pricing page charges per task", "market"),
    ("Handles caller interruptions", "Pages say its voice agent stops when the caller talks", "market"),
    ("Uses a mid-market ERP", "Pages mention an ERP", "technology"),
    ("Many employees or branches", "Pages state 100 or more employees or five or more branches", "size"),
    ("Workplace amenities", "Promotes workplace amenities for employees", "operations"),
    ("Operates in North America", "", "location"), ("Hospitality venue type", "", "type"),
    ("Hourly workforce", "", "hiring"), ("Runs multi-channel campaigns", "", "operations"),
])
def test_what_a_criterion_is_about(label, description, about):
    assert attribution.subject(SimpleNamespace(label=label, description=description)) == about


def test_attribution_never_raises_an_answer_and_the_model_can_only_lower_it():
    crit = SimpleNamespace(label="Runs multi-channel campaigns", description="")
    quote = "We run email, events and paid social campaigns every quarter."
    assert attribution.judge({"quote": quote, "strength": "indirect"}, crit)[0] == "indirect"
    assert attribution.judge({"quote": quote, "strength": "direct"}, crit, model_kind="own_operations")[0] == "direct"
    pitch = "Our platform runs your campaigns across email and ads."
    assert attribution.judge({"quote": pitch, "strength": "direct"}, crit, model_kind="own_operations")[0] is None
    assert attribution.judge({"quote": quote, "strength": "direct"}, crit, model_kind="product_or_service")[0] is None


def _research(answers):
    return CompanyResearch(company_name="Acme", industry=None, overview=None, products_and_services=[],
                           target_customers=None, employee_count=None, employee_count_text=None,
                           employee_evidence=None, answers=answers)


def test_live_research_sets_aside_a_verified_quote_that_doesnt_establish_its_criterion():
    page = Page("https://acme.example/", "homepage", "Acme",
                "Acme. Our platform automates your campaigns across every channel. We host 40 webinars a year.")
    icp = ICP(summary="s", criteria=[Criterion(id="c0", label="Runs multi-channel campaigns", description="",
                                               weight=60, required=True),
                                     Criterion(id="c1", label="Hosts webinars", description="", weight=40)])
    answers = [CriterionAnswer(criterion_id="c0", status="confirmed", strength="direct", passage_is="own_operations",
                               evidence=Evidence(quote="Our platform automates your campaigns across every channel",
                                                 source_url="https://acme.example/")),
               CriterionAnswer(criterion_id="c1", status="confirmed", strength="direct", passage_is="own_operations",
                               evidence=Evidence(quote="We host 40 webinars a year", source_url="https://acme.example/"))]
    got = verify_research(_research(answers), [page], icp)
    assert got["c0"]["status"] == "unknown" and got["c0"]["quote"] is None  # never negative: unknown, set aside
    assert got["c0"]["set_aside"]["reason"].startswith("Set aside: describes what it sells")
    assert got["c0"]["attribution"]["statement"] == "product"
    assert got["c1"]["status"] == "confirmed" and got["c1"]["strength"] == "direct"
    assert got["c1"]["attribution"] == {**got["c1"]["attribution"], "statement": "operation", "model_says": "own_operations"}


def test_no_company_industry_or_seller_words_in_the_attribution_rules():
    source = (pathlib.Path(attribution.__file__)).read_text().lower()
    for word in ("nooks", "different.ai", "instawork", "artly", "barista", "stadium", "venue", "hospitality",
                 "disney", "tao group", "hubspot", "beamery", "coframe", "trackstreet", "tendedbar", "yokai",
                 "cocktail", "cruise", r"\bcrm\b"):
        assert not re.search(word if word.startswith("\\b") else rf"\b{re.escape(word)}", source), word


def test_a_noun_like_planning_is_not_a_plan():
    crit = SimpleNamespace(label="Estate planning", description="Offers estate planning to clients")
    quote = "Our advisers offer estate planning to high-net-worth families."
    assert attribution.classify(quote)["statement"] != "planned"
    assert attribution.judge({"quote": quote, "strength": "direct"}, crit)[0] == "direct"


def test_the_paid_attribution_check_is_reproducible_offline():
    """evals/attribution_model_eval.py's stored run (2026-12-29, $0.0916): scored again with no calls."""
    from evals import attribution_model_eval as m
    r = m.score()
    assert r["spent_usd"] <= 0.10 and r["companies"] == 82
    held = r["heldout"]["model"]
    assert (held["correct"], held["graded_direct"]) == (10, 14)
    assert r["all"]["model"]["kept_but_labelled_no"] < r["all"]["rules"]["kept_but_labelled_no"] < r["all"]["before"]["kept_but_labelled_no"]
