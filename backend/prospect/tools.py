"""The agent's tools.

Research pipeline (called by Python, see research.py):
    generate_icp    prospect.icp
    scrape_company  prospect.scraper
    enrich_company  prospect.enrichment
    score_company   prospect.scoring

Follow-up questions (called by the chat agent, see agent.py). These only read
existing research, so follow-ups never re-scrape or pay for re-extraction:
    filter_prospects, explain_score, export_csv
"""

import csv
import io

from prospect.icp import generate_icp  # noqa: F401
from prospect.enrichment import enrich_company  # noqa: F401
from prospect.scoring import score_company  # noqa: F401
from prospect.scraper import scrape_company  # noqa: F401


def _norm(text):
    return " ".join((text or "").lower().split())


def find_company(companies, name_or_domain):
    """Match a company by domain or (partial) name."""
    needle = _norm(name_or_domain)
    for c in companies:
        if needle in (_norm(c["domain"]), _norm(c.get("name"))):
            return c
    for c in companies:
        if needle and (needle in _norm(c.get("name")) or needle in _norm(c["domain"])):
            return c
    return None


def filter_prospects(companies, page_text=None, *, min_score=None, max_score=None, fit=None,
                     review_status=None, criterion=None, criterion_status="confirmed",
                     mentions=None, max_employees=None, min_employees=None, query=None,
                     sort="score_desc", limit=None):
    """Filter and sort researched companies. Returns ids plus notes on companies
    that couldn't be evaluated (e.g. headcount not stated)."""
    page_text = page_text or (lambda domain: "")
    rows, unknown_size = [], []
    for c in companies:
        if c["fit"] in (None, "Failed"):
            continue
        if min_score is not None and c["score"] < min_score:
            continue
        if max_score is not None and c["score"] > max_score:
            continue
        if fit and c["fit"] not in fit:
            continue
        if review_status and c["review_status"] != review_status:
            continue
        if criterion:
            match = [b for b in c["breakdown"]
                     if b["criterion_id"] == criterion or _norm(criterion) in _norm(b["label"])]
            if not match or match[0]["status"] != criterion_status:
                continue
        if mentions:
            haystack = _norm(page_text(c["domain"]) + " " + str(c.get("profile") or ""))
            if _norm(mentions) not in haystack:
                continue
        if max_employees is not None or min_employees is not None:
            count = (c.get("profile") or {}).get("employee_count")
            if count is None:
                unknown_size.append(c["name"])
                continue
            if max_employees is not None and count > max_employees:
                continue
            if min_employees is not None and count < min_employees:
                continue
        if query and _norm(query) not in _norm(c.get("name") + " " + c["domain"]):
            continue
        rows.append(c)

    rows.sort(key=lambda c: c["score"], reverse=(sort != "score_asc"))
    if limit:
        rows = rows[:limit]
    return {
        "count": len(rows),
        "domains": [c["domain"] for c in rows],
        "companies": [{"name": c["name"], "domain": c["domain"], "score": c["score"], "coverage": c.get("coverage"), "fit": c["fit"]} for c in rows],
        "excluded_unknown_size": unknown_size,
    }


def explain_score(companies, company):
    """The evidence behind one company's score."""
    c = find_company(companies, company)
    if c is None:
        return {"error": f"No researched company matches '{company}'"}
    return {
        "name": c["name"], "domain": c["domain"], "score": c["score"], "coverage": c.get("coverage"), "fit": c["fit"],
        "review_status": c["review_status"], "explanation": c["explanation"],
        "ceiling": c.get("ceiling"),
        "criteria": [{"label": b["label"], "status": b["status"], "evidence": b.get("evidence"), "points": b["points"],
                      "weight": b["weight"], "required": b.get("required"), "basis": b.get("basis"),
                      "quote": b["quote"], "reading": b.get("reading"), "source_url": b["source_url"],
                      **({"set_aside": b["set_aside"]} if b.get("set_aside") else {}),
                      **({"attribution_note": b["attribution_note"]} if b.get("attribution_note") else {})}
                     for b in c["breakdown"]],
    }


def export_csv(companies, icp, domains=None):
    """CSV text for the selected companies (all if domains is None), ranked by score."""
    rows = [c for c in companies if domains is None or c["domain"] in domains]
    rows.sort(key=lambda c: -1 if c["score"] is None else c["score"], reverse=True)
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["Company", "Website", "Industry", "Employees",
                     *[c.label for c in icp.criteria],
                     "ICP Score", "Coverage", "Fit", "Research status", "Missing information", "Explanation", "Sources"])
    for c in rows:
        p = c.get("profile") or {}
        status = {b["criterion_id"]: b["status"] for b in c["breakdown"]}
        writer.writerow([
            c.get("name") or c["domain"], c["url"], p.get("industry") or "",
            p.get("employee_count") or p.get("employee_count_text") or "",
            *[status.get(cr.id, "") for cr in icp.criteria],
            "" if c["score"] is None else c["score"],
            "" if c.get("coverage") is None else f"{c['coverage']}%", c["fit"] or "", c["review_status"],
            "; ".join(c["missing"]), c["explanation"], " ".join(pg["url"] for pg in c.get("pages") or []),
        ])
    return out.getvalue()
