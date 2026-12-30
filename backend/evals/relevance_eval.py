"""Phase 2.4 evaluation: event relevance and account prioritization for the three sellers, offline.

  .venv/bin/python -m evals.relevance_eval sample     # the labelling sample: events only, no grades
  .venv/bin/python -m evals.relevance_eval sample2    # the second sample (labelled after tuning, before grading)
  .venv/bin/python -m evals.relevance_eval            # grades against the labels, prioritization, examples

On the 2.3 replay of the same 117-company cohort (evals/provider_signal_eval.py: boards, newsroom,
technology and recorded TheirStack records): every event in the window is graded for every seller
(Different, Instawork, Artly AI) with the lenses in data/phase_2/relevance_sellers.json, so the same
event is read three ways (the cross-seller test). Labels (data/phase_2/relevance_labels.json) cover a
fixed sample: every non-hiring event, every provider posting, and up to two role postings and one
leadership posting per function, each labelled for all three sellers. Accounts are prioritized per seller
on its own rows with the fit each company had after attribution (the 2.1 rows), never across sellers.
No model and no network.
"""

import json
import sys
import time
from collections import Counter
from pathlib import Path

from prospect.signals import assess, events, prioritize, relevance

DATA = Path(__file__).parent / "data" / "phase_2"
SELLERS = DATA / "relevance_sellers.json"
LABELS = DATA / "relevance_labels.json"
OUT = DATA / "relevance_2_4.json"
# The rules' first run on the first sample, before any change (2026-12-29), kept as measured.
FIRST_MEASUREMENT = {"labels": 171, "accuracy": 0.772,
                     "direct": {"precision": 0.421, "recall": 0.727}, "indirect": {"precision": 0.511, "recall": 0.852},
                     "irrelevant": {"precision": 0.944, "recall": 0.759}, "false_direct": 11, "missed_direct": 3,
                     "causes": ["'associate' read as a frontline title", "a board's department taken as the role's function "
                                "('Business Operations' for a deal desk)", "any frontline role counted for work that is one "
                                "service, not labor", "a new headquarters and a software market entry read as new sites",
                                "acquisitions with no sites read as on-site growth", "'Marketing Operations Manager' read as "
                                "both marketing and operations"]}
# The second sample's first run (labelled after the first round of fixes, before grading), kept as measured;
# one more fix followed (a role's function from its title's head phrase), so its later numbers are tuned too.
SECOND_FIRST_MEASUREMENT = {"labels": 102, "accuracy": 0.912, "direct": {"precision": 0.444, "recall": 0.8},
                            "indirect": {"precision": 0.714, "recall": 0.625}, "irrelevant": {"precision": 0.977,
                            "recall": 0.944}, "false_direct": 5, "missed_direct": 1,
                            "causes": ["'Growth' in a sales or engineering title read as marketing", "'People Operations' "
                                       "read as operations", "a title's trailing list of sectors read as a function"]}


def lenses():
    data = json.loads(SELLERS.read_text())["sellers"]
    return {name: relevance.lens(s["icp"], buyer_roles=s["buyer_roles"], seller=s["seller"]) for name, s in data.items()}


def build():
    from evals import provider_signal_eval
    store, now, rows, split, cohort, stage, stats, timings, ts_rows, ts_calls = provider_signal_eval.build()
    found = {d: events.for_company(store, d, since=now - 90 * 86400) for d in cohort}
    return store, now, rows, cohort, found


def sample(found):
    """The labelled sample: every non-hiring event, every provider posting, and per function up to two role
    postings and one leadership posting (sorted by id: fixed)."""
    out, per = [], Counter()
    for e in sorted((e for es in found.values() for e in es), key=lambda e: e["id"]):
        f = e["facts"] or {}
        if e["type"] != "hiring" or f.get("provider") == "theirstack":
            out.append(e)
            continue
        key = (f.get("function"), e["subtype"])
        if per[key] < (1 if e["subtype"] == "leadership_role" else 2):
            per[key] += 1
            out.append(e)
    return out


def sample2(found):
    """A second sample, labelled after the rules were tuned on the first and before they were run on it: per
    function, the third to fifth role postings and the second and third leadership postings (sorted by id),
    never in the first sample. Role postings only: the first sample already holds every other event."""
    first = {e["id"] for e in sample(found)}
    out, per = [], Counter()
    for e in sorted((e for es in found.values() for e in es), key=lambda e: e["id"]):
        f = e["facts"] or {}
        if e["type"] != "hiring" or f.get("provider") == "theirstack" or e["id"] in first:
            continue
        key = (f.get("function"), e["subtype"])
        per[key] += 1
        if (e["subtype"] == "leadership_role" and per[key] <= 2) or (e["subtype"] == "role_posted" and per[key] <= 3):
            out.append(e)
    return out


def _brief(e, quote=None):
    f = e["facts"] or {}
    return {"id": e["id"], "company": e["company_id"], "type": e["type"], "subtype": e["subtype"], "title": e["title"],
            "function": f.get("function"), "level": f.get("level"), "role": f.get("role"), "person": f.get("person"),
            "tool": f.get("tool"), "category": f.get("category"), "place": f.get("place"), "product": f.get("product"),
            "active": f.get("active"), "credibility": e["credibility"], "quote": (quote or "")[:160]}


def dump_sample(which=sample):
    store, now, rows, cohort, found = build()
    ev = which(found)
    evid = events.evidence_of(store, [e["id"] for e in ev])
    print(json.dumps([_brief(e, ((evid.get(e["id"]) or [{}])[0]).get("quote")) for e in ev], indent=1))


def run():
    started = time.perf_counter()
    store, now, rows, cohort, found = build()
    lz = lenses()
    all_events = [e for es in found.values() for e in es]
    evid = events.evidence_of(store, [e["id"] for e in all_events])
    graded = {}  # (seller, event_id) -> assessment
    t0 = time.perf_counter()
    for e in all_events:
        q = ((evid.get(e["id"]) or [{}])[0]).get("quote")
        for s, L in lz.items():
            a = relevance.assess(e, L, now, quote=q)
            a["timing"] = prioritize.timing(e, a, [r.get("source_url") for r in evid.get(e["id"]) or []], now)
            graded[(s, e["id"])] = a
    per_grade_ms = (time.perf_counter() - t0) * 1000 / max(1, len(graded))

    def score(labels):
        conf, wrong = Counter(), []
        for key, want in labels.items():
            s, eid = key.split("|", 1)
            a = graded.get((s, eid))
            if a is None:
                continue
            got = a["relevance"]
            conf[(want, got)] += 1
            if want != got:
                e = next(x for x in all_events if x["id"] == eid)
                wrong.append({"seller": s, "event": e["title"], "type": e["type"], "label": want, "rules": got,
                              "reasoning": a["reasoning"][:300]})
        n = sum(conf.values())

        def pr(grade):
            tp = conf[(grade, grade)]
            p = sum(v for (w, g), v in conf.items() if g == grade)
            r = sum(v for (w, g), v in conf.items() if w == grade)
            return {"precision": round(tp / p, 3) if p else None, "recall": round(tp / r, 3) if r else None,
                    "labelled": r, "graded": p}
        return {"labels": n, "accuracy": round(sum(v for (w, g), v in conf.items() if w == g) / n, 3) if n else None,
                "per_grade": {g: pr(g) for g in relevance.GRADES},
                "confusion": {f"{w}->{g}": v for (w, g), v in sorted(conf.items())},
                "false_direct": sum(v for (w, g), v in conf.items() if g == "direct" and w != "direct"),
                "missed_direct": sum(v for (w, g), v in conf.items() if w == "direct" and g != "direct"),
                "false_signal": sum(v for (w, g), v in conf.items() if w == "irrelevant" and g != "irrelevant"),
                "disagreements": wrong}

    raw = json.loads(LABELS.read_text()) if LABELS.exists() else {}
    first = score(raw.get("labels") or {})
    second = score((raw.get("second_sample") or {}).get("labels") or {})

    # Cross-seller: the same event, different grades.
    by_event = {}
    for (s, eid), a in graded.items():
        by_event.setdefault(eid, {})[s] = a["relevance"]
    differ = [eid for eid, g in by_event.items() if len(set(g.values())) > 1]

    # Accounts per seller, on its own rows (the fit each company had after attribution).
    prio, examples = {}, {}
    for s in lz:
        mine = [r for r in rows if r["seller"].startswith(s.split()[0])]
        accounts = []
        for r in mine:
            d = r["domain"]
            scored = []
            for e in found.get(d) or []:
                a = graded[(s, e["id"])]
                scored.append((e, a, a["timing"]))
            acct = prioritize.account(scored, r["after"], now)
            # The replay keeps no fit score: the directly confirmed criteria stand in as the last key.
            accounts.append({"domain": d, "fit": r["after"], "fit_score": r.get("direct_after") or 0,
                             "class": r.get("class"), "timing": acct, "_scored": scored})
        o = prioritize.order(accounts)
        prio[s] = {
            "rows": len(mine), "fit": dict(Counter(a["fit"] for a in accounts)),
            "with_relevant_signal": sum(1 for a in accounts if a["timing"]["signal_state"] == "relevant_signals_found"),
            "tiers": dict(Counter(a["timing"]["tier"] for a in accounts if a["timing"]["tier"])),
            "ranked": [_row(a) for a in o["ranked"]],
            "needs_review_top": [_row(a) for a in o["needs_review"][:8]],
            "not_ranked": [a["domain"] for a in o["not_ranked"]],
            "order_without_signals_unchanged": _order_without_signals(accounts),
            "breakdowns": [_breakdown(a, graded, s) for a in sorted(
                [a for a in accounts if a["timing"]["best"]], key=lambda a: -a["timing"]["timing_score"])[:2]],
            "fit_gate": _fit_gate(accounts, now),
        }
    # Examples: one event read by all three sellers, and per seller its best account's breakdown.
    showcase = []
    for eid in differ[:0] or _showcase(all_events, by_event):
        e = next(x for x in all_events if x["id"] == eid)
        showcase.append({"event": _brief(e, ((evid.get(eid) or [{}])[0]).get("quote")),
                         "by_seller": {s: {k: graded[(s, eid)][k] for k in ("relevance", "temporal", "reasoning")}
                                       | {"dimensions": {d: v["match"] for d, v in graded[(s, eid)]["dimensions"].items()},
                                          "timing": graded[(s, eid)]["timing"]} for s in lz}})
    totals = {s: dict(Counter(graded[(s, e["id"])]["relevance"] for e in all_events)) for s in lz}
    out = {
        "about": __doc__.strip().splitlines()[0], "events": len(all_events), "companies": len(cohort),
        "grades_by_seller": totals,
        "temporal": dict(Counter(graded[(next(iter(lz)), e["id"])]["temporal"] for e in all_events)),
        "first_sample": first, "second_sample": second,
        "first_measurements": {"first_sample": FIRST_MEASUREMENT, "second_sample": SECOND_FIRST_MEASUREMENT},
        "cross_seller": {"events_graded_differently": len(differ), "of": len(by_event),
                         "patterns": dict(Counter(tuple(sorted(g.items())).__str__() for g in by_event.values()).most_common(8))},
        "prioritization": prio, "examples": showcase,
        "latency": {"per_grade_ms": round(per_grade_ms, 3), "seconds_total": round(time.perf_counter() - started, 1)},
        "cost": {"usd": 0.0, "model_calls": 0, "network_requests": 0},
    }
    return out


def _row(a):
    t = a["timing"]
    b = t.get("best") or {}
    return {"domain": a["domain"], "class": a.get("class"), "fit": a["fit"], "fit_score": a["fit_score"],
            "signal_state": t["signal_state"],
            "tier": t["tier"], "timing_score": t["timing_score"], "independent_signals": t["independent_signals"],
            "best": b.get("title"), "best_relevance": b.get("relevance"), "caps": t["caps"]}


def _breakdown(a, graded, seller):
    """An account's scoring: every independent cluster with its best event's points and caps, the correlated
    events folded into it, and how many events were graded irrelevant."""
    t = a["timing"]
    clusters = []
    for c in t["clusters"][:4]:
        g = graded[(seller, c["best_event_id"])]
        clusters.append({"cluster": c["key"], "events_in_cluster": c["events"], "best_event": c["title"],
                         "relevance": c["relevance"], "temporal": c["temporal"], "points": g["timing"]["parts"],
                         "score": c["score"], "tier": c["tier"], "caps": g["timing"]["caps"]})
    return {"domain": a["domain"], "fit": a["fit"], "fit_score": a["fit_score"], "timing_score": t["timing_score"],
            "tier": t["tier"], "account_caps": t["caps"], "events_assessed": t["events_assessed"],
            "irrelevant": t["irrelevant"], "independent_signals": t["independent_signals"], "clusters": clusters}


def _fit_gate(accounts, now):
    """The account with the strongest timing, re-scored as if its fit were each tier: timing never moves fit."""
    top = max((a for a in accounts if a["timing"]["best"]), key=lambda a: a["timing"]["timing_score"], default=None)
    if not top:
        return None
    by = {f: prioritize.account(top["_scored"], f, now) for f in ("High", "Medium", "Needs review", "Low")}
    return {"domain": top["domain"], "actual_fit": top["fit"],
            "as_if": {f: {"tier": x["tier"], "timing_score": x["timing_score"], "outreach_allowed": x["outreach_allowed"],
                          "caps": x["caps"]} for f, x in by.items()}}


def _order_without_signals(accounts):
    """With every signal removed, the order is fit tier then fit score; companies without signals keep their
    relative order when signals are added (acceptance test A5)."""
    bare = [{**a, "timing": None} for a in accounts]
    base = [a["domain"] for a in sorted(bare, key=prioritize.sort_key)]
    with_sig = [a["domain"] for a in sorted(accounts, key=prioritize.sort_key)
                if a["timing"]["signal_state"] != "relevant_signals_found"]
    return [d for d in base if d in with_sig] == with_sig


def _showcase(all_events, by_event):
    """Up to six events graded differently by the sellers, one per type where possible."""
    seen, out = set(), []
    for e in sorted(all_events, key=lambda x: (x["type"] == "hiring", x["id"])):
        g = by_event[e["id"]]
        if len(set(g.values())) > 1 and (e["type"], e["subtype"]) not in seen:
            seen.add((e["type"], e["subtype"]))
            out.append(e["id"])
    return out[:6]


if __name__ == "__main__":
    if sys.argv[1:] == ["sample"]:
        dump_sample()
    elif sys.argv[1:] == ["sample2"]:
        dump_sample(sample2)
    else:
        result = run()
        OUT.write_text(json.dumps(result, indent=1, default=str) + "\n")
        brief = lambda r: {k: r[k] for k in ("labels", "accuracy", "per_grade", "false_direct", "missed_direct",  # noqa: E731
                                             "false_signal")}
        print(json.dumps({"events": result["events"], "first_sample": brief(result["first_sample"]),
                          "second_sample": brief(result["second_sample"]),
                          "cross_seller": result["cross_seller"]["events_graded_differently"]}, indent=1))
