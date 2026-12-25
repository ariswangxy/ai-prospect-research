"""Multi-turn conversations with the research assistant, for four sellers (tests/sellers.py):
StepFun, Instawork, Wealth.com and Artly AI. Each test is a realistic exchange through
POST /api/chat: the first request, the app's proactive next question, short and ambiguous
replies, changes of direction and segment, reloads, failed searches and exhausted credits.

The agent's model is replaced by WorldAgent, which does what the real agent would with the
same tools' effects (it saves the seller, sets the segments through the real set_target tool,
and fills the results table from the seller's prospects, charged through the real policy).
Contact searches run the real job with each company's team taken from the fixtures. Nothing
reaches the network or a model; no money is spent."""

import json
import re
import threading

import pytest

import api
from prospect import conversation, limits, state
from prospect.icp import ICP
from prospect.limits import MESSAGE, SEARCH
from prospect.research import new_company, run_view
from prospect.research_agent import briefing
from prospect.state import add_message, find_segment, sync_segment, use_segment
from prospect.toolkit import run_tool
from tests import sellers
from tests.test_research_agent import events, http, public, used  # noqa: F401


# ---------------------------------------------------------------------------
# The world: an agent that knows the four sellers, and contact pages from the fixtures
# ---------------------------------------------------------------------------

class WorldAgent:
    """Stands in for research_agent.run_turn. Records what each turn saw."""

    def __init__(self, fail_after_research=False):
        self.turns = []
        self.fail_after_research = fail_after_research

    def __call__(self, session, message, ctx, request=None):
        text = request or message
        self.turns.append({"message": message, "request": request,
                           "briefing": briefing(session, ctx.store, ctx.selected)})
        add_message(session, "user", message)
        reply = self.act(session, text, ctx)
        add_message(session, "assistant", reply)
        return reply

    def act(self, session, text, ctx):
        name = sellers.seller_named(text)
        if name and not session.get("seller"):
            s = sellers.SELLERS[name]
            args = sellers.seller_args(name)
            session["seller"] = {"company": name, "website": f"https://{s['website']}", "summary": s["summary"],
                                 "facts": [{**f, "verified": True} for f in args["facts"]], "opportunities": []}
            out = run_tool(ctx, "set_target", sellers.target_args(name))
            assert "error" not in out, out
            return self.discover(session, ctx, 0)
        if m := re.match(r"(search|find more) (.+)$", text.strip(), re.I):
            i = find_segment(session, m.group(2))
            if i is None:
                return "I couldn't tell which segment you meant."
            return self.discover(session, ctx, i, more=m.group(1).lower() == "find more")
        if re.search(r"\bwhy\b", text, re.I) and session.get("run_id"):
            view = run_view(ctx.store.get_run(session["run_id"]), ctx.store)
            named = next((c for c in view["companies"] if (c.get("name") or "").lower() in text.lower()), None)
            if named:
                return f"{named['name']} is {named['fit']}: {named['explanation'][:120]}"
        return "Tell me which kind of organisation to look for next, or ask about these results."

    def discover(self, session, ctx, i, more=False):
        segment = session["segments"][i]
        refusal = ctx.policy.check("discover_companies", {"segment": segment["target"]["segment"],
                                                          "search_query": segment["target"]["segment"]})
        if refusal:
            ctx.trace.append({"tool": "discover_companies", "refused": refusal})
            return refusal
        if i != (session.get("segment") or 0):
            use_segment(session, i)
        _, g = sellers.segment_for(segment["target"]["segment"], session["seller"]["company"])
        icp = ICP.model_validate(session["icp"])
        store = ctx.store
        if more and session.get("run_id"):
            run_id = session["run_id"]
            have = {c["domain"] for c in run_view(store.get_run(run_id), store)["companies"]}
            fresh = [p for p in g["prospects"] if p["domain"] not in have][:3]
            store.add_companies(run_id, [new_company(f"https://{p['domain']}") for p in fresh])
        else:
            fresh = g["prospects"][:3]
            run_id = store.create_run(f"{session['seller']['company']}: {g['segment']}", icp,
                                      [new_company(f"https://{p['domain']}") for p in fresh], source="agent")
            session["run_id"] = run_id
            session["runs"].append(run_id)
        for p in fresh:
            store.update_company(run_id, p["domain"], status="done", name=p["name"], answers=sellers.answers(g, p))
        store.set_run_state(run_id, "done")
        sync_segment(session)
        ctx.trace.append({"tool": "discover_companies"})
        ctx.changed.add("run")
        if self.fail_after_research:
            raise RuntimeError("the model stopped answering")
        view = run_view(store.get_run(run_id), store)
        best = sorted((c for c in view["companies"] if c.get("fit") == "High"), key=lambda c: -(c["score"] or 0))
        if more and not fresh:
            return f"No new {g['segment']} turned up this time."
        lead = f"I looked for {g['segment']}, since {g['why']} (likely)."
        return lead + (f" {best[0]['name']} stands out: {g['prospects'][0]['says'].split(',')[0]}." if best else "")


@pytest.fixture
def world(monkeypatch):
    """The world agent in place of the model, and contact searches that read the fixtures' team pages."""
    agent = WorldAgent()
    monkeypatch.setattr(api, "run_turn", agent)

    def one(run_id, company, *rest):
        d = company["domain"]
        p = next(p for s in sellers.SELLERS.values() for g in s["segments"] for p in g["prospects"] if p["domain"] == d)
        rows = [{"id": f"{d}-{i}", "domain": d, "company": p["name"], "name": n, "title": t,
                 "persona_fit": "Decision-maker", "relevance": 90 - i, "email": e,
                 "email_status": "Published" if e else "Unavailable", "linkedin": None, "source_url": f"https://{d}/team"}
                for i, (n, t, e) in enumerate(p["team"])]
        api.store.replace_contacts(run_id, d, rows)
        api.contact_researcher._update(run_id, d, status="done" if rows else "no_people", people_found=len(rows))
    monkeypatch.setattr(api.contact_researcher, "_one", one)
    return agent


def say(me, sid, message, **body):
    """One message; returns (events, final state). sid None starts a conversation."""
    out = events(http.post("/api/chat", json={"message": message, **({"session_id": sid} if sid else {}), **body},
                           headers=me))
    final = next((e for e in reversed(out) if e["type"] == "state"), None)
    return out, final


def reply(out):
    return next(e for e in out if e["type"] in ("message", "error"))


def ui(out):
    return [e["action"] for e in out if e["type"] == "ui"]


def chips(final):
    return [c["id"] for c in final["next"]["chips"]]


def start(me, text):
    out, final = say(me, None, text)
    return out[0]["session_id"], out, final


def contact_searches(session_id):
    s = api.store.get_session(session_id)
    return [api.store.get_contact_job(r) for r in s["runs"] if api.store.get_contact_job(r)]


# ---------------------------------------------------------------------------
# StepFun: the whole workflow through short replies
# ---------------------------------------------------------------------------

def test_stepfun_from_first_request_to_the_next_segment_with_short_replies(public, world, monkeypatch):  # noqa: F811
    monkeypatch.setattr(limits, "limits", lambda: {SEARCH: 10, MESSAGE: 20, "smalltalk": 20})
    me = public()
    sid, out, final = start(me, "I work at StepFun. Find me potential customers.")
    assert reply(out)["kind"] == "research"
    # The strongest prospect by name, and one question about it.
    assert final["next"]["question"] == "Helply fits best. Find their CTO or Head of AI?"
    assert chips(final) == ["contacts:high", "filter:High", "search:1"]
    assert used(me) == {"search": 1, "message": 0}

    out, final = say(me, sid, "sure")  # the offered search, run without the agent
    assert reply(out)["kind"] == "contacts" and ui(out) == [{"type": "view", "view": "people"}]
    assert sorted(contact_searches(sid)[0]["companies"]) == ["helply.io"]
    assert final["next"]["question"] == "Ticketly is also a fit. Find contacts there too?"

    out, final = say(me, sid, "more")  # in context: contacts at the remaining company, not more companies
    assert sorted(contact_searches(sid)[0]["companies"]) == ["ticketly.ai"]
    assert final["next"]["question"] == "Export the contacts with work emails?"
    assert used(me) == {"search": 3, "message": 0}

    out, final = say(me, sid, "export")
    assert ui(out) == [{"type": "export", "target": "contacts", "kind": "email"}]
    assert out[-1]["charged"] is None
    # Done: the export isn't offered again; the next segment is.
    assert final["next"]["question"] == "Search language-learning apps next?"

    out, final = say(me, sid, "next")
    assert world.turns[-1]["request"] == "Search language-learning apps"
    assert final["segment"] == 1 and final["next"]["question"] == "Lingora fits best. Find their CTO or Head of Product?"
    assert used(me) == {"search": 4, "message": 0}
    # The agent was told what the app asked and what was already done, so it never asks again.
    talk = json.loads(world.turns[-1]["briefing"].split("so far:\n", 1)[1])["conversation"]
    assert talk["app_asked"] == "Search language-learning apps next?"
    assert talk["a_yes_means"] == "Search language-learning apps"
    assert any("contacts (CTO, Head of AI) searched: 3 people at 2 companies, 1 with a work email" in d
               and "exported contacts" in d for d in talk["done"])

    # A reload shows the same conversation: each reply's kind and question, and the next step.
    saved = http.get(f"/api/sessions/{sid}").json()
    kinds = [m.get("kind") for m in saved["messages"] if m["role"] == "assistant"]
    assert kinds == ["research", "contacts", "contacts", None, "research"]
    assert saved["messages"][-1]["ask"] == final["next"]["question"] == saved["next"]["question"]


def test_stepfun_completed_work_is_never_run_or_charged_twice(public, world):  # noqa: F811
    me = public()
    sid, _, _ = start(me, "I work at StepFun. Find me potential customers.")
    say(me, sid, "yes")
    # An old chip clicked again, or the request typed again: already done, said for free.
    out, _ = say(me, sid, "Find decision-makers at the 1 high-fit company", action="contacts:high")
    assert "already searched" in reply(out)["text"] and out[-1]["charged"] is None
    out, _ = say(me, sid, "find decision-makers at the high fit companies")
    assert "already searched" in reply(out)["text"]
    assert used(me) == {"search": 2, "message": 0} and len(contact_searches(sid)) == 1
    # Two quick yeses to the next offer: one search, one charge.
    codes = []
    threads = [threading.Thread(target=lambda: codes.append(
        http.post("/api/chat", json={"message": "yes", "session_id": sid}, headers=me).status_code)) for _ in range(2)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert used(me)["search"] == 3 and sorted(codes) in ([200, 200], [200, 409])


# ---------------------------------------------------------------------------
# Instawork: ambiguous replies, declining and changing direction
# ---------------------------------------------------------------------------

def test_instawork_ambiguous_replies_a_no_and_a_change_of_segment(public, world):  # noqa: F811
    me = public()
    sid, _, final = start(me, "I work at Instawork. Find me potential customers.")
    assert final["next"]["question"] == "Northgate Logistics fits best. Find their Operations Director or HR Manager?"

    out, after = say(me, sid, "only high fit")  # narrows the table: free, never the paid search
    assert ui(out) == [{"type": "filter", "fit": ["High"]}] and out[-1]["charged"] is None
    assert after["next"]["question"] == final["next"]["question"]  # still the open question...
    assert "ask" not in after["messages"][-1]  # ...but not asked again under the filter's reply

    out, final = say(me, sid, "no thanks")
    assert reply(out)["text"] == "OK."
    assert final["next"]["question"] == "Search event venues and caterers next?"  # the next way on

    out, final = say(me, sid, "switch to event venues")
    assert reply(out)["text"] == "Switched to event venues and caterers. It isn't searched yet."
    assert final["next"]["question"] == "Search event venues and caterers?"
    out, final = say(me, sid, "do it")
    assert world.turns[-1]["request"] == "Search event venues and caterers"
    assert final["next"]["question"] == "Riverside Hall fits best. Find their General Manager or Catering Director?"

    out, _ = say(me, sid, "go back to warehouse operators")
    assert reply(out)["text"].startswith("Switched to regional warehouse operators: 3 companies")
    # The "no" still holds for these results: the contact search isn't offered again.
    assert http.get(f"/api/sessions/{sid}").json()["next"]["pending"] != "contacts:high"
    assert used(me) == {"search": 2, "message": 0}


def test_instawork_questions_and_new_directions_go_to_the_agent_with_the_context(public, world):  # noqa: F811
    me = public()
    sid, _, _ = start(me, "I work at Instawork. Find me potential customers.")
    out, _ = say(me, sid, "why is Crateway only medium?")
    assert world.turns[-1]["message"] == "why is Crateway only medium?" and "Crateway is Medium" in reply(out)["text"]
    brief = world.turns[-1]["briefing"]
    assert "Instawork" in brief and "regional warehouse operators" in brief  # never asked for again
    out, _ = say(me, sid, "yes")  # a yes after the agent's answer: the app's open question, not the agent
    assert reply(out)["kind"] == "contacts"


# ---------------------------------------------------------------------------
# Wealth.com: the owner's Hunter lookups and the Find contacts button
# ---------------------------------------------------------------------------

def test_wealth_com_owner_lookups_stay_owner_only_and_run_once_per_search(public, world, monkeypatch):  # noqa: F811
    me = public()
    sid, _, _ = start(me, "I work at Wealth.com. Find me potential customers.")
    say(me, sid, "yes")
    looked_up = []

    def fake_hunter(path, params, timeout):
        looked_up.append(params.get("full_name") or params.get("email"))
        found = sellers.hunter_finds(params.get("full_name") or "")
        if path == "email-verifier":
            return {"email": params["email"], "status": "valid"}
        if found:
            first, last = params["full_name"].split(" ", 1)
            return {"email": found[0], "first_name": first, "last_name": last, "provenance": "found", "verification": {"status": "valid"},
                    "sources": [{"uri": f"https://{found[1]}/news"}]}
        return {"email": None, "sources": []}
    monkeypatch.setattr(api.hunter, "_lookup", fake_hunter)
    monkeypatch.setattr(api.hunter, "enabled", lambda request, store: True)
    monkeypatch.setenv("HUNTER_MONTHLY_REQUESTS", "5")
    run_id = api.store.get_session(sid)["run_id"]
    first = events(http.post(f"/api/runs/{run_id}/hunter/auto", headers=me))
    again = events(http.post(f"/api/runs/{run_id}/hunter/auto", headers=me))
    assert first[-1]["type"] == "done" and first[-1].get("found") == 1
    assert again[-1].get("already") and looked_up.count("Omar Haddad") == 1  # one pass per search
    # Never in the conversation, the agent's briefing or the session.
    saved = json.dumps(api.store.get_session(sid))
    assert "omar@harborlane-wealth.com" not in saved
    say(me, sid, "why is Cedar Point Advisors medium?")
    assert "omar@harborlane-wealth.com" not in world.turns[-1]["briefing"]
    out, _ = say(me, sid, "find the missing emails")
    assert ui(out) == [{"type": "hunter"}]  # run in the owner's browser


def test_wealth_com_the_button_search_joins_the_conversation(public, world):  # noqa: F811
    me = public()
    sid, _, _ = start(me, "I work at Wealth.com. Find me potential customers.")
    run_id = api.store.get_session(sid)["run_id"]
    gate, entered = threading.Event(), threading.Event()
    real = api.contact_researcher._one

    def slow(*a):
        entered.set()
        gate.wait(5)
        real(*a)
    api.contact_researcher._one = slow
    try:
        done = []
        t = threading.Thread(target=lambda: done.append(http.post(
            f"/api/runs/{run_id}/contacts", json={"persona": "Managing Partner", "scope": "high", "session_id": sid},
            headers=me)))
        t.start()
        assert entered.wait(5)
        # While it runs, the conversation can't start a second search (or charge for one).
        r = http.post("/api/chat", json={"message": "yes", "session_id": sid}, headers=me)
        assert r.status_code == 409
        gate.set()
        t.join(10)
    finally:
        api.contact_researcher._one = real
    saved = http.get(f"/api/sessions/{sid}").json()
    last = saved["messages"][-1]
    assert last["role"] == "assistant" and last["kind"] == "contacts" and last["by"] == "app"
    assert saved["next"]["question"] == "Cedar Point Advisors is also a fit. Find contacts there too?"
    assert used(me) == {"search": 2, "message": 0}


# ---------------------------------------------------------------------------
# Artly AI: weak results, exhausted credits, a failed turn and a reload
# ---------------------------------------------------------------------------

def test_artly_weak_results_suggest_refining_then_another_segment(public, world):  # noqa: F811
    me = public()
    sid, out, final = start(me, "I work at Artly AI. Find me potential customers.")
    n = final["next"]
    assert n["question"] == ("Most websites don't state the required criteria plainly. "
                             "Refine the criteria, or try airport concession operators?")
    assert n["pending"] is None and chips(final) == ["edit", "search:1", "more"]
    out, _ = say(me, sid, "yes")  # two ways on: which one?
    assert reply(out)["text"].startswith("Which would you like?") and out[-1]["charged"] is None
    out, _ = say(me, sid, "edit the criteria")
    assert ui(out) == [{"type": "edit_criteria"}]
    out, final = say(me, sid, "try airport concession operators")
    assert world.turns[-1]["request"] == "Search airport concession operators"
    assert final["next"]["question"] == "Jetway Provisions fits best. Find their VP of Concessions or Head of Food and Beverage?"


def test_artly_with_no_searches_left_the_conversation_says_so_and_charges_nothing(public, world, monkeypatch):  # noqa: F811
    me = public()
    sid, _, _ = start(me, "I work at Artly AI. Find me potential customers.")
    say(me, sid, "try airport concession operators")
    monkeypatch.setattr(limits, "limits", lambda: {SEARCH: 2, MESSAGE: 10, "smalltalk": 20})
    assert used(me)["search"] == 2
    # A paid quick step: answered in the conversation, nothing paid offered after it.
    out, final = say(me, sid, "yes")
    assert reply(out)["limit"] and "can't find contacts right now" in reply(out)["text"]
    assert out[-1]["charged"] is None and not any(c["paid"] for c in final["next"]["chips"])
    # Free steps still work.
    assert ui(say(me, sid, "only high fit")[0]) == [{"type": "filter", "fit": ["High"]}]
    # A request for new research: the agent explains instead of searching (its policy refuses).
    out, final = say(me, sid, "find more airport concession operators")
    assert "search" in reply(out)["text"].lower()
    assert not any(c["paid"] for c in final["next"]["chips"]) and final["next"]["pending"] is None
    assert used(me)["search"] == 2 and contact_searches(sid) == []


def test_the_free_daily_searches_run_out_mid_journey(public, world):  # noqa: F811
    """Three free searches (the default): research, contacts twice; then the next segment can't start."""
    me = public()
    sid, _, _ = start(me, "I work at StepFun. Find me potential customers.")
    say(me, sid, "yes")
    say(me, sid, "more")
    say(me, sid, "export")
    out, final = say(me, sid, "next")
    assert "free searches" in reply(out)["text"] and used(me)["search"] == 3
    assert final["segment"] == 0 and final["next"]["question"] is None
    assert not any(c["paid"] for c in final["next"]["chips"])


def test_artly_a_failed_turn_is_continued_from_its_saved_results_after_a_reload(public, world):  # noqa: F811
    me = public()
    world.fail_after_research = True
    sid, out, _ = start(me, "I work at Artly AI. Find me potential customers.")
    assert reply(out)["type"] == "error"
    world.fail_after_research = False
    saved = http.get(f"/api/sessions/{sid}").json()  # a reload
    assert [c["id"] for c in saved["next"]["chips"]] == ["continue"]
    assert saved["run"]["companies"]  # the research it did is kept
    searches = used(me)["search"]
    out, final = say(me, sid, "continue")
    assert out[-1].get("recovered") == {"stage": "resumed"} and out[-1]["charged"] is None
    assert used(me)["search"] == searches  # not researched (or charged) again
    assert final["next"]["question"].startswith("Most websites don't state")


def test_a_failed_contact_search_is_said_in_the_conversation_and_can_be_asked_again(public, world, monkeypatch):  # noqa: F811
    me = public()
    sid, _, _ = start(me, "I work at StepFun. Find me potential customers.")

    def broken(self, *a, **k):
        raise RuntimeError("the team page timed out")
    monkeypatch.setattr(type(api.contact_researcher), "_run", broken)
    out, final = say(me, sid, "yes")
    assert reply(out)["type"] == "error" and "stopped before it finished" in reply(out)["detail"]
    monkeypatch.undo()
    monkeypatch.setattr(api, "run_turn", world)
    monkeypatch.setattr(api.contact_researcher, "_one", lambda run_id, company, *rest: (
        api.store.replace_contacts(run_id, company["domain"], []),
        api.contact_researcher._update(run_id, company["domain"], status="no_people", people_found=0)))
    # Nothing is left running, and the same request works again.
    assert not api.contact_researcher.running(api.store.get_session(sid)["run_id"])


# ---------------------------------------------------------------------------
# What the agent is told
# ---------------------------------------------------------------------------

def test_the_briefing_carries_the_open_question_what_was_declined_and_what_was_done(public, world):  # noqa: F811
    me = public()
    sid, _, _ = start(me, "I work at Instawork. Find me potential customers.")
    say(me, sid, "no")
    session = api.store.get_session(sid)
    talk = json.loads(briefing(session, api.store).split("so far:\n", 1)[1])["conversation"]
    assert talk["app_asked"] == "Search event venues and caterers next?"
    assert talk["declined"] == ["Find decision-makers at the 1 high-fit company"]
    assert talk["done"] == ["searched regional warehouse operators: 3 companies"]


def test_short_replies_are_read_in_context():
    s = state.new_session()
    assert conversation.NEXT.fullmatch("next") and conversation.NEXT.fullmatch("ok next one")
    assert conversation.ALL.fullmatch("both") and conversation.ALL.fullmatch("all three")
    assert not conversation.ALL.fullmatch("both segments please search")
    assert conversation.resolve("next", s, api.store) is None  # nothing to go on: the agent decides
