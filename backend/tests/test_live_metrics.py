"""evals/live_metrics.py: buyer precision, leakage, recall and cost per genuinely qualified buyer are
computed from manual classes, and the saved iteration E data is complete (every company classified)."""

from evals import live_metrics as lm


def run(seller, companies, cost=0.1, searches=2, seconds=60):
    return {"seller": seller, "cost_usd": cost, "searches": searches, "seconds": seconds,
            "verification": {"answers_verified": 3, "answers_discarded": 1}, "companies": companies}


def test_metrics_count_only_genuine_buyers_as_qualified():
    classes = {"S": {"b1.com": {"class": "B"}, "b2.com": {"class": "B"}, "c.com": {"class": "C"},
                     "a.com": {"class": "A"}}}
    m = lm.metrics([run("S", [{"domain": "b1.com", "fit": "High", "workflow_quote": True},
                              {"domain": "c.com", "fit": "High"}, {"domain": "a.com", "fit": "Medium"},
                              {"domain": "b2.com", "fit": "Needs review"}], cost=0.3, searches=3)], classes)
    assert m["precision_high"] == {"n": 1, "of": 2, "rate": 0.5}
    assert m["competitor_leakage"]["n"] == 1 and m["adjacent_leakage"]["n"] == 1
    assert m["recall_within_candidates"] == {"n": 1, "of": 2, "rate": 0.5}
    assert m["lost_buyers"] == ["b2.com (Needs review)"]
    assert m["cost_per_qualified_buyer"] == 0.3 and m["qualified_buyers_per_search"] == 0.333


def test_no_qualified_buyer_means_no_cost_figure_and_unclassified_is_reported():
    m = lm.metrics([run("S", [{"domain": "x.com", "fit": "High"}])], {"S": {}})
    assert m["cost_per_qualified_buyer"] is None and m["unclassified"] == ["S: x.com"]


def test_the_saved_iteration_e_data_is_fully_classified():
    runs, classes = lm.load()
    assert len(runs) == 40  # iteration E and #26 (34), the Q2 live check (6)
    assert lm.metrics(runs, classes)["unclassified"] == []
