from types import SimpleNamespace

import pytest

from prospect import icp as icp_mod
from prospect.icp import DEFAULT_ICP, build_icp, criteria_hash, normalize_weights, validate_icp
from tests.helpers import FakeClient


@pytest.mark.parametrize("weights", [[35, 25, 20, 10, 10], [1, 1, 1], [40, 40, 40, 40, 40, 40], [0, 0], [7, 13, 22]])
def test_normalized_weights_total_100(weights):
    result = normalize_weights(weights)
    assert sum(result) == 100 and len(result) == len(weights)


def test_normalize_keeps_proportions():
    assert normalize_weights([35, 25, 20, 10, 10]) == [35, 25, 20, 10, 10]
    assert normalize_weights([2, 1, 1]) == [50, 25, 25]


def test_default_icp_is_valid():
    assert validate_icp(DEFAULT_ICP) == []
    assert [c.weight for c in DEFAULT_ICP.criteria] == [35, 20, 30, 15]
    assert not any("employee" in c.id for c in DEFAULT_ICP.criteria)


def test_validate_catches_bad_totals():
    bad = DEFAULT_ICP.model_copy(deep=True)
    bad.criteria[0].weight = 50
    assert "Weights must total 100" in validate_icp(bad)


def test_criteria_hash_ignores_weights_but_not_wording():
    reweighted = DEFAULT_ICP.model_copy(deep=True)
    reweighted.criteria[0].weight, reweighted.criteria[1].weight = 30, 30
    assert criteria_hash(reweighted) == criteria_hash(DEFAULT_ICP)
    reworded = DEFAULT_ICP.model_copy(deep=True)
    reworded.criteria[0].description = "Something else"
    assert criteria_hash(reworded) != criteria_hash(DEFAULT_ICP)


def test_build_icp_makes_unique_ids_and_caps_at_six():
    drafts = [("Same name", "d", 10)] * 8
    icp = build_icp("s", drafts)
    assert len(icp.criteria) == 6
    assert len({c.id for c in icp.criteria}) == 6


def test_generate_icp_uses_structured_output():
    draft = icp_mod._DraftICP(summary="Dental clinics", criteria=[
        icp_mod._DraftCriterion(label="Dental clinic", description="Offers dental care", weight=30),
        icp_mod._DraftCriterion(label="Independent", description="Not part of a chain", weight=20),
    ])
    client = FakeClient(draft)
    result = icp_mod.generate_icp("I sell to dentists", client=client, model="m")
    assert client.calls[0]["text_format"] is icp_mod._DraftICP
    assert [c.weight for c in result.criteria] == [60, 40]
    assert result.criteria[0].id == "dental_clinic"
