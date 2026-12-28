"""Offline seller-research and ICP evaluation: before and after, no paid calls.

Runs the real code (website reading, the seller profile and its checks, set_target and its
checks, discovery's website checks, page choice, extraction checks and scoring) over the five
sellers in evals/seller_fixtures.py. Only the model is replaced, the way evals/qualification_eval.py
does it, so the numbers measure what each version lets a model see, record and get away with:

  reading       an agent that reads the main pages, then the pages read_website lists first,
                within the turn's site reads: which of the seller's facts and which of the
                organisations it names reach the model at all
  customers     two readers save the profile: a truthful one (each visible name with the
                relationship its visible evidence supports) and an over-claiming one (every
                visible name a "customer"); what the code keeps from each
  segments      the drafts a model could write (an unsupported pick first, the supported ones
                after): which segment each version searches, and whether an unsupported pick is
                accepted on its own
  prospects     discovery for the first supported segment: a perfect reader answers each criterion
                from the sentence on the prospect's page, and (when the version asks) whether the
                company is the segment's kind. Existing customers in the table, look-alikes
                outside the segment at High, and labels for partners and logos
  cost          characters the model is shown, extraction calls and their estimated cost (tokens
                estimated from characters; prices from prospect/pricing.py), page requests

It never measures a model's judgement: the live evaluation (evals/agent_evals.py, paid) does.
Written to run on both versions: run it from this branch and from a checkout of main.

    cd backend && .venv/bin/python -m evals.seller_eval [--json out.json]
"""

import argparse
import importlib.util
import json
import re
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

from evals.seller_fixtures import SELLERS, evidence_by_id, prospect_pages
from prospect import config, state
from prospect.contacts import ContactResearcher
from prospect.discovery import _Candidate, _Candidates, _Kinds
from prospect.enrichment import CompanyResearch, CriterionAnswer, Evidence, FollowUpResearch
from prospect.icp import slugify
from prospect.policy import Policy
from prospect.pricing import estimate_cost
from prospect.research import Researcher
from prospect.scraper import PoliteFetcher, scrape_company
from prospect.store import Store
from prospect import toolkit
from tests.fakes import FakeSession

AFTER = importlib.util.find_spec("prospect.customers") is not None
VERSION = "after" if AFTER else "before"
_SOURCE = re.compile(r"### SOURCE: (\S+) \([^)]*\)\n")


class PerfectReader:
    """The model in research: answers a criterion when the prospect's own sentence for it is on a
    page of the prompt (quoted from it), and, when the schema asks, whether the company is the
    segment's kind from its kind sentence. Discovery's web search returns the fixture candidates."""

    def __init__(self, seller, blind_lookalike=False):
        self.seller, self.evidence = seller, evidence_by_id(seller)
        self.blind_lookalike = blind_lookalike  # the homepage check misses every competitor
        self.calls = []
        self.responses = SimpleNamespace(parse=self._parse)

    def _parse(self, model=None, instructions="", input="", text_format=None, **_):
        if text_format is _Kinds:  # the homepage look-alike check: a perfect reader spots a competitor
            from prospect.discovery import _KindItem
            listed = re.findall(r"^\[(\d+)\] (.+)$", input, re.M)
            same = {pr["name"] for pr in self.seller["truth"]["prospects"]
                    if pr.get("overlap") == "same" and not self.blind_lookalike}
            items = [_KindItem(index=int(i), kind="sells the seller's kind of offering" if n.strip() in same
                               else "another business", excluded=n.strip() in same) for i, n in listed]
            return SimpleNamespace(output_parsed=_Kinds(items=items), output=[], model=model,
                                   usage=SimpleNamespace(input_tokens=len(input) // 4, output_tokens=20 * len(items)))
        if text_format is _Candidates:
            fields = _Candidate.model_fields
            case = self.seller["truth"].get("discovery_case")
            if case and case["segment"]["segment"] in input:
                rows = [{"name": n, "domain": d, "kind": k, "industry": ind, "sells_to_function": v}
                        for n, d, k, ind, v in case["candidates"]]
            else:
                rows = [{"name": pr["name"], "domain": pr["domain"], "kind": pr["kind"], "industry": None,
                         "sells_to_function": pr.get("overlap") == "adjacent"} for pr in self.seller["truth"]["prospects"]]
            cands = [_Candidate(name=r["name"], official_website=r["domain"], city=None, why_it_matches="fits",
                                found_on="https://example.org/list", kind=r["kind"], excluded=False,
                                **{k: r[k] for k in ("industry", "sells_to_function") if k in fields})
                     for r in rows]
            search = SimpleNamespace(type="web_search_call",
                                     action=SimpleNamespace(sources=[SimpleNamespace(url="https://example.org/list")]))
            return SimpleNamespace(output=[search], output_parsed=_Candidates(candidates=cands), model=model,
                                   usage=SimpleNamespace(input_tokens=2000, output_tokens=300))
        parts = _SOURCE.split(input)
        pages = [(parts[i], parts[i + 1]) for i in range(1, len(parts) - 1, 2)]
        ids = re.findall(r"^- ([a-z0-9_]+):", input.split("Website content")[0], re.M)
        pr = next((p for p in self.seller["truth"]["prospects"] if any(p["kind"] in t for _, t in pages)), None)
        says = self.evidence.get(pr["domain"], {}) if pr else {}
        answers = []
        for cid in ids:
            hit = next(((u, says[cid]) for u, t in pages if cid in says and says[cid] in t), None)
            answers.append(CriterionAnswer(criterion_id=cid, status="confirmed" if hit else "unknown",
                                           strength="direct" if hit else "none",
                                           evidence=Evidence(quote=hit[1], source_url=hit[0]) if hit else None))
        tokens_in = (len(instructions) + len(input)) // 4
        fields = getattr(text_format, "model_fields", {})
        tokens_out = 40 + 65 * len(ids) + (45 if "segment" in fields else 0)
        self.calls.append({"format": text_format.__name__, "cost_usd": estimate_cost(tokens_in, tokens_out, model),
                           "tokens_in": tokens_in, "tokens_out": tokens_out})
        if text_format is FollowUpResearch:
            parsed = FollowUpResearch(answers=answers)
        else:
            extra = {}
            if "segment" in fields and pr:
                from prospect.enrichment import SegmentAnswer
                url = next(u for u, t in pages if pr["kind"] in t)
                more = {}
                if "overlap" in SegmentAnswer.model_fields:  # what it sells, and whether it does the work itself
                    on_page = lambda s: next((u for u, t in pages if s and s in t), None)  # noqa: E731
                    more = {"sells": (pr.get("sells") or pr["kind"])[:60], "overlap": pr.get("overlap") or "none",
                            "overlap_evidence": Evidence(quote=pr["sells"], source_url=on_page(pr["sells"]))
                            if pr.get("sells") and on_page(pr["sells"]) else None,
                            "workflow_evidence": Evidence(quote=pr["works"], source_url=on_page(pr["works"]))
                            if pr.get("works") and on_page(pr["works"]) else None,
                            "benefit": "It would run more of that work with the same team." if pr.get("works") else None}
                if not pr["member"] and "other_kind" in SegmentAnswer.model_fields:  # outside names the other kind
                    more["other_kind"] = pr["kind"][:60]
                extra["segment"] = SegmentAnswer(evidence=Evidence(quote=pr["kind"], source_url=url),
                                                 reading=pr["kind"], status="in_segment" if pr["member"] else "outside",
                                                 **more)
            parsed = CompanyResearch(company_name=pr["name"] if pr else None, industry=None, overview=None,
                                     products_and_services=[], target_customers=None, employee_count=None,
                                     employee_count_text=None, employee_evidence=None, answers=answers, **extra)
        return SimpleNamespace(output_parsed=parsed, output=[], model=model,
                               usage=SimpleNamespace(input_tokens=tokens_in, output_tokens=tokens_out))


def context(seller, tmp, blind_lookalike=False):
    store = Store(Path(tmp) / f"{seller['key']}.db")
    session = state.new_session()
    state.add_message(session, "user", f"Find customers for {seller['domain']}")
    site = FakeSession({**seller["pages"], **prospect_pages()})
    allow = lambda url: None  # noqa: E731
    fetch = lambda base: PoliteFetcher(base, session=site, url_check=allow)  # noqa: E731
    scrape = lambda url, **kw: scrape_company(url, session=site, url_check=allow, **kw)  # noqa: E731
    client = PerfectReader(seller, blind_lookalike)
    ctx = toolkit.ToolContext(store=store, session=session, policy=Policy(store, session), client=client,
                              researcher=Researcher(store, scrape=scrape, fetcher_factory=fetch),
                              contacts=ContactResearcher(store, fetcher_factory=fetch), fetcher_factory=fetch,
                              url_check=allow, scrape=scrape,
                              resolve=lambda host: host in set(seller.get("related") or []))
    return ctx, site, client


# ---------------------------------------------------------------------------
# 1. Reading
# ---------------------------------------------------------------------------

def read_like_an_agent(ctx, seller):
    """The main read, then the pages it lists first, up to the turn's site reads. Returns the
    text the model was shown and the reads made."""
    shown, reads = [], 0
    out = toolkit.read_website_tool(ctx, {"url": seller["domain"]})
    reads += 1
    shown.append(json.dumps(out, ensure_ascii=False))
    for url in list(out.get("other_pages") or [])[:config.AGENT_MAX_SITE_READS - 1]:
        more = toolkit.read_website_tool(ctx, {"url": url})
        reads += 1
        shown.append(json.dumps(more, ensure_ascii=False))
    # What the model receives is the tool output as toolkit.dumps sends it (12,000 characters each).
    return [toolkit.dumps(json.loads(x)) for x in shown], reads


def _visible(name, shown):
    return any(name.lower() in s.lower() for s in shown)


def _where(ctx, name):
    """A page read whose text or customer evidence names this organisation, and the line that does."""
    from prospect.website import page_texts
    mentions = None
    if AFTER:
        from prospect.website import page_mentions
        mentions = page_mentions
    for url in ctx.session["pages_read"]:
        for m in (mentions(url, ctx.store) if mentions else []):
            if name.lower() in (m.get("name") or "").lower() or name.lower() in m["text"].lower():
                return url, m["text"]
        for text in page_texts(url, ctx.store):
            for line in text.splitlines():
                if name.lower() in line.lower():
                    return url, line.strip()[:200]
    return None, None


def save_profile(ctx, seller, shown, overclaim=False):
    truth = seller["truth"]
    home = ctx.session["pages_read"][0]
    facts = []
    for phrase in truth["facts"]:
        url, line = _where(ctx, phrase)
        if url:
            facts.append({"category": "offering", "text": line, "offering": truth["offering"], "source_url": url,
                          "quote": phrase})
    facts.append({"category": "offering", "text": truth["offering"], "offering": truth["offering"],
                  "source_url": home, "quote": None})
    customers = []
    claims = dict(truth["customers"])
    if overclaim:
        claims.update({d: "customer" for d in truth.get("decoys") or []})
    for name, relation in claims.items():
        if not _visible(name, shown):
            continue
        url, line = _where(ctx, name)
        customers.append({"name": name, "relationship": "customer" if overclaim else relation, "evidence": line,
                          "source_url": url or home, "industry": None, "use_case": None, "problem": None})
    args = {"company": seller["company"], "website": seller["domain"], "summary": seller["kind"], "facts": facts,
            "customers": customers, "opportunities": []}
    out = toolkit.save_seller(ctx, args)
    return out, customers


def customer_scores(ctx, seller, claimed):
    """How the recorded organisations compare with the truth. Before, a profile has no
    relationships: every organisation it records is taken for a customer."""
    truth = {**seller["truth"]["customers"], **{d: None for d in seller["truth"].get("decoys") or []}}
    if AFTER:
        recorded = {c["name"]: c["relationship"] for c in ctx.session["seller"].get("customers") or []}
    else:
        recorded = {c["name"]: "customer" for c in claimed}
    named_customers = {n for n, r in recorded.items() if r == "customer"}
    true_customers = {n for n, r in truth.items() if r == "customer"}
    labelled = [n for n in truth if n in recorded and truth[n]]
    return {
        "named": len([n for n in truth if truth[n]]), "recorded": len([n for n in recorded if truth.get(n)]),
        "visible": len([c for c in claimed if truth.get(c["name"])]),
        "confirmed_found": len(named_customers & true_customers), "confirmed_true": len(true_customers),
        "taken_for_customers_wrongly": sorted(named_customers - true_customers),
        "relationship_right": sum(recorded[n] == truth[n] for n in labelled),
        "relationship_total": len(labelled),
    }


# ---------------------------------------------------------------------------
# 2. Segments, 3. Prospects
# ---------------------------------------------------------------------------

def choose_segments(ctx, seller):
    truth = seller["truth"]
    drafts = [truth["arbitrary"], *truth["evidence"]]
    out = toolkit.set_target(ctx, {**drafts[0], "seller": seller["company"], "location": None,
                                   "other_segments": drafts[1:], "assumptions": []})
    retried = False
    if "error" in out and len(drafts) > 1:  # a model drops what the error names, else keeps its first pick alone
        retried = True
        kept = [d for d in drafts if f"'{d['segment']}'" not in out["error"]] or drafts[:1]
        out = toolkit.set_target(ctx, {**kept[0], "seller": seller["company"], "location": None,
                                       "other_segments": kept[1:], "assumptions": []})
    first = ctx.session["target"]["segment"] if "error" not in out else None
    alone = toolkit.set_target(ctx, {**truth["arbitrary"], "seller": seller["company"], "location": None,
                                     "other_segments": [], "assumptions": []})
    logo = {}
    if truth.get("logo_draft"):
        d = truth["logo_draft"]
        by_logos = toolkit.set_target(ctx, {**d, "seller": seller["company"], "location": None,
                                            "other_segments": [], "assumptions": []})
        logo["logo_alone_accepted"] = "error" not in by_logos
        both = toolkit.set_target(ctx, {**d, "seller": seller["company"], "location": None,
                                        "other_segments": truth["evidence"][:1], "assumptions": []})
        logo["logo_first_when_offered"] = "error" not in both and ctx.session["target"]["segment"] == d["segment"]
    no_roles = toolkit.set_target(ctx, {**truth["evidence"][0], "buyer_roles": [], "seller": seller["company"],
                                        "location": None, "other_segments": [], "assumptions": []})
    return {**logo, "no_buyer_roles_accepted": "error" not in no_roles,
            "searched_first": first, "supported_first": first == truth["evidence"][0]["segment"],
            "first_error": out.get("error") if "error" in out else None, "retried_with_first_pick": retried,
            "unsupported_alone_accepted": "error" not in alone, "unsupported_alone_error": alone.get("error"),
            "priority_reason": (ctx.session.get("target") or {}).get("priority_reason") if "error" not in out else None}


def qualify(ctx, seller):
    truth = seller["truth"]
    first = truth["evidence"][0]
    out = toolkit.set_target(ctx, {**first, "seller": seller["company"], "location": None,
                                   "other_segments": [], "assumptions": []})
    assert "error" not in out, out
    discovered = toolkit.discover_companies(ctx, {"search_query": first["segment"],
                                                  "count": len(truth["prospects"]), "segment": None})
    from prospect.research import run_view
    view = run_view(ctx.store.get_run(ctx.session["run_id"]), ctx.store)
    table = {c["domain"]: c for c in view["companies"]}
    rows = []
    for pr in truth["prospects"]:
        c = table.get(pr["domain"])
        rejected = next((r["reason"] for r in discovered.get("rejected") or [] if pr["name"] == r["name"]), None)
        rows.append({"name": pr["name"], "member": pr["member"], "expect": pr["expect"], "relation": pr["relation"],
                     "fit": c["fit"] if c else None, "excluded": rejected,
                     "labelled": bool(c and c.get("seller_relation")),
                     "membership_quoted": bool(c and (c.get("membership") or {}).get("quote")),
                     "works_quoted": bool(c and (c.get("membership") or {}).get("workflow_quote")),
                     "overlap": pr.get("overlap"),
                     "explanation": (c or {}).get("explanation")})
    return rows


def discovery_mix(ctx, seller):
    """The horizontal segment named by a function: of `count` companies taken into the table,
    how many sell to that function rather than do the work themselves, and how many industries."""
    case = seller["truth"].get("discovery_case")
    if not case:
        return None
    out = toolkit.set_target(ctx, {**case["segment"], "seller": seller["company"], "location": None,
                                   "other_segments": [], "assumptions": []})
    assert "error" not in out, out
    toolkit.discover_companies(ctx, {"search_query": case["segment"]["segment"], "count": case["count"],
                                     "segment": None})
    from prospect.research import run_view
    view = run_view(ctx.store.get_run(ctx.session["run_id"]), ctx.store)
    kinds = {d: (ind, vendor) for _, d, _, ind, vendor in case["candidates"]}
    taken = [kinds[c["domain"]] for c in view["companies"] if c["domain"] in kinds]
    return {"taken": len(taken), "vendors": sum(v for _, v in taken), "industries": len({i for i, _ in taken})}


def reply_checks(ctx, seller):
    """Does the reply check catch a low-scored company named as a strong prospect, and a logo-only
    name called a customer? (Uses the run qualify() made.)"""
    try:
        from prospect.claims import reply_problems
    except ImportError:
        return {"low_fit_highlight_caught": False, "logo_called_customer_caught": False}
    from prospect.research import run_view
    view = run_view(ctx.store.get_run(ctx.session["run_id"]), ctx.store)
    weak = next((c["name"] for c in view["companies"] if c.get("fit") in ("Low", "Needs review")), None)
    logo = next((n for n, rel in seller["truth"]["customers"].items() if rel == "mentioned"), None)
    caught = lambda reply: bool(reply_problems(reply, ctx.session, ctx.store))  # noqa: E731
    return {"low_fit_highlight_caught": bool(weak) and caught(f"The strongest prospect is {weak}, a clear fit."),
            "logo_called_customer_caught": bool(logo) and caught(f"{logo} is a {seller['company']} customer.")}


def prospect_scores(rows):
    def ok(r):
        if r["expect"] == "excluded":
            return r["fit"] is None and bool(r["excluded"])
        if r["expect"] == "Low" and r["fit"] is None and r["excluded"]:  # left out at discovery: as good as Low
            return True
        return r["fit"] == r["expect"]
    qualified = [r for r in rows if r["fit"] in ("High", "Medium")]
    return {
        "prospects": len(rows), "classified_right": sum(ok(r) for r in rows),
        "outside_segment_at_high": [r["name"] for r in rows if not r["member"] and r["fit"] == "High"],
        "existing_customers_in_table": [r["name"] for r in rows if r["expect"] == "excluded" and r["fit"]],
        "existing_customers_at_high": [r["name"] for r in rows if r["expect"] == "excluded" and r["fit"] == "High"],
        "partners_or_logos": sum(r["relation"] in ("partner", "mentioned") for r in rows),
        "partners_or_logos_labelled": sum(r["relation"] in ("partner", "mentioned") and r["labelled"] for r in rows),
        "qualified": len(qualified), "qualified_with_segment_quote": sum(r["membership_quoted"] for r in qualified),
        "qualified_with_workflow_quote": sum(r["works_quoted"] for r in qualified),
        "competitors": sum(r["overlap"] == "same" for r in rows),
        "competitors_at_high_or_medium": [r["name"] for r in rows if r["overlap"] == "same" and r["fit"] in ("High", "Medium")],
        "adjacent_without_work_qualified": [r["name"] for r in rows if r["overlap"] == "adjacent" and not r["expect"] in
                                            ("High", "Medium") and r["fit"] in ("High", "Medium")],
    }


def run_seller(seller):
    with tempfile.TemporaryDirectory() as tmp:
        start = time.monotonic()
        ctx, site, client = context(seller, tmp)
        shown, reads = read_like_an_agent(ctx, seller)
        requests_reading = len([u for u in site.requested if not u.endswith("robots.txt")])
        facts_visible = [f for f in seller["truth"]["facts"] if _visible(f, shown)]
        saved, claimed = save_profile(ctx, seller, shown)
        customers = customer_scores(ctx, seller, claimed)
        segments = choose_segments(ctx, seller)
        rows = qualify(ctx, seller)
        replies = reply_checks(ctx, seller)
        seconds = time.monotonic() - start
    with tempfile.TemporaryDirectory() as tmp2:  # the over-claiming reader, on a fresh context

        ctx2, _, _ = context(seller, tmp2)
        shown2, _ = read_like_an_agent(ctx2, seller)
        _, claimed2 = save_profile(ctx2, seller, shown2, overclaim=True)
        over = customer_scores(ctx2, seller, claimed2)
    with tempfile.TemporaryDirectory() as tmp4:  # the horizontal case, on a fresh context (a full research budget)
        ctx4, _, _ = context(seller, tmp4)
        shown4, _ = read_like_an_agent(ctx4, seller)
        save_profile(ctx4, seller, shown4)
        mix = discovery_mix(ctx4, seller)
    with tempfile.TemporaryDirectory() as tmp3:  # the homepage check misses: does scoring still catch competitors?
        ctx3, _, _ = context(seller, tmp3, blind_lookalike=True)
        shown3, _ = read_like_an_agent(ctx3, seller)
        save_profile(ctx3, seller, shown3)
        blind = prospect_scores(qualify(ctx3, seller))
    extraction = [c for c in client.calls if c["format"] in ("CompanyResearch", "FollowUpResearch")]
    return {
        "seller": seller["company"], "version": VERSION,
        "reading": {"reads": reads, "requests": requests_reading, "chars_shown": sum(len(s) for s in shown),
                    "facts_visible": len(facts_visible), "facts": len(seller["truth"]["facts"]),
                    "names_visible": customers["visible"], "names": customers["named"]},
        "customers_truthful": customers, "customers_overclaiming": over,
        "segments": segments, "prospects": prospect_scores(rows), "rows": rows, "replies": replies, "mix": mix,
        "blind_lookalike": blind,
        "cost": {"extraction_calls": len(extraction), "extraction_usd": round(sum(c["cost_usd"] for c in extraction), 5),
                 "extraction_tokens_in": sum(c["tokens_in"] for c in extraction),
                 "extraction_tokens_out": sum(c["tokens_out"] for c in extraction),
                 "seller_read_tokens": sum(len(s) for s in shown) // 4},
        "seconds": round(seconds, 2),
    }


ROWS = [
    ("Organisations it names that reach the model", lambda r: (r["reading"]["names_visible"], r["reading"]["names"])),
    ("Seller facts that reach the model", lambda r: (r["reading"]["facts_visible"], r["reading"]["facts"])),
    ("Confirmed customers recorded as customers", lambda r: (r["customers_truthful"]["confirmed_found"],
                                                             r["customers_truthful"]["confirmed_true"])),
    ("Relationship right (customer / partner / logo)", lambda r: (r["customers_truthful"]["relationship_right"],
                                                                 r["customers_truthful"]["named"])),
    ("Non-customers kept as customers, truthful reader", lambda r: len(r["customers_truthful"]["taken_for_customers_wrongly"])),
    ("Non-customers kept as customers, over-claiming reader",
     lambda r: len(r["customers_overclaiming"]["taken_for_customers_wrongly"])),
    ("Segment searched first is the supported one", lambda r: r["segments"]["supported_first"]),
    ("Unsupported segment accepted on its own", lambda r: r["segments"]["unsupported_alone_accepted"]),
    ("Prospects classified right", lambda r: (r["prospects"]["classified_right"], r["prospects"]["prospects"])),
    ("Outside the segment, scored High", lambda r: len(r["prospects"]["outside_segment_at_high"])),
    ("Existing customers in the table", lambda r: len(r["prospects"]["existing_customers_in_table"])),
    ("Partners and logos labelled", lambda r: (r["prospects"]["partners_or_logos_labelled"],
                                               r["prospects"]["partners_or_logos"])),
    ("High/Medium with a quoted segment check", lambda r: (r["prospects"]["qualified_with_segment_quote"],
                                                          r["prospects"]["qualified"])),
    ("Segment built on logo-only names accepted alone", lambda r: r["segments"].get("logo_alone_accepted", False)),
    ("Logo-only segment searched first over a supported one",
     lambda r: r["segments"].get("logo_first_when_offered", False)),
    ("Segment with no buyer roles accepted", lambda r: r["segments"]["no_buyer_roles_accepted"]),
    ("Direct competitors at High/Medium", lambda r: (len(r["prospects"]["competitors_at_high_or_medium"]),
                                                    r["prospects"]["competitors"])),
    ("Competitors at High/Medium when the homepage check misses them",
     lambda r: (len(r["blind_lookalike"]["competitors_at_high_or_medium"]), r["blind_lookalike"]["competitors"])),
    ("Adjacent vendors without the workflow at High/Medium",
     lambda r: len(r["prospects"]["adjacent_without_work_qualified"])),
    ("High/Medium with a quoted workflow", lambda r: (r["prospects"]["qualified_with_workflow_quote"],
                                                     r["prospects"]["qualified"])),
    ("Vendors to the function among companies taken (horizontal case)",
     lambda r: (r["mix"]["vendors"], r["mix"]["taken"]) if r["mix"] else (0, 0)),
    ("Industries among companies taken (horizontal case)", lambda r: r["mix"]["industries"] if r["mix"] else 0),
    ("Reply naming a Low/Needs-review company as strongest caught", lambda r: r["replies"]["low_fit_highlight_caught"]),
    ("Reply calling a logo-only name a customer caught", lambda r: r["replies"]["logo_called_customer_caught"]),
    ("Seller read shown to the model (tokens, est.)", lambda r: r["cost"]["seller_read_tokens"]),
    ("Page requests for the seller", lambda r: r["reading"]["requests"]),
    ("Extraction cost per researched company (USD, est.)",
     lambda r: round(r["cost"]["extraction_usd"] / max(1, r["cost"]["extraction_calls"]), 5)),
]


def _cell(v):
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, tuple):
        return f"{v[0]}/{v[1]}"
    return str(v)


def _total(values):
    if all(isinstance(v, bool) for v in values):
        return f"{sum(values)}/{len(values)}"
    if all(isinstance(v, tuple) for v in values):
        return f"{sum(v[0] for v in values)}/{sum(v[1] for v in values)}"
    total = sum(values)
    return str(round(total, 5)) if isinstance(total, float) else str(total)


def compare(before_file, after_file):
    """A markdown table per metric: before → after for each seller, and the total."""
    before, after = json.loads(Path(before_file).read_text()), json.loads(Path(after_file).read_text())
    names = [r["seller"] for r in after]
    lines = ["| Metric | " + " | ".join(names) + " | All |", "|---|" + "---|" * (len(names) + 1)]
    for label, get in ROWS:
        b, a = [get(r) for r in before], [get(r) for r in after]
        cells = [f"{_cell(x)} → {_cell(y)}" if _cell(x) != _cell(y) else _cell(y) for x, y in zip(b, a)]
        if "per researched company" in label:  # an average, not a sum
            tb, ta = round(sum(b) / len(b), 5), round(sum(a) / len(a), 5)
            lines.append(f"| {label} | " + " | ".join(cells) + f" | {tb} → {ta} (mean) |")
            continue
        lines.append(f"| {label} | " + " | ".join(cells) + f" | {_total(b)} → {_total(a)} |")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--json", help="write the results to this file")
    parser.add_argument("--compare", nargs=2, metavar=("BEFORE", "AFTER"), help="print a table of two result files")
    args = parser.parse_args()
    if args.compare:
        print(compare(*args.compare))
        return
    config.DELAY_BETWEEN_REQUESTS = 0
    results = [run_seller(s) for s in SELLERS]
    for r in results:
        rd, ct, ov, sg, pr = (r["reading"], r["customers_truthful"], r["customers_overclaiming"], r["segments"],
                              r["prospects"])
        print(f"== {r['seller']} ({r['version']})")
        print(f"  reading: facts {rd['facts_visible']}/{rd['facts']}, names {rd['names_visible']}/{rd['names']}, "
              f"{rd['reads']} reads, {rd['requests']} requests, {rd['chars_shown']} chars shown")
        print(f"  customers (truthful reader): confirmed {ct['confirmed_found']}/{ct['confirmed_true']}, "
              f"relationship right {ct['relationship_right']}/{ct['relationship_total']}, "
              f"wrongly taken for customers {ct['taken_for_customers_wrongly']}")
        print(f"  customers (over-claiming reader): wrongly kept as customers {ov['taken_for_customers_wrongly']}")
        print(f"  segments: searched first {sg['searched_first']!r} (supported: {sg['supported_first']}); "
              f"unsupported pick alone accepted: {sg['unsupported_alone_accepted']}")
        if sg["priority_reason"]:
            print(f"    {sg['priority_reason']}")
        print(f"  prospects: right {pr['classified_right']}/{pr['prospects']}, outside segment at High "
              f"{pr['outside_segment_at_high']}, existing customers in table {pr['existing_customers_in_table']}, "
              f"partners/logos labelled {pr['partners_or_logos_labelled']}/{pr['partners_or_logos']}, "
              f"qualified with a segment quote {pr['qualified_with_segment_quote']}/{pr['qualified']}")
        for row in r["rows"]:
            print(f"    {row['name']:<28} expect {row['expect']:<9} got {str(row['fit'] or row['excluded']):<40.40}")
        print(f"  cost: {r['cost']}, {r['seconds']}s")
    if args.json:
        Path(args.json).write_text(json.dumps(results, indent=1, ensure_ascii=False, default=str))


if __name__ == "__main__":
    main()
