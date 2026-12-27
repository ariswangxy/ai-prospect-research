"""The coverage-by-method measurement (evals/signal_methods.py) reads pages conservatively: real job
titles only, publication dates only, technology only from what a page loads, and the four states
never call missing evidence negative."""

from datetime import datetime, timezone

from evals import signal_methods as m


def test_roles_need_a_role_word_and_skip_navigation():
    assert m.is_role("Sales Development Representative - UK")
    assert m.is_role("Barista, Terminal B") and m.is_role("Head of Demand Generation")
    for nav in ("Why Venuworks", "Workplace Culture", "Find your next opportunity", "View all jobs", "Become a partner"):
        assert not m.is_role(nav), nav


def test_publication_dates_skip_deadlines():
    text = "Press release December 10, 2026 Forrester study. Applications close on Friday 18 December 2026."
    dates = [d.date().isoformat() for d, _ in m.publication_dates(text)]
    assert dates == ["2026-12-10"]
    assert [d.date().isoformat() for d, _ in m.publication_dates("NEW YORK, Dec. 14, 2026 — Alloy")] == ["2026-12-14"]


def test_jobposting_json_ld_is_found_inside_a_graph():
    html = ('<script type="application/ld+json">{"@context":"https://schema.org","@graph":[{"@type":"Organization"},'
            '{"@type":"JobPosting","title":"Marketing Manager","datePosted":"2026-12-17T15:31:57+01:00"}]}</script>')
    jobs = [o for o in m._ld_objects(html) if "JobPosting" in m._types(o)]
    assert [j["title"] for j in jobs] == ["Marketing Manager"]
    assert m._within(m._date(jobs[0]["datePosted"]))


def test_technology_is_what_the_page_loads_never_what_it_says():
    loads = '<script src="https://js.hs-scripts.com/123.js"></script><p>We beat ZoomInfo and Marketo.</p>'
    assert m.observed_tech([loads], "marketing") == ["HubSpot"]
    assert m.observed_tech(['<a href="https://order.toasttab.com/x">Order</a>'], "ordering") == ["Toast"]


def row(**kw):
    base = {"reachable": True, "baseline": {"reach": "ok", "boards": [], "feeds": []},
            "careers": {"roles": 0, "pages": []}, "jsonld": {"dated": 0, "relevant_in_window": 0},
            "wd_workable": [], "newsroom": {"pages": [], "dated_items": 0, "in_window": 0, "new_feed_items_in_window": 0}}
    for k, v in kw.items():
        base[k] = {**base[k], **v} if isinstance(v, dict) else v
    return base


def test_states_never_turn_missing_evidence_into_no_signals():
    assert m.signal_state(row(), 4) == "insufficient_coverage"
    assert m.signal_state(row(reachable=False), 4) == "insufficient_coverage"
    undated = row(careers={"roles": 6, "pages": ["https://x.example/careers"]})   # roles, but no dates
    assert m.hiring_by_method(undated)[-1] == "undated" and m.signal_state(undated, 4) == "insufficient_coverage"
    dated_both = row(jsonld={"dated": 3, "relevant_in_window": 0}, newsroom={"pages": ["n"], "dated_items": 4})
    assert m.signal_state(dated_both, 4) == "no_signals_found"
    assert m.signal_state(row(newsroom={"pages": ["n"], "dated_items": 2, "in_window": 1}), 4) == "signals_found"


def test_a_guessed_board_counts_only_when_its_name_matches():
    guess = {"status": "needs_confirmation", "name_match": True, "relevant_90d": 1}
    assert m.hiring_by_method(row(baseline={"boards": [guess]}))[1] == "dated"
    assert m.hiring_by_method(row(baseline={"boards": [{**guess, "name_match": False}]}))[1] is None
    assert m.NOW == datetime(2026, 12, 26, tzinfo=timezone.utc)
