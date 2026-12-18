"""Frozen copy of prospect/scoring.py on main (0a586e7, PR #9), for the before/after comparison in
evals/scoring_eval.py. Not used by the product.

Tool: score_company() - deterministic scoring with the approved criteria.

No AI here: points are the weights of confirmed criteria, so every score can
be explained line by line. Fit and coverage are kept apart: coverage is how
much of the ICP (by weight) the website answered either way. Unknown is never
treated as a "no": when the unknowns could change the tier, the fit is
"Needs review" instead of a guess.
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


def _points(criterion, status, strength):
    """Points and the reason for them, for one criterion."""
    w = criterion.weight
    if status == "confirmed" and strength == "indirect":
        if criterion.required:
            return 0, "required, but the evidence only implies it: needs a direct statement"
        return w // 2, "indirect evidence: half points"
    if status == "confirmed":
        return w, "confirmed"
    return 0, "rejected" if status == "rejected" else "unknown"


def score_company(company, icp):
    """Score one researched company dict. Returns the fields the UI needs.

    Points: a criterion confirmed directly earns its weight; confirmed only indirectly, half
    its weight (rounded down), or nothing if it is required; rejected or unknown, nothing.
    Fit: a rejected required criterion means Low. A required criterion not confirmed directly
    means Needs review. Otherwise the tier of the score, or Needs review when the unknown
    criteria could still change it. Research from before evidence strength existed counts as
    direct, and an ICP without required criteria scores as it always did."""
    if company.get("status") == "failed":
        return {"score": None, "coverage": None, "fit": "Failed", "review_status": "failed", "breakdown": [], "missing": [],
                "explanation": f"Couldn't research this company: {company.get('error') or 'website unavailable'}."}
    if company.get("status") != "done":
        return {"score": None, "coverage": None, "fit": None, "review_status": "pending", "breakdown": [], "missing": [],
                "explanation": ""}

    answers = company.get("answers") or {}
    breakdown = []
    for c in icp.criteria:
        a = answers.get(c.id) or {"status": "unknown", "quote": None, "source_url": None, "note": None}
        strength = (a.get("strength") or "direct") if a["status"] == "confirmed" else None
        points, reason = _points(c, a["status"], strength)
        breakdown.append({
            "criterion_id": c.id, "label": c.label, "weight": c.weight, "status": a["status"],
            "points": points, "quote": a.get("quote"), "source_url": a.get("source_url"), "note": a.get("note"),
            "required": c.required, "basis": c.basis, "strength": strength, "reason": reason,
        })

    score = sum(b["points"] for b in breakdown)
    total = sum(b["weight"] for b in breakdown) or 1
    unknown_points = sum(b["weight"] for b in breakdown if b["status"] == "unknown")
    coverage = round(100 * (total - unknown_points) / total)
    required = [b for b in breakdown if b["required"]]
    failed_gate = [b for b in required if b["status"] == "rejected"]
    open_gate = [b for b in required if b["status"] != "rejected" and b["strength"] != "direct"]
    settled = fit_tier(score, icp)
    if failed_gate:
        fit, needs_review = "Low", False
    elif open_gate:
        fit, needs_review = "Needs review", True
    else:
        needs_review = fit_tier(score + unknown_points, icp) != settled
        fit = "Needs review" if needs_review else settled

    confirmed = [b["label"] for b in breakdown if b["status"] == "confirmed" and b["strength"] == "direct"]
    implied = [b["label"] for b in breakdown if b["status"] == "confirmed" and b["strength"] == "indirect"]
    rejected = [b["label"] for b in breakdown if b["status"] == "rejected"]
    missing = [b["label"] for b in breakdown if b["status"] == "unknown"]
    if failed_gate:
        parts = [f"Low fit: required {_join([_quoted(b) for b in failed_gate])} "
                 f"{'is' if len(failed_gate) == 1 else 'are'} rejected. {score} points, {coverage}% coverage."]
    elif open_gate:
        unknown_gate = [b["label"] for b in open_gate if b["status"] == "unknown"]
        implied_gate = [b["label"] for b in open_gate if b["status"] == "confirmed"]
        why = ([f"required {_join(unknown_gate)} {'is' if len(unknown_gate) == 1 else 'are'} unknown"] if unknown_gate else []) + \
              ([f"required {_join(implied_gate)} {'has' if len(implied_gate) == 1 else 'have'} only indirect evidence"]
               if implied_gate else [])
        parts = [f"Needs review: {' and '.join(why)}. {score} points, {coverage}% coverage."]
    elif needs_review:
        parts = [f"{score} verified points, {coverage}% coverage. The missing criteria could change the fit."]
    else:
        parts = [f"{settled} fit: {score} verified points, {coverage}% coverage."]
    if required and not failed_gate and not open_gate:
        parts.append(f"Required criteria confirmed directly: {_join([b['label'] for b in required])}.")
    if confirmed:
        parts.append(f"Confirmed: {_join(confirmed)}.")
    if implied:
        parts.append(f"Implied only (half points, or none if required): {_join(implied)}.")
    if rejected:
        parts.append(f"Rejected: {_join(rejected)}.")
    if missing:
        parts.append(f"Unknown: {_join(missing)}.")

    return {"score": score, "coverage": coverage, "fit": fit,
            "review_status": "needs_review" if needs_review else "complete",
            "breakdown": breakdown, "missing": missing, "explanation": " ".join(parts)}


def _quoted(b):
    return f"{b['label']} (“{b['quote']}”)" if b.get("quote") else b["label"]
