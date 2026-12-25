"""Live seller-research evaluation: real OpenAI calls, real websites, real cost.

    cd backend && .venv/bin/python -m evals.seller_live_eval --yes-spend [--runs 2] [--budget 4] [--out FILE]

Not part of the test suite. For each of the five sellers in evals/seller_fixtures.py it sends the
seller's bare domain as a new conversation's first message (the way the Different.ai case was
typed) through the same code path as /api/chat, once per run, each run in a fresh database, so no
cached seller profile or research is reused. Written to run on both versions: run it from this
branch and from a checkout of main, with the same arguments.

It records, per turn: the seller profile (facts, and on versions that have them, customers by
relationship), which of the organisations the seller's site names reached the profile, the
segments and the one searched, the companies found with their fit (and, where judged, their
segment membership and how the seller's site names them), confirmed customers left out of
discovery, the reply, cost, model calls, web searches and seconds. Grading what the segments and
prospects mean is left to a reader: the output keeps everything needed.

It stops before the next turn could take the total past --budget (each turn is capped at
AGENT_MAX_TURN_USD by the policy, plus a margin).
"""

import argparse
import json
import sys
import tempfile
import time
from pathlib import Path

from openai import OpenAI

from evals.seller_fixtures import SELLERS
from prospect import config, state
from prospect.contacts import ContactResearcher
from prospect.policy import Policy
from prospect.research import Researcher, run_view
from prospect.research_agent import run_turn
from prospect.store import Store
from prospect.toolkit import ToolContext

MARGIN_USD = 0.05  # over the per-turn cap: tools' own calls are counted by the same policy


def known_names(seller, session):
    """Which organisations the seller's site names (fixture truth, taken from its public pages)
    reached the profile, and how it records them."""
    profile = session.get("seller") or {}
    records = {c["name"].lower(): c["relationship"] for c in profile.get("customers") or []}
    text = " ".join(f["text"] + " " + (f.get("quote") or "") for f in profile.get("facts") or []).lower()
    out = {}
    for name, truth in seller["truth"]["customers"].items():
        got = next((r for n, r in records.items() if name.lower() in n or n in name.lower()), None)
        out[name] = {"truth": truth, "recorded": got or ("in facts" if name.lower() in text else None)}
    return out


def turn(seller, model, tmp):
    store = Store(Path(tmp) / f"{seller['key']}.db")
    session = state.new_session()
    policy = Policy(store, session, allowance=None)
    policy.begin()
    lines, start = [], time.monotonic()
    ctx = ToolContext(store=store, session=session, policy=policy, client=OpenAI(), researcher=Researcher(store),
                      contacts=ContactResearcher(store),
                      emit=lambda t: lines.append(f"{time.monotonic() - start:6.1f}s {t}"))
    error = None
    try:
        reply = run_turn(session, seller["domain"], ctx, model=model)
    except Exception as exc:
        reply, error = "", f"{type(exc).__name__}: {exc}"
    seconds = round(time.monotonic() - start, 1)
    run = store.get_run(session["run_id"]) if session.get("run_id") else None
    view = run_view(run, store) if run else None
    discovery = (view or {}).get("discovery") or {}
    profile = session.get("seller") or {}
    log = (session.get("turn_logs") or [{}])[-1]
    return {
        "seller": seller["company"], "message": seller["domain"], "error": error, "reply": reply,
        "seconds": seconds,
        # Every model call of the turn, the tools' own included (the turn log), or the policy's count.
        "cost_usd": round(max(policy.usage.get("cost_usd", 0), log.get("cost_usd") or 0), 4),
        "model_calls": policy.counts["steps"], "agent_searches": policy.counts["web_searches"],
        "milestones": log.get("milestones"), "progress": lines,
        "tools": [{k: t[k] for k in ("tool", "refused", "error") if k in t} for t in ctx.trace if "tool" in t],
        "profile": {"company": profile.get("company"), "website": profile.get("website"),
                    "summary": profile.get("summary"),
                    "facts": [{"category": f.get("category"), "text": f["text"], "verified": f["verified"]}
                              for f in profile.get("facts") or []],
                    "customers": [{k: c.get(k) for k in ("name", "relationship", "verified", "basis", "industry",
                                                         "use_case", "note")}
                                  for c in profile.get("customers") or []],
                    "opportunities": [o["application"] for o in profile.get("opportunities") or []]},
        "known_names": known_names(seller, session),
        "segments": [{"segment": g["target"]["segment"], "offering": g["target"].get("offering"),
                      "need": g["target"].get("need"), "why": g["target"].get("why"),
                      "evidence": g["target"].get("evidence"), "priority_reason": g["target"].get("priority_reason"),
                      "criteria": [f"{c['label']} ({c['weight']}{', required' if c.get('required') else ''}, "
                                   f"{c.get('basis')})" for c in g["icp"]["criteria"]],
                      "searched": bool(g.get("run_id"))}
                     for g in session.get("segments") or []],
        "companies": [{"name": c.get("name") or c["domain"], "domain": c["domain"], "fit": c.get("fit"),
                       "score": c.get("score"), "membership": (c.get("membership") or {}).get("status"),
                       "membership_quote": (c.get("membership") or {}).get("quote"),
                       "seller_relation": (c.get("seller_relation") or {}).get("relationship"),
                       "explanation": c.get("explanation")} for c in (view or {}).get("companies", [])],
        "left_out_as_customers": [e["name"] for e in discovery.get("candidates") or []
                                  if (e.get("result") or "").startswith("Already a customer")],
    }


def show(r):
    print(f"\n{'=' * 90}\n{r['seller']} ({r['message']}): {r['seconds']}s, ${r['cost_usd']}, {r['model_calls']} model "
          f"calls, {r['agent_searches']} web searches{'  ERROR ' + r['error'] if r['error'] else ''}")
    p = r["profile"]
    print(f"PROFILE: {p['summary']}")
    print(f"  facts {len(p['facts'])} ({sum(f['verified'] for f in p['facts'])} verified)")
    by = {}
    for c in p["customers"]:
        by.setdefault(c["relationship"], []).append(c["name"])
    for rel, names in by.items():
        print(f"  {rel}: {', '.join(names)}")
    print("  known names: " + ", ".join(f"{n}={v['recorded'] or '—'} (truth {v['truth']})"
                                         for n, v in r["known_names"].items()))
    for i, g in enumerate(r["segments"]):
        print(f"SEGMENT {i + 1}{' (searched)' if g['searched'] else ''}: {g['segment']} | {g['offering']} | {g['need']}")
        print(f"  criteria: {'; '.join(g['criteria'])}")
        if g["priority_reason"]:
            print(f"  reason: {g['priority_reason']}")
    for c in r["companies"]:
        print(f"  {c['name'][:34]:34} {c['fit'] or '-':13} {str(c['score']):4} member={c['membership']} "
              f"relation={c['seller_relation']}")
    if r["left_out_as_customers"]:
        print(f"  left out as existing customers: {', '.join(r['left_out_as_customers'])}")
    print(f"REPLY: {r['reply']}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--yes-spend", action="store_true", help="required: this makes paid OpenAI calls")
    parser.add_argument("--runs", type=int, default=2)
    parser.add_argument("--budget", type=float, default=4.0, help="stop before the total could pass this (USD)")
    parser.add_argument("--model", default=config.AGENT_MODEL)
    parser.add_argument("--only", nargs="*", help="seller keys (different, stepfun, instawork, wealth, artly)")
    parser.add_argument("--out")
    args = parser.parse_args()
    sellers = [s for s in SELLERS if not args.only or s["key"] in args.only]
    worst = config.AGENT_MAX_TURN_USD + MARGIN_USD
    print(f"{len(sellers)} sellers x {args.runs} runs, model {args.model}, worst case ${worst:.2f} a turn, "
          f"budget ${args.budget:.2f}")
    if not args.yes_spend:
        print("Not run: pass --yes-spend to make the paid calls.")
        return 2
    results, total = [], 0.0
    plan = [(run_no, seller) for run_no in range(args.runs) for seller in sellers]
    for run_no, seller in plan:
        if total + worst > args.budget:
            print(f"\nStopped: ${total:.4f} spent, the next turn could pass the ${args.budget:.2f} budget.")
            break
        with tempfile.TemporaryDirectory() as tmp:
            r = turn(seller, args.model, tmp)
        r["run"] = run_no + 1
        total += r["cost_usd"]
        results.append(r)
        show(r)
        if args.out:
            Path(args.out).write_text(json.dumps(results, indent=1, ensure_ascii=False, default=str))
    print(f"\nTOTAL ${total:.4f} over {len(results)} turns, {sum(r['seconds'] for r in results):.0f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
