"""FastAPI backend.  Run:  uvicorn api:app --reload --port 8010"""

import hashlib
import json
import uuid

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import Response
from openai import OpenAI
from pydantic import BaseModel

from prospect import agent, config
from prospect.contacts import ContactResearcher, export_contacts_csv
from prospect.discovery import Discoverer, add_usage, plan_search
from prospect.intent import NO_ACTION, awaiting_answer, quick_intent, readiness, route_followup
from prospect.personas import default_persona, suggest_persona
from prospect.icp import ICP, generate_icp, validate_icp
from prospect.research import Researcher, TooManyCompanies, load_demo, prepare_companies, run_view
from prospect.store import Store
from prospect.tools import export_csv

app = FastAPI(title="AI Prospect Research")
store = Store()
researcher = Researcher(store)
contact_researcher = ContactResearcher(store)
discoverer = Discoverer(store, researcher, contact_researcher)


class ICPRequest(BaseModel):
    prompt: str
    use_demo: bool = False
    discover: bool = False  # no company list: find companies on the web
    history: list[dict] = []  # earlier turns before research: [{role, text}]
    session_id: str | None = None  # carries the cost of clarifying questions into the run


class RunRequest(BaseModel):
    prompt: str
    icp: ICP
    urls: list[str] = []
    use_demo: bool = False
    plan_id: str | None = None  # set when companies should be discovered on the web


class ContactsRequest(BaseModel):
    persona: str
    scope: str = "high"  # all | high | selected
    domains: list[str] = []
    per_company: int | None = None


def scope_domains(view, scope, domains=()):
    """Companies a contact search covers: all researched, high-fit only, or a selection."""
    ok = [c for c in view["companies"] if c["status"] == "done"]
    if scope == "all":
        return [c["domain"] for c in ok]
    if scope == "high":
        return [c["domain"] for c in ok if c["fit"] == "High"]
    return [c["domain"] for c in ok if c["domain"] in set(domains)]


class ChatRequest(BaseModel):
    message: str


def _same_text(a, b):
    return " ".join(a.lower().split()) == " ".join(b.lower().split())


def _get_view(run_id):
    run = store.get_run(run_id)
    if run is None:
        raise HTTPException(404, "Run not found")
    return run_view(run, store)


def _page_text(domain):
    cached = store.get_scrape(domain, allow_stale=True) or {}
    return " ".join(p["text"] for p in cached.get("pages", []))


@app.get("/api/config")
def get_config():
    demo = load_demo()
    return {
        "openai_enabled": config.openai_enabled(),
        "max_companies": config.MAX_COMPANIES_PER_RUN,
        "max_discovered": config.MAX_DISCOVERED_COMPANIES,
        "demo": {"prompt": demo["prompt"], "researched_on": demo["researched_on"],
                 "domains": [c["domain"] for c in demo["companies"]]},
    }


@app.post("/api/icp")
def create_icp(req: ICPRequest):
    """Step 3: turn the description into editable criteria."""
    history = [m for m in req.history if m.get("role") in ("user", "assistant") and m.get("text")][-10:]
    quick = quick_intent(req.prompt, awaiting_answer(history))
    if quick:  # greetings, acknowledgements, gibberish: nothing happens and nothing is spent
        return {"intent": quick, "action": "none"}
    demo = load_demo()
    if req.use_demo and _same_text(req.prompt, demo["prompt"]):
        return {"intent": "company_qualification", "icp": demo["icp"], "source": "cached_demo"}
    if not config.openai_enabled():
        raise HTTPException(400, "Live research isn't set up yet. Use the sample to explore.")
    try:
        if not req.discover:  # the user supplied websites: qualify those
            return {"intent": "company_qualification", "icp": generate_icp(req.prompt).model_dump(), "source": "generated"}
        session_id = req.session_id or uuid.uuid4().hex[:12]
        spent = store.get_meta(f"session:{session_id}") or {}
        plan, usage = plan_search(req.prompt, history=history)
        spent = add_usage(dict(spent), usage)
        intent, question = readiness(plan, history)
        if question:
            store.put_meta(f"session:{session_id}", spent)
            return {"intent": intent, "clarify": question, "session_id": session_id, "usage": spent}
        criteria_usage = {}
        icp = generate_icp(plan["request"], usage_out=criteria_usage)
        spent = add_usage(spent, criteria_usage)
        plan_id = discoverer.save_plan(plan, spent)
        return {"intent": intent, "icp": icp.model_dump(), "source": "generated", "plan": plan, "plan_id": plan_id,
                "prompt": plan["request"], "session_id": session_id, "usage": spent}
    except Exception as exc:
        raise HTTPException(502, f"Couldn't generate criteria: {exc}")


@app.post("/api/runs")
def create_run(req: RunRequest):
    """Step 4: start research (or load the cached demo)."""
    problems = validate_icp(req.icp)
    if problems:
        raise HTTPException(422, "; ".join(problems))
    if req.use_demo:
        try:
            return {"run_id": researcher.start_demo(req.prompt, req.icp)}
        except ValueError as exc:
            if not config.openai_enabled():
                raise HTTPException(400, str(exc))
            # Criteria changed: research the sample companies live instead.
            req.urls = [c["domain"] for c in load_demo()["companies"]]
    if not config.openai_enabled():
        raise HTTPException(400, "Live research isn't set up yet. Use the sample to explore.")
    if req.plan_id and not req.urls:
        try:
            return {"run_id": discoverer.start(req.prompt, req.icp, req.plan_id)}
        except ValueError as exc:
            raise HTTPException(422, str(exc))
    try:
        companies = prepare_companies(req.urls)
    except (TooManyCompanies, ValueError) as exc:
        raise HTTPException(422, str(exc))
    # The same research while it's still running (a double click, a resend) returns that run.
    key = "dedupe:" + hashlib.sha1(json.dumps([req.prompt, req.icp.model_dump(), sorted(req.urls)],
                                              sort_keys=True).encode()).hexdigest()
    previous = store.get_meta(key)
    if previous and (run := store.get_run(previous["run_id"])) and run["state"] != "done":
        return {"run_id": previous["run_id"], "duplicate": True}
    run_id = researcher.start(req.prompt, req.icp, companies)
    store.put_meta(key, {"run_id": run_id})
    return {"run_id": run_id}


@app.get("/api/runs/{run_id}")
def get_run(run_id: str):
    """Poll this for live progress and results."""
    return _get_view(run_id)


@app.post("/api/runs/{run_id}/chat")
def chat(run_id: str, req: ChatRequest):
    """Step 6: follow-up questions answered from existing research."""
    view = _get_view(run_id)
    if view["state"] != "done":
        raise HTTPException(409, "Research is still running")
    ctx = agent.ChatContext(run_id, view["companies"], ICP.model_validate(view["icp"]), _page_text,
                            view=view, contacts=contact_researcher, scope=scope_domains)
    intent, args = route_followup(req.message)
    if intent in NO_ACTION:  # nothing to do, nothing stored, nothing spent
        return {"reply": "", "actions": [], "mode": "local", "intent": intent}
    if intent != "follow_up":
        result = {"reply": agent.local_reply(ctx, intent, args), "actions": ctx.actions, "mode": "local"}
    else:
        history = [m for m in view["messages"] if m["role"] in ("user", "assistant")]
        result = agent.chat(ctx, req.message, history)
        if result.get("usage"):
            store.put_meta(f"chat:{run_id}", add_usage(store.get_meta(f"chat:{run_id}") or {}, result["usage"]))
    result["intent"] = intent
    store.add_message(run_id, "user", {"text": req.message})
    store.add_message(run_id, "assistant", {"text": result["reply"], "actions": result["actions"], "mode": result["mode"]})
    return result


@app.post("/api/runs/{run_id}/companies/{domain}/retry")
def retry_company(run_id: str, domain: str):
    """Research one company again, ignoring cached pages and answers."""
    view = _get_view(run_id)
    if not any(c["domain"] == domain for c in view["companies"]):
        raise HTTPException(404, "Company not found in this run")
    if not config.openai_enabled():
        raise HTTPException(400, "Live research isn't set up yet, so this company can't be retried.")
    researcher.retry(run_id, domain, ICP.model_validate(view["icp"]))
    return {"ok": True}


@app.get("/api/runs/{run_id}/persona")
def persona_suggestion(run_id: str):
    """Titles to look for, suggested from what the user sells."""
    view = _get_view(run_id)
    if config.openai_enabled():
        try:
            text, _ = suggest_persona(view["prompt"], OpenAI())
            if text:
                return {"persona": text, "source": "ai"}
        except Exception:
            pass
    return {"persona": default_persona(view["prompt"]), "source": "default"}


@app.post("/api/runs/{run_id}/contacts")
def find_contacts(run_id: str, req: ContactsRequest):
    """Find decision-makers at the chosen companies (runs in the background)."""
    view = _get_view(run_id)
    if contact_researcher.running(run_id):
        raise HTTPException(409, "Already finding contacts for this research.")
    if not req.persona.strip():
        raise HTTPException(422, "Describe who you want to reach.")
    domains = scope_domains(view, req.scope, req.domains)
    if not domains:
        raise HTTPException(422, "No companies match. Pick another set of companies.")
    contact_researcher.start(view, req.persona, domains, req.per_company)
    return _get_view(run_id)


@app.get("/api/runs/{run_id}/contacts.csv")
def export_contacts(run_id: str, ids: str | None = Query(None)):
    view = _get_view(run_id)
    selected = [i for i in ids.split(",") if i] if ids else None
    return Response(export_contacts_csv(view["contacts"], selected), media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="contacts.csv"'})


@app.get("/api/runs/{run_id}/export.csv")
def export(run_id: str, domains: str | None = Query(None)):
    view = _get_view(run_id)
    selected = [d for d in domains.split(",") if d] if domains else None
    text = export_csv(view["companies"], ICP.model_validate(view["icp"]), selected)
    return Response(text, media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="prospects.csv"'})
