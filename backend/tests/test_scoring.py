from prospect.scoring import score_company
from tests.helpers import ICP

# DEFAULT_ICP: advisory 35, independent 20, HNW families 30, US 15


def company(statuses, status="done"):
    ids = [c.id for c in ICP.criteria]
    return {"status": status, "answers": {i: {"status": s, "quote": None, "source_url": None} for i, s in zip(ids, statuses)}}


def test_points_are_weights_of_confirmed_criteria():
    r = score_company(company(["confirmed"] * 4), ICP)
    assert r["score"] == 100 and r["coverage"] == 100 and r["fit"] == "High" and r["review_status"] == "complete"


def test_unknown_lowers_coverage_not_fit():
    r = score_company(company(["confirmed", "confirmed", "confirmed", "unknown"]), ICP)
    assert r["score"] == 85 and r["coverage"] == 85 and r["missing"] == ["Based in the US"]
    assert r["fit"] == "High" and r["review_status"] == "complete"  # can't change tier
    assert "No evidence yet: Based in the US" in r["explanation"]


def test_missing_information_is_never_low_fit():
    r = score_company(company(["confirmed", "unknown", "unknown", "unknown"]), ICP)
    assert r["score"] == 35 and r["coverage"] == 35
    assert r["fit"] == "Needs review" and r["review_status"] == "needs_review"


def test_rejections_count_toward_coverage():
    r = score_company(company(["rejected", "unknown", "rejected", "confirmed"]), ICP)
    assert r["score"] == 15 and r["coverage"] == 80 and r["fit"] == "Low"
    assert "Contradicted: Financial advisory firm and High-net-worth individuals and families" in r["explanation"]


def test_weights_come_from_the_icp():
    icp = ICP.model_copy(deep=True)
    icp.criteria[0].weight, icp.criteria[3].weight = 40, 10
    r = score_company(company(["confirmed", "unknown", "unknown", "unknown"]), icp)
    assert r["score"] == 40


def test_failed_and_pending_companies():
    failed = score_company({"status": "failed", "error": "HTTP 403"}, ICP)
    assert failed["fit"] == "Failed" and failed["coverage"] is None
    assert score_company({"status": "scraping"}, ICP)["review_status"] == "pending"
