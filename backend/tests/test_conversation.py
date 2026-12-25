"""Conversation-first next steps (prospect/conversation.py) and the chat actions that run them
(POST /api/chat): proactive questions and chips worked out from stored results, short replies
("yes", "all of them", "only high fit", "export", "continue") understood against the pending step,
the same actions as the toolbar, charging, duplicates, reloads and failed actions.
No network, no model calls: the contact search reads no websites (its per-company step is faked)."""

import copy
import json
import threading

import pytest

import api
from prospect import conversation, limits, state
from prospect.conversation import resolve, suggest
from prospect.icp import ICP
from prospect.limits import MESSAGE, SEARCH
from prospect.research import new_company, run_view
from prospect.research_agent import ACCEPTED, run_turn
from tests.test_research_agent import Agent, events, http, make, public, used  # noqa: F401

CRITERIA = [
    {"id": "independent_advisory_firm", "label": "Independent advisory firm", "description": "Says so",
     "weight": 40, "required": True, "basis": "fit"},
    {"id": "wealth_planning", "label": "Wealth planning", "description": "Offers it", "weight": 30,
     "required": False, "basis": "fit"},
    {"id": "serves_families", "label": "Serves families", "description": "Families", "weight": 30,
     "required": False, "basis": "need"}]
ICP_A = {"summary": "Advisory practices", "criteria": CRITERIA, "high_threshold": 80, "medium_threshold": 50}
ICP_B = {"summary": "Outpatient clinics", "criteria": [
    {"id": "runs_clinics", "label": "Runs clinics", "description": "Clinics", "weight": 100, "required": True,
     "basis": "fit"}], "high_threshold": 80, "medium_threshold": 50}
ADVISORY = {"segment": "advisory practices for business owners", "offering": "Scheduling software", "need": None,
            "location": None, "exclude": None, "why": "many meetings"}
CLINICS = {"segment": "outpatient clinics", "offering": "Patient reminders", "need": None, "location": None,
           "exclude": None, "why": "missed appointments"}
ROLES = ["CEO", "Managing Partner"]


def _answer(status):
    return {"status": status, "quote": None if status == "unknown" else "quoted", "source_url": "https://x.com",
            "strength": "direct" if status == "confirmed" else None, "note": None}


ANSWERS = {  # what each fit's research said (prospect/scoring.py turns it into the fit)
    "High": {c["id"]: _answer("confirmed") for c in CRITERIA},
    "Medium": {"independent_advisory_firm": _answer("confirmed"), "wealth_planning": _answer("confirmed")},
    "Low": {"independent_advisory_firm": _answer("rejected")},
}


def seed(fits, *, segments=2, roles=ROLES, last="Researched them.", failed=()):
    """A saved conversation whose segment in use has a results table with these fits."""
    store = api.store
    session = state.new_session()
    domains = list(fits) + list(failed)
    run_id = store.create_run("Northwind: scheduling", ICP.model_validate(ICP_A),
                              [new_company(f"https://{d}") for d in domains], source="agent")
    store.set_run_state(run_id, "done")
    for d, fit in fits.items():
        store.update_company(run_id, d, status="done", name=d.split(".")[0].title(), answers=ANSWERS[fit])
    for d in failed:
        store.update_company(run_id, d, status="failed", error="HTTP 403")
    first = {"target": ADVISORY, "icp": ICP_A, "run_id": run_id, "buyer_roles": roles}
    others = [{"target": CLINICS, "icp": ICP_B, "run_id": None, "buyer_roles": ["Practice Manager"]}]
    session.update(seller={"company": "Northwind", "website": "https://northwind.ai", "summary": "", "facts": []},
                   target=ADVISORY, icp=copy.deepcopy(ICP_A), run_id=run_id, runs=[run_id], buyer_roles=roles,
                   segments=[first, *others][:segments], segment=0)
    state.add_message(session, "user", "I work at Northwind. Find me customers.")
    if last is not None:
        state.add_message(session, "assistant", last)
    store.put_session(session)
    return session


def view(session):
    return run_view(api.store.get_run(session["run_id"]), api.store)


def add_contacts(session, people, persona="CEO, Managing Partner", covered=None):
    """A finished contact search: people = {domain: [(name, email or None)]}."""
    run_id = session["run_id"]
    v = view(session)
    covered = covered or list(people)
    job, _ = api.contact_researcher.begin(v, persona, covered)
    for d in covered:
        api.store.replace_contacts(run_id, d, [_contact(d, n, e, i) for i, (n, e) in enumerate(people.get(d, []))])
        job["companies"][d]["status"] = "done"
    api.store.put_contact_job(run_id, {**job, "state": "done", "summary": "Found them."})


def _contact(domain, name, email, i=0):
    return {"id": f"{domain}-{i}", "domain": domain, "company": domain.split(".")[0].title(), "name": name,
            "title": "CEO", "persona_fit": "Decision-maker", "relevance": 80, "email": email,
            "email_status": "Published" if email else "Unavailable", "linkedin": None, "source_url": f"https://{domain}"}


def nxt(session):
    return conversation.refresh(session, api.store)


def ids(chips):
    return [c["id"] for c in chips]


# ---------------------------------------------------------------------------
# Proactive next steps
# ---------------------------------------------------------------------------

def test_after_company_research_it_offers_decision_makers_at_the_high_fit_companies():
    s = seed({"alpha.com": "High", "beta.com": "High", "gamma.com": "Medium", "delta.com": "Low"})
    n = nxt(s)
    # It names the strongest prospects (best score first) and asks one question about them.
    assert n["question"] == "Alpha and Beta fit best. Find their CEO or Managing Partner?"
    assert n["pending"] == "contacts:high"
    assert ids(n["chips"]) == ["contacts:high", "filter:High", "search:1"]
    assert [c["paid"] for c in n["chips"]] == [True, False, True]


def test_with_only_medium_fits_it_offers_those():
    n = nxt(seed({"alpha.com": "Medium", "beta.com": "Low"}))
    assert n["pending"] == "contacts:medium"
    assert n["question"] == "Alpha is the closest fit (medium). Find their CEO or Managing Partner?"


def test_many_strong_prospects_are_named_briefly_and_roles_fall_back_to_decision_makers():
    s = seed({"alpha.com": "High", "beta.com": "High", "gamma.com": "High"}, roles=["CTO", "CEO", "COO"])
    assert nxt(s)["question"] == "Alpha, Beta and 1 more fit best. Find decision-makers there?"


def test_weak_results_recommend_another_segment_or_refining():
    s = seed({"alpha.com": "Low", "beta.com": "Low"})
    n = nxt(s)
    # Two ways on, so no single action for a bare "yes": refining comes first.
    assert n["question"] == "None of these is a high or medium fit. Refine the criteria, or try outpatient clinics?"
    assert n["pending"] is None and ids(n["chips"]) == ["edit", "search:1", "more"]
    one = seed({"alpha.com": "Low"}, segments=1)
    n = nxt(one)
    assert n["pending"] == "edit" and n["question"].endswith("Refine the criteria?")
    assert ids(n["chips"])[:2] == ["edit", "more"]
    # Declined: searching again with other wording is next.
    conversation.decline(one)
    assert nxt(one)["pending"] == "more"


def test_mostly_unclear_results_say_why():
    s = seed({"alpha.com": "Low"}, segments=1)
    api.store.update_company(s["run_id"], "alpha.com", answers={})  # nothing stated: needs review
    assert nxt(s)["question"].startswith("Most websites don't state the required criteria plainly.")


def test_no_readable_websites_suggests_searching_again():
    n = nxt(seed({}, failed=["down.com"]))
    assert "could be read" in n["question"] and n["pending"] == "more"


def test_few_results_also_offer_more_companies():
    n = nxt(seed({"alpha.com": "High"}))
    assert "more" in ids(n["chips"]) and len(n["chips"]) <= 3


def test_after_contacts_it_summarises_and_offers_the_remaining_companies_then_export():
    s = seed({"alpha.com": "High", "beta.com": "Medium"})
    add_contacts(s, {"alpha.com": [("Ana Ruiz", "ana@alpha.com")]})
    n = nxt(s)
    assert n["pending"] == "contacts:more" and n["question"] == "Beta is also a fit. Find contacts there too?"
    assert ids(n["chips"])[:2] == ["contacts:more", "export:contacts"]
    add_contacts(s, {"alpha.com": [("Ana Ruiz", "ana@alpha.com")], "beta.com": [("Maya Patel", None)]})
    n = nxt(s)
    assert n["question"] == "Export the contacts with work emails?" and n["pending"] == "export:contacts"


def test_after_an_export_the_next_segment_is_offered_and_the_export_isnt_asked_again():
    s = seed({"alpha.com": "High"})
    add_contacts(s, {"alpha.com": [("Ana Ruiz", "ana@alpha.com")]})
    assert nxt(s)["pending"] == "export:contacts"
    conversation.mark_done(s, api.store, "export:contacts:email")
    n = nxt(s)
    assert n["question"] == "Search outpatient clinics next?" and n["pending"] == "search:1"
    assert "export:contacts" not in ids(n["chips"])
    # New contacts are new results: exporting them is worth offering again.
    add_contacts(s, {"alpha.com": [("Ana Ruiz", "ana@alpha.com"), ("Tom Park", "tom@alpha.com")]})
    assert nxt(s)["pending"] == "export:contacts"


def test_with_every_segment_searched_and_exported_it_offers_more_companies():
    s = seed({"alpha.com": "High"}, segments=1)
    add_contacts(s, {"alpha.com": [("Ana Ruiz", "ana@alpha.com")]})
    conversation.mark_done(s, api.store, "export:contacts")
    assert nxt(s)["pending"] == "more"


def test_nothing_is_offered_while_work_runs_or_after_the_agent_asked_its_own_question():
    s = seed({"alpha.com": "High"}, last="Which company do you sell for?")
    assert nxt(s)["chips"] == [] and nxt(s)["question"] is None
    s = seed({"alpha.com": "High"})
    api.store.update_company(s["run_id"], "alpha.com", status="extracting")
    assert nxt(s)["chips"] == []


def test_an_interrupted_turn_offers_continue():
    s = seed({"alpha.com": "High"}, last=None)
    n = nxt(s)
    assert ids(n["chips"]) == ["continue"] and n["question"] is None


def test_a_no_holds_until_the_results_change():
    s = seed({"alpha.com": "High", "beta.com": "High"})
    nxt(s)
    conversation.decline(s)
    n = nxt(s)
    # The next way on is offered instead: the other segment.
    assert n["pending"] == "search:1" and n["question"] == "Search outpatient clinics next?"
    assert "contacts:high" not in ids(n["chips"])
    api.store.update_company(s["run_id"], "beta.com", answers=ANSWERS["Medium"])  # the state changed
    assert nxt(s)["pending"] == "contacts:high"


def test_never_more_than_three_chips():
    for fits in ({"a.com": "High", "b.com": "Medium"}, {"a.com": "Low"}, {}, {"a.com": "Medium"}):
        assert len(nxt(seed(fits))["chips"]) <= 3


# ---------------------------------------------------------------------------
# Understanding replies
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("text", ["yes", "Yes!", "sure", "ok", "go ahead", "yes please", "do it", "Sounds good.",
                                  "continue", "let's do it", "y"])
def test_yes_runs_the_pending_step(text):
    s = seed({"alpha.com": "High", "beta.com": "Medium"})
    nxt(s)
    step = resolve(text, s, api.store)
    assert step.kind == "contacts" and step.domains == ["alpha.com"] and step.persona == "CEO, Managing Partner"


@pytest.mark.parametrize("text", ["no", "no thanks", "not now", "nope", "later", "skip"])
def test_no_declines_it(text):
    s = seed({"alpha.com": "High"})
    nxt(s)
    assert resolve(text, s, api.store).id == "decline"


def test_all_of_them_and_only_high_fit_answer_the_contacts_question():
    s = seed({"alpha.com": "High", "beta.com": "Medium", "gamma.com": "Low"})
    nxt(s)
    assert sorted(resolve("all of them", s, api.store).domains) == ["alpha.com", "beta.com", "gamma.com"]
    assert resolve("All", s, api.store).kind == "contacts"
    assert resolve("yes, only high fit", s, api.store).domains == ["alpha.com"]
    assert resolve("sure, just the medium fit ones", s, api.store).domains == ["beta.com"]
    assert sorted(resolve("yes for high and medium fit", s, api.store).domains) == ["alpha.com", "beta.com"]
    # On its own it narrows the table: free, never a paid search.
    for text in ("only high fit", "show only high fit", "high fit only", "just the high-fit ones"):
        step = resolve(text, s, api.store)
        assert step.kind == "ui" and step.ui == {"type": "filter", "fit": ["High"]}, text


def test_only_high_fit_without_a_contacts_question_filters_the_table():
    s = seed({"alpha.com": "High", "beta.com": "Medium"})
    add_contacts(s, {"alpha.com": [], "beta.com": []})
    nxt(s)
    step = resolve("only high fit", s, api.store)
    assert step.ui == {"type": "filter", "fit": ["High"]} and step.reply == "Showing the 1 high-fit company."
    assert resolve("show all", s, api.store).ui == {"type": "filter", "fit": None}
    assert resolve("only low fit", s, api.store).kind == "reply"  # none: says so, filters nothing


def test_export_means_companies_before_contacts_and_contacts_after():
    s = seed({"alpha.com": "High", "beta.com": "Low"})
    nxt(s)
    assert resolve("export", s, api.store).ui == {"type": "export", "target": "companies", "domains": None}
    assert resolve("export the high fit companies", s, api.store).ui["domains"] == ["alpha.com"]
    assert resolve("export contacts", s, api.store).kind == "reply"  # none yet
    add_contacts(s, {"alpha.com": [("Ana Ruiz", "ana@alpha.com"), ("Tom Park", None)]})
    nxt(s)
    assert resolve("export", s, api.store).ui == {"type": "export", "target": "contacts", "kind": "email"}
    assert resolve("download a CSV of all contacts", s, api.store).ui["kind"] == "all"
    assert resolve("export verified contacts", s, api.store).ui["kind"] == "verified"
    assert resolve("export the companies", s, api.store).ui["target"] == "companies"
    assert resolve("yes", s, api.store).ui["target"] == "contacts"  # the pending step


def test_a_yes_to_a_question_with_several_answers_asks_which():
    s = seed({"alpha.com": "Low"})
    n = nxt(s)
    assert n["pending"] is None and n["question"]
    assert resolve("yes", s, api.store).id == "ambiguous"


def test_without_a_question_a_yes_is_left_to_the_agent_or_small_talk():
    s = seed({"alpha.com": "High"}, last="Which company do you sell for?")
    nxt(s)
    assert resolve("yes", s, api.store) is None


def test_contact_requests_in_general_words_run_the_same_search_as_the_button():
    s = seed({"alpha.com": "High", "beta.com": "Medium"})
    nxt(s)
    assert resolve("find decision-makers", s, api.store).domains == ["alpha.com"]
    assert sorted(resolve("Find contacts at all companies", s, api.store).domains) == ["alpha.com", "beta.com"]
    assert resolve("find decision makers at the ticked companies", s, api.store,
                   selected=["beta.com"]).domains == ["beta.com"]
    assert resolve("find their CTOs", s, api.store) is None  # roles of their own: the agent


def test_views_segments_more_and_criteria_in_words():
    s = seed({"alpha.com": "High"})
    nxt(s)
    assert resolve("show people", s, api.store).ui == {"type": "view", "view": "people"}
    assert resolve("go to the companies", s, api.store).ui == {"type": "view", "view": "companies"}
    assert resolve("switch to outpatient clinics", s, api.store).kind == "segment"
    assert resolve("go back to advisory practices", s, api.store).kind == "ui"  # the one in use
    assert resolve("show the clinics", s, api.store).segment == 1
    assert resolve("find outpatient clinics in Texas", s, api.store) is None  # a new request: the agent
    assert resolve("the second segment", s, api.store).segment == 1
    step = resolve("search outpatient clinics", s, api.store)
    assert step.kind == "agent" and step.message == "Search outpatient clinics"
    assert resolve("search advisory practices for business owners", s, api.store).kind == "ui"  # done already
    step = resolve("find more", s, api.store)
    assert step.kind == "agent" and step.message == "Find more advisory practices for business owners"
    assert resolve("edit the criteria", s, api.store).ui == {"type": "edit_criteria"}
    assert resolve("why is Alpha a high fit?", s, api.store) is None  # a question: the agent
    assert resolve("is outpatient clinics a better segment", s, api.store) is None
    assert resolve("which high fit companies have a CEO", s, api.store) is None


def test_weights_and_requirements_change_by_rescoring():
    s = seed({"alpha.com": "High"})
    step = resolve("set wealth planning to 20", s, api.store)
    weights = {c["id"]: c["weight"] for c in step.icp["criteria"]}
    assert step.kind == "rescore" and weights["wealth_planning"] == 20 and sum(weights.values()) == 100
    step = resolve("make serves families required", s, api.store)
    assert step.kind == "rescore" and next(c for c in step.icp["criteria"] if c["id"] == "serves_families")["required"]
    assert resolve("make independent advisory firm required", s, api.store).kind == "reply"  # already


def test_removing_a_criterion_waits_for_a_yes():
    s = seed({"alpha.com": "High"})
    step = resolve("remove wealth planning", s, api.store)
    assert step.kind == "confirm" and "1 search" in step.reply
    assert [c["id"] for c in step.icp["criteria"]] == ["independent_advisory_firm", "serves_families"]
    assert sum(c["weight"] for c in step.icp["criteria"]) == 100
    conversation.ask_to_confirm(s, step, api.store)
    assert resolve("yes", s, api.store).kind == "research"
    assert resolve("no", s, api.store).id == "criteria:keep"


def test_a_chip_runs_its_action_and_a_stale_one_reads_its_words():
    s = seed({"alpha.com": "High", "beta.com": "Medium"})
    nxt(s)
    assert resolve("Find decision-makers at the 1 high-fit company", s, api.store, "contacts:high").domains == ["alpha.com"]
    # Not offered now (no contacts were found, so nothing is "more"): read as words instead.
    assert resolve("Find decision-makers at all companies", s, api.store, "contacts:more").kind == "contacts"
    assert resolve("Filter", s, api.store, "filter:High").ui == {"type": "filter", "fit": ["High"]}


def test_the_same_contact_search_isnt_run_twice():
    s = seed({"alpha.com": "High"})
    add_contacts(s, {"alpha.com": [("Ana Ruiz", None)]})
    step = conversation.step_for("contacts:high", s, view(s))
    assert step.kind == "reply" and "already searched" in step.reply


def test_the_agent_sees_the_question_and_what_a_yes_accepted(tmp_path):
    ctx, _ = make(tmp_path, said=())
    ctx.session["messages"] = [{"role": "user", "text": "I work at Northwind", "at": 0},
                               {"role": "assistant", "text": "Researched 3.", "at": 1, "ask": "Search outpatient clinics?"}]
    agent = Agent("Searched.")
    run_turn(ctx.session, "yes", ctx, client=agent, request="Search outpatient clinics")
    inputs = agent.calls[0]["input"]
    assert inputs[1]["content"] == "Researched 3.\n\nSearch outpatient clinics?"
    assert inputs[-1] == {"role": "developer", "content": ACCEPTED.format(
        asked="Search outpatient clinics?", request="Search outpatient clinics")}


# ---------------------------------------------------------------------------
# /api/chat: running the steps
# ---------------------------------------------------------------------------

@pytest.fixture
def people(monkeypatch):
    """The contact search's per-company step, without websites: these people at these companies."""
    found = {"alpha.com": [("Ana Ruiz", "ana@alpha.com"), ("Tom Park", None)], "beta.com": [("Maya Patel", None)]}

    def one(run_id, company, *rest):
        d = company["domain"]
        api.store.replace_contacts(run_id, d, [_contact(d, n, e, i) for i, (n, e) in enumerate(found.get(d, []))])
        api.contact_researcher._update(run_id, d, status="done", people_found=len(found.get(d, [])))
    monkeypatch.setattr(api.contact_researcher, "_one", one)
    return found


@pytest.fixture
def no_agent(monkeypatch):
    monkeypatch.setattr(api, "run_turn", lambda *a, **k: pytest.fail("the agent must not run"))


def chat(me, session, message, **body):
    return events(http.post("/api/chat", json={"message": message, "session_id": session["id"], **body}, headers=me))


def of(out, kind):
    return [e for e in out if e["type"] == kind]


def saved(session):
    return state.load(api.store, session["id"])


def test_yes_finds_contacts_without_the_agent_for_one_search_then_offers_export(public, people, no_agent):  # noqa: F811
    me = public()
    s = seed({"alpha.com": "High", "beta.com": "Low"})
    nxt(s)
    api.store.put_session(s)
    out = chat(me, s, "yes")
    assert of(out, "progress")[0]["text"] == "Finding CEO, Managing Partner at 1 company"
    assert {"type": "ui", "action": {"type": "view", "view": "people"}} in out
    message = of(out, "message")[0]["text"]
    assert message.startswith("Found 2 contacts across 1 company") and "1 has a published work email" in message
    assert out[-1]["charged"] == SEARCH and used(me) == {"search": 1, "message": 0}
    final = of(out, "state")[-1]
    assert final["next"]["pending"] == "export:contacts" and final["next"]["question"] == "Export the contacts with work emails?"
    msgs = saved(s)["messages"]
    assert [m["text"] for m in msgs[-2:]] == ["yes", message] and msgs[-1]["by"] == "app"
    assert msgs[-1]["ask"] == "Export the contacts with work emails?" and msgs[-1]["kind"] == "contacts"
    assert of(out, "message")[0]["kind"] == "contacts"
    # A second yes exports (free): the search is never run or charged again.
    out = chat(me, s, "yes")
    assert of(out, "ui")[0]["action"] == {"type": "export", "target": "contacts", "kind": "email"}
    assert out[-1]["charged"] is None and used(me) == {"search": 1, "message": 0}
    # Exported: the next step moves on to the other segment instead of offering the export again.
    assert of(out, "state")[-1]["next"]["question"] == "Search outpatient clinics next?"


def test_a_chip_click_runs_the_same_search(public, people, no_agent):  # noqa: F811
    me = public()
    s = seed({"alpha.com": "High", "beta.com": "High"})
    nxt(s)
    api.store.put_session(s)
    out = chat(me, s, "Find decision-makers at the 2 high-fit companies", action="contacts:high")
    assert sorted((api.store.get_contact_job(s["run_id"]) or {})["companies"]) == ["alpha.com", "beta.com"]
    assert out[-1]["charged"] == SEARCH


def test_free_steps_cost_nothing_and_work_without_live_access(public, monkeypatch, no_agent):  # noqa: F811
    me = public()
    s = seed({"alpha.com": "High", "beta.com": "Medium"})
    monkeypatch.setattr(api.config, "openai_enabled", lambda: False)  # no live research at all
    out = chat(me, s, "only high fit")
    assert of(out, "ui")[0]["action"] == {"type": "filter", "fit": ["High"]}
    assert of(out, "message")[0]["text"] == "Showing the 1 high-fit company." and out[-1]["charged"] is None
    assert chat(me, s, "export")[1]["action"]["target"] == "companies"
    assert of(chat(me, s, "show people"), "ui")[0]["action"]["view"] == "people"
    assert of(chat(me, s, "edit criteria"), "ui")[0]["action"] == {"type": "edit_criteria"}
    # A paid step still needs live access: refused before anything is charged.
    r = http.post("/api/chat", json={"message": "yes", "session_id": s["id"]}, headers=me)
    assert r.status_code == 400
    monkeypatch.setattr(api.config, "openai_enabled", lambda: True)
    assert used(me) == {"search": 0, "message": 0}
    assert [m["text"] for m in saved(s)["messages"] if m["role"] == "user"][-4:] == [
        "only high fit", "export", "show people", "edit criteria"]


def test_a_paid_step_with_no_search_left_is_refused_and_nothing_is_charged(public, monkeypatch, people, no_agent):  # noqa: F811
    me = public()
    s = seed({"alpha.com": "High"})
    monkeypatch.setattr(limits, "limits", lambda: {SEARCH: 0, MESSAGE: 10, "smalltalk": 20})
    nxt(s)
    api.store.put_session(s)
    out = chat(me, s, "find decision-makers")
    # Said in the conversation, not as an error: nothing charged, nothing paid offered for now.
    reply = of(out, "message")[0]
    assert reply["limit"] and "can't find contacts right now" in reply["text"] and out[-1]["charged"] is None
    assert not any(c["paid"] for c in of(out, "state")[-1]["next"]["chips"])
    assert api.store.get_contact_job(s["run_id"]) is None
    assert [m["text"] for m in saved(s)["messages"]][-2:] == ["find decision-makers", reply["text"]]
    assert used(me)["message"] == 0
    # The conversation isn't left locked: the next message goes through.
    assert chat(me, s, "only high fit")[-1]["type"] == "done"


def test_a_second_request_while_one_works_is_refused(public, no_agent):  # noqa: F811
    me = public()
    s = seed({"alpha.com": "High"})
    token = api.store.claim_turn(s["id"], 60)
    r = http.post("/api/chat", json={"message": "only high fit", "session_id": s["id"]}, headers=me)
    assert r.status_code == 409 and "Still working" in r.json()["detail"]
    assert http.post(f"/api/sessions/{s['id']}/segment", json={"index": 1}).status_code == 409
    api.store.release_turn(s["id"], token)
    assert chat(me, s, "only high fit")[-1]["type"] == "done"
    assert used(me) == {"search": 0, "message": 0}


def test_two_yeses_at_once_charge_one_search(public, people, no_agent):  # noqa: F811
    me = public()
    s = seed({"alpha.com": "High"})
    nxt(s)
    api.store.put_session(s)
    codes = []

    def send():
        r = http.post("/api/chat", json={"message": "yes", "session_id": s["id"]}, headers=me)
        codes.append(r.status_code)
    threads = [threading.Thread(target=send) for _ in range(2)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert used(me)["search"] == 1 and sorted(codes) in ([200, 200], [200, 409])


def test_a_failed_contact_search_says_so_and_leaves_nothing_running(public, monkeypatch, no_agent):  # noqa: F811
    me = public()
    s = seed({"alpha.com": "High"})
    nxt(s)
    api.store.put_session(s)

    def broken(self, *a, **k):
        raise RuntimeError("the site crashed the reader")
    monkeypatch.setattr(type(api.contact_researcher), "_run", broken)
    out = chat(me, s, "yes")
    error = of(out, "error")[0]
    assert error["status"] == 502 and "stopped before it finished" in error["detail"]
    assert api.store.get_contact_job(s["run_id"])["state"] == "done"
    after = saved(s)
    assert after["messages"][-1]["role"] == "assistant"  # the conversation isn't left waiting
    assert chat(me, s, "show people")[-1]["type"] == "done"  # nor locked


def test_reload_restores_the_history_and_the_next_step(public, people, no_agent):  # noqa: F811
    me = public()
    s = seed({"alpha.com": "High"})
    nxt(s)
    api.store.put_session(s)
    chat(me, s, "yes")
    page = http.get(f"/api/sessions/{s['id']}").json()
    assert page["next"]["pending"] == "export:contacts" and len(page["next"]["chips"]) <= 3
    assert page["messages"][-1]["ask"] == page["next"]["question"]
    assert "declined" not in page["next"] and "key" not in page["next"]


def test_a_confirmation_survives_a_reload_and_its_yes_researches_for_one_search(public, monkeypatch, no_agent):  # noqa: F811
    me = public()
    s = seed({"alpha.com": "High", "beta.com": "Medium"})
    out = chat(me, s, "remove wealth planning")
    assert "1 search" in of(out, "message")[0]["text"] and out[-1]["charged"] is None
    page = http.get(f"/api/sessions/{s['id']}").json()
    assert page["next"]["pending"] == "criteria:confirm" and page["next"]["question"] == "Go ahead?"
    researched = []

    def research(run_id, icp, companies):
        researched.append([c["criterion_id"] for c in []] or [c.id for c in icp.criteria])
        for c in companies:
            api.store.update_company(run_id, c["domain"], status="done", answers=ANSWERS["High"])
        api.store.set_run_state(run_id, "done")
    monkeypatch.setattr(api.researcher, "run", research)
    out = chat(me, s, "yes")
    assert researched == [["independent_advisory_firm", "serves_families"]]
    assert of(out, "message")[0]["text"] == "Researched them again against the new criteria."
    assert of(out, "message")[0]["kind"] == "research"
    assert out[-1]["charged"] == SEARCH and used(me)["search"] == 1
    after = saved(s)
    assert len(after["runs"]) == 2 and [c["id"] for c in after["icp"]["criteria"]] == [
        "independent_advisory_firm", "serves_families"]


def test_no_keeps_the_criteria(public, no_agent):  # noqa: F811
    me = public()
    s = seed({"alpha.com": "High"})
    chat(me, s, "remove wealth planning")
    out = chat(me, s, "no")
    assert of(out, "message")[0]["text"] == "OK, the criteria stay as they are."
    assert len(saved(s)["icp"]["criteria"]) == 3 and saved(s)["next"]["pending"] != "criteria:confirm"


def test_a_weight_change_rescores_in_place_for_free(public, no_agent):  # noqa: F811
    me = public()
    s = seed({"alpha.com": "Medium"})
    out = chat(me, s, "set serves families to 10")
    run = of(out, "run")[0]["view"]
    assert {c["id"]: c["weight"] for c in run["icp"]["criteria"]}["serves_families"] == 10
    assert run["id"] == s["run_id"] and out[-1]["charged"] is None


def test_switching_segments_in_words_is_the_menus_switch(public, no_agent):  # noqa: F811
    me = public()
    s = seed({"alpha.com": "High"})
    out = chat(me, s, "switch to outpatient clinics")
    assert of(out, "state")[-1]["segment"] == 1 and of(out, "run")[0]["view"] is None
    assert of(out, "message")[0]["text"] == "Switched to outpatient clinics. It isn't searched yet."
    n = of(out, "state")[-1]["next"]
    assert n["pending"] == "search:1" and n["question"] == "Search outpatient clinics?"


def test_a_yes_to_searching_a_segment_is_the_agents_turn_with_the_request(public, monkeypatch):  # noqa: F811
    me = public()
    s = seed({"alpha.com": "High"})
    nxt(s)
    conversation.decline(s)  # not the contacts: the other segment is offered next
    nxt(s)
    api.store.put_session(s)
    seen = []

    def turn(session, message, ctx, request=None):
        seen.append((message, request))
        state.add_message(session, "user", message)
        state.add_message(session, "assistant", "Searched.")
        return "Searched."
    monkeypatch.setattr(api, "run_turn", turn)
    chat(me, s, "yes")
    assert seen == [("yes", "Search outpatient clinics")]


def test_a_reply_to_the_agents_own_question_still_goes_to_the_agent(public, monkeypatch):  # noqa: F811
    me = public()
    s = seed({"alpha.com": "High"}, last="Do you sell to clinics or advisers?")
    seen = []
    monkeypatch.setattr(api, "run_turn", lambda s_, m, c: seen.append(m) or "ok")
    chat(me, s, "yes")
    assert seen == ["yes"]


def test_email_lookups_are_offered_only_to_the_owner(public, people, monkeypatch, no_agent):  # noqa: F811
    me = public()
    s = seed({"alpha.com": "High"})
    add_contacts(s, {"alpha.com": [("Tom Park", None)]})
    out = chat(me, s, "find the missing emails")
    assert not of(out, "ui") and "never guess" in of(out, "message")[0]["text"]
    assert "hunter" not in json.dumps(saved(s)).lower()
    monkeypatch.setattr(api.hunter, "enabled", lambda request, store: True)
    out = chat(me, s, "look up their emails")
    assert of(out, "ui")[0]["action"] == {"type": "hunter"}


def test_toolbar_actions_update_the_next_step(public):  # noqa: F811
    s = seed({"alpha.com": "High"})
    nxt(s)
    api.store.put_session(s)
    page = http.post(f"/api/sessions/{s['id']}/segment", json={"index": 1}).json()
    assert page["next"]["pending"] == "search:1"
    http.post(f"/api/sessions/{s['id']}/segment", json={"index": 0})
    icp = copy.deepcopy(ICP_A)
    icp["criteria"][1]["weight"], icp["criteria"][2]["weight"] = 20, 40
    r = http.post(f"/api/sessions/{s['id']}/criteria", json={"icp": icp})
    assert r.status_code == 200
    assert saved(s)["next"]["pending"] == "contacts:high" and not api.store.turn_held(s["id"])
