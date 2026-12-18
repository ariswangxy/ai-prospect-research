"""Live evaluation of the research agent: real OpenAI calls, real websites, real cost.

    cd backend && .venv/bin/python -m evals.agent_evals [scenario ...] [--db PATH] [--model NAME]

Not part of the test suite (it spends money and the web changes). Each scenario is a list
of user messages sent to one conversation, through the same code path as /api/chat. For
every turn it prints the progress lines, the reply, the results table, the time taken and
the cost, then checks properties that should hold whatever the model decides:
the seller was researched from sources, no question was asked when a search was possible,
companies were found and scored with quoted evidence, one turn charged at most one search.
"""

import argparse
import functools
import json
import re
import sys
import time

print = functools.partial(print, flush=True)  # noqa: A001  (progress shows while it runs)

from openai import OpenAI

from prospect import config, state
from prospect.contacts import ContactResearcher
from prospect.policy import Policy
from prospect.research import Researcher, run_view
from prospect.research_agent import run_turn
from prospect.store import Store
from prospect.toolkit import ToolContext

SCENARIOS = {
    "stepfun": ["I work at StepFun. Find me potential customers."],
    "stepfun-cheaper": ["Find companies that need cheaper AI models for StepFun."],
    "augmentus": ["Find potential customers for Augmentus.tech."],
    "stripe": ["Who should I sell to if I work at Stripe?"],
    "shelters": ["Find Chicago animal shelters that need foster volunteers."],
    "voice": ["I sell AI voice agents. Find potential customers."],
    "two-turn": ["companies that need cheaper models", "StepFun"],
    "change-industry": ["I work at StepFun. Find me potential customers.",
                        "Try fintech companies instead."],
    "websites": ["I work at StepFun. Evaluate these as prospects: notion.so, canva.com, duolingo.com"],
    "contacts": ["I work at StepFun. Find me potential customers.",
                 "Find the CTO or head of AI at the high-fit ones."],
}


def table(view):
    return [(c.get("name") or c["domain"], c["domain"], c["status"], c.get("fit"), c.get("score"),
             sum(b["status"] == "confirmed" for b in c.get("breakdown", [])))
            for c in view["companies"]] if view else []


def checks(turn_no, scenario, session, reply, view, policy):
    """Properties every good turn has. Returns [(name, ok)]."""
    out = []
    is_question = reply.rstrip().endswith("?") and not view
    first_search = scenario in ("stepfun", "stepfun-cheaper", "augmentus", "stripe", "shelters", "voice",
                                "change-industry", "websites", "contacts") and turn_no == 0
    if first_search or (scenario == "two-turn" and turn_no == 1) or (scenario == "change-industry" and turn_no == 1):
        out.append(("acted without asking", not is_question))
        rows = table(view)
        done = [r for r in rows if r[2] == "done"]
        out.append(("companies researched", len(done) > 0))
        out.append(("evidence quoted", any(r[5] > 0 for r in done)))
        out.append(("one search charged", policy.charged == "search"))
    if any(name in " ".join(state.user_texts(session)).lower() for name in ("stepfun", "stripe", "augmentus")):
        seller = session.get("seller") or {}
        facts = seller.get("facts") or []
        out.append(("seller researched with sources", bool(facts)))
        if turn_no == 0:
            out.extend(seller_checks(scenario, seller))
    if scenario == "change-industry" and turn_no == 1:
        out.append(("new table for the new target", len(session["runs"]) > 1 and session["run_id"] != session["runs"][0]))
    if scenario == "websites":
        out.append(("user's websites researched",
                    {"notion.so", "canva.com", "duolingo.com"} <= {r[1] for r in table(view)}))
    if scenario == "contacts" and turn_no == 1:
        out.append(("contacts searched", bool((view or {}).get("contacts_job"))))
    return out


# What the seller's own pages show it offers (checked 2026-12): a profile should cover each.
SELLER_EVIDENCE = {
    "stepfun": {"model API": r"\bapi\b", "speech": r"speech|voice|audio|asr|tts",
                "multimodal": r"image|video|multimodal", "coding": r"cod(e|ing)",
                "devices or vehicles": r"device|iot|hardware|vehicle|cockpit|car"},
}


def seller_checks(scenario, seller):
    """A broad profile: several offerings, most facts quoted from pages, inferences apart."""
    facts = seller.get("facts") or []
    offerings = {f.get("offering") or f["text"] for f in facts if f.get("category") == "offering"}
    out = [("seller: 2+ offerings", len(offerings) >= 2),
           ("seller: half its facts quoted from its pages", sum(f["verified"] for f in facts) * 2 >= len(facts)),
           ("seller: business model known", any(f.get("category") == "business_model" for f in facts)),
           ("seller: opportunities marked inferred", all(o.get("inferred") for o in seller.get("opportunities", [])))]
    text = " ".join(f["text"] + " " + (f.get("offering") or "") for f in facts).lower()
    for label, pattern in SELLER_EVIDENCE.get(scenario.split("-")[0], {}).items():
        out.append((f"seller covers {label}", bool(re.search(pattern, text))))
    return out


def run(name, messages, store, model):
    session = state.new_session()
    print(f"\n{'=' * 100}\n{name}")
    results = []
    for i, message in enumerate(messages):
        policy = Policy(store, session, allowance=None)
        policy.begin()
        start = time.monotonic()
        stamp = lambda t: print(f"   {time.monotonic() - start:6.1f}s · {t}")  # noqa: E731
        ctx = ToolContext(store=store, session=session, policy=policy, client=OpenAI(),
                          researcher=Researcher(store), contacts=ContactResearcher(store), emit=stamp)
        error = None
        try:
            reply = run_turn(session, message, ctx, model=model)
        except Exception as exc:  # report and carry on with the next scenario
            reply, error = "", f"{type(exc).__name__}: {exc}"
        seconds = round(time.monotonic() - start, 1)
        state.save(store, session)
        run = store.get_run(session["run_id"]) if session.get("run_id") else None
        view = run_view(run, store) if run else None
        print(f"USER: {message}\nAGENT ({seconds}s, ${policy.usage.get('cost_usd', 0):.4f}, "
              f"{policy.counts['steps']} model calls, {policy.counts['web_searches']} agent searches, "
              f"charged {policy.charged}):\n{reply or error}")
        for t in ctx.trace:
            if "review" in t:
                print(f"   ↺ sent back: {t['review'][:90]}")
            else:
                note = t.get("refused") or t.get("error")
                print(f"   ⚙ {t['tool']}{' — ' + note[:90] if note else ''}")
        if session.get("seller"):
            s = session["seller"]
            print(f"SELLER: {s['company']} {s.get('website')} — {s.get('summary')}")
            for f in s["facts"]:
                print(f"   {'✓' if f['verified'] else '~'} [{f.get('category')}] {f['text']}  ({f['source_url']})")
            for o in s.get("opportunities", []):
                print(f"   ? (inferred) {o['application']} — {o['rationale']}")
        if session.get("target"):
            print(f"TARGET: {session['target']['segment']} | exclude: {session['target'].get('exclude')}")
            print("CRITERIA: " + ", ".join(f"{c['label']} {c['weight']}" for c in session["icp"]["criteria"]))
        for row in table(view):
            print(f"   {row[0][:40]:40} {row[1]:28} {row[2]:8} {str(row[3]):12} {row[4]}  ({row[5]} confirmed)")
        if view and view.get("contacts"):
            for c in view["contacts"][:8]:
                print(f"   👤 {c['name']} — {c['title']} @ {c['company']} [{c.get('email_status')}]")
        result = checks(i, name, session, reply, view, policy)
        for check, ok in result:
            print(f"   {'PASS' if ok else 'FAIL'}  {check}")
        results.append({"scenario": name, "turn": i, "seconds": seconds, "cost_usd": policy.usage.get("cost_usd", 0),
                        "model_calls": policy.counts["steps"], "agent_searches": policy.counts["web_searches"],
                        "companies": len(table(view)), "checks": result, "error": error})
    return results


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("scenarios", nargs="*", default=list(SCENARIOS))
    parser.add_argument("--db", default="/tmp/agent_evals.db")
    parser.add_argument("--model", default=config.AGENT_MODEL)
    parser.add_argument("--out", default=None, help="write results as JSON here")
    args = parser.parse_args()
    store = Store(args.db)
    print(f"model {args.model}")
    results = []
    for name in args.scenarios:
        results += run(name, SCENARIOS[name], store, args.model)
    print(f"\n{'=' * 100}\nSUMMARY ({args.model})")
    for r in results:
        failed = [c for c, ok in r["checks"] if not ok]
        print(f"  {r['scenario']:16} turn {r['turn']}  {r['seconds']:6.1f}s  ${r['cost_usd']:.4f}  "
              f"{r['model_calls']:2} calls  {r['companies']} companies  "
              f"{'ERROR ' + r['error'] if r['error'] else ('FAIL: ' + ', '.join(failed)) if failed else 'ok'}")
    print(f"  total ${sum(r['cost_usd'] for r in results):.4f}, "
          f"{sum(r['seconds'] for r in results):.0f}s")
    if args.out:
        with open(args.out, "w") as f:
            json.dump(results, f, indent=1)
    return 0 if all(ok for r in results for _, ok in r["checks"]) else 1


if __name__ == "__main__":
    sys.exit(main())
