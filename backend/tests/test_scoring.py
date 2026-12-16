from prospect.scoring import score_company
from tests.helpers import ICP


def company(statuses, status="done"):
    ids = [c.id for c in ICP.criteria]
    return {"status": status, "answers": {i: {"status": s, "quote": None, "source_url": None} for i, s in zip(ids, statuses)}}


def test_points_are_weights_of_confirmed_criteria():
    r = score_company(company(["confirmed"] * 5), ICP)
    assert r["score"] == 100 and r["fit"] == "High" and r["review_status"] == "complete"


def test_unknown_is_flagged_not_counted_as_no():
    r = score_company(company(["confirmed", "confirmed", "confirmed", "confirmed", "unknown"]), ICP)
    assert r["score"] == 90 and r["missing"] == ["11–200 employees"]
    assert r["review_status"] == "complete"  # can't change tier
    assert "Not stated on the website: 11–200 employees" in r["explanation"]


def test_needs_review_when_unknowns_could_change_the_tier():
    r = score_company(company(["confirmed", "unknown", "unknown", "unknown", "unknown"]), ICP)
    assert r["score"] == 35 and r["fit"] == "Low" and r["review_status"] == "needs_review"


def test_rejected_criteria_are_explained():
    r = score_company(company(["unknown", "rejected", "unknown", "unknown", "unknown"]), ICP)
    assert r["score"] == 0 and "Rejected: Serves individuals and families" in r["explanation"]


def test_weights_come_from_the_icp():
    icp = ICP.model_copy(deep=True)
    icp.criteria[0].weight, icp.criteria[4].weight = 40, 5
    r = score_company(company(["confirmed", "unknown", "unknown", "unknown", "unknown"]), icp)
    assert r["score"] == 40


def test_failed_and_pending_companies():
    assert score_company({"status": "failed", "error": "HTTP 403"}, ICP)["fit"] == "Failed"
    assert score_company({"status": "scraping"}, ICP)["review_status"] == "pending"
