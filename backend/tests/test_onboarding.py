"""Onboarding: a new conversation can open with nothing but the company's name or website, and
that company is taken as the seller; sentences, descriptions of whom to find and lists of
prospect websites are handled as before. No network: the model is faked."""

import pytest

from prospect import state, toolkit
from prospect.intent import quick_intent, standalone_company
from prospect.research_agent import seller_only_note
from tests.test_research_agent import CRITERIA, TARGET, make


@pytest.mark.parametrize("text, found", [
    ("wealth.com", ("website", "wealth.com")),
    ("https://www.Wealth.com/", ("website", "wealth.com")),
    ("northwind.ai/pricing", ("website", "northwind.ai")),
    ("Wealth.com.", ("website", "wealth.com")),
    ("Northwind", ("name", "Northwind")),
    ("Fabrikam AI", ("name", "Fabrikam AI")),
    ("IBM", ("name", "IBM")),
])
def test_a_company_alone_is_recognised(text, found):
    assert standalone_company(text) == found


@pytest.mark.parametrize("text", [
    "I work at Northwind. Find me potential customers.",
    "Find dental clinics in Austin",
    "dental clinics",                  # a kind of organisation, by its plural
    "Independent RIAs in Texas",
    "Who should I sell to?",
    "a.com, b.com, c.com",            # a list of prospects
    "acme.com beta.io",
    "Evaluate these: acme.com",
    "hi", "thanks", "asdfgh", "",
    "We sell scheduling software\nto clinics",
])
def test_requests_descriptions_and_lists_are_not_a_company_alone(text):
    assert standalone_company(text) is None


def test_names_in_capitals_are_not_mistaken_for_noise():
    assert quick_intent("HGTV") is None and quick_intent("3M") is None and quick_intent("IBM") is None
    assert quick_intent("ASDF") == "invalid" and quick_intent("OK") == "greeting" and quick_intent("hgtv") == "invalid"


def _session(*texts):
    session = state.new_session()
    for i, t in enumerate(texts):
        state.add_message(session, "user" if i % 2 == 0 else "assistant", t)
    return session


def test_the_first_message_alone_makes_the_company_the_seller():
    note = seller_only_note(_session("wealth.com"), "wealth.com")
    assert "the website wealth.com: the company they sell for" in note
    assert "without asking" in note and "discover_companies" in note
    assert "unless it plainly names a kind of organisation" in seller_only_note(_session("dentists"), "dentists")


def test_only_the_first_message_of_a_new_conversation():
    assert seller_only_note(_session("hello", "Hi! What's your company?", "wealth.com"), "wealth.com") is None
    assert seller_only_note(_session("Find dental clinics in Austin"), "Find dental clinics in Austin") is None
    started = _session("wealth.com")
    started["seller"] = {"company": "Wealth.com"}
    assert seller_only_note(started, "wealth.com") is None


def test_the_note_reaches_the_model_for_that_turn_only(tmp_path):
    from types import SimpleNamespace

    from prospect.research_agent import run_turn
    seen = []

    class Model:
        def create(self, **kw):
            seen.append(kw["input"])
            return SimpleNamespace(output=[], output_text="Which company?", model="m",
                                   usage=SimpleNamespace(input_tokens=10, output_tokens=5,
                                                         input_tokens_details=None, output_tokens_details=None))

    ctx, _ = make(tmp_path, said=())
    run_turn(ctx.session, "wealth.com", ctx, client=SimpleNamespace(responses=Model()))
    developer = [m for m in seen[0] if m.get("role") == "developer"]
    assert len(developer) == 1 and "the company they sell for" in developer[0]["content"]
    assert all(m["role"] != "developer" for m in ctx.session["messages"])  # not kept in the conversation


def test_research_progress_names_each_stage(tmp_path):
    ctx, _ = make(tmp_path, said=["I work at Acme"])
    events = []
    ctx.emit = events.append
    toolkit.read_website_tool(ctx, {"url": "acme.com"})
    toolkit.save_seller(ctx, {"company": "Acme", "website": "acme.com", "summary": "Advisory", "opportunities": [],
                              "facts": [{"category": "offering", "offering": None, "text": "Fee-only advisory",
                                         "source_url": "https://acme.com", "quote": None}]})
    toolkit.set_target(ctx, {**TARGET, "criteria": CRITERIA})
    assert events == ["Reading acme.com", "Profiled Acme: 1 fact from its sources",
                      f"Looking for {TARGET['segment']}"]
