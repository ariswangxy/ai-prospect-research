"""A turn whose research succeeded but whose reply didn't: the reply comes from the stored results
(no model call), the failure is logged and kept with the turn, research is never repeated and
nothing is charged twice. A model failure before any work is still an error. No network, no paid
calls."""

import logging

import pytest

import api
from prospect import config, research_agent, state, toolkit
from prospect.limits import SEARCH
from prospect.recovery import interrupted, is_continuation, research_settled, results_reply
from prospect.research import new_company
from prospect.research_agent import INTERRUPTED, run_turn
from tests.test_discovery import cand
from tests.test_research_agent import TARGET, Agent, Allowances, call, events, http, make, public, used  # noqa: F401


class Failing(Agent):
    """The scripted agent; an exception in the script is raised by that call. after(n): runs once
    the n-th call (1-based) has returned."""

    def __init__(self, *script, after=None):
        super().__init__(*script)
        self.after = after or {}

    def create(self, **kwargs):
        if isinstance(self.script[0], Exception):
            self.calls.append(kwargs)
            raise self.script.pop(0)
        out = super().create(**kwargs)
        if hook := self.after.get(len(self.calls)):
            hook()
        return out


def researched(tmp_path, **kw):
    allow = Allowances()
    ctx, _ = make(tmp_path, said=(), allowance=allow, candidates=[cand("Acme Wealth", "acme.com")], **kw)
    ctx.session["seller"] = {"company": "Seller", "website": "https://seller.ai", "summary": "", "facts": []}
    ctx.policy.begin()
    return ctx, allow


SEARCH_STEPS = ([call("set_target", TARGET)],
                [call("discover_companies", {"search_query": "advisory firms", "count": 1})])


# ---------------------------------------------------------------------------
# run_turn
# ---------------------------------------------------------------------------

def test_a_failed_reply_after_research_answers_from_the_table(tmp_path, caplog):
    ctx, allow = researched(tmp_path)
    agent = Failing(*SEARCH_STEPS, RuntimeError("upstream 500"))
    with caplog.at_level(logging.WARNING):
        reply = run_turn(ctx.session, "Find advisory firms", ctx, client=agent)
    assert reply.startswith("The research finished and is saved, but the written summary couldn't be generated")
    assert "RuntimeError: upstream 500" in reply  # the real reason, said
    assert "[Acme Wealth](https://acme.com): High, score 100" in reply
    assert "1 company was researched and scored: 1 High." in reply
    assert allow.taken == [SEARCH]  # charged once, for the research that was done
    assert [m["role"] for m in ctx.session["messages"]] == ["user", "assistant"]
    assert ctx.outcome == {"stage": "model call", "reason": "RuntimeError: upstream 500", "recovered": True}
    assert ctx.session["turn_logs"][-1]["outcome"]["reason"] == "RuntimeError: upstream 500"
    assert "agent model call failed" in caplog.text and "upstream 500" in caplog.text


def test_a_model_failure_before_any_work_is_still_an_error(tmp_path):
    ctx, _ = researched(tmp_path)
    with pytest.raises(RuntimeError):
        run_turn(ctx.session, "Find advisory firms", ctx, client=Failing(RuntimeError("down")))


def test_with_no_time_left_the_reply_call_isnt_started(tmp_path):
    now = [0.0]
    ctx, _ = researched(tmp_path, clock=lambda: now[0])
    late = lambda: now.__setitem__(0, config.MAX_RUN_SECONDS - 5)  # noqa: E731  (the last tool ran long)
    query = [call("query_results", {"fit": None, "min_score": None, "company": None})]
    agent = Failing(*SEARCH_STEPS, query, "never sent", after={3: late})
    reply = run_turn(ctx.session, "Find advisory firms", ctx, client=agent)
    assert len(agent.calls) == 3  # no fourth call: the host would have cut it off
    assert "no time left to write the reply" in reply and "Acme Wealth" in reply
    assert ctx.outcome["stage"] == "reply"


def test_an_empty_last_reply_answers_from_the_table(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "AGENT_MAX_STEPS", 3)
    ctx, _ = researched(tmp_path)
    reply = run_turn(ctx.session, "Find advisory firms", ctx, client=Failing(*SEARCH_STEPS, ""))
    assert "the step limit was reached before a reply" in reply and "Acme Wealth" in reply


def test_a_reply_the_model_wrote_is_used_as_before(tmp_path):
    ctx, _ = researched(tmp_path)
    reply = run_turn(ctx.session, "Find advisory firms", ctx, client=Failing(*SEARCH_STEPS, "Acme Wealth: High."))
    assert reply == "Acme Wealth: High." and ctx.outcome == {}


def test_a_failure_while_grounding_the_reply_answers_from_the_table(tmp_path, monkeypatch):
    ctx, _ = researched(tmp_path)

    def broken(session, store):
        raise ValueError("bad run")
    monkeypatch.setattr(research_agent, "known_sites", broken)
    reply = run_turn(ctx.session, "Find advisory firms", ctx, client=Failing(*SEARCH_STEPS, "Done."))
    assert "grounding the reply: ValueError: bad run" in reply and "Acme Wealth" in reply


def test_a_failure_before_any_company_says_research_didnt_finish(tmp_path):
    ctx, _ = researched(tmp_path)
    reply = run_turn(ctx.session, "Find advisory firms", ctx,
                     client=Failing([call("set_target", TARGET)], RuntimeError("timeout")))
    assert reply.startswith("This turn stopped before it finished (model call: RuntimeError: timeout)")
    assert "No companies were researched yet" in reply and "not searched yet" in reply


def test_the_turn_after_an_interrupted_one_is_told_not_to_redo_its_work(tmp_path):
    ctx, _ = researched(tmp_path)
    state.add_message(ctx.session, "user", "wealth.com")  # its turn never replied
    agent = Failing("Here are the results.")
    run_turn(ctx.session, "find more like these", ctx, client=agent)
    notes = [i["content"] for i in agent.calls[0]["input"] if isinstance(i, dict) and i.get("role") == "developer"]
    assert INTERRUPTED in notes
    agent = Failing("Fine.")
    run_turn(ctx.session, "thanks, and the second segment?", ctx, client=agent)
    assert INTERRUPTED not in [i.get("content") for i in agent.calls[0]["input"] if isinstance(i, dict)]


# ---------------------------------------------------------------------------
# recovery helpers
# ---------------------------------------------------------------------------

def test_what_counts_as_continuing():
    for text in ("continue", "Continue.", "please continue", "go on", "keep going!", "resume", "proceed",
                 "continue with the results", "what happened?"):
        assert is_continuation(text), text
    for text in ("continue with hospitals", "next segment", "find their CTOs", "try fintech instead", ""):
        assert not is_continuation(text), text


def test_the_summary_names_only_what_was_stored(tmp_path):
    ctx, _ = make(tmp_path, said=())
    ctx.session["seller"] = {"company": "Seller", "website": "https://seller.ai"}
    toolkit.set_target(ctx, TARGET)
    run_id = toolkit._run(ctx)
    ctx.store.add_companies(run_id, [
        {**new_company("https://acme.com"), "status": "done", "name": "Acme Wealth", "answers": {}},
        {**new_company("https://gone.org"), "status": "failed", "error": "HTTP 403"},
        new_company("https://later.com")])
    text = results_reply(ctx.session, ctx.store)
    assert "Seller: Seller (https://seller.ai)." in text and "wealth managers for affluent families" in text
    assert "[Acme Wealth](https://acme.com)" in text and "1 website couldn't be read." in text
    assert "1 company wasn’t researched yet" in text and not research_settled(ctx.session, ctx.store)


# ---------------------------------------------------------------------------
# /api/chat
# ---------------------------------------------------------------------------

def _broken_after_research(session, message, ctx, queued=False):
    state.add_message(session, "user", message)
    session["seller"] = {"company": "Seller", "website": "https://seller.ai", "summary": "", "facts": []}
    toolkit.set_target(ctx, TARGET)
    run_id = toolkit._run(ctx)
    rows = [{**new_company("https://acme.com"), "status": "done", "name": "Acme Wealth", "answers": {}}]
    ctx.store.add_companies(run_id, rows + ([new_company("https://later.com")] if queued else []))
    raise RuntimeError("the reply call failed")


def _interrupt(monkeypatch, me, queued=False):
    monkeypatch.setattr(api, "run_turn", lambda s, m, c: _broken_after_research(s, m, c, queued))
    out = events(http.post("/api/chat", json={"message": "wealth.com"}, headers=me))
    assert any(e["type"] == "error" for e in out)
    return out[0]["session_id"]


def test_continue_after_an_interrupted_turn_answers_from_the_table_for_free(public, monkeypatch):  # noqa: F811
    me = public()
    sid = _interrupt(monkeypatch, me)
    before = used(me)
    monkeypatch.setattr(api, "run_turn", lambda *a: pytest.fail("the research must not run again"))
    out = events(http.post("/api/chat", json={"message": "continue", "session_id": sid}, headers=me))
    message = next(e for e in out if e["type"] == "message")
    assert message["text"].startswith("Your last message's research finished, but its reply didn't arrive.")
    assert "[Acme Wealth](https://acme.com)" in message["text"]
    assert out[-1] == {"type": "done", "usage": {}, "seconds": 0, "charged": None, "recovered": {"stage": "resumed"}}
    assert used(me) == before  # nothing charged
    session = http.get(f"/api/sessions/{sid}").json()
    assert [m["role"] for m in session["messages"]] == ["user", "user", "assistant"]


def test_the_failure_reason_is_kept_with_the_session_not_shown(public, monkeypatch):  # noqa: F811
    me = public()
    sid = _interrupt(monkeypatch, me)
    stored = state.load(api.store, sid)
    assert stored["last_error"]["error"] == "RuntimeError: the reply call failed"
    assert "last_error" not in http.get(f"/api/sessions/{sid}").json()


def test_continue_with_research_still_queued_goes_to_the_agent(public, monkeypatch):  # noqa: F811
    me = public()
    sid = _interrupt(monkeypatch, me, queued=True)
    seen = []

    def turn(session, message, ctx):
        seen.append(message)
        state.add_message(session, "user", message)
        state.add_message(session, "assistant", "Researched the rest.")
        return "Researched the rest."
    monkeypatch.setattr(api, "run_turn", turn)
    events(http.post("/api/chat", json={"message": "continue", "session_id": sid}, headers=me))
    assert seen == ["continue"]


def test_a_new_request_after_an_interrupted_turn_goes_to_the_agent(public, monkeypatch):  # noqa: F811
    me = public()
    sid = _interrupt(monkeypatch, me)
    seen = []
    monkeypatch.setattr(api, "run_turn", lambda s, m, c: seen.append(m) or "ok")
    events(http.post("/api/chat", json={"message": "search the second segment", "session_id": sid}, headers=me))
    assert seen == ["search the second segment"]


def test_the_done_event_says_when_the_reply_was_recovered(public, monkeypatch):  # noqa: F811
    def turn(session, message, ctx):
        ctx.outcome.update(stage="reply", reason="RuntimeError: x", recovered=True)
        return "From the table."
    monkeypatch.setattr(api, "run_turn", turn)
    out = events(http.post("/api/chat", json={"message": "find advisory firms"}, headers=public()))
    assert out[-1]["recovered"] == {"stage": "reply", "reason": "RuntimeError: x", "recovered": True}


def test_interrupted_means_the_last_message_has_no_reply():
    s = state.new_session()
    assert not interrupted(s)
    state.add_message(s, "user", "wealth.com")
    assert interrupted(s)
    state.add_message(s, "assistant", "Done.")
    assert not interrupted(s)
