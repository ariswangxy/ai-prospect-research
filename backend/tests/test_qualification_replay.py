"""evals/qualification_replay.py on the labelled iteration E records: the splits share no company, the
reconstruction reproduces the fits main recorded, and the Q2 rules only ever remove or downgrade a
qualification: they never invent one."""

import pytest

from evals import qualification_replay as rp


@pytest.fixture(scope="module")
def rows():
    records, inputs = rp.load()
    return rp.replay(records, inputs, "stand_in")


def test_one_record_per_company_and_no_domain_in_both_splits():
    records, _ = rp.load()
    keys = [(r["seller"], r["domain"]) for r in records]
    assert len(keys) == len(set(keys)) == 212
    dev = {r["domain"] for r in records if r["split"] == "dev"}
    held = {r["domain"] for r in records if r["split"] == "heldout"}
    assert dev and held and not dev & held


def test_the_reconstruction_reproduces_mains_recorded_fits(rows):
    if rp.main_scorer() is None:
        pytest.skip("the commit before Q2 (evals.qualification_replay.BASELINE) isn't available")
    e = [r for r in rows if r["source"] == "E" and r["recorded_fit"] not in (None, "Failed")]
    assert sum(r["main"] == r["recorded_fit"] for r in e) >= 0.95 * len(e)


def test_the_q2_rules_never_qualify_a_company_main_did_not(rows):
    for r in rows:
        for mode in ("q2_upper", "q2_lower"):
            if r[mode] in rp.QUALIFIED:
                assert r["main"] in rp.QUALIFIED or r["source"] != "E", (r["domain"], mode)


def test_no_competitor_stays_qualified_once_its_own_text_names_the_offering(rows):
    for r in rows:
        if r["q2_lower_role"] == "competitor":
            assert r["q2_lower"] not in rp.QUALIFIED, r["domain"]
