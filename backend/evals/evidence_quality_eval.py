"""Evidence quality (D-027): does each verified quote establish its criterion? Offline, no paid calls.

    cd backend && .venv/bin/python -m evals.evidence_quality_eval            # accuracy, dev and held-out
    cd backend && .venv/bin/python -m evals.evidence_quality_eval --cases    # every case, before and after
    cd backend && .venv/bin/python -m evals.evidence_quality_eval --fits     # buyer metrics on the 122 records

Labels: evals/data/evidence_quality/labelled_cases.json (224 confirmed answers from the Q2 records and the
Phase 1c second look, labelled before any rule was written; the rubric is in the file). Rules were tuned on
the dev split only; held-out is reported apart.

- Direct accuracy: of the answers graded direct, the share whose label is direct.
- Direct recall: of the answers labelled direct, the share still graded direct (valid evidence kept).
- Kept as evidence: graded direct or indirect.
"""

import argparse
import json
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

from prospect import attribution

DATA = Path(__file__).resolve().parent / "data" / "evidence_quality" / "labelled_cases.json"
REGRESSION = {  # the six misreads found in the Phase 1c report, by domain and criterion
    ("trackstreet.com", "Use of AI or automation in marketing"), ("beamery.com", "Use of AI in marketing"),
    ("coframe.com", "Multi-channel campaign management"), ("hubspot.com", "B2B marketing focus"),
    ("tendedbar.com", "High-traffic venue"), ("yokaiexpress.com", "Hospitality or venue operation")}


def load():
    return json.loads(DATA.read_text())["cases"]


def after(case):
    """The strength the case keeps once attribution is applied: direct, indirect or None (unknown)."""
    crit = SimpleNamespace(label=case["criterion"], description=case.get("description") or "")
    strength, note, attr = attribution.judge({"quote": case["quote"], "source_url": case["source_url"],
                                              "strength": case["graded"]}, crit, case.get("name") or "",
                                             case["domain"])
    return strength, note, attr


def metrics(cases, graded):
    """graded: {case id: direct | indirect | None}."""
    direct = [c for c in cases if graded[c["id"]] == "direct"]
    kept = [c for c in cases if graded[c["id"]] in ("direct", "indirect")]
    labelled_direct = [c for c in cases if c["label"]["establishes"] == "direct"]
    ok = sum(c["label"]["establishes"] == "direct" for c in direct)
    return {
        "cases": len(cases),
        "graded_direct": len(direct),
        "direct_correct": ok,
        "direct_accuracy": round(ok / len(direct), 3) if direct else None,
        "direct_recall": round(sum(graded[c["id"]] == "direct" for c in labelled_direct) / len(labelled_direct), 3)
        if labelled_direct else None,
        "labelled_direct": len(labelled_direct),
        "kept_as_evidence": len(kept),
        "kept_but_labelled_no": sum(c["label"]["establishes"] == "no" for c in kept),
        "wrong_direct_by_statement": dict(Counter(c["label"]["statement"] for c in direct
                                                  if c["label"]["establishes"] != "direct")),
    }


def report(cases=None):
    cases = cases if cases is not None else load()
    before = {c["id"]: c["graded"] for c in cases}
    now = {c["id"]: after(c)[0] for c in cases}
    out = {}
    for name, part in (("dev", [c for c in cases if c["split"] == "dev"]),
                       ("heldout", [c for c in cases if c["split"] == "heldout"]),
                       ("current_prompt", [c for c in cases if c["origin"] != "q2_record"]),
                       ("all", cases)):
        out[name] = {"before": metrics(part, before), "after": metrics(part, now)}
    out["regression_cases"] = [{"domain": c["domain"], "criterion": c["criterion"], "before": c["graded"],
                                "after": now[c["id"]], "label": c["label"]["establishes"]}
                               for c in cases if (c["domain"], c["criterion"]) in REGRESSION]
    keep = ("nooks.ai", "disneyworld.disney.go.com", "taogroup.com")
    out["preserve_cases"] = [{"domain": c["domain"], "criterion": c["criterion"], "quote": c["quote"][:90],
                              "before": c["graded"], "after": now[c["id"]], "label": c["label"]["establishes"]}
                             for c in cases if c["domain"] in keep]
    return out


def attributed(answers, criteria, name, domain):
    """The answers once attribution is applied: what doesn't establish its criterion becomes unknown (set
    aside, never negative), what only supports it becomes indirect. As enrichment.verify_research does live."""
    out = {}
    by_id = {c.id: c for c in criteria}
    for cid, a in answers.items():
        a = dict(a)
        if a.get("status") == "confirmed" and a.get("quote") and cid in by_id:
            strength, note, attr = attribution.judge(a, by_id[cid], name or "", domain)
            a["attribution"] = attr
            if strength is None:
                a = {**a, "status": "unknown", "strength": None, "note": note,
                     "set_aside": {"quote": a["quote"], "source_url": a.get("source_url"), "reason": note}}
            elif strength != a.get("strength"):
                a.update(strength=strength, strength_note=note)
        out[cid] = a
    return out


def fit_rows():
    """{population: [{"seller", "domain", "class", "split", "before", "after", ...}]}: each company's fit
    before and after attribution, on (1) the 122 records with website and board facts and (2) the 32
    Phase 1c companies with every source and the second look's answers. No model call."""
    from evals import connectors_eval as ce
    from evals import qualification_replay as replay
    records, inputs = replay.load()
    inputs_for = ce._inputs_for(inputs)
    snap = json.loads(ce.BOARDS.read_text())
    by_id = {o["id"]: o for o in snap["observations"]}
    per = {c["domain"]: c for c in snap["companies"]}
    run = json.loads(ce.RESULT.read_text())
    run_obs = run["observations"]
    second = {(c["seller"], c["domain"]): c for c in run["companies"] if not c.get("live")}
    pops = {"records_122": [], "phase_1c_32": []}
    for rec in records:
        if rec["source"] != "E":
            continue
        criteria, answers = replay.reconstruct(rec)
        urls = {b["label"]: b.get("source_url") for b in rec.get("breakdown") or []}
        for c in criteria:
            if answers.get(c.id, {}).get("quote") and not answers[c.id].get("source_url"):
                answers[c.id]["source_url"] = urls.get(c.label)
        c = per.get(rec["domain"]) or {}
        facts = [{**by_id[i], "stale": False} for i in c.get("observation_ids") or [] if i in by_id]
        populations = [("records_122", answers, facts)]
        row2 = second.get((rec["seller"], rec["domain"]))
        if row2:
            looked = dict(answers)
            for cid in (row2.get("follow_up") or {}).get("resolved") or []:
                looked[cid] = (row2.get("answers_after") or {}).get(cid) or looked.get(cid)
            facts2 = [{**run_obs[i], "stale": False} for i in row2.get("observation_ids") or [] if i in run_obs]
            populations.append(("phase_1c_32", looked, facts2))
        for pop, ans, obs in populations:
            row = {k: rec[k] for k in ("seller", "domain", "class", "split")}
            before, _ = ce._fit(rec, ans, obs, inputs_for)
            after_, _ = ce._fit(rec, attributed(ans, criteria, rec.get("name"), rec["domain"]), obs, inputs_for)
            row["before"], row["after"] = before["fit"], after_["fit"]
            row["evidence_before"] = sum(b["evidence"] != "missing" for b in before["breakdown"])
            row["evidence_after"] = sum(b["evidence"] != "missing" for b in after_["breakdown"])
            row["direct_before"] = sum(b["evidence"] == "direct" for b in before["breakdown"])
            row["direct_after"] = sum(b["evidence"] == "direct" for b in after_["breakdown"])
            pops[pop].append(row)
    return pops


def fits():
    """Buyer metrics, before and after attribution, on the fit_rows() populations. No model call."""
    from evals import company_facts_eval as cfe
    pops = fit_rows()
    out = {}
    for pop, rows in pops.items():
        g = {}
        for split in ("dev", "heldout", "all"):
            part = [r for r in rows if split == "all" or r["split"] == split]
            g[split] = {"before": cfe._metrics(part, "before"), "after": cfe._metrics(part, "after"),
                        "criteria_with_evidence": (sum(r["evidence_before"] for r in part),
                                                   sum(r["evidence_after"] for r in part)),
                        "direct_criteria": (sum(r["direct_before"] for r in part), sum(r["direct_after"] for r in part))}
        g["changed"] = [f"{r['domain']} ({r['seller']}, {r['class']}): {r['before']} -> {r['after']}" for r in rows
                        if r["before"] != r["after"]]
        out[pop] = g
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cases", action="store_true")
    ap.add_argument("--split", default=None)
    ap.add_argument("--fits", action="store_true")
    args = ap.parse_args()
    if args.fits:
        print(json.dumps(fits(), indent=1))
        return
    cases = load()
    if args.cases:
        for c in cases:
            if args.split and c["split"] != args.split:
                continue
            s, note, attr = after(c)
            flag = "" if (s == "direct") == (c["label"]["establishes"] == "direct") else "  <-- "
            print(f"{c['split'][:1]} {c['graded'][:1]}->{(s or '-')[:1]} label={c['label']['establishes'][:1]}"
                  f"/{c['label']['statement']:5} got={attr['statement']:12} {attr['criterion_about']:10} "
                  f"{c['domain'][:22]:22} {c['criterion'][:28]:28} {c['quote'][:80]!r}{flag}")
        return
    print(json.dumps(report(cases), indent=1))


if __name__ == "__main__":
    main()
