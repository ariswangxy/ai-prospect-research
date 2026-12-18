"""Evidence assessment and scoring, second round (Phase 2f): what evidence means, not which words
it shares; coverage apart from the score; need apart from fit; the agent's reply and the scores
in agreement. Regression cases for the production StepFun run of 2026-12-18 (Teloz, ConnectTo).
No network, no paid calls."""

import pytest

from evals.qualification_fixtures import _icp
from prospect import research, toolkit
from prospect.enrichment import INSTRUCTIONS, CompanyResearch, CriterionAnswer, Evidence, context_of, verify_research
from prospect.evidence import rank_links
from prospect.icp import Criterion
from prospect.research_agent import INSTRUCTIONS as AGENT_INSTRUCTIONS
from prospect.scoring import score_company
from prospect.scraper import Page
from tests.test_research_agent import make


@pytest.fixture(autouse=True)
def no_delay(monkeypatch):
    monkeypatch.setattr("prospect.config.DELAY_BETWEEN_REQUESTS", 0)


def voice_icp():
    """Shaped like the production StepFun segment: voice agents (required), interruption handling, volume."""
    icp = _icp("voice AI agent platforms", [
        ("voice", "AI voice agents", "AI agents that talk with callers on the phone", 40),
        ("interrupt", "Handles caller interruptions", "The voice agent stops or adapts when a caller talks over it", 35),
        ("volume", "High call volume", "Call volumes or enterprise contact centre customers", 25)])
    flags = {"ai_voice_agents": (True, "fit"), "handles_caller_interruptions": (False, "need"),
             "high_call_volume": (False, "need")}
    return icp.model_copy(update={"criteria": [c.model_copy(update=dict(zip(("required", "basis"), flags[c.id])))
                                               for c in icp.criteria]})


def done(**answers):
    def one(v):
        status, *rest = v if isinstance(v, tuple) else (v,)
        return {"status": status, "quote": "q" if status != "unknown" else None, "source_url": None, "note": None,
                "strength": rest[0] if rest else ("direct" if status == "confirmed" else None)}
    return {"status": "done", "answers": {k: one(v) for k, v in answers.items()}}


PAGES = [Page("https://teloz.example", "homepage", "T", "AI voice agents that answer every call."),
         Page("https://teloz.example/features", "features", "F",
              "Live monitoring dashboard.\nSupervisors can barge in on any live call to coach agents.")]


def research_of(*answers):
    return CompanyResearch(company_name=None, industry=None, overview=None, products_and_services=[],
                           target_customers=None, employee_count=None, employee_count_text=None,
                           employee_evidence=None, answers=list(answers))


# ---------------------------------------------------------------------------
# Extraction: meaning first
# ---------------------------------------------------------------------------

def test_the_model_reads_the_passage_before_judging_it():
    order = list(CriterionAnswer.model_fields)
    assert order.index("evidence") < order.index("reading") < order.index("status") < order.index("strength")
    assert "Judge meaning, not words" in INSTRUCTIONS and "another sense of the word" in INSTRUCTIONS


def test_teloz_a_passage_sharing_the_words_is_set_aside_not_scored():
    """Teloz scored 100 on supervisors "barging in" for a criterion about callers interrupting."""
    icp = voice_icp()
    answers = verify_research(research_of(
        CriterionAnswer(criterion_id="ai_voice_agents", status="confirmed", strength="direct",
                        evidence=Evidence(quote="AI voice agents that answer every call", source_url="https://teloz.example"),
                        reading="the company's AI agents answer phone calls"),
        CriterionAnswer(criterion_id="handles_caller_interruptions", status="unknown",
                        evidence=Evidence(quote="Supervisors can barge in on any live call to coach agents",
                                          source_url="https://teloz.example/features"),
                        reading="supervisors join calls to coach staff; nothing about callers interrupting the agent"),
    ), PAGES, icp)
    aside = answers["handles_caller_interruptions"]
    assert aside["status"] == "unknown" and aside["quote"] is None
    assert aside["set_aside"]["quote"].startswith("Supervisors can barge in")
    assert answers["ai_voice_agents"]["reading"] == "the company's AI agents answer phone calls"
    assert answers["ai_voice_agents"]["context"] == "AI voice agents that answer every call."
    r = score_company({"status": "done", "answers": answers}, icp)
    assert r["score"] == 40 and r["fit"] == "Needs review" and r["fit"] != "High"
    assert "Set aside, as it doesn't show the criterion: Handles caller interruptions (“Supervisors can barge in" \
        in r["explanation"]


def test_a_set_aside_passage_must_still_be_on_the_page():
    icp = voice_icp()
    answers = verify_research(research_of(CriterionAnswer(
        criterion_id="handles_caller_interruptions", status="unknown",
        evidence=Evidence(quote="invented words", source_url="https://teloz.example"), reading="x")), PAGES, icp)
    assert "set_aside" not in answers["handles_caller_interruptions"]


def test_context_is_the_line_around_the_quote():
    ev = Evidence(quote="barge in on any live call", source_url="https://teloz.example/features")
    assert context_of(ev, PAGES) == "Supervisors can barge in on any live call to coach agents."
    long = [Page("https://x.example", "homepage", "X", "word " * 200 + "the quoted part " + "word " * 200)]
    ctx = context_of(Evidence(quote="the quoted part", source_url="https://x.example"), long)
    assert "the quoted part" in ctx and len(ctx) <= 302 and ctx.startswith("…") and ctx.endswith("…")


def test_research_cached_by_the_old_extraction_is_not_reused(tmp_path, monkeypatch):
    from prospect.icp import criteria_hash
    from prospect.store import Store
    store = Store(tmp_path / "s.db")
    icp = voice_icp()
    store.put_research("teloz.example", criteria_hash(icp), {"name": "Old", "answers": {}})
    assert research.EXTRACTION_VERSION and store.get_research("teloz.example", criteria_hash(icp)
                                                             + research.EXTRACTION_VERSION) is None


# ---------------------------------------------------------------------------
# Scoring: four kinds of evidence, coverage apart from score, need apart from fit
# ---------------------------------------------------------------------------

def test_each_criterion_shows_its_kind_of_evidence():
    r = score_company(done(ai_voice_agents="confirmed", handles_caller_interruptions=("confirmed", "indirect"),
                           high_call_volume="rejected"), voice_icp())
    assert [b["evidence"] for b in r["breakdown"]] == ["direct", "indirect", "contradicts"]
    r = score_company(done(ai_voice_agents="confirmed"), voice_icp())
    assert [b["evidence"] for b in r["breakdown"]] == ["direct", "missing", "missing"]


def test_coverage_is_not_the_score():
    """Coverage says how much is known; the score, how much of it qualifies."""
    r = score_company(done(ai_voice_agents="confirmed", handles_caller_interruptions=("confirmed", "indirect"),
                           high_call_volume="rejected"), voice_icp())
    assert (r["score"], r["coverage"], r["ceiling"]) == (57, 100, 57)
    r = score_company(done(ai_voice_agents="confirmed", high_call_volume="confirmed"), voice_icp())
    assert (r["score"], r["coverage"], r["ceiling"]) == (65, 65, 100)


def test_missing_evidence_stays_unknown_and_never_makes_low():
    r = score_company(done(ai_voice_agents="confirmed"), voice_icp())  # 40: Low on evidence, could be High
    assert r["fit"] == "Needs review" and r["missing"] == ["Handles caller interruptions", "High call volume"]
    assert "up to 60 more points" in r["explanation"]
    assert all(b["status"] == "unknown" for b in r["breakdown"][1:])


def test_a_confirmed_failure_of_a_required_criterion_prevents_high():
    r = score_company(done(ai_voice_agents="rejected", handles_caller_interruptions="confirmed",
                           high_call_volume="confirmed"), voice_icp())
    assert r["score"] == 60 and r["fit"] == "Low" and "contradicts required AI voice agents" in r["explanation"]


def test_high_needs_direct_evidence_of_the_need():
    icp = _icp("x", [("a", "Kind", "k", 40), ("b", "Size", "s", 40), ("c", "Pain", "p", 20)])
    icp = icp.model_copy(update={"criteria": [
        icp.criteria[0].model_copy(update={"required": True, "basis": "fit"}),
        icp.criteria[1].model_copy(update={"basis": "fit"}), icp.criteria[2].model_copy(update={"basis": "need"})]})
    fits_only = score_company(done(kind="confirmed", size="confirmed", pain="rejected"), icp)
    assert fits_only["score"] == 80 and fits_only["fit"] == "Medium"
    assert "no need criterion is confirmed directly" in fits_only["explanation"]
    assert "Need 0 of 20 points, fit 80 of 80." in fits_only["explanation"]
    assert score_company(done(kind="confirmed", size="confirmed", pain="confirmed"), icp)["fit"] == "High"
    implied = score_company(done(kind="confirmed", size="confirmed", pain=("confirmed", "indirect")), icp)
    assert implied["score"] == 90 and implied["fit"] == "Medium"


def test_with_every_gate_confirmed_the_fit_is_what_the_evidence_shows():
    """No forced distribution: each tier follows from the evidence alone."""
    icp = voice_icp()
    tiers = {score_company(done(ai_voice_agents="confirmed", handles_caller_interruptions=i, high_call_volume=v),
                           icp)["fit"] for i in ("confirmed", "unknown", "rejected") for v in ("confirmed", "unknown")}
    assert tiers == {"High", "Medium", "Needs review"}


def test_the_explanation_says_why_and_what_is_missing():
    r = score_company(done(ai_voice_agents="confirmed", high_call_volume="confirmed"), voice_icp())
    assert r["fit"] == "Medium"
    for part in ("Medium fit.", "Score 65, from evidence on 65% of the criteria", "Need 25 of 60 points, fit 40 of 40.",
                 "Required criteria confirmed directly: AI voice agents.", "Confirmed: AI voice agents and High call volume.",
                 "No evidence yet: Handles caller interruptions (up to 35 more points)."):
        assert part in r["explanation"]


# ---------------------------------------------------------------------------
# The agent's reply and the scores agree (ConnectTo)
# ---------------------------------------------------------------------------

def _table(ctx):
    icp = voice_icp()
    answers = {"ai_voice_agents": {"status": "confirmed", "quote": "AI voice agents talk with your callers",
                                   "source_url": "https://connectto.example", "note": None, "strength": "direct"},
               "handles_caller_interruptions": {"status": "confirmed", "strength": "direct",
                                                "quote": "Transfers the call to a live agent whenever a caller asks",
                                                "source_url": "https://connectto.example/features", "note": None},
               "high_call_volume": {"status": "confirmed", "quote": "two million calls a month", "strength": "direct",
                                    "source_url": "https://connectto.example", "note": None}}
    company = {**research.new_company("https://connectto.example"), "status": "done", "name": "ConnectTo",
               "answers": answers}
    ctx.session["run_id"] = ctx.store.create_run("voice", icp, [company])
    return ctx


def test_connectto_the_agent_sets_aside_a_quote_it_finds_unconvincing(tmp_path):
    """ConnectTo scored 100 while the agent wrote that call transfers don't establish interruption
    handling. Now the agent sets the quote aside, and the score it reports is the rescored one."""
    ctx = _table(make(tmp_path)[0])
    before = toolkit.query_results(ctx, {"company": "connectto"})
    assert before["fit"] == "High" and before["score"] == 100
    out = toolkit.set_aside_evidence(ctx, {"company": "ConnectTo", "criterion": "Handles caller interruptions",
                                           "reason": "call transfers aren't the agent handling interruptions"})
    assert out["set_aside"] == "Handles caller interruptions"
    assert (out["fit"], out["score"]) == ("Medium", 65) and "Handles caller interruptions" in out["missing"]
    after = toolkit.query_results(ctx, {"company": "connectto"})
    assert (after["fit"], after["score"]) == (out["fit"], out["score"])  # the table and the reply agree
    crit = next(c for c in after["criteria"] if c["label"] == "Handles caller interruptions")
    assert crit["status"] == "unknown" and crit["set_aside"]["by"] == "agent"
    assert crit["set_aside"]["quote"].startswith("Transfers the call")
    assert "run" in ctx.changed


def test_setting_aside_never_confirms_and_needs_a_reason(tmp_path):
    ctx = _table(make(tmp_path)[0])
    args = {"company": "connectto.example", "criterion": "High call volume"}
    assert "error" in toolkit.set_aside_evidence(ctx, {**args, "reason": " "})
    assert "error" in toolkit.set_aside_evidence(ctx, {**args, "criterion": "Nothing", "reason": "x"})
    assert "error" in toolkit.set_aside_evidence(ctx, {**args, "company": "other.example", "reason": "x"})
    toolkit.set_aside_evidence(ctx, {**args, "reason": "it is a customer's volume"})
    assert "no evidence to set aside" in toolkit.set_aside_evidence(ctx, {**args, "reason": "again"})["error"]


def test_the_agent_is_told_to_keep_its_reply_and_the_scores_in_agreement(tmp_path):
    assert "set_aside_evidence" in AGENT_INSTRUCTIONS and "the reply and the scores must agree" in AGENT_INSTRUCTIONS
    assert "names look-alike wording that doesn't count" in AGENT_INSTRUCTIONS
    ctx = _table(make(tmp_path)[0])
    assert ctx.policy.check("set_aside_evidence", {}) is None  # free: no AI, no search
    result = toolkit._result(toolkit.run_view(ctx.store.get_run(ctx.session["run_id"]), ctx.store)["companies"][0])
    assert result["why"].startswith("High fit.") and result["evidence"][1]["evidence"] == "direct"


# ---------------------------------------------------------------------------
# Evidence collection: jobs pages for hiring criteria; a second look when missing evidence matters
# ---------------------------------------------------------------------------

def _crit(label, description, cid="c"):
    return Criterion(id=cid, label=label, description=description, weight=50)


def test_a_hiring_criterion_reads_the_jobs_page():
    links = [("https://x.example/jobs", "Jobs"), ("https://x.example/news", "News")]
    picked = rank_links(links, [_crit("Staffing pressure", "Mentions staff shortages or hiring baristas")], 2)
    assert [u for u, *_ in picked][:1] == ["https://x.example/jobs"]


def test_other_criteria_still_skip_jobs_pages():
    links = [("https://x.example/careers", "Careers"), ("https://x.example/about", "About")]
    picked = rank_links(links, [_crit("Food safety audits", "Mentions HACCP or food safety audits")], 2)
    assert [u for u, *_ in picked] == ["https://x.example/about"]
    picked = rank_links(links, [_crit("Hiring", "Careers pages list open roles")], 2)
    assert "https://x.example/careers" in [u for u, *_ in picked]


def test_a_company_whose_missing_evidence_could_change_its_fit_gets_a_second_look():
    r = score_company(done(ai_voice_agents="confirmed", high_call_volume="confirmed"), voice_icp())
    assert r["fit"] == "Medium" and r["review_status"] == "complete" and r["missing_could_change"]
    full = score_company(done(ai_voice_agents="confirmed", handles_caller_interruptions="confirmed",
                              high_call_volume="confirmed"), voice_icp())
    assert not full["missing_could_change"]
