"""Offering-term wording experiment (D-021): does the proposed description of set_target's
offering_terms make the agent write words competitors use, without flagging buyers?

    cd backend && .venv/bin/python -m evals.offering_terms_experiment generate --out terms.json  # paid
    cd backend && .venv/bin/python -m evals.offering_terms_experiment score terms.json             # free

generate: one small call per seller, variant and sample to the agent model with only the seller's
saved profile and a tool holding the segment and its offering terms (the description under test,
nothing else differs). A hard cap (--cap, USD) stops before a call that could pass it.
score: grounds the terms in code, then runs the replay's competitor check on the iteration E records
(all 212 records: caught, false negatives, false positives, dev and held-out apart) and, on the 122
iteration E records, the precision at High/Medium.
"""

import argparse
import json
import sys
from pathlib import Path

from evals import qualification_replay as replay
from prospect import qualification, toolkit
from prospect.pricing import usage_of

SELLERS = ("Different", "Artly AI", "Instawork")
VARIANTS = {"before": toolkit.OFFERING_TERMS_DESCRIPTION_BEFORE, "proposed": toolkit.OFFERING_TERMS_DESCRIPTION}
MODEL = "gpt-5.4-mini"  # the agent's default (D-014), whatever AGENT_MODEL is set to locally
WORST_CALL_USD = 0.006   # the most one call can cost here (about 2k input, 800 output tokens), reserved first


def tool(description):
    return {"type": "function", "name": "set_target", "strict": True,
            "description": "Set the seller's first customer segment and the terms that find its competitors.",
            "parameters": {"type": "object", "additionalProperties": False, "required": ["segment", "offering_terms"],
                           "properties": {"segment": toolkit._SEGMENT["segment"],
                                          "offering_terms": {"type": "array", "items": {"type": "string"},
                                                             "description": description}}}}


def generate(out, samples, cap):
    from openai import OpenAI
    client = OpenAI()
    _, inputs = replay.load()
    spent, results = 0.0, []
    for sample in range(samples):
        for seller in SELLERS:
            for variant, description in VARIANTS.items():
                if spent + WORST_CALL_USD > cap:
                    print(f"stopped: ${spent:.4f} spent, the next call could pass the ${cap} cap", file=sys.stderr)
                    Path(out).write_text(json.dumps({"spent_usd": spent, "results": results}, indent=1))
                    return
                r = client.responses.create(
                    model=MODEL, tools=[tool(description)], tool_choice="required", max_output_tokens=800,
                    reasoning={"effort": "low"},
                    instructions="You choose the seller's first customer segment from its saved profile. Call set_target.",
                    input=f"The seller's saved profile:\n{inputs['profile_text'][seller]}")
                usage = usage_of(r, model=MODEL)
                spent += usage["cost_usd"]
                call = next(o for o in r.output if getattr(o, "type", "") == "function_call")
                args = json.loads(call.arguments)
                results.append({"seller": seller, "variant": variant, "sample": sample, "segment": args["segment"],
                                "offering_terms": args["offering_terms"], "cost_usd": usage["cost_usd"]})
                print(f"{seller:10} {variant:8} ${usage['cost_usd']:.4f} {args['offering_terms']}", file=sys.stderr)
    Path(out).write_text(json.dumps({"spent_usd": round(spent, 6), "model": MODEL, "results": results}, indent=1))


def score(path):
    data = json.loads(Path(path).read_text())
    records, inputs = replay.load()
    texts = inputs["profile_text"]
    out = {"spent_usd": data["spent_usd"], "variants": {}}
    for variant in VARIANTS:
        samples = sorted({r["sample"] for r in data["results"] if r["variant"] == variant})
        per_sample = []
        for sample in samples:
            chosen, grounding = {}, {}
            for r in data["results"]:
                if r["variant"] == variant and r["sample"] == sample:
                    kept, dropped = qualification.ground_terms(r["offering_terms"], texts[r["seller"]])
                    grounding[r["seller"]] = {"kept": kept, "dropped": dropped}
                    # the technology categories are the live check's: only the terms are under test
                    chosen[r["seller"]] = {"offering_terms": r["offering_terms"],
                                           "workflow_technologies": inputs["generated"][r["seller"]]["workflow_technologies"]}
            rows = replay.replay(records, {**inputs, "trial": chosen}, "trial")
            e = [x for x in rows if x["source"] == "E"]
            check = {split: _check(replay.competitor_check([x for x in rows if split == "all" or x["split"] == split],
                                                          "q2_lower"))
                     for split in ("dev", "heldout", "all")}
            m = replay.metrics(e, "q2_lower")
            per_sample.append({"sample": sample, "grounding": grounding, "competitors": check,
                               "precision_qualified": m["precision_qualified"], "competitors_at_hm": m["competitors_at_hm"],
                               "recall": m["recall"]})
        out["variants"][variant] = per_sample
    print(json.dumps(out, indent=1))


def _check(c):
    return {"competitors": c["competitors"], "caught": c["caught"], "possible": c["sent_to_review_as_possible"],
            "false_negatives": len(c["false_negatives"]), "false_positives": c["false_positives"],
            "buyers_flagged": c["buyers_flagged"]}


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("generate")
    g.add_argument("--out", required=True)
    g.add_argument("--samples", type=int, default=2)
    g.add_argument("--cap", type=float, default=0.05)
    s = sub.add_parser("score")
    s.add_argument("path")
    args = ap.parse_args()
    generate(args.out, args.samples, args.cap) if args.cmd == "generate" else score(args.path)


if __name__ == "__main__":
    main()
