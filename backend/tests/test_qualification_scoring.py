"""Qualification scoring: required vs. signal criteria, need vs. fit, evidence strength,
the 40% weight cap, set_target's rules for criteria, transparent explanations, and research
made before any of these existed scoring exactly as it did. No network, no paid calls."""

import itertools

import pytest

from evals.scoring_eval import evaluate, score_v1
from prospect import toolkit
from prospect.enrichment import UNCLASSIFIED, CompanyResearch, CriterionAnswer, Evidence, verify_research
from prospect.icp import ICP, build_icp, cap_weights, criteria_hash
from prospect.scoring import score_company
from prospect.scraper import Page
from tests.test_segments import AGENTS, C, segment, stepfun, targets  # noqa: F401  (fixture)


@pytest.fixture(autouse=True)
def no_delay(monkeypatch):
    monkeypatch.setattr("prospect.config.DELAY_BETWEEN_REQUESTS", 0)


def icp(*criteria):
    """criteria: (label, weight, required, basis)."""
    return build_icp("test segment", [(label, label, w, req, basis) for label, w, req, basis in criteria])


GATED = icp(("Independent RIA", 30, True, "fit"), ("Estate planning", 30, False, "need"),
            ("HNW clients", 20, False, "need"), ("Team of advisors", 20, False, "fit"))


def company(**answers):
    """answers: criterion id -> "confirmed" | "confirmed:indirect" | "rejected" | "unknown"."""
    out = {}
    for cid, value in answers.items():
        status, _, strength = value.partition(":")
        out[cid] = {"status": status, "quote": None if status == "unknown" else f"{cid} quote",
                    "source_url": None if status == "unknown" else "https://x.example", "note": None,
                    **({"strength": strength or "direct"} if status == "confirmed" else {})}
    return {"status": "done", "answers": out}


# ---------------------------------------------------------------------------
# Points
# ---------------------------------------------------------------------------

def test_direct_evidence_earns_full_points_and_indirect_half_for_a_signal():
    r = score_company(company(independent_ria="confirmed", estate_planning="confirmed",
                              hnw_clients="confirmed:indirect", team_of_advisors="confirmed:indirect"), GATED)
    points = {b["criterion_id"]: b["points"] for b in r["breakdown"]}
    assert points == {"independent_ria": 30, "estate_planning": 30, "hnw_clients": 10, "team_of_advisors": 10}
    assert r["score"] == 80 and r["fit"] == "High"
    hnw = next(b for b in r["breakdown"] if b["criterion_id"] == "hnw_clients")
    assert hnw["strength"] == "indirect" and hnw["reason"] == "indirect evidence: half points"


def test_half_points_round_down():
    odd = icp(("Gate", 35, True, "fit"), ("Signal", 25, False, "need"), ("Other", 40, False, "fit"))
    r = score_company(company(gate="confirmed", signal="confirmed:indirect", other="confirmed"), odd)
    assert [b["points"] for b in r["breakdown"]] == [35, 12, 40]


# ---------------------------------------------------------------------------
# Required criteria gate the fit
# ---------------------------------------------------------------------------

def test_a_rejected_required_criterion_means_low_whatever_the_score():
    r = score_company(company(independent_ria="rejected", estate_planning="confirmed", hnw_clients="confirmed",
                              team_of_advisors="confirmed"), GATED)
    assert r["score"] == 70 and r["fit"] == "Low" and r["review_status"] == "complete"
    assert r["explanation"].startswith("Low fit: the site contradicts required Independent RIA (“independent_ria quote”).")


def test_an_unknown_required_criterion_means_needs_review():
    r = score_company(company(estate_planning="confirmed", hnw_clients="confirmed", team_of_advisors="confirmed"), GATED)
    assert r["fit"] == "Needs review" and r["review_status"] == "needs_review"
    assert r["explanation"].startswith("Needs review: required Independent RIA has no evidence.")


def test_a_required_criterion_needs_direct_confirmation():
    r = score_company(company(independent_ria="confirmed:indirect", estate_planning="confirmed",
                              hnw_clients="confirmed", team_of_advisors="confirmed"), GATED)
    gate = r["breakdown"][0]
    assert gate["points"] == 0 and "needs a direct statement" in gate["reason"]
    assert r["fit"] == "Needs review" and "is only implied" in r["explanation"]


def test_with_every_required_criterion_confirmed_the_tier_comes_from_the_score():
    r = score_company(company(independent_ria="confirmed", estate_planning="rejected", hnw_clients="confirmed",
                              team_of_advisors="rejected"), GATED)
    assert r["score"] == 50 and r["fit"] == "Medium"
    assert "Required criteria confirmed directly: Independent RIA." in r["explanation"]
    # Every required criterion confirmed: missing signals don't send it to review. The fit is what
    # the evidence shows, and the explanation says what is missing and what it could add.
    r = score_company(company(independent_ria="confirmed", estate_planning="confirmed"), GATED)
    assert r["score"] == 60 and r["fit"] == "Medium" and r["ceiling"] == 100 and r["missing_could_change"]
    assert "No evidence yet: HNW clients and Team of advisors (up to 40 more points)." in r["explanation"]


# ---------------------------------------------------------------------------
# Backward compatibility
# ---------------------------------------------------------------------------

LEGACY = ICP.model_validate({"summary": "x", "criteria": [
    {"id": "a", "label": "A", "description": "a", "weight": 35}, {"id": "b", "label": "B", "description": "b", "weight": 20},
    {"id": "c", "label": "C", "description": "c", "weight": 30}, {"id": "d", "label": "D", "description": "d", "weight": 15}]})


def test_an_icp_saved_before_required_criteria_loads_as_all_signals():
    assert all(c.required is False and c.basis is None for c in LEGACY.criteria)


@pytest.mark.parametrize("statuses", list(itertools.product(["confirmed", "rejected", "unknown"], repeat=4)))
def test_research_from_before_scores_exactly_as_it_did(statuses):
    """Answers without a strength, criteria without required: score and fit equal main's scoring."""
    answers = {cid: {"status": s, "quote": "q" if s != "unknown" else None, "source_url": None, "note": None}
               for cid, s in zip("abcd", statuses)}
    old, new = score_v1({"status": "done", "answers": answers}, LEGACY), score_company({"status": "done", "answers": answers}, LEGACY)
    assert (new["score"], new["coverage"], new["fit"]) == (old["score"], old["coverage"], old["fit"])


def test_extraction_records_strength_and_never_assumes_direct():
    page = Page("https://x.example", "homepage", "X", "We have twelve branches. Visit our locations.")
    research = CompanyResearch(company_name=None, industry=None, overview=None, products_and_services=[],
                               target_customers=None, employee_count=None, employee_count_text=None, employee_evidence=None,
                               answers=[CriterionAnswer(criterion_id="a", status="confirmed", strength="indirect",
                                                        evidence=Evidence(quote="Visit our locations", source_url=page.url)),
                                        CriterionAnswer(criterion_id="b", status="confirmed",  # strength left out
                                                        evidence=Evidence(quote="twelve branches", source_url=page.url)),
                                        CriterionAnswer(criterion_id="c", status="rejected", strength="direct",
                                                        evidence=Evidence(quote="We have twelve", source_url=page.url))])
    answers = verify_research(research, [page], LEGACY)
    # A rejection keeps its grade: it stands only when direct (D-015).
    assert [answers[c]["strength"] for c in "abcd"] == ["indirect", "indirect", "direct", None]
    assert answers["b"]["strength_note"] == UNCLASSIFIED and "strength_note" not in answers["a"]


# ---------------------------------------------------------------------------
# Weights
# ---------------------------------------------------------------------------

def test_no_criterion_carries_more_than_40_percent():
    assert cap_weights([60, 20, 20]) == [40, 30, 30]
    assert cap_weights([90, 5, 5]) == [40, 30, 30]
    assert cap_weights([35, 25, 20, 10, 10]) == [35, 25, 20, 10, 10]  # already within: unchanged
    assert cap_weights([60, 40]) == [60, 40]  # two criteria can't meet the cap: left as they are
    for weights in ([100, 1, 1, 1, 1], [45, 45, 10], [7, 13, 22], [0, 0, 0]):
        capped = cap_weights(weights)
        assert sum(capped) == 100 and max(capped) <= 40


def test_required_and_basis_dont_change_the_questions_asked():
    """Marking a criterion required rescores cached research; it doesn't research again."""
    plain = build_icp("s", [("A", "a", 40), ("B", "b", 30), ("C", "c", 30)])
    gated = build_icp("s", [("A", "a", 40, True, "fit"), ("B", "b", 30, False, "need"), ("C", "c", 30)])
    assert criteria_hash(plain) == criteria_hash(gated)
    assert [(c.required, c.basis) for c in gated.criteria] == [(True, "fit"), (False, "need"), (False, None)]


# ---------------------------------------------------------------------------
# set_target's rules for criteria
# ---------------------------------------------------------------------------

THREE = [C("Ships an AI agent feature", "Its product includes an AI agent", 40, True, "need"),
         C("Developer-facing product", "Sells to software developers", 30),
         C("Publishes API docs", "Has public API documentation", 30)]


@pytest.mark.parametrize("criteria, problem", [
    (THREE[:2], "needs 3 to 5 criteria (it has 2)"),
    (THREE + [C(f"Extra {i}", "x", 10) for i in range(3)], "needs 3 to 5 criteria (it has 6)"),
    ([{**c, "required": False} for c in THREE], "mark 1 to 2 criteria required"),
    ([{**c, "required": True} for c in THREE], "mark 1 to 2 criteria required"),
    ([{**c, "basis": "fit"} for c in THREE], "no criterion shows the need"),
])
def test_set_target_refuses_criteria_that_break_the_rules(stepfun, criteria, problem):  # noqa: F811
    out = toolkit.set_target(stepfun, targets({**AGENTS, "criteria": criteria}))
    assert problem in out["error"]


def test_set_target_caps_weights_and_keeps_required_and_basis(stepfun):  # noqa: F811
    criteria = [{**THREE[0], "weight": 70}, THREE[1], THREE[2]]
    out = toolkit.set_target(stepfun, targets({**AGENTS, "criteria": criteria}))
    assert [c["weight"] for c in out["icp"]["criteria"]] == [40, 30, 30]
    assert [(c["required"], c["basis"]) for c in out["icp"]["criteria"]] == [(True, "need"), (False, "fit"), (False, "fit")]


def test_a_required_criterion_may_confirm_the_kind_itself(stepfun):  # noqa: F811
    """'Independent RIA' for independent RIAs restates the segment; as a gate it catches look-alikes."""
    ria = segment("independent RIAs", "Step 5", "x", [
        C("Independent RIA", "Says it is an independent RIA", 30, True, "fit"),
        C("Estate planning service", "Reviews estate plans", 40, False, "need"), C("Team of advisors", "Five or more", 30)])
    assert "error" not in toolkit.set_target(stepfun, targets(ria))
    as_signal = {**ria, "criteria": [{**ria["criteria"][0], "required": False}, {**ria["criteria"][1], "required": True},
                                     ria["criteria"][2]]}
    assert "only restates 'independent RIAs'" in toolkit.set_target(stepfun, targets(as_signal))["error"]


def test_the_schema_asks_for_required_and_basis_on_every_criterion():
    spec = next(s for s in toolkit.specs() if s["name"] == "set_target")
    item = spec["parameters"]["properties"]["criteria"]["items"]
    assert {"required", "basis"} <= set(item["required"])
    assert item["properties"]["basis"]["enum"] == ["need", "fit"]


# ---------------------------------------------------------------------------
# The offline evaluation, as a regression guard
# ---------------------------------------------------------------------------

def test_scoring_evaluation_before_and_after():
    result = evaluate()
    for group, gain in (("tuning", 20), ("holdout", 20), ("unseen", 15)):
        o = result[group]["overall"]
        assert o["scoring_only"]["coverage_mean"] == o["before"]["coverage_mean"]  # same evidence: only scoring differs
        assert o["after"]["agreement_pct"] >= o["before"]["agreement_pct"] + gain
        assert o["after"]["needs_review_pct"] < o["before"]["needs_review_pct"]
    unseen = result["unseen"]["overall"]
    assert unseen["after"]["tied_pct"] < unseen["before"]["tied_pct"]
    assert unseen["after"]["score_is_coverage_pct"] < unseen["before"]["score_is_coverage_pct"]
    rows = {(r["segment"][:12], r["domain"]): r["after"]["fit"] for g in result.values() for r in g["rows"]}
    assert rows[("StepFun → ro", "forgebots.example")] == "Low"          # a rejected must-have
    assert rows[("Artly AI → c", "pinehollow.example")] == "Low"         # no bar at all
    assert rows[("Wealth.com →", "maplestreet.example")] in ("High", "Low")  # High only with production's criteria
    assert rows[("HOLDOUT Rota", "copperkettle.example")] == "Needs review"  # locations implied, never stated
    assert rows[("HOLDOUT Sent", "harveststate.example")] == "Low"       # a bank, not a credit union
    # Unseen: the production errors' patterns, read for meaning.
    naive = {(r["segment"][:12], r["domain"]): r["before"]["fit"] for r in result["unseen"]["rows"]}
    for domain in ("parlant.example", "relaydesk.example"):           # Teloz and ConnectTo patterns
        assert naive[("UNSEEN StepF", domain)] == "High" and rows[("UNSEEN StepF", domain)] == "Medium"
    assert rows[("UNSEEN StepF", "quietline.example")] == "Low"          # no AI voice agent
    assert naive[("UNSEEN Ledge", "fultontrading.example")] == "High"    # "made by 40 manufacturers"
    assert rows[("UNSEEN Ledge", "fultontrading.example")] == "Needs review"
