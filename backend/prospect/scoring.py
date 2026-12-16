"""Tool: score_company() - deterministic scoring with the approved criteria.

No AI here: points are the weights of confirmed criteria, so every score can
be explained line by line. Unknown is never treated as a "no"; instead the
company is flagged for review when the unknowns could change its fit tier.
"""


def fit_tier(score, icp):
    if score >= icp.high_threshold:
        return "High"
    if score >= icp.medium_threshold:
        return "Medium"
    return "Low"


def _join(labels):
    if len(labels) <= 1:
        return "".join(labels)
    return ", ".join(labels[:-1]) + " and " + labels[-1]


def score_company(company, icp):
    """Score one researched company dict. Returns the fields the UI needs."""
    if company.get("status") == "failed":
        return {"score": None, "fit": "Failed", "review_status": "failed", "breakdown": [], "missing": [],
                "explanation": f"Couldn't research this company: {company.get('error') or 'website unavailable'}."}
    if company.get("status") != "done":
        return {"score": None, "fit": None, "review_status": "pending", "breakdown": [], "missing": [], "explanation": ""}

    answers = company.get("answers") or {}
    breakdown = []
    for c in icp.criteria:
        a = answers.get(c.id) or {"status": "unknown", "quote": None, "source_url": None, "note": None}
        breakdown.append({
            "criterion_id": c.id, "label": c.label, "weight": c.weight, "status": a["status"],
            "points": c.weight if a["status"] == "confirmed" else 0,
            "quote": a.get("quote"), "source_url": a.get("source_url"), "note": a.get("note"),
        })

    score = sum(b["points"] for b in breakdown)
    fit = fit_tier(score, icp)
    unknown_points = sum(b["weight"] for b in breakdown if b["status"] == "unknown")
    needs_review = fit_tier(score + unknown_points, icp) != fit

    confirmed = [b["label"] for b in breakdown if b["status"] == "confirmed"]
    rejected = [b["label"] for b in breakdown if b["status"] == "rejected"]
    missing = [b["label"] for b in breakdown if b["status"] == "unknown"]
    parts = [f"Scored {score}/100 ({fit} fit)."]
    if confirmed:
        parts.append(f"Confirmed: {_join(confirmed)}.")
    if rejected:
        parts.append(f"Rejected: {_join(rejected)}.")
    if missing:
        parts.append(f"Not stated on the website: {_join(missing)}.")
    if needs_review:
        parts.append("Confirming the missing criteria could change the fit, so it needs review.")

    return {"score": score, "fit": fit, "review_status": "needs_review" if needs_review else "complete",
            "breakdown": breakdown, "missing": missing, "explanation": " ".join(parts)}
