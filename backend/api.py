"""FastAPI backend.  Run:  uvicorn api:app --reload --port 8010"""

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel

from prospect import agent, config
from prospect.icp import ICP, generate_icp, validate_icp
from prospect.research import Researcher, TooManyCompanies, load_demo, prepare_companies, run_view
from prospect.store import Store
from prospect.tools import export_csv

app = FastAPI(title="AI Prospect Research")
store = Store()
researcher = Researcher(store)


class ICPRequest(BaseModel):
    prompt: str
    use_demo: bool = False


class RunRequest(BaseModel):
    prompt: str
    icp: ICP
    urls: list[str] = []
    use_demo: bool = False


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
        "demo": {"prompt": demo["prompt"], "researched_on": demo["researched_on"],
                 "domains": [c["domain"] for c in demo["companies"]]},
    }


@app.post("/api/icp")
def create_icp(req: ICPRequest):
    """Step 3: turn the description into editable criteria."""
    demo = load_demo()
    if req.use_demo and _same_text(req.prompt, demo["prompt"]):
        return {"icp": demo["icp"], "source": "cached_demo"}
    if not config.openai_enabled():
        raise HTTPException(400, "Live research isn't set up yet. Use the sample to explore.")
    try:
        return {"icp": generate_icp(req.prompt).model_dump(), "source": "generated"}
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
    try:
        companies = prepare_companies(req.urls)
    except (TooManyCompanies, ValueError) as exc:
        raise HTTPException(422, str(exc))
    return {"run_id": researcher.start(req.prompt, req.icp, companies)}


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
    ctx = agent.ChatContext(run_id, view["companies"], ICP.model_validate(view["icp"]), _page_text)
    history = [m for m in view["messages"] if m["role"] in ("user", "assistant")]
    result = agent.chat(ctx, req.message, history)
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


@app.get("/api/runs/{run_id}/export.csv")
def export(run_id: str, domains: str | None = Query(None)):
    view = _get_view(run_id)
    selected = [d for d in domains.split(",") if d] if domains else None
    text = export_csv(view["companies"], ICP.model_validate(view["icp"]), selected)
    return Response(text, media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="prospects.csv"'})
