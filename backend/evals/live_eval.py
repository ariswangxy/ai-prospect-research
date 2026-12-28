"""Live evaluation: real OpenAI calls, real websites, real cost. Not part of the test suite.

    cd backend && .venv/bin/python -m evals.live_eval --exp E1 --label prod \
        --sellers different artly instawork --agent-model gpt-4.1-mini --tool-model gpt-4.1-mini \
        --turn-cap 0.20 --reserve 0.09 --budget 0.80 --iteration-budget 5 --ledger /tmp/ledger.json --out FILE

Each seller's bare domain is a new conversation's first message, through the same code path as
/api/chat, in a fresh database (no cache reused). Hard ceilings: --iteration-budget across every run
that shares --ledger (each finished turn is appended), and --budget for this experiment. A turn's
AGENT_MAX_TURN_USD = min(--turn-cap, left - SAFETY - reserve * turns_after), so later turns keep room;
a turn whose cap would be under MIN_CAP is skipped. --strategy replaces discovery's search query
with a generic template (no seller or industry named) to compare discovery strategies.
Key: OPENAI_API_KEY from backend/.env, this process only, never printed. Log every run in
docs/evals/SPENDING_LOG.md. Score the output with evals/live_metrics.py.
"""
import argparse, json, os, sys, tempfile, time, traceback
from pathlib import Path
from dotenv import dotenv_values

SAFETY, MIN_CAP = 0.02, 0.05
# Official standard-tier prices (developers.openai.com/api/docs/pricing, read 2026-12-27), per 1M tokens:
# input, cached input, output.
PRICES = {"gpt-4.1-mini": [0.40, 0.10, 1.60], "gpt-4.1": [2.00, 0.50, 8.00], "gpt-5.4-mini": [0.75, 0.075, 4.50],
          "gpt-6.2-sol": [2.00, 0.10, 10.00], "gpt-6.3-astra": [8.00, 0.40, 40.00], "gpt-5.6-terra": [2.00, 0.20, 12.00],
          "gpt-6.1-terra": [1.00, 0.05, 5.00], "gpt-5.5": [5.00, 0.50, 30.00], "gpt-6-luna": [0.10, 0.01, 0.50]}

ap = argparse.ArgumentParser()
ap.add_argument("--exp", required=True)
ap.add_argument("--label", required=True)
ap.add_argument("--sellers", nargs="+", required=True)
ap.add_argument("--agent-model", default="gpt-4.1-mini")
ap.add_argument("--tool-model", default="gpt-4.1-mini")
ap.add_argument("--turn-cap", type=float, default=0.20)
ap.add_argument("--reserve", type=float, default=0.09, help="kept for each later turn")
ap.add_argument("--budget", type=float, required=True, help="this experiment's ceiling")
ap.add_argument("--message", default=None, help="first message (default: the seller's bare domain)")
ap.add_argument("--strategy", default="S0", choices=["S0", "S1", "S2", "S3"],
                help="discovery query: S0 the agent's own, S1 hiring the buyer role, S2 lookalike of confirmed "
                     "customers, S3 recent events")
ap.add_argument("--out", required=True)
ap.add_argument("--ledger", required=True, help="JSON list of finished turns, shared by an iteration's runs")
ap.add_argument("--iteration-budget", type=float, required=True)
args = ap.parse_args()

vals = dotenv_values(Path(__file__).resolve().parent.parent / ".env")
LEDGER, ITERATION_BUDGET = Path(args.ledger), args.iteration_budget
os.environ["OPENAI_API_KEY"] = vals.get("OPENAI_API_KEY") or sys.exit("no key")
os.environ["AGENT_MODEL"], os.environ["OPENAI_MODEL"] = args.agent_model, args.tool_model
os.environ["MODEL_PRICES_JSON"] = json.dumps(PRICES)
sys.path.insert(0, os.getcwd())

from openai import OpenAI  # noqa: E402
from prospect import config, state  # noqa: E402
from prospect.contacts import ContactResearcher  # noqa: E402
from prospect.policy import Policy  # noqa: E402
from prospect.research import Researcher, run_view  # noqa: E402
from prospect.research_agent import run_turn  # noqa: E402
from prospect.store import Store  # noqa: E402
from prospect.toolkit import ToolContext  # noqa: E402
from evals.seller_fixtures import SELLERS  # noqa: E402



def _qualification(q):
    """The qualification answers, without their evidence lists (kept short)."""
    if not q:
        return None
    return {"identity": q["identity"]["answer"], "sells": q["sells"]["answer"], "workflow": q["workflow"]["level"],
            "workflow_technology": q["workflow"]["technology"], "need": q["need"]["level"],
            "criteria": q["criteria"]["answer"], "role": q["role"]["answer"], "terms_matched": q["role"]["terms_matched"],
            "unknowns": q["unknowns"]}


def company_detail(c):
    mem = c.get("membership") or {}
    return {"name": c.get("name") or c["domain"], "domain": c["domain"], "fit": c.get("fit"), "score": c.get("score"),
            "status": c.get("status"), "explanation": c.get("explanation"), "summary": c.get("summary"),
            "membership": {k: mem.get(k) for k in ("status", "quote", "source_url", "note", "sells", "overlap",
                                                    "overlap_quote", "workflow_quote", "workflow_source", "benefit",
                                                    "other_kind")},
            "qualification": _qualification(c.get("qualification")),
            "technology": [t.get("value") for t in c.get("technology") or []],
            "technology_checked": c.get("technology_checked"),
            "seller_relation": c.get("seller_relation"), "buyer_check": c.get("buyer_check"),
            "breakdown": [{k: b.get(k) for k in ("label", "status", "quote", "source_url", "note", "points", "weight",
                                                 "required", "basis", "strength", "level", "set_aside")}
                          for b in c.get("breakdown") or []],
            "missing": c.get("missing")}



assert config.AGENT_MODEL == args.agent_model and config.OPENAI_MODEL == args.tool_model
from prospect.pricing import missing_prices  # noqa: E402
assert not missing_prices(), "a model has no price"


CURRENT = {}


def strategy_query(plan):
    """The experiment's search query for this plan (generic templates: no seller or industry named)."""
    roles = [r for r in (CURRENT.get("session") or {}).get("buyer_roles") or [] if r][:2]
    segment = plan["segment"]
    if args.strategy == "S1" and roles:
        return f"companies hiring a {' or '.join(roles)} ({segment})"
    if args.strategy == "S2" and plan.get("customer_examples"):
        names = "; ".join(c.split(" (")[0] for c in plan["customer_examples"][:4])
        return f"companies similar to {names}: {segment}"
    if args.strategy == "S3":
        return f"{segment} that raised funding, launched a product or expanded in the last 6 months"
    return None


if args.strategy != "S0":
    import prospect.toolkit as toolkit_mod
    real_search = toolkit_mod.search_companies

    def search_companies(plan, criteria, client=None, model=None, second=True, exclude=()):
        q = strategy_query(plan)
        CURRENT.setdefault("queries", []).append({"agent": plan.get("search_query"), "used": q or plan.get("search_query"),
                                                  "retry": bool(plan.get("retry"))})
        return real_search({**plan, "search_query": q} if q else plan, criteria, client, model, second, exclude)
    toolkit_mod.search_companies = search_companies


def ledger():
    return json.loads(LEDGER.read_text()) if LEDGER.exists() else []


def turn(seller, message, tmp):
    store = Store(Path(tmp) / f"{seller['key']}.db")
    session = state.new_session()
    CURRENT.clear()
    CURRENT["session"] = session
    policy = Policy(store, session, allowance=None)
    policy.begin()
    lines, start = [], time.monotonic()
    ctx = ToolContext(store=store, session=session, policy=policy, client=OpenAI(), researcher=Researcher(store),
                      contacts=ContactResearcher(store),
                      emit=lambda t: lines.append(f"{time.monotonic() - start:6.1f}s {t}"))
    error = None
    try:
        reply = run_turn(session, message, ctx, model=args.agent_model)
    except Exception as exc:
        reply, error = "", f"{type(exc).__name__}: {exc}"
    seconds = round(time.monotonic() - start, 1)
    log = (session.get("turn_logs") or [{}])[-1]
    r = {"seller": seller["company"], "message": message, "error": error, "reply": reply, "seconds": seconds,
         "cost_usd": round(max(policy.usage.get("cost_usd", 0), log.get("cost_usd") or 0), 4),
         "model_calls": policy.counts["steps"], "agent_searches": policy.counts["web_searches"],
         "milestones": log.get("milestones"), "by_stage": log.get("by_stage"), "progress": lines,
         "strategy": args.strategy, "strategy_queries": CURRENT.get("queries"),
         "tools": [{k: t[k] for k in ("tool", "refused", "error") if k in t} for t in ctx.trace if "tool" in t]}
    try:
        run = store.get_run(session["run_id"]) if session.get("run_id") else None
        view = run_view(run, store) if run else None
        r["detail"] = [company_detail(c) for c in (view or {}).get("companies", [])]
        disc = (view or {}).get("discovery") or {}
        r["discovery"] = {k: disc.get(k) for k in ("queries", "searches", "request", "funnel") if k in disc}
        r["discovery_candidates"] = [{k: e.get(k) for k in ("name", "domain", "website", "result")}
                                     for e in disc.get("candidates") or []]
    except Exception:
        r["detail_error"] = traceback.format_exc()[-1500:]
    try:
        profile = session.get("seller") or {}
        r["profile"] = {"company": profile.get("company"), "summary": profile.get("summary"),
                        "facts": [{"category": f.get("category"), "text": f["text"], "verified": f["verified"]}
                                  for f in profile.get("facts") or []],
                        "customers": [{k: c.get(k) for k in ("name", "relationship", "verified", "basis")}
                                      for c in profile.get("customers") or []]}
        r["segments"] = [{"segment": g["target"]["segment"], "need": g["target"].get("need"),
                          "workflow": g["target"].get("workflow"), "buyer_roles": g.get("buyer_roles"),
                          "evidence": g["target"].get("evidence"), "searched": bool(g.get("run_id")),
                          "summary": (g.get("icp") or {}).get("summary"),
                          "criteria": [{k: c.get(k) for k in ("label", "weight", "required", "basis")}
                                       for c in (g.get("icp") or {}).get("criteria") or []],
                          "offering_terms": (g.get("icp") or {}).get("offering_terms"),
                          "offering_terms_dropped": g["target"].get("offering_terms_dropped"),
                          "workflow_technologies": (g.get("icp") or {}).get("workflow_technologies")}
                         for g in session.get("segments") or []]
        r["companies"] = [{"name": d["name"], "domain": d["domain"], "fit": d["fit"], "score": d["score"],
                           "membership": d["membership"]["status"]} for d in r.get("detail") or []]
        r["verification"] = {
            "answers_verified": sum(1 for d in r.get("detail") or [] for b in d["breakdown"]
                                    if b.get("quote") and b["status"] in ("confirmed", "rejected")),
            "answers_discarded": sum(1 for d in r.get("detail") or [] for b in d["breakdown"]
                                     if (b.get("note") or "").startswith("AI answer discarded"))}
    except Exception:
        r["summary_error"] = traceback.format_exc()[-1500:]
    return r


def main():
    by_key = {s["key"]: s for s in SELLERS}
    results, spent = [], 0.0
    for i, k in enumerate(args.sellers):
        after = len(args.sellers) - i - 1
        iteration_left = ITERATION_BUDGET - sum(e["cost_usd"] for e in ledger())
        left = min(args.budget - spent, iteration_left)
        cap = round(min(args.turn_cap, left - SAFETY - args.reserve * after), 4)
        if cap < MIN_CAP:
            print(f"SKIP {k}: cap would be ${cap:.3f} (experiment ${spent:.4f}, iteration left ${iteration_left:.4f})",
                  flush=True)
            continue
        config.AGENT_MAX_TURN_USD = cap
        seller = by_key[k]
        with tempfile.TemporaryDirectory() as tmp:
            r = turn(seller, args.message.format(domain=seller["domain"]) if args.message else seller["domain"], tmp)
        r.update(exp=args.exp, label=args.label, agent_model=args.agent_model, tool_model=args.tool_model,
                 turn_cap_usd=cap, index=i)
        spent += r["cost_usd"]
        results.append(r)
        Path(args.out).write_text(json.dumps(results, indent=1, ensure_ascii=False, default=str))
        LEDGER.write_text(json.dumps(ledger() + [{"exp": args.exp, "label": args.label, "seller": r["seller"],
                                                  "cost_usd": r["cost_usd"], "seconds": r["seconds"],
                                                  "error": r["error"], "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}],
                                     indent=1))
        print(f"{args.exp}/{args.label} {r['seller']:10} cap ${cap:.3f} cost ${r['cost_usd']:.4f} exp ${spent:.4f} "
              f"{r['seconds']}s companies {len(r.get('detail') or [])} error={r['error']}"
              f"{' DETAIL_ERR' if 'detail_error' in r else ''}{' SUMMARY_ERR' if 'summary_error' in r else ''}",
              flush=True)
    print(f"TOTAL {args.exp}/{args.label} ${spent:.4f} over {len(results)} turns; iteration spent "
          f"${sum(e['cost_usd'] for e in ledger()):.4f}", flush=True)


main()
