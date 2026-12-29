"""Offline replay of the Q2 qualification rules on the labelled iteration E companies. No model calls.

    cd backend && .venv/bin/python -m evals.qualification_replay [--inputs stand_in|generated] [--json]

Each record in evals/data/iteration_e/records.json holds one labelled company's recorded research
(membership, per-criterion answers, explanation) from a live run, and the technology its homepage
showed. The replay rebuilds the segment's criteria (exact for #26-era runs, which saved them;
reconstructed from the breakdown and explanation for iteration E runs), then scores each company:

  main            the rules before Q2 (prospect/scoring.py at BASELINE, main before #33, read with git), on the answers as
                  recorded: checks the reconstruction (fidelity: replayed fit = recorded fit);
  q2 upper        the Q2 rules, the recorded negative verdicts kept (as if the model named the other kind
                  and graded every rejection direct): the most the new verification could keep;
  q2 lower        the Q2 rules, every recorded "outside" without the other kind read as unclear and
                  every rejection set aside (as if the model graded none direct).
The live check measures where the model actually falls between the bounds.

Seller-derived inputs (offering terms, workflow technology categories) come from
seller_inputs.json: "stand_in" (hand-written, provisional) or "generated" (what the agent wrote in the
live check). Terms are grounded on each seller's recorded profile, as set_target grounds them.

Reported per split (dev: the cases read to find the root causes and a hash sample; heldout: the
rest, by domain) and per seller: buyer precision at High and at High/Medium, recall within evaluated
candidates, competitor and adjacent leakage, Needs review rate, qualified buyers; and the competitor
check's false positives and false negatives, separately. #26-era records carry no workflow evidence
(those runs didn't ask), so they are replayed without the workflow requirement, for the membership,
rejection, identity and competitor rules only.
"""

import argparse
import json
import re
import subprocess
import types
from collections import Counter, defaultdict
from pathlib import Path

from prospect import qualification
from prospect import scoring as q2_scoring
from prospect.icp import ICP, Criterion

DATA = Path(__file__).parent / "data" / "iteration_e"
QUALIFIED = ("High", "Medium")
_STOPS = (" Contradicted:", " Set aside", " No evidence yet:", " It sells", " How it could", " The seller's site",
          " Implied only", " Confirmed:", " Need ", " Required criteria", " Its site loads", " It is another kind")


def load():
    records = json.loads((DATA / "records.json").read_text())["records"]
    inputs = json.loads((DATA / "seller_inputs.json").read_text())
    return records, inputs


# main as it was before Q2 (#33) merged: the merge of #32. A fixed commit, not origin/main, which moves on.
BASELINE = "a5d9f76b30bf3074daf0e459087c7bcb3123650a"


def main_scorer():
    """prospect/scoring.py before Q2 (at BASELINE), or None without git."""
    try:
        src = subprocess.run(["git", "show", f"{BASELINE}:backend/prospect/scoring.py"], capture_output=True,
                             text=True, check=True, cwd=Path(__file__).parent).stdout
    except Exception:
        return None
    module = types.ModuleType("scoring_main")
    exec(compile(src, "scoring_main.py", "exec"), module.__dict__)
    return module


def _section(text, start):
    at = text.find(start)
    if at < 0:
        return ""
    rest = text[at + len(start):]
    ends = [rest.find(s) for s in _STOPS if rest.find(s) >= 0]
    return rest[:min(ends)] if ends else rest


def _head(text):
    at = text.find(" Score ")
    return text[:at] if at >= 0 else text


def reconstruct(rec):
    """(criteria [Criterion], answers {id: answer}) as the run had them, as near as the record allows."""
    exp = rec["explanation"]
    implied = _section(exp, "Implied only (half points, none if required): ")
    required_ok = _section(exp, "Required criteria confirmed directly: ")
    head = _head(exp)
    if rec["breakdown"] is None:  # a #26-era run: exact criteria; the evidence from the explanation
        crit = rec["segment"]["criteria"] or []
        confirmed = _section(exp, "Confirmed: ")
        contradicted = _section(exp, "Contradicted: ") + (head if "contradicts required" in head else "")
        rows = []
        for c in crit:
            label = c["label"]
            kind = ("indirect" if label in implied else "direct" if label in confirmed else
                    "contradicts" if label in contradicted else "missing")
            rows.append({"label": label, "weight": c["weight"], "required": c["required"], "basis": c["basis"],
                         "kind": kind, "quote": "q" if kind != "missing" else None})
    else:
        bd = rec["breakdown"]
        rows = []
        for b in bd:
            kind = {"confirmed": "indirect" if b["label"] in implied else "direct", "rejected": "contradicts"}.get(
                b["status"], "missing")
            rows.append({"label": b["label"], "points": b["points"], "kind": kind, "quote": b.get("quote")})
        known = "Required criteria confirmed directly" in exp
        head_req = head.split("required", 1)[1] if "required" in head else ""
        for r in rows:
            r["required"] = (r["label"] in required_ok) if known else (r["label"] in head_req)
        if not known and not any(r["required"] for r in rows):
            # The head was replaced by a gate (outside, competitor) and no required criterion was confirmed
            # directly: some required one wasn't. Every criterion not confirmed directly is marked required.
            for r in rows:
                r["required"] = r["kind"] != "direct"
        m = re.search(r"up to (\d+) more points", exp)
        missing_total = int(m.group(1)) if m else 0
        for r in rows:
            if r["kind"] == "direct":
                r["weight"] = r["points"]
            elif r["kind"] == "indirect" and r["points"]:
                r["weight"], r["required"] = 2 * r["points"], False
        known_w = sum(r.get("weight", 0) for r in rows)
        miss = [r for r in rows if r["kind"] == "missing"]
        other = [r for r in rows if "weight" not in r and r["kind"] != "missing"]
        _share(miss, missing_total)
        _share(other, max(0, 100 - known_w - missing_total))
        if not other and miss:  # make the total 100: the missing ones take what is left
            _share(miss, max(0, 100 - known_w))
        need = re.search(r"Need (\d+) of (\d+) points", exp)
        _basis(rows, int(need.group(1)), int(need.group(2))) if need else None
    criteria, answers = [], {}
    for i, r in enumerate(rows):
        cid = f"c{i}"
        criteria.append(Criterion(id=cid, label=r["label"], description=r["label"], weight=max(0, r.get("weight", 0)),
                                  required=bool(r.get("required")), basis=r.get("basis")))
        status = {"direct": "confirmed", "indirect": "confirmed", "contradicts": "rejected"}.get(r["kind"], "unknown")
        answers[cid] = {"status": status, "quote": r.get("quote") or ("q" if status != "unknown" else None),
                        "source_url": None, "note": None,
                        "strength": "direct" if r["kind"] == "direct" else "indirect" if r["kind"] == "indirect" else None}
    return criteria, answers


def _share(rows, total):
    if not rows:
        return
    each, extra = divmod(total, len(rows))
    for i, r in enumerate(rows):
        r["weight"] = each + (1 if i < extra else 0)


def _basis(rows, need_points, need_weight):
    """Mark as need the criteria whose weights add up to the explanation's need weight and points."""
    n = len(rows)
    for mask in range(1, 1 << n):
        chosen = [rows[i] for i in range(n) if mask >> i & 1]
        pts = sum(r.get("points", r["weight"] if r["kind"] == "direct" else 0) for r in chosen)
        if sum(r["weight"] for r in chosen) == need_weight and pts == need_points:
            for r in rows:
                r["basis"] = "need" if r in chosen else "fit"
            return


def company(rec, answers, mode, inputs_for):
    membership = dict(rec["membership"] or {})
    if rec["source"] == "E" and "workflow_quote" not in membership and "How it could benefit" in rec["explanation"]:
        # E1's harness didn't keep the workflow quote; the benefit sentence is written only with one.
        membership["workflow_quote"] = "(a workflow passage, verified in the run; its text wasn't kept)"
    answers = {k: dict(v) for k, v in answers.items()}
    if mode == "q2_lower":
        if membership.get("status") == "outside" and not membership.get("other_kind"):
            membership["status"] = "unclear"  # verify_segment: the other kind wasn't named
        for a in answers.values():
            if a["status"] == "rejected":  # verify_research: not graded direct, set aside
                a.update(status="unknown", set_aside={"quote": a["quote"], "reason": "doesn't contradict it"})
    elif mode == "q2_upper":
        if membership.get("status") == "outside":
            membership.setdefault("other_kind", "another kind of organisation")
        for a in answers.values():
            if a["status"] == "rejected":
                a["strength"] = "direct"
    out = {"status": "done", "name": rec["name"], "answers": answers, "membership": membership or None}
    if mode != "main":
        out.update(technology=rec.get("technology") or [], technology_checked=rec.get("technology_checked"))
    return out


def icp_for(rec, criteria, mode, inputs_for):
    ic = ICP(summary=rec["segment"]["summary"] or "the segment", criteria=criteria)
    if rec["source"] == "E":
        ic.workflow = rec["segment"]["workflow"] or "the segment's workflow"
        ic.seller_offering = "the seller's offering"
    if mode != "main":
        terms, tech = inputs_for(rec["seller"])
        ic.offering_terms, ic.workflow_technologies = terms, tech
    return ic


def replay(records, inputs, which="stand_in"):
    main = main_scorer()
    texts = inputs["profile_text"]
    chosen = inputs.get(which) or {}

    def inputs_for(seller):
        spec = chosen.get(seller) or {}
        kept, _ = qualification.ground_terms(spec.get("offering_terms"), texts.get(seller, ""))
        from prospect.technology import known
        return kept, known(spec.get("workflow_technologies"))

    rows = []
    for rec in records:
        criteria, answers = reconstruct(rec)
        row = {k: rec[k] for k in ("seller", "domain", "class", "split", "source", "recorded_fit")}
        for mode in ("main", "q2_upper", "q2_lower"):
            ic = icp_for(rec, criteria, mode, inputs_for)
            scorer = main if mode == "main" and main else q2_scoring
            res = scorer.score_company(company(rec, answers, mode, inputs_for), ic)
            row[mode] = res["fit"]
            if mode != "main":
                row[f"{mode}_role"] = res["qualification"]["role"]["answer"]
            if mode == "q2_lower":
                q = res["qualification"]
                row["why_not"] = {
                    "required_not_direct": [r["label"] for r in q["criteria"]["required"] if r["level"] != "direct"],
                    "score": res["score"], "workflow": q["workflow"]["level"],
                    "technology": q["workflow"]["technology"], "role": q["role"]["answer"]}
        rows.append(row)
    return rows


def metrics(rows, mode):
    hm = [r for r in rows if r[mode] in QUALIFIED]
    high = [r for r in rows if r[mode] == "High"]
    buyers = [r for r in rows if r["class"] == "B"]
    q = sum(r["class"] == "B" for r in hm)
    f = lambda a, b: f"{a}/{b}"  # noqa: E731
    return {"companies": len(rows), "precision_high": f(sum(r["class"] == "B" for r in high), len(high)),
            "precision_qualified": f(q, len(hm)), "recall": f(q, len(buyers)),
            "competitors_at_hm": f(sum(r["class"] == "C" for r in hm), len(hm)),
            "adjacent_at_hm": f(sum(r["class"] == "A" for r in hm), len(hm)),
            "needs_review": f(sum(r[mode] == "Needs review" for r in rows), len(rows)), "qualified_buyers": q}


def competitor_check(rows, mode):
    """The competitor check against the classes: flagged = role competitor (Low); possible = sent to review."""
    role = f"{mode}_role"
    flagged = [r for r in rows if r[role] == "competitor"]
    comps = [r for r in rows if r["class"] == "C"]
    return {"competitors": len(comps),
            "caught": sum(r[role] == "competitor" for r in comps),
            "sent_to_review_as_possible": sum(r[role] == "possible_competitor" for r in comps),
            "false_negatives": sorted(r["domain"] for r in comps if r[role] != "competitor"),
            "false_positives": sorted(f"{r['domain']} ({r['class']})" for r in flagged if r["class"] != "C"),
            "buyers_flagged": sum(r["class"] == "B" for r in flagged)}


def report(rows):
    out = {}
    e = [r for r in rows if r["source"] == "E"]
    fid = [r for r in e if r["recorded_fit"] not in (None, "Failed")]
    out["fidelity_main_vs_recorded"] = f"{sum(r['main'] == r['recorded_fit'] for r in fid)}/{len(fid)}"
    out["fidelity_mismatches"] = [f"{r['seller']}: {r['domain']} recorded {r['recorded_fit']}, replayed {r['main']}"
                                  for r in fid if r["main"] != r["recorded_fit"]]
    for split in ("dev", "heldout", "all"):
        part = [r for r in e if split == "all" or r["split"] == split]
        out[split] = {mode: metrics(part, mode) for mode in ("recorded_fit", "main", "q2_upper", "q2_lower")}
        out[split]["by_seller_q2_lower"] = {s: metrics([r for r in part if r["seller"] == s], "q2_lower")
                                            for s in sorted({r["seller"] for r in part})}
        out[split]["by_seller_q2_upper"] = {s: metrics([r for r in part if r["seller"] == s], "q2_upper")
                                            for s in sorted({r["seller"] for r in part})}
    out["competitor_check_all_records"] = {split: competitor_check([r for r in rows if split == "all" or r["split"] == split],
                                                                   "q2_upper") for split in ("dev", "heldout", "all")}
    older = [r for r in rows if r["source"] != "E"]
    out["older_records_membership_rules"] = {mode: metrics(older, mode) for mode in ("recorded_fit", "q2_upper", "q2_lower")}
    out["lost_buyers_q2_lower"] = [{"seller": r["seller"], "domain": r["domain"], "fit": r["q2_lower"], **r["why_not"]}
                                   for r in e if r["class"] == "B" and r["q2_lower"] not in QUALIFIED]
    out["changed"] = Counter(f"{r['main']} -> {r['q2_lower']} ({r['class']})" for r in e if r["main"] != r["q2_lower"])
    return out


def main_cli():
    ap = argparse.ArgumentParser()
    ap.add_argument("--inputs", default="stand_in", choices=["stand_in", "generated"])
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--rows", action="store_true", help="print each company's fits")
    args = ap.parse_args()
    records, inputs = load()
    if args.inputs == "generated" and not inputs.get("generated"):
        raise SystemExit("No generated inputs yet: run the live check first")
    rows = replay(records, inputs, args.inputs)
    out = report(rows)
    if args.rows:
        for r in rows:
            print(json.dumps(r, ensure_ascii=False))
    print(json.dumps(out, indent=1, default=dict))
    return 0


if __name__ == "__main__":
    raise SystemExit(main_cli())
