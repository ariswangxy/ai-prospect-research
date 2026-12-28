"""Evidence strength must be classified, never assumed direct; discovery says why it found fewer
companies than asked for."""

from openai.lib._pydantic import to_strict_json_schema

from prospect import config, research
from prospect.enrichment import UNCLASSIFIED, CompanyResearch, CriterionAnswer, Evidence, verify_research
from prospect.icp import ICP
from prospect.recovery import results_reply
from prospect.scoring import score_company
from prospect.scraper import Page
from prospect.toolkit import shortfall
from tests.test_discovery_yield import FIRST, SECOND, check_and_run, no_delay, ready  # noqa: F401

ICP_ = ICP.model_validate({"summary": "s", "criteria": [
    {"id": "a", "label": "A", "description": "a", "weight": 60},
    {"id": "b", "label": "B", "description": "b", "weight": 40}]})
PAGE = Page("https://x.example", "homepage", "X", "We have twelve branches. Visit our locations.")


def research_of(*answers):
    return CompanyResearch(company_name=None, industry=None, overview=None, products_and_services=[],
                           target_customers=None, employee_count=None, employee_count_text=None,
                           employee_evidence=None, answers=list(answers))


def confirmed(cid, quote, **kw):
    return CriterionAnswer(criterion_id=cid, status="confirmed", evidence=Evidence(quote=quote, source_url=PAGE.url), **kw)


# ---------------------------------------------------------------------------
# The schema the model fills
# ---------------------------------------------------------------------------

def test_the_api_schema_requires_a_strength_and_has_no_null():
    schema = to_strict_json_schema(CriterionAnswer)
    assert "strength" in schema["required"]
    assert schema["properties"]["strength"] == {**schema["properties"]["strength"],
                                                "type": "string", "enum": ["direct", "indirect", "none"]}
    assert "default" not in schema["properties"]["strength"] and "anyOf" not in schema["properties"]["strength"]


def test_a_missing_or_null_strength_reads_as_unclassified():
    assert CriterionAnswer.model_validate({"criterion_id": "a", "status": "confirmed"}).strength == "none"
    assert CriterionAnswer.model_validate({"criterion_id": "a", "status": "confirmed", "strength": None}).strength == "none"


# ---------------------------------------------------------------------------
# Extraction: what is stored
# ---------------------------------------------------------------------------

def test_an_unclassified_confirmed_answer_is_stored_as_indirect_and_flagged():
    answers = verify_research(research_of(confirmed("a", "twelve branches", strength="none"),
                                          confirmed("b", "Visit our locations")), [PAGE], ICP_)
    for cid in "ab":
        assert answers[cid]["status"] == "confirmed" and answers[cid]["strength"] == "indirect"
        assert answers[cid]["strength_note"] == UNCLASSIFIED


def test_a_classified_answer_keeps_its_strength_unflagged():
    answers = verify_research(research_of(confirmed("a", "twelve branches", strength="direct"),
                                          confirmed("b", "Visit our locations", strength="indirect")), [PAGE], ICP_)
    assert (answers["a"]["strength"], answers["b"]["strength"]) == ("direct", "indirect")
    assert "strength_note" not in answers["a"] and "strength_note" not in answers["b"]


def test_a_rejection_stands_only_when_graded_direct_and_unknown_has_no_strength():
    answers = verify_research(research_of(
        CriterionAnswer(criterion_id="a", status="rejected", strength="direct",
                        evidence=Evidence(quote="twelve branches", source_url=PAGE.url)),
        CriterionAnswer(criterion_id="b", status="unknown", strength="indirect")), [PAGE], ICP_)
    assert (answers["a"]["status"], answers["a"]["strength"]) == ("rejected", "direct")
    assert answers["b"]["strength"] is None
    # A rejection that isn't a plain statement against the criterion: its passage is set aside.
    weak = verify_research(research_of(
        CriterionAnswer(criterion_id="a", status="rejected", strength="none",
                        evidence=Evidence(quote="twelve branches", source_url=PAGE.url))), [PAGE], ICP_)
    assert weak["a"]["status"] == "unknown" and weak["a"]["set_aside"]["reason"] == "doesn't contradict it"


# ---------------------------------------------------------------------------
# Scoring
# ---------------------------------------------------------------------------

def scored(**answers):
    return score_company({"status": "done", "answers": answers}, ICP_)


def test_unclassified_evidence_earns_half_points_and_score_differs_from_coverage():
    """The live failure: every answer unclassified made score equal coverage. Not any more."""
    s = scored(a={"status": "confirmed", "quote": "q", "strength": "indirect", "strength_note": UNCLASSIFIED},
               b={"status": "confirmed", "quote": "q", "strength": None})
    assert s["coverage"] == 100 and s["score"] == 30 + 20
    assert all(b["evidence"] == "indirect" and b["unclassified"] for b in s["breakdown"])
    assert all(b["reason"].startswith("evidence strength wasn't classified") for b in s["breakdown"])


def test_direct_evidence_earns_full_points():
    s = scored(a={"status": "confirmed", "quote": "q", "strength": "direct"},
               b={"status": "confirmed", "quote": "q", "strength": "indirect"})
    assert s["score"] == 60 + 20 and [b["unclassified"] for b in s["breakdown"]] == [False, False]


def test_historical_answers_without_the_field_still_count_as_direct():
    """Research stored before evidence strength existed has no strength key: it scores as it always did."""
    s = scored(a={"status": "confirmed", "quote": "q", "source_url": None, "note": None},
               b={"status": "rejected", "quote": "q", "source_url": None, "note": None})
    assert s["score"] == 60 and s["coverage"] == 100
    assert s["breakdown"][0]["evidence"] == "direct" and not s["breakdown"][0]["unclassified"]


def test_research_cached_before_the_fix_is_not_reused():
    assert ":strength" in research.EXTRACTION_VERSION


# ---------------------------------------------------------------------------
# Discovery: why fewer than asked for
# ---------------------------------------------------------------------------

def test_shortfall_reasons():
    assert shortfall(10, 10, 10, False, None) is None
    assert shortfall(10, 10, 8, False, "today's spending cap is reached") == \
        "a second search didn't run: today's spending cap is reached"
    assert shortfall(10, 10, 8, True, None) == "two searches found no more companies whose websites checked out"
    assert shortfall(10, 4, 4, False, None) == "this message's research limit left room for 4"
    assert shortfall(15, 10, 10, False, None) == f"one search finds at most {config.MAX_DISCOVERED_COMPANIES} companies"
    assert shortfall(10, 4, 2, False, None) == "the search found no more companies whose websites checked out"


def test_a_refused_retry_gives_its_reason_to_the_agent_and_the_user(tmp_path):
    ctx, events = ready(tmp_path, FIRST, SECOND)
    ctx.policy.usage["cost_usd"] = (config.AGENT_MAX_TURN_USD - config.RESERVE_FOR_REPLY_USD
                                    - config.RESERVE_PER_DISCOVERY_CALL_USD - config.RESERVE_PER_RESEARCHED_USD * 1.5)
    out = check_and_run(ctx, {"search_query": "advisory firms", "count": 3})
    reason = "a second search didn't run: this message's spending limit doesn't cover another search"
    assert out["short_reason"] == reason and out["funnel"]["short_reason"] == reason
    assert f"Stopped at 1 of 3: {reason}" in events
    assert "short_reason" in out["next"]
    meta = ctx.store.get_meta(f"run:{ctx.session['run_id']}")
    assert meta["funnel"][-1]["short_reason"] == reason
    assert f"Fewer companies than asked for: {reason}." in results_reply(ctx.session, ctx.store)


def test_each_refusal_has_its_own_reason(tmp_path, monkeypatch):
    ctx, _ = ready(tmp_path)
    monkeypatch.setattr(ctx.policy, "time_left", lambda: 30)
    assert not ctx.policy.retry_discovery()
    assert ctx.policy.retry_refused == "not enough time was left in this message for another search"
    ctx.policy.spent = lambda: config.MAX_DAILY_SPEND_USD
    assert not ctx.policy.retry_discovery() and ctx.policy.retry_refused == "today's spending cap is reached"
    ctx.policy.counts["discoveries"] = config.AGENT_MAX_DISCOVERIES
    assert ctx.policy.retry_refused and not ctx.policy.retry_discovery()
    assert ctx.policy.retry_refused == f"this message already used its {config.AGENT_MAX_DISCOVERIES} searches"


def test_a_retry_that_still_falls_short_says_so(tmp_path):
    ctx, events = ready(tmp_path, FIRST, [])
    out = check_and_run(ctx, {"search_query": "advisory firms", "count": 3})
    assert out["funnel"]["discovery_passes"] == 2
    assert out["short_reason"] == "two searches found no more companies whose websites checked out"


def test_enough_companies_means_no_reason(tmp_path):
    ctx, events = ready(tmp_path, FIRST, SECOND)
    out = check_and_run(ctx, {"search_query": "advisory firms", "count": 3})
    assert "short_reason" not in out and "short_reason" not in out["funnel"]
    assert not any(e.startswith("Stopped at") for e in events)
