"""A web-search citation copied into a URL field never costs the turn its reply.

Live runs (2026-12-25) failed while grounding the reply with "ValueError: Invalid IPv6 URL" in 13
of 38 turns, on main and on the customer-evidence branch alike. In all 10 whose input was
captured, discovery's model had filled found_on with the search tool's Markdown citation instead
of a URL, known_sites put https:// in front of it, and urlparse rejected the "[" in the host. The
model's reply was then replaced by the generic one from the results table. The inputs below are
ones those runs recorded.
No network, no paid calls."""

import pytest

from prospect.policy import ground_links
from prospect.research_agent import known_sites, run_turn
from prospect.safety import domain_of, normalize_url, plain_url
from tests.test_discovery import cand
from tests.test_research_agent import TARGET, Allowances, call, make  # noqa: F401
from tests.test_turn_recovery import Failing

RECORDED = [
    "([prnewswire.com](https://www.prnewswire.com/news-releases/workwhile-the-worker-first-labor-marketplace-"
    "launches-expansion-into-hospitality--events-industries-301832062.html?utm_source=openai))",
    "([fortune.com](https://www.fortune.com/ranking/aiq/?utm_source=openai))",
    "([upgrow.io](https://www.upgrow.io/case-study/e2open-paid-media/?utm_source=openai))",
]


@pytest.mark.parametrize("found_on", RECORDED)
def test_the_recorded_inputs_are_what_broke_the_reply(found_on):
    with pytest.raises(ValueError, match="Invalid IPv6 URL"):
        domain_of(normalize_url(found_on))  # unchanged: callers that parse a model's field clean it first


def test_the_url_inside_a_citation_is_kept():
    assert plain_url(RECORDED[1]) == "https://www.fortune.com/ranking/aiq/?utm_source=openai"
    assert domain_of(plain_url(RECORDED[0])) == "prnewswire.com"
    assert plain_url("https://acme.com/about") == "https://acme.com/about"
    assert plain_url("acme.com") == "acme.com"  # a bare domain is a website
    assert plain_url("See https://acme.com/x.") == "https://acme.com/x"
    assert plain_url("[acme]") == "" and plain_url(None) == "" and plain_url("") == ""


def turn_ctx(tmp_path, found_on):
    ctx, _ = make(tmp_path, said=(), allowance=Allowances(),
                  candidates=[cand("Acme Wealth", "acme.com", found=found_on)])
    ctx.session["seller"] = {"company": "Seller", "website": "https://seller.ai", "summary": "", "facts": []}
    ctx.policy.begin()
    return ctx


STEPS = ([call("set_target", TARGET)], [call("discover_companies", {"search_query": "advisory firms", "count": 1})])


@pytest.mark.parametrize("found_on", RECORDED)
def test_a_citation_in_found_on_keeps_the_models_reply(tmp_path, found_on):
    ctx = turn_ctx(tmp_path, found_on)
    reply = run_turn(ctx.session, "Find advisory firms", ctx,
                     client=Failing(*STEPS, "Acme Wealth looks strong: see [Acme](https://acme.com)."))
    assert reply == "Acme Wealth looks strong: see [Acme](https://acme.com)."
    assert ctx.outcome == {}  # no recovered failure: before the fix, "grounding the reply: … Invalid IPv6 URL"
    assert domain_of(plain_url(found_on)) in known_sites(ctx.session, ctx.store)


def test_discovery_stores_the_url_not_the_citation(tmp_path):
    ctx = turn_ctx(tmp_path, RECORDED[0])
    run_turn(ctx.session, "Find advisory firms", ctx, client=Failing(*STEPS, "Done."))
    meta = ctx.store.get_meta(f"run:{ctx.session['run_id']}")
    assert [c["found_on"] for c in meta["candidates"]] == [plain_url(RECORDED[0])]


def test_a_malformed_address_from_any_source_is_skipped(tmp_path):
    ctx = turn_ctx(tmp_path, "https://example.org/list")
    ctx.session["sources"] = ["https://news.example/list", RECORDED[2], "https://[::1"]
    assert "news.example" in known_sites(ctx.session, ctx.store)


def test_a_malformed_address_in_the_reply_is_never_a_link():
    text = f"Found on https://{RECORDED[1]} and https://[broken, plus [Acme](https://acme.com)."
    out = ground_links(text, {"acme.com"})
    assert "[Acme](https://acme.com)" in out
    assert "https://(" not in out and "https://[" not in out
