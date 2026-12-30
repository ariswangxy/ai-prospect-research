"""FastAPI backend.  Run:  uvicorn api:app --reload --port 8010"""

import hashlib
import json
import logging
import queue
import threading
import time
import uuid
from types import SimpleNamespace
from typing import Annotated

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import Response, StreamingResponse
from openai import OpenAI
from pydantic import AfterValidator, BaseModel

from prospect import access, agent, config, conversation, hunter, limits
from prospect.pricing import missing_prices
from prospect.access import live_status, openai_refusal, public_open, record_spend
from prospect.limits import MESSAGE, SEARCH, SMALLTALK
from prospect.smalltalk import casual_reply
from prospect.contacts import ContactResearcher, export_contacts_csv
from prospect.discovery import Discoverer, add_usage
from prospect.intent import NO_ACTION, awaiting_answer, quick_intent, route_followup
from prospect.strategist import next_turn
from prospect.personas import default_persona, suggest_persona
from prospect.icp import ICP, criteria_hash, generate_icp, validate_icp
from prospect.research import Researcher, TooManyCompanies, load_demo, new_company, prepare_companies, run_view
from prospect import sources
from prospect.sources import budget
from prospect.store import Store
from prospect.tools import export_csv
from prospect import state as sessions
from prospect.policy import LimitReached, Policy, ground_links
from prospect.recovery import interrupted, is_continuation, research_settled, results_reply
from prospect.research_agent import known_sites, run_turn
from prospect.telemetry import CallLog
from prospect.toolkit import ToolContext, _follow_job

app = FastAPI(title="AI Prospect Research")
store = Store()
researcher = Researcher(store)
contact_researcher = ContactResearcher(store)
discoverer = Discoverer(store, researcher, contact_researcher)


# User text that reaches the model is capped, as in /api/chat. A request body can be megabytes,
# and every character would be billed, again on each agent step and in later turns.
MAX_MESSAGE_CHARS = 4000
MAX_PERSONA_CHARS = 500
Message = Annotated[str, AfterValidator(lambda s: s[:MAX_MESSAGE_CHARS])]


class ICPRequest(BaseModel):
    prompt: Message
    use_demo: bool = False
    discover: bool = False  # no company list: find companies on the web
    history: list[dict] = []  # earlier turns before research: [{role, text}]
    session_id: str | None = None  # carries the cost of clarifying questions into the run


class RunRequest(BaseModel):
    prompt: Message
    icp: ICP
    urls: list[str] = []
    use_demo: bool = False
    plan_id: str | None = None  # set when companies should be discovered on the web


class ContactsRequest(BaseModel):
    persona: Annotated[str, AfterValidator(lambda s: s[:MAX_PERSONA_CHARS])]
    scope: str = "high"  # all | high | selected
    domains: list[str] = []
    per_company: int | None = None
    search_web: bool = False  # also look for missing roles on the open web (discovered runs)
    session_id: str | None = None  # the conversation the button belongs to: the search joins it


def scope_domains(view, scope, domains=()):
    """Companies a contact search covers: all researched, high-fit only, or a selection."""
    ok = [c for c in view["companies"] if c["status"] == "done"]
    if scope == "all":
        return [c["domain"] for c in ok]
    if scope == "high":
        return [c["domain"] for c in ok if c["fit"] == "High"]
    return [c["domain"] for c in ok if c["domain"] in set(domains)]


class ChatRequest(BaseModel):
    message: Message


class SmallTalkRequest(BaseModel):
    message: str
    after_research: bool = False


def _same_text(a, b):
    return " ".join(a.lower().split()) == " ".join(b.lower().split())


def _get_view(run_id):
    run = store.get_run(run_id)
    if run is None:
        raise HTTPException(404, "Run not found")
    return run_view(run, store)


STREAM_INTERVAL = 1.0  # seconds between progress updates


def _busy(view):
    in_progress = any(c["status"] not in ("done", "failed") for c in view["companies"])
    return view["state"] != "done" or in_progress or (view.get("contacts_job") or {}).get("state") == "running"


def stream_run(run_id, work=None):
    """Do `work` inside this request and stream the run as NDJSON: one run view per
    line whenever it changes, ending when the work is done. Serverless functions stop
    when the response ends, so nothing runs after it. Without work, follow a run
    another request is already working on."""
    def lines():
        thread = None
        if work:
            def guarded():
                try:
                    work()
                except Exception:
                    logging.exception("research work failed")
                    store.set_run_state(run_id, "done")
            thread = threading.Thread(target=guarded, daemon=True)
            thread.start()
        last = None
        while True:
            running = thread.is_alive() if thread else None
            view = _get_view(run_id)
            line = json.dumps(view, separators=(",", ":"))
            if line != last:
                yield line + "\n"
                last = line
            if not (running if thread else _busy(view)):
                break
            time.sleep(STREAM_INTERVAL)
    return StreamingResponse(lines(), media_type="application/x-ndjson",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


def require_live(request):
    """Stop here unless this visitor may spend OpenAI credit (see prospect/access.py)."""
    allowed, reason = live_status(request, store)
    if not allowed:
        code = 400 if not config.openai_enabled() else 429 if "budget" in reason else 403
        raise HTTPException(code, reason)


def allowance(request, kind):
    """Use one of this visitor's free daily `kind` (code holders aren't limited).
    Returns a function that gives it back; raises 429 when none are left."""
    if access.has_access(request):
        return lambda: None
    refund = limits.take(store, request, kind)
    if refund is None:
        raise HTTPException(429, limits.message(kind))
    return refund


def _page_text(domain):
    cached = store.get_scrape(domain, allow_stale=True) or {}
    return " ".join(p["text"] for p in cached.get("pages", []))


@app.get("/api/health")
def health():
    """Cheap check for the host's health probe and for waking a sleeping free instance."""
    return {"ok": True}


@app.post("/api/smalltalk")
def smalltalk(req: SmallTalkRequest, request: Request):
    """A greeting, thanks or unclear message. With live access the model answers in a
    sentence or two (counted toward today's spending); otherwise reply is null and the
    browser shows its built-in reply. Never starts research."""
    if not live_status(request, store)[0]:
        return {"reply": None, "mode": "local"}
    if not access.has_access(request) and limits.take(store, request, SMALLTALK) is None:
        return {"reply": None, "mode": "local"}  # past the day's AI greetings: the built-in reply
    try:
        kind = "invalid" if quick_intent(req.message) == "invalid" else "greeting"
        reply, usage = casual_reply(req.message, req.after_research, kind=kind)
    except Exception as exc:
        logging.warning("small talk failed: %s", openai_refusal(exc) or type(exc).__name__)
        return {"reply": None, "mode": "local"}
    record_spend(store, "smalltalk", usage)
    return {"reply": reply or None, "mode": "agent", "usage": usage}


@app.get("/api/config")
def get_config(request: Request):
    demo = load_demo()
    live, reason = live_status(request, store)
    hunter_on = hunter.enabled(request, store)
    return {
        # Whether this visitor can run live research; the sample always works.
        "live": live,
        "hunter_enabled": hunter_on,
        "hunter_auto": hunter_on and hunter.auto_per_search() > 0,
        "live_blocked": reason,
        "access_required": config.openai_enabled() and not access.has_access(request) and not public_open(),
        # This visitor's free allowance today; null for code holders (no limits).
        "limits": None if access.has_access(request) or not live else limits.remaining(store, request),
        "openai_enabled": config.openai_enabled(),
        # Which model does what (no secrets): the agent plans and reasons, OPENAI_MODEL extracts.
        "models": {"agent": config.AGENT_MODEL, "extraction": config.OPENAI_MODEL,
                   "unpriced": missing_prices()},
        "max_companies": config.MAX_COMPANIES_PER_RUN,
        "max_discovered": config.MAX_DISCOVERED_COMPANIES,
        "max_researched_per_message": config.AGENT_MAX_RESEARCHED,
        "demo": {"prompt": demo["prompt"], "researched_on": demo["researched_on"],
                 "domains": [c["domain"] for c in demo["companies"]]},
        # The owner's check that a deployment has its provider keys: set or not, never a value. Visitors get null.
        "providers": sources.status(store) if access.has_access(request) else None,
    }


@app.post("/api/icp")
def create_icp(req: ICPRequest, request: Request):
    """Step 3: turn the description into editable criteria."""
    history = [{**m, "text": str(m["text"])[:MAX_MESSAGE_CHARS]} for m in req.history
               if m.get("role") in ("user", "assistant") and m.get("text")][-10:]
    quick = quick_intent(req.prompt, awaiting_answer(history))
    if quick:  # greetings, acknowledgements, gibberish: nothing happens and nothing is spent
        return {"intent": quick, "action": "none"}
    demo = load_demo()
    if req.use_demo and _same_text(req.prompt, demo["prompt"]):
        return {"intent": "company_qualification", "icp": demo["icp"], "source": "cached_demo"}
    require_live(request)
    refund = allowance(request, MESSAGE)
    try:
        if not req.discover:  # the user supplied websites: qualify those
            criteria_usage = {}
            icp = generate_icp(req.prompt, usage_out=criteria_usage)
            record_spend(store, "planning", criteria_usage)
            return {"intent": "company_qualification", "icp": icp.model_dump(), "source": "generated"}
        session_id = req.session_id or uuid.uuid4().hex[:12]
        spent = store.get_meta(f"session:{session_id}") or {}
        brief = store.get_meta(f"brief:{session_id}") or {}
        turn, usage = next_turn(req.prompt, history, brief, store=store)
        record_spend(store, "planning", usage)
        spent = add_usage(dict(spent), usage)
        store.put_meta(f"session:{session_id}", spent)
        store.put_meta(f"brief:{session_id}", {"seller": turn["seller"],
                                               "segments": turn["segments"] or brief.get("segments") or []})
        if turn["action"] != "search":  # a recommendation or a question: the conversation goes on
            intent = "product_exploration" if turn["action"] == "recommend" else "research_clarification"
            return {"intent": intent, "clarify": turn["message"], "session_id": session_id, "usage": spent}
        plan = turn["plan"]
        criteria_usage = {}
        icp = generate_icp(plan["request"], usage_out=criteria_usage)
        record_spend(store, "planning", criteria_usage)
        spent = add_usage(spent, criteria_usage)
        plan_id = discoverer.save_plan(plan, spent)
        return {"intent": "company_discovery", "icp": icp.model_dump(), "source": "generated", "plan": plan, "plan_id": plan_id,
                "prompt": plan["request"], "session_id": session_id, "usage": spent}
    except Exception as exc:
        refund()  # nothing came of it: the message doesn't count
        if refusal := openai_refusal(exc):
            raise HTTPException(429, refusal)
        raise HTTPException(502, f"Couldn't generate criteria: {exc}")


@app.post("/api/runs")
def create_run(req: RunRequest, request: Request):
    """Step 4: start research (or load the cached demo)."""
    problems = validate_icp(req.icp)
    if problems:
        raise HTTPException(422, "; ".join(problems))
    if req.use_demo:
        try:
            return stream_run(researcher.start_demo(req.prompt, req.icp))
        except ValueError as exc:
            if not live_status(request, store)[0]:
                raise HTTPException(400, str(exc))
            # Criteria changed: research the sample companies live instead.
            req.urls = [c["domain"] for c in load_demo()["companies"]]
    require_live(request)
    if req.plan_id and not req.urls:
        refund = allowance(request, SEARCH)
        try:
            run_id, new = discoverer.create(req.prompt, req.icp, req.plan_id)
        except ValueError as exc:
            refund()
            raise HTTPException(422, str(exc))
        if not new:
            refund()  # following a search already counted
        return stream_run(run_id, (lambda: discoverer._run(run_id, req.icp)) if new else None)
    try:
        companies = prepare_companies(req.urls)
    except (TooManyCompanies, ValueError) as exc:
        raise HTTPException(422, str(exc))
    # The same research while it's still running (a double click, a resend) returns that run.
    key = "dedupe:" + hashlib.sha1(json.dumps([req.prompt, req.icp.model_dump(), sorted(req.urls)],
                                              sort_keys=True).encode()).hexdigest()
    previous = store.get_meta(key)
    if previous and (run := store.get_run(previous["run_id"])) and run["state"] != "done":
        return stream_run(previous["run_id"])  # follow the run already under way
    allowance(request, SEARCH)
    run_id = researcher.create(req.prompt, req.icp, companies)
    store.put_meta(key, {"run_id": run_id})
    return stream_run(run_id, lambda: researcher.run(run_id, req.icp, companies))


# ---------------------------------------------------------------------------
# The research agent (prospect/research_agent.py): one endpoint for the whole conversation
# ---------------------------------------------------------------------------

class AgentChatRequest(BaseModel):
    message: str
    session_id: str | None = None
    selected: list[str] = []  # domains ticked in the results table ("find their CTOs")
    action: str | None = None  # a quick-reply chip's id (prospect/conversation.py); message is its words


GREETING_REPLY = "Hi! Tell me what you sell, or which organisations you'd like to find."
PING_SECONDS = 10  # a long tool step (discovery, research) sends a ping at least this often


def _ndjson(events):
    return StreamingResponse((json.dumps(e, separators=(",", ":"), default=str) + "\n" for e in events),
                             media_type="application/x-ndjson",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


@app.post("/api/chat")
def agent_chat(req: AgentChatRequest, request: Request):
    """One message to the research agent, streamed as NDJSON events:
    session, progress {text}, run {view}, ui {action}, message {text}, state {...}, done {usage, seconds},
    or error {status, detail}. The conversation lives on the server (prospect/state.py).
    state is also sent mid-turn, as soon as the seller, segments or criteria are set. done carries
    the turn's latency milestones, in seconds from when this request arrived (prospect/telemetry.py).

    Before the agent, prospect/conversation.py reads the message (or the chip's action) against the
    session's next step. The app's own actions run here without the agent: free ones at once
    (filter, export, show people, switch segment, rescore, a short answer), paid ones the way their
    toolbar button runs them (a contact search, changed criteria: one search each). Anything else is
    the agent's turn, as before. ui events tell the browser what to show (a filter, the People tab,
    a download). One request per conversation works at a time (409 otherwise)."""
    received = time.monotonic()
    text = req.message.strip()[:MAX_MESSAGE_CHARS]
    if not text:
        raise HTTPException(422, "Write a message.")
    selected = [d for d in req.selected if isinstance(d, str)][:50]
    action = (req.action or "")[:80] or None
    session = sessions.load(store, req.session_id)
    if not _resumable(session, text) and conversation.resolve(text, session, store, action, selected) is None \
            and quick_intent(text, _asked(session)) in NO_ACTION:  # "yes" answers a question; otherwise small talk
        return _ndjson([{"type": "session", "session_id": session["id"]}, *_casual(text, request, session)])
    # One piece of work per conversation at a time: a second tab, a double click or a resend waits.
    release = _claim(session["id"])
    handed_off = False  # the work's own thread lets the conversation go when it is saved
    try:
        session = sessions.load(store, session["id"])  # as the last turn left it
        opening = {"type": "session", "session_id": session["id"]}
        if _resumable(session, text):
            # The last turn's research finished but its reply never arrived: answer from the table,
            # free, instead of running (and charging) the whole turn again.
            return _ndjson([opening, *list(_resumed(text, session))])
        step = conversation.resolve(text, session, store, action, selected)
        if step and step.kind in QUICK:
            return _ndjson([opening, *_quick(step, text, session, request)])
        if step and step.kind in PAID_STEPS:
            response = _ndjson(_paid_step(step, text, session, request, received, release))
        else:
            response = _agent_turn(text, session, request, selected, received, release,
                                   step.message if step and step.kind == "agent" else None)
        handed_off = True
        return response
    finally:
        if not handed_off:
            release()


TURN_LOCK_SECONDS = config.MAX_RUN_SECONDS + 30  # longer than any request: a holder that dies lets go
BUSY = "Still working on the last message in this conversation: wait for it to finish."
QUICK = {"reply", "ui", "segment", "rescore", "confirm"}
PAID_STEPS = {"contacts", "research"}


def _claim(session_id):
    """Hold the conversation for one piece of work. Returns release(); 409 while another holds it."""
    token = store.claim_turn(session_id, TURN_LOCK_SECONDS)
    if token is None:
        raise HTTPException(409, BUSY)
    released = []

    def release():
        if not released:
            released.append(True)
            store.release_turn(session_id, token)
    return release


def _asked(session):
    """The last reply asked something: the agent's own question, or the app's next step."""
    history = [m for m in session["messages"] if m["role"] in ("user", "assistant")]
    return bool(history) and history[-1]["role"] == "assistant" and (
        history[-1]["text"].rstrip().endswith("?") or bool(history[-1].get("ask")))


def _resumable(session, text):
    return interrupted(session) and is_continuation(text) and research_settled(session, store)


def _settle(session):
    """The next step for what the turn left, kept with the session and its reply."""
    try:
        conversation.attach(session, conversation.refresh(session, store))
    except Exception:
        logging.exception("working out the next step failed")  # the reply stands without one


def _app_reply(session, text, reply):
    sessions.add_message(session, "user", text)
    sessions.add_message(session, "assistant", reply)
    session["messages"][-1]["by"] = "app"  # written here from the results, not by the agent


def _quick(step, text, session, request):
    """A free step, done here at once (no AI, nothing charged). Returns its events."""
    out, reply = [], step.reply
    if step.kind == "ui" and step.ui["type"] == "hunter":
        # Owner-only lookups run in the owner's browser (prospect/hunter.py); nobody else hears of them.
        if hunter.enabled(request, store) and session.get("run_id") and _view_of(session)["contacts"]:
            reply = "Checking for missing work emails."
            out.append({"type": "ui", "action": step.ui})
        else:
            reply = "Contacts show the work emails their websites publish. I never guess an address."
    elif step.ui:
        out.append({"type": "ui", "action": step.ui})
        if step.ui["type"] == "export":
            conversation.mark_done(session, store, step.id)
    if step.kind == "segment":
        view = _switch_segment(session, step.segment)
        name = session["target"]["segment"]
        n = len(view["companies"]) if view else 0
        reply = (f"Switched to {name}: {n} {'company' if n == 1 else 'companies'}." if n
                 else f"Switched to {name}. It isn't searched yet.") + step.reply.split(".", 1)[1].rstrip()
        out += [{"type": "ui", "action": {"type": "segment"}}, {"type": "run", "view": view}]
    if step.kind == "rescore":
        _apply_criteria(session, ICP.model_validate(step.icp))
        out += [{"type": "run", "view": _view_of(session)}, {"type": "ui", "action": {"type": "view", "view": "companies"}}]
    _app_reply(session, text, reply)
    if step.kind == "confirm":
        conversation.ask_to_confirm(session, step, store)
        conversation.attach(session, session["next"])
    else:
        if step.id in ("decline", "criteria:keep"):
            conversation.decline(session)
        _settle(session)
    sessions.save(store, session)
    return [*out, {"type": "message", "text": reply}, {"type": "state", **sessions.public_view(session)},
            {"type": "done", "usage": {}, "seconds": 0, "charged": None}]


def _view_of(session):
    run = store.get_run(session["run_id"]) if session.get("run_id") else None
    return run_view(run, store) if run else None


def _stream(session, events, started, done=lambda: {}):
    """Events from the work's queue, with the run view whenever it changes (the table fills while it
    works) and a ping during long quiet steps; then the final state and done. None ends the work."""
    yield {"type": "session", "session_id": session["id"]}
    last_view, quiet = None, 0.0
    while True:
        try:
            event = events.get(timeout=STREAM_INTERVAL)
            quiet = 0.0
        except queue.Empty:
            event, quiet = "tick", quiet + STREAM_INTERVAL
            if quiet >= PING_SECONDS:  # keeps proxies and the browser's inactivity timer from giving up
                quiet = 0.0
                yield {"type": "ping"}
        if session.get("run_id"):
            run = store.get_run(session["run_id"])
            view = run_view(run, store) if run else None
            # The cost panel's running timer changes every second: not worth a new event.
            line = json.dumps({**view, "costs": {**view["costs"], "seconds": None}}, default=str) if view else None
            if line and line != last_view:
                last_view = line
                yield {"type": "run", "view": view}
        if event is None:
            break
        if event != "tick":
            yield event
    yield {"type": "state", **sessions.public_view(session)}
    yield {"type": "done", "seconds": round(time.monotonic() - started, 1), **done()}


def _paid_step(step, text, session, request, received, release):
    """A paid step the way its toolbar button runs it, charged one search: a contact search (Find
    contacts) or the same companies researched against changed criteria (the criteria editor).
    Checked and charged here, before streaming; then run on its own thread, which saves the session
    and lets it go. The reply is built from the results (no AI)."""
    require_live(request)
    view = _view_of(session)
    if view is None:
        raise HTTPException(409, "There are no results for that yet.")
    try:
        refund = allowance(request, SEARCH)
    except HTTPException as exc:
        if exc.status_code != 429:
            raise
        try:
            return _out_of_searches(step, text, session, exc.detail)
        finally:
            release()
    try:
        if step.kind == "contacts":
            _, work = _contact_search(view, step.persona, step.domains, search_web=True)
            first = f"Finding {step.persona} at {len(step.domains)} {'company' if len(step.domains) == 1 else 'companies'}"
        else:
            icp = ICP.model_validate(step.icp)
            if problems := validate_icp(icp):
                raise HTTPException(422, problems[0])
            _, work = _apply_criteria(session, icp)
            n = len(view["companies"])
            first = f"Researching {n} {'company' if n == 1 else 'companies'} against the new criteria"
    except ValueError as exc:
        refund()
        raise HTTPException(422, str(exc))
    except BaseException:
        refund()
        raise
    sessions.add_message(session, "user", text)
    sessions.save(store, session)  # a checkpoint: the request is kept even if the work is cut off
    run_id = session["run_id"]
    events = queue.Queue()
    events.put({"type": "progress", "text": first})
    failed = []

    def run():
        try:
            if step.kind == "contacts":
                _follow_job(SimpleNamespace(store=store, contacts=contact_researcher,
                                            emit=lambda line: events.put({"type": "progress", "text": line})),
                            run_id, work)
            else:
                work()
        except Exception as exc:
            logging.exception("%s step failed", step.kind)
            failed.append(exc)
            if step.kind == "contacts" and (job := store.get_contact_job(run_id)) and job["state"] == "running":
                store.put_contact_job(run_id, {**job, "state": "done"})  # never left looking busy
            store.set_run_state(run_id, "done")
        try:
            reply = _step_reply(step, run_id, bool(failed))
            sessions.add_message(session, "assistant", reply)
            session["messages"][-1].update(by="app", kind="contacts" if step.kind == "contacts" else "research")
            _settle(session)
            if not (access.has_access(request) or limits.has_left(store, request, limits.SEARCH)):
                _free_only(session)  # that was today's last search: offer only what's free
            sessions.save(store, session)
            if failed:
                events.put({"type": "error", "status": 502, "detail": reply})
            else:
                events.put({"type": "ui", "action": {"type": "view",
                                                     "view": "people" if step.kind == "contacts" else "companies"}})
                events.put({"type": "message", "text": reply,
                            "kind": "contacts" if step.kind == "contacts" else "research"})
        finally:
            release()
            events.put(None)

    threading.Thread(target=run, daemon=True).start()
    return _stream(session, events, received, lambda: {"usage": _step_usage(step, run_id), "charged": SEARCH})


def _out_of_searches(step, text, session, detail):
    """A paid step with no search left today: said in the conversation, nothing charged, and the
    step not offered again for these results; what's free (filters, exports) still works."""
    what = "find contacts" if step.kind == "contacts" else "research them again"
    reply = (f"{detail.rstrip('.')}, so I can't {what} right now. "
             "You can still filter, switch segments or export what's here.")
    _app_reply(session, text, reply)
    nxt = session.get("next") or {}
    nxt["declined"] = list(dict.fromkeys([*(nxt.get("declined") or []), step.id, *(
        [nxt["pending"]] if nxt.get("pending") else [])]))
    session["next"] = nxt
    _settle(session)
    _free_only(session)
    sessions.save(store, session)
    return [{"type": "session", "session_id": session["id"]}, {"type": "message", "text": reply, "limit": True},
            {"type": "state", **sessions.public_view(session)}, {"type": "done", "usage": {}, "seconds": 0, "charged": None}]


def _free_only(session):
    """No search left today: the next step offers only what's free (paid chips and a paid question go)."""
    nxt = session.get("next") or {}
    nxt["chips"] = [c for c in nxt.get("chips") or [] if not c.get("paid")]
    if nxt.get("pending") and not any(c["id"] == nxt["pending"] for c in nxt["chips"]):
        if session["messages"] and session["messages"][-1].get("ask") == nxt.get("question"):
            session["messages"][-1].pop("ask", None)
        nxt.update(question=None, pending=None)
    session["next"] = nxt


def _step_usage(step, run_id):
    """What a paid step cost, as the run's own cost report counts it (estimates from token counts)."""
    if step.kind == "contacts":
        u = (store.get_contact_job(run_id) or {}).get("usage") or {}
        return {"calls": u.get("ai_calls", 0), "web_searches": u.get("web_searches", 0),
                "cost_usd": round(u.get("cost_usd", 0) + u.get("email_cost_usd", 0), 6)}
    total = run_view(store.get_run(run_id), store)["costs"]["total"]
    return {k: total.get(k, 0) for k in ("calls", "web_searches", "cost_usd")}


def _step_reply(step, run_id, failed):
    """What a paid step did, from the stored results."""
    view = run_view(store.get_run(run_id), store)
    if step.kind == "contacts":
        if failed:
            return "The contact search stopped before it finished. Contacts found so far are in the People tab."
        return (view.get("contacts_job") or {}).get("summary") or "The contact search finished."
    if failed:
        return "Researching against the new criteria stopped before it finished. Results so far are in the table."
    return "Researched them again against the new criteria."


def _agent_turn(text, session, request, selected, received, release, accepted=None):
    """The research agent's turn, streamed. accepted: what a short reply ("yes") accepted, in words.
    The turn's thread saves the session and then lets it go (release)."""
    require_live(request)
    unlimited = access.has_access(request)
    policy = Policy(store, session, allowance=None if unlimited else (lambda kind: limits.take(store, request, kind)),
                    search_left=None if unlimited else (lambda: limits.has_left(store, request, limits.SEARCH)))
    try:
        policy.begin()
    except LimitReached as exc:
        raise HTTPException(429, str(exc))

    events = queue.Queue()
    calls = CallLog(started=received)

    def emit(line):
        calls.mark("first_progress")
        events.put({"type": "progress", "text": line})

    def publish():  # a copy, made on the agent's thread: the stream serialises it later
        events.put(json.loads(json.dumps({"type": "state", **sessions.public_view(session)}, default=str)))

    ctx = ToolContext(store=store, session=session, policy=policy, client=OpenAI(), researcher=researcher,
                      contacts=contact_researcher, emit=emit, publish=publish, calls=calls,
                      checkpoint=lambda: sessions.save(store, session), selected=selected,
                      owner=access.has_access(request))

    def work():
        try:
            reply = run_turn(session, text, ctx, **({"request": accepted} if accepted else {}))
            if kind := _turn_kind(ctx.trace):
                session["messages"][-1]["kind"] = kind
            events.put({"type": "message", "text": reply, **({"kind": kind} if kind else {})})
        except Exception as exc:
            logging.exception("agent turn failed")
            session["last_error"] = {"at": time.time(), "error": f"{type(exc).__name__}: {str(exc)[:300]}"}
            policy.failed()
            detail = openai_refusal(exc) or "Couldn't finish that. Try again, or rephrase it."
            events.put({"type": "error", "status": 429 if openai_refusal(exc) else 502, "detail": detail})
        finally:
            try:
                _settle(session)
                if policy.no_search or not (unlimited or limits.has_left(store, request, limits.SEARCH)):
                    _free_only(session)  # the agent said today's searches are used up: don't offer one
                sessions.save(store, session)
            finally:
                release()
                events.put(None)

    threading.Thread(target=work, daemon=True).start()
    return _ndjson(_stream(session, events, received, lambda: {
        "usage": policy.usage, "charged": policy.charged, "milestones": calls.milestones()["milestones"],
        **({"recovered": dict(ctx.outcome)} if ctx.outcome else {})}))


def _turn_kind(trace):
    """What a turn did, for the conversation to show its summary (also after a reload):
    contacts (a contact search ran), research (companies were found or researched), else None."""
    ran = {t["tool"] for t in trace if t.get("tool") and not t.get("refused") and not t.get("error")}
    if "find_contacts" in ran:
        return "contacts"
    if ran & {"discover_companies", "research_companies"}:
        return "research"
    return None


RESUMED = "Your last message's research finished, but its reply didn't arrive. From the results table:"


def _resumed(text, session):
    """The reply the interrupted turn never sent, from stored results: no model call, no charge."""
    sessions.add_message(session, "user", text)
    reply = ground_links(results_reply(session, store, RESUMED), known_sites(session, store))
    sessions.add_message(session, "assistant", reply)
    _settle(session)
    sessions.save(store, session)
    logging.info("resumed an interrupted turn from stored results (session %s)", session["id"])
    yield {"type": "message", "text": reply}
    yield {"type": "state", **sessions.public_view(session)}
    yield {"type": "done", "usage": {}, "seconds": 0, "charged": None, "recovered": {"stage": "resumed"}}


def _casual(text, request, session):
    """Greetings and noise: a sentence back, never research, charged as small talk."""
    reply = None
    if live_status(request, store)[0] and (access.has_access(request) or limits.take(store, request, SMALLTALK)):
        try:
            kind = "invalid" if quick_intent(text) == "invalid" else "greeting"
            reply, usage = casual_reply(text, bool(session.get("run_id")), kind=kind)
            record_spend(store, "smalltalk", usage)
        except Exception as exc:
            logging.warning("small talk failed: %s", openai_refusal(exc) or type(exc).__name__)
    yield {"type": "message", "text": reply or GREETING_REPLY, "casual": True}
    yield {"type": "done", "usage": {}, "seconds": 0, "charged": None}


class CriteriaRequest(BaseModel):
    icp: ICP


# ---------------------------------------------------------------------------
# Actions shared by the toolbar's endpoints and the conversation (POST /api/chat)
# ---------------------------------------------------------------------------

def _same_questions(session, icp):
    """The criteria ask the same questions as the table's (only weights or required changed)."""
    run = store.get_run(session["run_id"])
    return criteria_hash(icp) == criteria_hash(ICP.model_validate_json(run["icp"]))


def _apply_criteria(session, icp):
    """Edited criteria for the segment in use. The same questions with new weights (or a changed
    requirement) rescore the table in place: free, no AI. Changed, added or removed criteria
    research the same companies again in a new table (the caller charges one search; cached pages
    are reused). Returns (run_id, work): work is None for a rescore. Later turns use the new criteria."""
    run = store.get_run(session["run_id"])
    session["icp"] = icp.model_dump()
    if _same_questions(session, icp):
        store.set_run_icp(run["id"], icp)
        return run["id"], None
    companies = [new_company(c["url"]) for c in run["companies"]]
    run_id = store.create_run(run["prompt"], icp, companies, source="agent")
    session["run_id"] = run_id
    session["runs"].append(run_id)
    return run_id, lambda: researcher.run(run_id, icp, companies)


def _switch_segment(session, index):
    """Make another of the conversation's segments the one in use. Returns its run view (None when
    it isn't searched yet). Free."""
    sessions.use_segment(session, index)
    return _view_of(session)


def _contact_search(view, persona, domains, per_company=None, search_web=False):
    """Begin the contact search the Find contacts button and the conversation both run: the
    best-scored of the given companies, at most AGENT_MAX_CONTACT_COMPANIES (one search covers
    them). Returns (job, work). The caller has charged the search."""
    if contact_researcher.running(view["id"]):
        raise HTTPException(409, "Already finding contacts for this research.")
    score = {c["domain"]: c.get("score") or 0 for c in view["companies"]}
    domains = sorted(domains, key=lambda d: -score.get(d, 0))[: config.AGENT_MAX_CONTACT_COMPANIES]
    return contact_researcher.begin(view, persona, domains, per_company, search_web=search_web)


@app.post("/api/sessions/{session_id}/criteria")
def apply_criteria(session_id: str, req: CriteriaRequest, request: Request):
    """Edited criteria for a conversation's results, streamed as run views (NDJSON); see
    _apply_criteria. Waits for no one: 409 while the conversation is working on a message."""
    found = store.get_session(session_id)
    if not found or not found.get("run_id") or not store.get_run(found["run_id"]):
        raise HTTPException(404, "No results to apply criteria to.")
    if problems := validate_icp(req.icp):
        raise HTTPException(422, problems[0])
    release = _claim(session_id)
    try:
        found = store.get_session(session_id)
        if not _same_questions(found, req.icp):
            require_live(request)
            allowance(request, SEARCH)
        run_id, work = _apply_criteria(found, req.icp)
        if work is None:
            _settle(found)
            sessions.save(store, found)
            release()
            return stream_run(run_id)
        sessions.save(store, found)
    except BaseException:
        release()
        raise

    def research():
        try:
            work()
        finally:
            try:
                after = store.get_session(session_id)
                _settle(after)
                sessions.save(store, after)
            finally:
                release()
    return stream_run(run_id, research)


class SegmentRequest(BaseModel):
    index: int


@app.post("/api/sessions/{session_id}/segment")
def use_segment(session_id: str, req: SegmentRequest):
    """Show another of the conversation's customer segments: its criteria and results table.
    Free (no AI); later agent turns start from it."""
    found = store.get_session(session_id)
    if not found:
        raise HTTPException(404, "Conversation not found")
    if not 0 <= req.index < len(found.get("segments") or []):
        raise HTTPException(422, "No such segment.")
    release = _claim(session_id)
    try:
        found = store.get_session(session_id)
        view = _switch_segment(found, req.index)
        _settle(found)
        sessions.save(store, found)
    finally:
        release()
    return {**sessions.public_view(found), "run": view}


@app.get("/api/sessions/{session_id}")
def get_session(session_id: str):
    """A conversation with the research agent, to resume it after a reload."""
    found = store.get_session(session_id)
    if not found:
        raise HTTPException(404, "Conversation not found")
    # The next step for the state as it is now (a toolbar search may have changed it), not saved:
    # a turn under way saves the session itself. A confirmation waiting for its answer stays.
    conversation.refresh(found, store, keep_confirm=True)
    view = sessions.public_view(found)
    run = store.get_run(found["run_id"]) if found.get("run_id") else None
    return {**view, "run": run_view(run, store) if run else None}


@app.get("/api/runs/{run_id}")
def get_run(run_id: str):
    """Poll this for live progress and results."""
    return _get_view(run_id)


@app.post("/api/runs/{run_id}/chat")
def chat(run_id: str, req: ChatRequest, request: Request):
    """Step 6: follow-up questions answered from existing research."""
    view = _get_view(run_id)
    if view["state"] != "done":
        raise HTTPException(409, "Research is still running")
    live = live_status(request, store)[0]
    # Without live access: filters, exports and offline answers still work; nothing is spent.
    ctx = agent.ChatContext(run_id, view["companies"], ICP.model_validate(view["icp"]), _page_text,
                            view=view, contacts=contact_researcher if live else None, scope=scope_domains)
    intent, args = route_followup(req.message)
    if intent in NO_ACTION:  # nothing to do, nothing stored, nothing spent
        return {"reply": "", "actions": [], "mode": "local", "intent": intent}
    if intent != "follow_up":
        result = {"reply": agent.local_reply(ctx, intent, args), "actions": ctx.actions, "mode": "local"}
    elif live and not access.has_access(request) and limits.take(store, request, MESSAGE) is None:
        result = {"reply": limits.message(MESSAGE), "actions": [], "mode": "local"}
    else:
        history = [m for m in view["messages"] if m["role"] in ("user", "assistant")]
        try:
            result = agent.chat(ctx, req.message, history, live=live)
        except Exception as exc:
            if not (refusal := openai_refusal(exc)):
                raise
            result = {"reply": refusal, "actions": [], "mode": "agent"}
        if result.get("usage"):
            store.put_meta(f"chat:{run_id}", add_usage(store.get_meta(f"chat:{run_id}") or {}, result["usage"]))
    result["intent"] = intent
    store.add_message(run_id, "user", {"text": req.message})
    store.add_message(run_id, "assistant", {"text": result["reply"], "actions": result["actions"], "mode": result["mode"]})
    return result


@app.post("/api/runs/{run_id}/companies/{domain}/retry")
def retry_company(run_id: str, domain: str, request: Request):
    """Research one company again, ignoring cached pages and answers."""
    view = _get_view(run_id)
    if not any(c["domain"] == domain for c in view["companies"]):
        raise HTTPException(404, "Company not found in this run")
    require_live(request)
    allowance(request, SEARCH)
    icp = ICP.model_validate(view["icp"])
    return stream_run(run_id, lambda: researcher.retry(run_id, domain, icp, background=False))


class DeeperRequest(BaseModel):
    criteria: list[str] | None = None


@app.post("/api/runs/{run_id}/companies/{domain}/deeper")
def research_deeper(run_id: str, domain: str, req: DeeperRequest, request: Request):
    """Research deeper on a company's open criteria (prospect/retrieval.py): free sources for anyone
    with live access; paid providers (within their credit caps) for the owner only."""
    view = _get_view(run_id)
    company = next((c for c in view["companies"] if c["domain"] == domain), None)
    if company is None:
        raise HTTPException(404, "Company not found in this run")
    if view.get("source") == "cached_demo":
        raise HTTPException(403, "Research deeper is off for the sample.")
    if company.get("status") != "done":
        raise HTTPException(409, "Research this company first.")
    require_live(request)
    allowance(request, SEARCH)
    icp = ICP.model_validate(view["icp"])
    owner = access.has_access(request) and budget.usable(store)
    return stream_run(run_id, lambda: researcher.deeper(run_id, domain, icp, req.criteria, owner=owner))


@app.post("/api/runs/{run_id}/companies/{domain}/signals/check")
def check_signals(run_id: str, domain: str, request: Request):
    """Check a company's open signal types with the paid providers (TheirStack, Tavily): the owner only, on
    demand, within their credit caps (prospect/signals/paid.py). Visitors get 403 and nothing is spent."""
    from prospect.evidence import Fetchers
    from prospect.signals import paid as signal_paid
    view = _get_view(run_id)
    company = next((c for c in view["companies"] if c["domain"] == domain), None)
    if company is None:
        raise HTTPException(404, "Company not found in this run")
    if view.get("source") == "cached_demo":
        raise HTTPException(403, "Signal checks are off for the sample.")
    ok, why = signal_paid.allowed(store, access.has_access(request))
    if not ok:
        raise HTTPException(403, why[:1].upper() + why[1:] + ".")
    if not company.get("signals"):
        raise HTTPException(409, "Signals are checked only for researched companies whose fit isn't Low.")
    result = signal_paid.check(store, company["facts"]["company_id"], owner=True, name=company.get("name"),
                               fetchers=Fetchers(researcher.fetcher_factory))
    after = _get_view(run_id)
    return {"check": result,
            "signals": next((c.get("signals") for c in after["companies"] if c["domain"] == domain), None)}


@app.get("/api/runs/{run_id}/persona")
def persona_suggestion(run_id: str, request: Request):
    """Titles to look for, suggested from what the user sells."""
    view = _get_view(run_id)
    search = limits.remaining(store, request)[SEARCH]
    searches_left = access.has_access(request) or search["used"] < search["limit"]
    if live_status(request, store)[0] and searches_left:
        try:
            text, usage = suggest_persona(view["prompt"], OpenAI())
            record_spend(store, "persona", usage)
            if text:
                return {"persona": text, "source": "ai"}
        except Exception:
            pass
    return {"persona": default_persona(view["prompt"]), "source": "default"}


@app.post("/api/runs/{run_id}/contacts")
def find_contacts(run_id: str, req: ContactsRequest, request: Request):
    """Find decision-makers at the chosen companies (runs in the background)."""
    view = _get_view(run_id)
    require_live(request)  # fetches company websites and may call OpenAI
    if contact_researcher.running(run_id):
        raise HTTPException(409, "Already finding contacts for this research.")
    if not req.persona.strip():
        raise HTTPException(422, "Describe who you want to reach.")
    domains = scope_domains(view, req.scope, req.domains)
    if not domains:
        raise HTTPException(422, "No companies match. Pick another set of companies.")
    # The conversation it belongs to, if any: held while it runs (no chat step starts a second
    # search meanwhile), and told what it found, so a reload and the agent see it too.
    found = store.get_session(req.session_id) if req.session_id else None
    session_id = found["id"] if found and run_id in (found.get("runs") or []) else None
    release = _claim(session_id) if session_id else (lambda: None)
    # One search covers the best-fitting few, like the conversation's: each company can mean
    # several page reads, AI calls and a web search.
    try:
        refund = allowance(request, SEARCH)
        try:
            _, work = _contact_search(view, req.persona, domains, req.per_company, search_web=req.search_web)
        except ValueError as exc:
            refund()
            raise HTTPException(422, str(exc))
        except BaseException:
            refund()
            raise
    except BaseException:
        release()
        raise

    def search():
        try:
            work()
        finally:
            try:
                if session_id:
                    _told(session_id, run_id)
            finally:
                release()
    return stream_run(run_id, search)


def _told(session_id, run_id):
    """A toolbar contact search's outcome, added to its conversation as the app's reply."""
    try:
        session = sessions.load(store, session_id)
        summary = (store.get_contact_job(run_id) or {}).get("summary")
        if summary and session.get("run_id") == run_id:
            sessions.add_message(session, "assistant", summary)
            session["messages"][-1].update(by="app", kind="contacts")
        _settle(session)
        sessions.save(store, session)
    except Exception:
        logging.exception("adding the contact search to the conversation failed")


def _hunter_view(request, run_id):
    if not hunter.enabled(request, store):
        raise HTTPException(403, "Owner access required.")
    view = _get_view(run_id)
    if view.get("source") == "cached_demo":
        raise HTTPException(403, "Email enrichment is disabled for the sample.")
    return view


@app.get("/api/runs/{run_id}/hunter")
def saved_emails(run_id: str, request: Request, response: Response):
    response.headers["Cache-Control"] = "private, no-store"
    contacts = _hunter_view(request, run_id)["contacts"]
    return hunter.private_contacts(store, contacts)


@app.post("/api/runs/{run_id}/hunter/auto")  # before /hunter/{contact_id}, which would match "auto"
def auto_emails(run_id: str, request: Request):
    """The automatic pass after an owner's contact search, streamed as NDJSON events."""
    view = _hunter_view(request, run_id)
    job = view.get("contacts_job")
    if not job or job["state"] != "done":
        raise HTTPException(409, "No finished contact search to look up.")
    return _ndjson(hunter.auto_enrich(store, run_id, job, view["contacts"]))


@app.post("/api/runs/{run_id}/hunter/retry")  # before /hunter/{contact_id}
def retry_emails(run_id: str, request: Request):
    """Look up the contacts Hunter has no answer for yet (skipped or failed), streamed as NDJSON."""
    return _ndjson(hunter.retry_skipped(store, _hunter_view(request, run_id)["contacts"]))


@app.post("/api/runs/{run_id}/hunter/{contact_id}")
def check_email(run_id: str, contact_id: str, request: Request, response: Response):
    response.headers["Cache-Control"] = "private, no-store"
    contacts = _hunter_view(request, run_id)["contacts"]
    contact = next((c for c in contacts if c["id"] == contact_id), None)
    if not contact:
        raise HTTPException(404, "Contact not found.")
    return {**contact, **hunter.enrich(store, contact)}


def _scores(view):
    """Each company's fit score, for the contacts export."""
    return {c["domain"]: c.get("score") for c in view.get("companies") or []}


@app.get("/api/runs/{run_id}/hunter.csv")
def export_private_contacts(run_id: str, request: Request, ids: str | None = Query(None)):
    view = _hunter_view(request, run_id)
    private = hunter.private_contacts(store, view["contacts"])
    selected = [i for i in ids.split(",") if i] if ids is not None else None
    segment = (view.get("icp") or {}).get("summary")
    return Response(export_contacts_csv(private, selected, segment, hunter=True, scores=_scores(view)), media_type="text/csv",
                    headers={"Cache-Control": "private, no-store", "Content-Disposition": 'attachment; filename="contacts.csv"'})


@app.get("/api/runs/{run_id}/contacts.csv")
def export_contacts(run_id: str, ids: str | None = Query(None)):
    view = _get_view(run_id)
    selected = [i for i in ids.split(",") if i] if ids else None
    return Response(export_contacts_csv(view["contacts"], selected, (view.get("icp") or {}).get("summary"),
                                        scores=_scores(view)),
                    media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="contacts.csv"'})


@app.get("/api/runs/{run_id}/export.csv")
def export(run_id: str, domains: str | None = Query(None)):
    view = _get_view(run_id)
    selected = [d for d in domains.split(",") if d] if domains else None
    text = export_csv(view["companies"], ICP.model_validate(view["icp"]), selected)
    return Response(text, media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="prospects.csv"'})
