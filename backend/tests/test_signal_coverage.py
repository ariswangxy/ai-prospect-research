"""The Phase 0 coverage measurement reports the four signal states honestly: "no signals found"
only when live sources covered the window, "insufficient coverage" otherwise, never a negative."""

from evals.signal_coverage import hiring_state, news_state, signal_state, type_state


def company(boards=(), feeds=(), reach="ok", unsupported=(), sitemaps=0):
    return {"reach": reach, "boards": list(boards), "feeds": list(feeds), "unsupported_ats": list(unsupported),
            "sitemaps": sitemaps}


def board(status="active", relevant=0):
    return {"status": status, "open": 3, "relevant_30d": relevant, "relevant_90d": relevant, "new_30d": 3, "new_90d": 3}


def feed(status="active", launches=0):
    return {"status": status, "kind": "blog", "launch_30d": launches, "launch_90d": launches, "new_30d": 2, "new_90d": 2}


def test_no_live_source_is_insufficient_coverage_never_no_signals():
    assert signal_state(company()) == "insufficient_coverage"
    assert signal_state(company(unsupported=["workday"], sitemaps=2)) == "insufficient_coverage"
    assert signal_state(company(reach="unreachable")) == "insufficient_coverage"
    assert hiring_state(company(boards=[board("needs_confirmation")])) == "needs_confirmation"  # a guess isn't used


def test_no_signals_found_needs_every_type_covered_by_a_live_source():
    assert signal_state(company(boards=[board()], feeds=[feed()])) == "no_signals_found"
    assert signal_state(company(feeds=[feed()])) == "insufficient_coverage"      # hiring not covered
    assert type_state(company(feeds=[feed()]), "launch") == "none_found"
    assert type_state(company(feeds=[feed()]), "hiring") == "insufficient"


def test_a_relevant_event_in_the_window_is_signals_found():
    assert signal_state(company(boards=[board(relevant=2)])) == "signals_found"
    assert signal_state(company(feeds=[feed(launches=1)])) == "signals_found"
    assert news_state(company(feeds=[feed("stale")])) == "stale" and news_state(company(sitemaps=1)) == "sitemap_only"
