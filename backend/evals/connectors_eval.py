"""Phase 1c connectors, bounded live evaluation: what TheirStack and Tavily add, through the research
workflow's own routing (prospect/retrieval.py), on Nooks and then on the buyers Q2 lost.

    cd backend && .venv/bin/python -m evals.connectors_eval plan      # free: the routing, worst-case credits
    cd backend && .venv/bin/python -m evals.connectors_eval collect   # paid, within the approved caps
    cd backend && .venv/bin/python -m evals.connectors_eval score     # offline, from the saved run

Keys are read from backend/.env by name, into this process only, never printed (no shell sourcing).

Who is evaluated:
  - Nooks (nooks.ai), with Different.ai's segment: researched live through the real workflow
    (website, its job boards, the model's reading, then the second look with paid sources). It has no
    manual class, so it shows coverage, not recall.
  - The 22 buyers Q2 lost (Different.ai, Instawork, Artly AI), from the recorded iteration E answers,
    and, for false positives, non-buyers of the same sellers (competitors and adjacent vendors first)
    under the same treatment.
For each, the second look runs as "Research deeper" would (every open criterion; supporting evidence
too, labelled): TheirStack and Tavily within the caps, their facts stored as observations, the pages
search found read by the model in one small call. Free pages of the site aren't added for the
recorded companies, so what changes is what the providers found.

Conditions (scored like every Phase 1a evaluation, both bounds):
  website       recorded answers + website facts
  boards        + first-party job boards
  theirstack    website + TheirStack records (supporting only)
  tavily        website + what search found: facts from pages read and the model's answers on them
  all           everything
Costs: credits per provider (free credits; dollar equivalents at the smallest paid plans, for scale),
OpenAI dollars, requests and seconds.
"""

import argparse
import json
import os
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

from evals import company_facts_eval as cfe
from evals import qualification_replay as replay
from prospect import config, observations, retrieval
from prospect import scoring as q2_scoring
from prospect.scraper import Page

OUT = Path(__file__).parent / "data" / "phase_1c"
RESULT = OUT / "connectors_eval.json"
BOARDS = cfe.OUT / "job_boards_snapshot.json"
VENUES = cfe.OUT / "theirstack_venues.json"
SCRATCH = Path(os.environ.get("SCRATCH", tempfile.gettempdir()))
CONDITIONS = ("website", "boards", "theirstack", "tavily", "all")
SELLERS = ("Different", "Instawork", "Artly AI")
CONTROLS = {"Different": 4, "Instawork": 3, "Artly AI": 3}
NOOKS = "nooks.ai"
# The approved caps (2026-12-28): 50 TheirStack credits, 50 Tavily credits, $1 of OpenAI.
CAPS = {"theirstack": 50, "tavily": 50, "openai_usd": 1.0}
PER_COMPANY = {"theirstack": 3, "tavily": 2}
OPENAI_STOP = 0.85  # no further model call once this is spent (the $1 cap keeps a margin)
# auto: research's own selective pass (a source is asked only when it could improve the criterion: a
# provider record or another site's page can't settle a required criterion, so it isn't asked for one).
MODE = os.environ.get("CONNECTORS_MODE", "auto")
# Dollar equivalents, for scale only (free credits were used): the smallest paid plans' unit prices.
USD_PER_CREDIT = {"theirstack": 19 / 1500, "tavily": 0.008}


def _env():
    """The provider keys and the OpenAI key from backend/.env into this process, by name, never shown."""
    from dotenv import dotenv_values
    values = dotenv_values(Path(__file__).parents[1] / ".env")
    for name in ("OPENAI_API_KEY", "THEIRSTACK_API_KEY", "TAVILY_API_KEY"):
        if values.get(name) and not os.environ.get(name):
            os.environ[name] = values[name]


def _caps():
    config.THEIRSTACK_MONTHLY_CREDITS = CAPS["theirstack"]
    config.TAVILY_MONTHLY_CREDITS = CAPS["tavily"]
    config.THEIRSTACK_CREDITS_PER_COMPANY = PER_COMPANY["theirstack"]
    config.TAVILY_CREDITS_PER_COMPANY = PER_COMPANY["tavily"]


def _inputs_for(inputs, which="generated"):
    texts, chosen = inputs["profile_text"], inputs.get(which) or {}

    def inputs_for(seller):
        from prospect import qualification
        from prospect.technology import known
        spec = chosen.get(seller) or {}
        kept, _ = qualification.ground_terms(spec.get("offering_terms"), texts.get(seller, ""))
        return kept, known(spec.get("workflow_technologies"))
    return inputs_for


def _is_website(o):
    return (o.get("method") or "").startswith("rule:site_facts")


def _source(o):
    m, ev = o.get("method") or "", o.get("evidence") or {}
    if m.startswith("provider:theirstack"):
        return "theirstack"
    if ev.get("found_by") == "tavily":
        return "tavily"
    if m.startswith("rule:job_boards"):
        return "boards"
    return "website"


def _fit(rec, answers, facts, inputs_for, mode="q2_lower"):
    criteria, _ = replay.reconstruct(rec) if rec.get("source") == "E" else (rec["criteria"], None)
    ic = replay.icp_for(rec, criteria, mode, inputs_for)
    base = replay.company(rec, answers, mode, inputs_for)
    return q2_scoring.score_company({**base, "observations": facts}, ic), ic


def targets():
    """(records to evaluate, inputs): the 22 lost buyers, then controls, from the iteration E records."""
    records, inputs = replay.load()
    inputs_for = _inputs_for(inputs)
    snap = json.loads(BOARDS.read_text())
    by_id = {o["id"]: o for o in snap["observations"]}
    per = {c["domain"]: c for c in snap["companies"]}
    lost, controls = [], {s: [] for s in SELLERS}
    for rec in records:
        if rec["source"] != "E" or rec["seller"] not in SELLERS:
            continue
        c = per.get(rec["domain"]) or {}
        facts = [{**by_id[i], "stale": False} for i in c.get("observation_ids") or [] if i in by_id]
        _, answers = replay.reconstruct(rec)
        scored, _ = _fit(rec, answers, [o for o in facts if _is_website(o)], inputs_for)
        if rec["class"] == "B" and scored["fit"] not in cfe.QUALIFIED:
            lost.append(rec)
        elif rec["class"] in ("C", "A", "W") and scored["fit"] not in cfe.QUALIFIED:
            controls[rec["seller"]].append(rec)
    picked = []
    for seller, n in CONTROLS.items():  # competitors and adjacent vendors first: they look most like buyers
        pool = sorted(controls[seller], key=lambda r: ({"C": 0, "A": 1, "W": 2}[r["class"]], r["domain"]))
        picked += pool[:n]
    return lost, picked, inputs


def _nooks_record(records):
    """Different.ai's segment, for Nooks (no manual class)."""
    base = next(r for r in records if r["source"] == "E" and r["seller"] == "Different" and r["class"] == "B")
    criteria, _ = replay.reconstruct(base)
    return {**base, "domain": NOOKS, "name": "Nooks", "class": "?", "split": "probe", "criteria": criteria}


# --- reuse of earlier TheirStack results (free) ------------------------------------------------------
def _reuse(store, now):
    """Load what the first TheirStack tests already bought (Nooks: 17 credits; six venues: 10 credits) as
    stored observations, so the routing reuses them instead of paying again."""
    from prospect.sources import theirstack
    reused = {}
    raw = SCRATCH / "ts_out"
    if (raw / "company.json").exists():
        c = json.loads((raw / "company.json").read_text())["response"]["data"][0]
        tech = json.loads((raw / "technologies.json").read_text())["response"]["data"] if (raw / "technologies.json").exists() else []
        cats = ["marketing_automation", "account_based_marketing", "advertising_tracking", "conversational_marketing"]
        obs = theirstack.observe_company(NOOKS, {**c, "technologies_found": tech}, cats)
        jobs = json.loads((raw / "jobs_marketing.json").read_text())["response"]["data"] if (raw / "jobs_marketing.json").exists() else []
        obs += theirstack.observe(NOOKS, jobs, function="marketing")
        _store_reused(store, NOOKS, obs, {"company": cats, "jobs_function": ["marketing"]}, now)
        reused[NOOKS] = len(obs)
    if VENUES.exists():
        venues = json.loads(VENUES.read_text())
        for domain, v in venues["venues"].items():
            obs = list(v.get("observations") or [])
            n = ((v.get("count_open_hourly") or {}).get("total_jobs") or 0)
            if v.get("count_all") is not None:
                obs.append(theirstack.observe_count("hourly", {"total_jobs": n}, venues["since"])[0])
            _store_reused(store, domain, obs, {"jobs_hourly": True}, now)
            reused[domain] = len(obs)
    return reused


def _store_reused(store, company_id, obs, purposes, now):
    from prospect import companies
    companies.resolve(store, f"https://{company_id}", now=now)
    sid = observations.touch_source(store, company_id, "theirstack", "", "monthly", now=now,
                                    meta={"reused_from": "earlier TheirStack tests (2026-12-28)"})
    observations.record(store, company_id, obs, source_id=sid, now=now)
    for purpose, detail in purposes.items():
        observations.touch_source(store, company_id, "theirstack", purpose, "monthly", now=now,
                                  meta={"detail": detail if isinstance(detail, list) else [], "credits": 0,
                                        "reused": True})


# --- plan (free) ---------------------------------------------------------------------------------
def plan():
    lost, controls, inputs = targets()
    inputs_for = _inputs_for(inputs)
    snap = json.loads(BOARDS.read_text())
    by_id = {o["id"]: o for o in snap["observations"]}
    per = {c["domain"]: c for c in snap["companies"]}
    rows = []
    for rec in lost + controls:
        c = per.get(rec["domain"]) or {}
        facts = [{**by_id[i], "stale": False, "valid_until": None} for i in c.get("observation_ids") or [] if i in by_id]
        criteria, answers = replay.reconstruct(rec)
        scored, ic = _fit(rec, answers, facts, inputs_for)
        base = replay.company(rec, answers, "q2_lower", inputs_for)["answers"]
        open_ids = {cr.id for cr, _ in retrieval.open_criteria(ic, base, facts)}
        p = retrieval.plan(ic, base, facts, paid=True, deeper=None if MODE == "auto" else open_ids)
        wanted = retrieval.purposes(p, ic)
        rows.append({"seller": rec["seller"], "domain": rec["domain"], "class": rec["class"], "fit": scored["fit"],
                     "open": len(open_ids), "theirstack": wanted["theirstack"],
                     "tavily": {k: len(v) for k, v in wanted["tavily"].items()}})
    worst_ts = sum(min(PER_COMPANY["theirstack"], (3 if "company" in r["theirstack"] else 0)
                       + 3 * ("jobs_hourly" in r["theirstack"]) + 3 * len(r["theirstack"].get("jobs_function") or []))
                   for r in rows)
    worst_tv = sum(min(PER_COMPANY["tavily"], sum(r["tavily"].values())) for r in rows)
    return {"companies": len(rows), "lost_buyers": len(lost), "controls": len(controls),
            "worst_case": {"theirstack": worst_ts, "tavily": worst_tv}, "rows": rows}


# --- collect (paid, within the caps) ------------------------------------------------------------------
def _balances():
    import urllib.request
    out = {}
    try:
        req = urllib.request.Request("https://api.theirstack.com/v1/billing/credit-balance",
                                     headers={"Authorization": "Bearer " + os.environ["THEIRSTACK_API_KEY"]})
        d = json.loads(urllib.request.urlopen(req, timeout=30).read())
        out["theirstack"] = {k: d.get(k) for k in ("credits", "credits_left", "used_credits")}
    except Exception as exc:
        out["theirstack"] = f"unread: {type(exc).__name__}"
    try:
        req = urllib.request.Request("https://api.tavily.com/usage",
                                     headers={"Authorization": "Bearer " + os.environ["TAVILY_API_KEY"]})
        d = json.loads(urllib.request.urlopen(req, timeout=30).read())
        out["tavily"] = {"plan": (d.get("account") or {}).get("current_plan"),
                         "plan_usage": (d.get("account") or {}).get("plan_usage"),
                         "plan_limit": (d.get("account") or {}).get("plan_limit"),
                         "paygo_limit": (d.get("account") or {}).get("paygo_limit")}
    except Exception as exc:
        out["tavily"] = f"unread: {type(exc).__name__}"
    return out


class _Budgeted:
    """The OpenAI client, stopped before the evaluation's dollar cap: a call is refused once OPENAI_STOP
    is spent (each follow-up call costs well under a cent)."""

    def __init__(self, client, spent):
        self.client, self.spent = client, spent
        self.responses = self

    def parse(self, **kw):
        if self.spent["usd"] >= OPENAI_STOP:
            raise RuntimeError("evaluation's OpenAI budget reached")
        t = time.time()
        r = self.client.responses.parse(**kw)
        from prospect.pricing import usage_of
        u = usage_of(r, kw.get("model"))
        self.spent["usd"] += u.get("cost_usd", 0.0)
        self.spent["calls"] += 1
        self.spent["seconds"] += time.time() - t
        return r


def collect(limit=None, db=None):
    _env()
    _caps()
    from openai import OpenAI

    from prospect import sources
    from prospect.evidence import Fetchers
    from prospect.research import Researcher, new_company
    from prospect.scraper import PoliteFetcher
    from prospect.sources import budget, tavily, theirstack
    from prospect.store import Store
    for name in ("OPENAI_API_KEY", "THEIRSTACK_API_KEY", "TAVILY_API_KEY"):
        if not os.environ.get(name):
            sys.exit(f"{name} isn't set in backend/.env")
    started = time.time()
    # db: continue in an earlier run's database: its stored searches, pages and provider facts are
    # reused (no new credits for them), and its ledger keeps the caps cumulative across both runs.
    store = Store(Path(db) if db else Path(tempfile.mkdtemp()) / "connectors.db")
    now = time.time()
    balances_before = _balances()
    # Resuming: keep the earlier run's finished rows, redo only those that failed, and count what it spent
    # against this run's caps.
    prior = json.loads((SCRATCH / "connectors_eval_full.json").read_text()) if db else None
    prior_ts = budget.summary(store).get("theirstack", {}).get("used", 0) if db else 0
    ts_client = theirstack.TheirStack(ceiling=CAPS["theirstack"] - prior_ts, store=store)
    tv_client = tavily.Tavily(store=store)
    sources.unregister("theirstack")
    sources.unregister("tavily")
    sources.register(theirstack.TheirStackProvider(ts_client))
    sources.register(tavily.TavilyProvider(tv_client))
    reused = _reuse(store, now)
    spent = dict(prior["openai"]) if prior else {"usd": 0.0, "calls": 0, "seconds": 0.0}
    client = _Budgeted(OpenAI(), spent)
    researcher = Researcher(store, client_factory=lambda: client, fetcher_factory=PoliteFetcher)
    records, inputs = replay.load()
    inputs_for = _inputs_for(inputs)
    out = {"started_at": started, "caps": CAPS, "per_company": PER_COMPANY, "reused": reused,
           "balances_before": balances_before, "companies": []}
    if prior:
        out["balances_before"] = prior["balances_before"]
        out["resumed"] = {"at": started, "balances_at_resume": balances_before, "openai_before": prior["openai"]}
    kept = {c["domain"]: c for c in (prior or {}).get("companies", []) if not c.get("error")}

    # 1. Nooks, live through the whole workflow (website, boards, the model's reading, the second look).
    nooks = _nooks_record(records) if NOOKS not in kept else None
    if nooks is None:
        out["companies"].append(kept[NOOKS])
    else:
        ic = replay.icp_for(nooks, nooks["criteria"], "q2_lower", inputs_for)
        company = new_company(f"https://{NOOKS}")
        run_id = store.create_run("connectors eval", ic, [company], source="live")
        t = time.time()
        config.FOLLOW_UP_PAGES = 2
        researcher._research_one(run_id, company, ic, client, follow_up=lambda: True, paid=True)
        done = store.get_run(run_id)["companies"][0]
        out["companies"].append({"seller": "Different", "domain": NOOKS, "class": "?", "split": "probe", "live": True,
                                 "seconds": round(time.time() - t, 1), "status": done.get("status"),
                                 "error": done.get("error"), "answers": done.get("answers"),
                                 "membership": done.get("membership"), "follow_up": done.get("follow_up"),
                                 "observation_ids": (done.get("facts") or {}).get("observation_ids") or [],
                                 "evidence_plan": done.get("evidence_plan"), "run_usage": store.get_run(run_id).get("usage")})
        print(f"nooks.ai: {done.get('status')} {time.time() - t:.1f}s, openai ${spent['usd']:.4f}", file=sys.stderr)

    # 2. The lost buyers, then the controls, from their recorded answers and stored facts.
    lost, controls, _ = targets()
    snap = json.loads(BOARDS.read_text())
    by_id = {o["id"]: o for o in snap["observations"]}
    per = {c["domain"]: c for c in snap["companies"]}
    todo = (lost + controls)[:limit] if limit else lost + controls
    for rec in todo:
        t = time.time()
        domain = rec["domain"]
        if domain in kept:
            out["companies"].append(kept[domain])
            continue
        c = per.get(domain) or {}
        from prospect import companies
        companies.resolve(store, f"https://{domain}", name=rec.get("name"), now=now)
        snap_obs = [by_id[i] for i in c.get("observation_ids") or [] if i in by_id]
        for src in ("website", "boards"):
            part = [{k: o[k] for k in ("category", "attribute", "value", "source_url", "evidence", "verification",
                                       "method", "refresh_policy") if k in o} | {"key": o.get("slot", "").split(":", 1)[-1]
                                                                             or None}
                    for o in snap_obs if (_source(o) == src)]
            if part:
                sid = observations.touch_source(store, domain, "website" if src == "website" else "job_boards", "",
                                                "page_7d", now=now)
                observations.record(store, domain, part, source_id=sid, now=now)
        facts = [o for o in observations.current(store, domain, as_of=now) if not o["stale"]]
        criteria, answers = replay.reconstruct(rec)
        scored, ic = _fit(rec, answers, facts, inputs_for)
        base = replay.company(rec, answers, "q2_lower", inputs_for)["answers"]
        open_ids = {cr.id for cr, _ in retrieval.open_criteria(ic, base, facts)}
        run_id = store.create_run("connectors eval", ic, [new_company(f"https://{domain}")], source="live")
        row = {"seller": rec["seller"], "domain": domain, "class": rec["class"], "split": rec["split"],
               "open_before": sorted(open_ids), "fit_before": scored["fit"]}
        calls_before = {"theirstack": len(ts_client.calls), "tavily": len(tv_client.calls)}
        usd_before, model_s_before = spent["usd"], spent["seconds"]
        try:
            new_answers, _, looked, new_ids = researcher._follow_up(
                run_id, domain, {}, [Page(f"https://{domain}", "homepage", "", "")], base, ic, client, lambda: True,
                Fetchers(PoliteFetcher), facts=facts, paid=True, company_id=domain, name=rec.get("name"),
                deeper=None if MODE == "auto" else open_ids)
            row.update(answers_after=new_answers, follow_up=looked, new_observation_ids=new_ids)
        except Exception as exc:
            row["error"] = f"{type(exc).__name__}: {str(exc)[:200]}"
            looked = None
        row["seconds"] = round(time.time() - t, 1)
        row["model_usd"] = round(spent["usd"] - usd_before, 5)
        row["model_seconds"] = round(spent["seconds"] - model_s_before, 2)
        row["calls"] = {"theirstack": ts_client.calls[calls_before["theirstack"]:],
                        "tavily": [{k: v for k, v in x.items()} for x in tv_client.calls[calls_before["tavily"]:]]}
        row["observation_ids"] = [o["id"] for o in observations.current(store, domain, as_of=time.time())]
        out["companies"].append(row)
        print(f"{domain} ({rec['class']}): {row['seconds']}s, theirstack {ts_client.spent}, "
              f"tavily {budget.summary(store)['tavily']['used']:g}, openai ${spent['usd']:.4f}"
              + (f" ERROR {row['error']}" if row.get("error") else ""), file=sys.stderr)
    out["observations"] = {o["id"]: o for o in store.rows("observations")}
    out["ledger"] = {"summary": budget.summary(store), "calls": budget.calls(store)}
    out["theirstack_spent"] = ts_client.spent
    out["openai"] = spent
    out["balances_after"] = _balances()
    out["finished_at"] = time.time()
    OUT.mkdir(parents=True, exist_ok=True)
    full = SCRATCH / "connectors_eval_full.json"
    full.write_text(json.dumps(out, indent=1, default=str))
    RESULT.write_text(json.dumps(_compact(out), indent=1, default=str))
    return out



def _compact(out):
    """What the repository keeps: facts and quotes as stored (no provider payloads, no search snippets)."""
    keep = dict(out)
    keep["observations"] = {i: {k: o[k] for k in ("id", "company_id", "category", "attribute", "value", "source_url",
                                                   "evidence", "verification", "method", "observed_at",
                                                   "last_checked_at", "refresh_policy", "valid_until")}
                            for i, o in out["observations"].items()}
    return keep


# --- score (offline) ------------------------------------------------------------------------------
def _with_tavily_answers(base, after, looked):
    """Recorded answers, plus those the second look took from pages search found."""
    if not after or not looked:
        return base
    search = set((looked or {}).get("search_pages") or [])
    merged = dict(base)
    for cid in (looked or {}).get("resolved") or []:
        a = after.get(cid) or {}
        if a.get("source_url") in search or not search:
            merged[cid] = a
    return merged


def _evidence_count(scored):
    return {"any": sum(b["evidence"] != "missing" for b in scored["breakdown"]),
            "required_direct": sum(b["required"] and b["evidence"] == "direct" for b in scored["breakdown"])}


def score():
    run = json.loads(RESULT.read_text())
    records, inputs = replay.load()
    inputs_for = _inputs_for(inputs)
    by_domain = {(r["seller"], r["domain"]): r for r in records if r["source"] == "E"}
    obs = run["observations"]
    rows = []
    for c in run["companies"]:
        if c.get("live"):
            continue
        rec = by_domain[(c["seller"], c["domain"])]
        facts = [{**obs[i], "stale": False} for i in c.get("observation_ids") or [] if i in obs]
        pools = {"website": [o for o in facts if _source(o) == "website"],
                 "boards": [o for o in facts if _source(o) in ("website", "boards")],
                 "theirstack": [o for o in facts if _source(o) in ("website", "theirstack")],
                 "tavily": [o for o in facts if _source(o) in ("website", "tavily")],
                 "all": facts}
        _, answers = replay.reconstruct(rec)
        with_search = _with_tavily_answers(answers, c.get("answers_after"), c.get("follow_up"))
        row = {k: c[k] for k in ("seller", "domain", "class", "split")}
        for mode in cfe.MODES:
            res = {}
            for cond in CONDITIONS:
                a = with_search if cond in ("tavily", "all") else answers
                res[cond], _ = _fit(rec, a, pools[cond], inputs_for, mode)
                row[f"{mode}_{cond}"] = res[cond]["fit"]
                row[f"{mode}_{cond}_evidence"] = _evidence_count(res[cond])
            row[f"{mode}_gains"] = {cond: [
                {"label": a2["label"], "required": a2["required"], "before": b["evidence"], "after": a2["evidence"],
                 "quote": (a2.get("quote") or "")[:200], "source_url": a2.get("source_url"), "note": a2.get("note")}
                for a2, b in zip(res[cond]["breakdown"], res["website"]["breakdown"])
                if _rank(a2["evidence"]) > _rank(b["evidence"])] for cond in CONDITIONS if cond != "website"}
            row[f"{mode}_open_required"] = [f"{b['label']} ({b['evidence']})" for b in res["all"]["breakdown"]
                                            if b["required"] and b["evidence"] != "direct"]
        row["seconds"] = c.get("seconds")
        row["model_usd"] = c.get("model_usd")
        row["credits"] = {"theirstack": sum(x.get("credits", 0) for x in c.get("calls", {}).get("theirstack", [])),
                          "tavily": sum(x.get("credits", 0) for x in c.get("calls", {}).get("tavily", []))}
        row["provider_seconds"] = {p: round(sum(x.get("seconds", 0) for x in c.get("calls", {}).get(p, [])), 2)
                                   for p in ("theirstack", "tavily")}
        row["error"] = c.get("error")
        rows.append(row)
    out = {"run": {k: run.get(k) for k in ("caps", "per_company", "reused", "balances_before", "balances_after",
                                            "theirstack_spent", "openai")},
           "ledger": run.get("ledger", {}).get("summary")}
    for group, part in (("lost_buyers", [r for r in rows if r["class"] == "B"]),
                        ("controls", [r for r in rows if r["class"] != "B"]), ("all", rows)):
        g = {}
        for mode in cfe.MODES:
            m = {}
            for cond in CONDITIONS:
                m[cond] = {"qualified": sum(r[f"{mode}_{cond}"] in cfe.QUALIFIED for r in part),
                           "fits": dict(Counter(r[f"{mode}_{cond}"] for r in part)),
                           "criteria_with_evidence": sum(r[f"{mode}_{cond}_evidence"]["any"] for r in part),
                           "required_direct": sum(r[f"{mode}_{cond}_evidence"]["required_direct"] for r in part)}
                if cond != "website":
                    gains = [(r, x) for r in part for x in r[f"{mode}_gains"][cond]]
                    m[cond].update({
                        "criteria_gained": len(gains), "required_gained": sum(x["required"] for _, x in gains),
                        "to_direct": sum(x["after"] == "direct" for _, x in gains),
                        "companies_with_gain": len({r["domain"] for r, _ in gains}),
                        "buyers_recovered": sorted(r["domain"] for r in part if r["class"] == "B"
                                                   and r[f"{mode}_website"] not in cfe.QUALIFIED
                                                   and r[f"{mode}_{cond}"] in cfe.QUALIFIED),
                        "false_positives": sorted(f"{r['domain']} ({r['class']})" for r in part if r["class"] != "B"
                                                  and r[f"{mode}_website"] not in cfe.QUALIFIED
                                                  and r[f"{mode}_{cond}"] in cfe.QUALIFIED)})
            g[mode] = m
        g["credits"] = {p: sum(r["credits"][p] for r in part) for p in ("theirstack", "tavily")}
        g["model_usd"] = round(sum(r["model_usd"] or 0 for r in part), 4)
        g["seconds"] = sorted(r["seconds"] or 0 for r in part)
        g["provider_seconds"] = {p: sorted(r["provider_seconds"][p] for r in part) for p in ("theirstack", "tavily")}
        out[group] = g
    # Credits from the ledger: every call of the run (and of a resumed run), Nooks and failed rows included.
    used = {p: ((run.get("ledger") or {}).get("summary") or {}).get(p, {}).get("used", out["all"]["credits"][p])
            for p in ("theirstack", "tavily")}
    usd = {p: round(used[p] * USD_PER_CREDIT[p], 3) for p in ("theirstack", "tavily")}
    total_usd = usd["theirstack"] + usd["tavily"] + (run.get("openai") or {}).get("usd", 0)
    recovered = out["lost_buyers"]["q2_lower"]["all"]["buyers_recovered"]
    out["cost"] = {"credits_used": used, "credit_usd_equivalent": usd, "openai_usd": round((run.get("openai") or {}).get("usd", 0), 4),
                   "total_usd_equivalent": round(total_usd, 3), "buyers_recovered": len(recovered),
                   "per_recovered_buyer": round(total_usd / len(recovered), 3) if recovered else None}
    out["rows"] = rows
    out["nooks"] = next(({k: c.get(k) for k in ("status", "error", "seconds", "follow_up", "evidence_plan", "run_usage")}
                         for c in run["companies"] if c.get("live")), None)
    return out


def _rank(e):
    return {"missing": 0, "contradicts": 0, "indirect": 1, "direct": 2}.get(e, 0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=["plan", "collect", "score"])
    ap.add_argument("--limit", type=int)
    ap.add_argument("--db", help="continue in this earlier run's database (cumulative caps, stored results)")
    args = ap.parse_args()
    if args.what == "plan":
        print(json.dumps(plan(), indent=1))
    elif args.what == "collect":
        collect(args.limit, args.db)
    else:
        print(json.dumps(score(), indent=1, default=str))


if __name__ == "__main__":
    main()
