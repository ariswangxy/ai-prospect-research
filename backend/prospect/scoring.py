"""Tool: score_company() - deterministic scoring with the approved criteria.

No AI here: points are the weights of confirmed criteria, so every score can be explained
line by line. Three numbers are kept apart:

  score     the qualification points the evidence earns (direct: full, indirect: half);
  coverage  how much of the ICP (by weight) has evidence either way, the confidence in it;
  ceiling   the score if every criterion still missing evidence were confirmed.

Each criterion's evidence is direct, indirect, contradicts (the site shows the company
doesn't meet it) or missing. Missing is never treated as a "no": when it could change the
tier, the fit is "Needs review" instead of a guess. A passage the extractor (or the agent, on
review) judged not to show the criterion counts as missing and is listed as set aside.

Only a contradiction counts against a company (D-015). Research enforces it where answers are
verified (prospect/enrichment.py): a rejection stands only when graded direct (the passage states
the opposite in plain words), and "outside" only with the other kind named; anything less is kept
as a passage set aside or "unclear". Research from before those rules scores exactly as it did.

The separate qualification questions (identity, what it sells, the workflow, the need, the
required criteria, competitor or buyer, what is unknown) are answered in prospect/qualification.py,
each with its evidence level; the gate below reads them. A company whose own website shows it is
another kind of organisation (the kind named, quoted) is Low whatever its points, unless its site
also shows it does the work itself (then a reviewer decides); one whose website doesn't show its
kind can't be High (Needs review instead). Research from before membership was judged has none and
scores as before.
A company the seller's own site names (a partner, a logo, a customer) is scored like any
other; its explanation says so.
"""


from prospect import fact_checks, qualification

# How missing signals affect the fit once every required criterion is confirmed. "settle": the
# fit is the score's tier, and missing evidence only means Needs review when it would otherwise be
# Low. "review" (the rule before, kept for criteria with no required ones): Needs review whenever
# missing evidence could change the tier. evals/scoring_eval.py measures both.
MISSING_SIGNALS = "settle"
# What a required criterion needs. "direct" (the rule): a statement in plain words; anything less is
# Needs review. "strong" (measured in evals/company_facts_eval.py, not adopted, D-023): supporting
# evidence that implies it (indirect) also passes the gate, for half its points, and caps the fit at
# Medium, never High.
REQUIRED_EVIDENCE = "direct"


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


def _kind(status, strength):
    if status == "confirmed":
        return strength
    return "contradicts" if status == "rejected" else "missing"


def strength_of(answer):
    """A confirmed answer's strength. Answers from before evidence strength existed have no
    "strength" key at all and count as direct, as they always did. An answer that has the key
    but no value was never classified: it counts as indirect, never as direct."""
    if answer.get("status") != "confirmed":
        return None
    if "strength" not in answer:
        return "direct"
    return answer["strength"] if answer["strength"] in ("direct", "indirect") else "indirect"


def _points(criterion, evidence):
    """Points and the reason for them, for one criterion."""
    w = criterion.weight
    if evidence == "indirect":
        if criterion.required and REQUIRED_EVIDENCE == "strong":
            return w // 2, "required, implied only: half points, Medium at most"
        if criterion.required:
            return 0, "required, but the evidence only implies it: needs a direct statement"
        return w // 2, "indirect evidence: half points"
    if evidence == "direct":
        return w, "confirmed"
    return 0, "contradicted by the site" if evidence == "contradicts" else "no evidence"


def _tier(points, icp, need_shown, has_need):
    """The tier of a score; High also needs direct evidence of the need, when the ICP names one."""
    tier = fit_tier(points, icp)
    return "Medium" if tier == "High" and has_need and not need_shown else tier


def score_company(company, icp):
    """Score one researched company dict. Returns the fields the UI needs.

    Points: a criterion confirmed directly earns its weight; confirmed only indirectly, half
    its weight (rounded down), or nothing if it is required; contradicted or missing, nothing.
    Fit:
      - a contradicted required criterion: Low;
      - a required criterion not confirmed directly: Needs review;
      - otherwise the tier of the score, except that High needs a need criterion confirmed
        directly (fit alone makes Medium), and Needs review when the evidence so far is Low but
        the missing criteria could lift it (MISSING_SIGNALS). Criteria with no required ones:
        Needs review whenever the missing criteria could change the tier, as before.
    Research from before evidence strength existed counts as direct (an answer with an empty
    strength counts as indirect), and an ICP without required
    criteria or need/fit basis scores as it always did."""
    if company.get("status") == "failed":
        return {"score": None, "coverage": None, "ceiling": None, "fit": "Failed", "review_status": "failed",
                "breakdown": [], "missing": [],
                "explanation": f"Couldn't research this company: {company.get('error') or 'website unavailable'}."}
    if company.get("status") != "done":
        return {"score": None, "coverage": None, "ceiling": None, "fit": None, "review_status": "pending",
                "breakdown": [], "missing": [], "explanation": ""}

    facts = company.get("observations") or []  # company facts the assessment cites (Phase 1a)
    answers, from_facts = fact_checks.support(icp.criteria, company.get("answers") or {}, facts, icp)
    breakdown = []
    for c in icp.criteria:
        a = answers.get(c.id) or {"status": "unknown", "quote": None, "source_url": None, "note": None}
        strength = strength_of(a)
        evidence = _kind(a["status"], strength)
        points, reason = _points(c, evidence)
        unclassified = bool(a["status"] == "confirmed" and (a.get("strength_note") or (
            "strength" in a and a["strength"] not in ("direct", "indirect"))))
        if unclassified:
            reason = "evidence strength wasn't classified: " + reason
        breakdown.append({
            "criterion_id": c.id, "label": c.label, "weight": c.weight, "status": a["status"],
            "level": {"direct": "direct", "indirect": "strong", "contradicts": "contradictory"}.get(
                evidence, "weak" if a.get("set_aside") else "unknown"),
            "points": points, "quote": a.get("quote"), "source_url": a.get("source_url"), "note": a.get("note"),
            "required": c.required, "basis": c.basis, "strength": strength, "evidence": evidence, "reason": reason,
            "unclassified": unclassified,
            "reading": a.get("reading"), "context": a.get("context"), "set_aside": a.get("set_aside"),
            "from_facts": a.get("basis") == "observation", "observation_ids": a.get("observation_ids"),
            "fact_check": a.get("check"),
            "attribution": (a.get("attribution") or {}).get("statement"), "attribution_note": a.get("attribution_note"),
        })

    score = sum(b["points"] for b in breakdown)
    total = sum(b["weight"] for b in breakdown) or 1
    missing_weight = sum(b["weight"] for b in breakdown if b["evidence"] == "missing")
    coverage = round(100 * (total - missing_weight) / total)
    ceiling = score + missing_weight
    required = [b for b in breakdown if b["required"]]
    failed_gate = [b for b in required if b["evidence"] == "contradicts"]
    open_gate = [b for b in required if b["evidence"] == "missing"
                 or (b["evidence"] == "indirect" and REQUIRED_EVIDENCE == "direct")]
    need = [b for b in breakdown if b["basis"] == "need"]
    need_shown = any(b["evidence"] == "direct" for b in need)
    need_possible = need_shown or any(b["evidence"] == "missing" for b in need)
    settled = _tier(score, icp, need_shown, bool(need))
    best = _tier(ceiling, icp, need_possible, bool(need))
    if failed_gate:
        fit, needs_review = "Low", False
    elif open_gate:
        fit, needs_review = "Needs review", True
    elif MISSING_SIGNALS == "settle" and required:
        # Every required criterion is confirmed: the fit is what the evidence shows. Missing
        # signals may still raise it (the explanation says which), but never make it Low.
        needs_review = settled == "Low" and best != "Low"
        fit = "Needs review" if needs_review else settled
    else:
        needs_review = best != settled
        fit = "Needs review" if needs_review else settled

    if fit == "High" and REQUIRED_EVIDENCE == "strong" and any(b["evidence"] == "indirect" for b in required):
        fit = "Medium"  # a required criterion only implied: never High
    explanation = _explain(breakdown, fit, settled, best, score, coverage, ceiling, failed_gate, open_gate,
                           need, need_shown, icp)
    membership = company.get("membership") or {}
    workflow_facts = fact_checks.workflow_support(icp, facts) if facts and not membership.get("workflow_quote") \
        else (None, None)
    answers_q = qualification.assess(company, icp, breakdown, workflow_facts)
    if from_facts:
        explanation += " Company facts used: " + "; ".join(
            f"{c.label}: {from_facts[c.id]['note'].removeprefix('From company facts: ')}"
            f"{' (“' + from_facts[c.id]['quote'][:140] + '”)' if from_facts[c.id]['quote'] else ''}"
            for c in icp.criteria if c.id in from_facts) + "."
    role = answers_q["role"]["answer"]
    if answers_q["identity"]["answer"] == "placeholder":
        explanation = (f"Low fit: {answers_q['identity']['note']}, so its website can't be checked against the "
                       "segment." + _after_head(explanation))
        fit, needs_review = "Low", False
    elif role == "other_kind":
        what = f" (“{membership['quote']}”)" if membership.get("quote") else ""
        kind = f" It is another kind: {membership['other_kind'].rstrip('.')}." if membership.get("other_kind") else ""
        explanation = (f"Low fit: its website shows it isn't one of {icp.summary}{what}, whatever the criteria "
                       "score." + kind + _after_head(explanation))
        fit, needs_review = "Low", False
    elif role == "other_kind_doing_work":
        if fit != "Low":
            kind = (membership.get("other_kind") or f"not one of {icp.summary}").rstrip(".")
            explanation = (f"Needs review: its website shows it is {kind} "
                           f"(“{membership.get('quote')}”), though it also does this work itself "
                           f"(“{_work_shown(membership, answers_q)}”). Check it would buy for its own use."
                           + _after_head(explanation))
            fit, needs_review = "Needs review", True
    elif membership.get("status") == "unclear" and fit == "High":
        explanation = (f"Needs review: High on the criteria, but its website doesn't show it is one of "
                       f"{icp.summary}." + _after_head(explanation))
        fit, needs_review = "Needs review", True
    if (membership and role not in ("other_kind", "other_kind_doing_work")
            and answers_q["identity"]["answer"] != "placeholder"
            and (icp.workflow or icp.seller_offering or icp.offering_terms)):
        fit, needs_review, explanation = _buyer_check(fit, needs_review, explanation, membership, icp, answers_q)
    if note := relation_note(company.get("seller_relation")):
        explanation += " " + note
    return {"score": score, "coverage": coverage, "ceiling": ceiling, "fit": fit,
            "missing_could_change": best != settled,
            "review_status": "needs_review" if needs_review else "complete",
            "breakdown": breakdown, "missing": [b["label"] for b in breakdown if b["evidence"] == "missing"],
            "explanation": explanation, "qualification": answers_q}


def _buyer_check(fit, needs_review, explanation, membership, icp, answers_q):
    """(fit, needs_review, explanation) once what the company sells and does is known.
    - A competitor (its own text names one of the seller's offering terms, quoted; without terms,
      the model's quoted "same"): Low, unless a quoted passage shows it also does the work itself
      (then a reviewer decides, never High or Medium).
    - A possible competitor (judged "same", but no offering term appears): High and Medium become
      Needs review.
    - High and Medium need the workflow shown: a quoted passage (direct). Technology for that work
      observed on its site plus a need criterion confirmed directly (strong) allows Medium, never
      High, and only for a company judged a buyer: an adjacent vendor's tags show its own marketing,
      not this work. Technology alone, or nothing, is Needs review: missing evidence, not evidence
      against."""
    role, level = answers_q["role"], answers_q["workflow"]["level"]
    # The work shown: a verified passage, or, for a company judged a buyer, a stored fact stating it
    # (prospect/fact_checks.py). A fact never rescues a competitor: it may describe the work it sells.
    works = membership.get("workflow_quote") or (_work_shown(membership, answers_q) or None
                                                 if role["answer"] == "buyer" else None)
    sells = (f" (“{membership.get('overlap_quote') or membership.get('quote')}”)"
             if membership.get("overlap_quote") or membership.get("quote") else "")
    named = f", and it names “{role['terms_matched'][0]}”" if role["terms_matched"] else ""
    tech = ", ".join(answers_q["workflow"]["technology"][:3])
    if role["answer"] == "competitor":
        if not works:
            return "Low", False, (f"Low fit: it sells the same kind of offering as the seller{sells}{named}: a "
                                  "competitor, not a buyer, whatever the criteria score." + _after_head(explanation))
        if fit in ("High", "Medium"):
            return "Needs review", True, (f"Needs review: it sells the same kind of offering as the seller{sells}, "
                                          f"though its site shows it does the work itself (“{works}”). Check that "
                                          "it would buy before contacting it." + _after_head(explanation))
    elif role["answer"] == "possible_competitor" and fit in ("High", "Medium"):
        return "Needs review", True, (f"Needs review: {fit} on the criteria, and it may sell the seller's kind of "
                                      f"offering{sells}, though none of the seller's offering terms appears in what it "
                                      "sells. Check it isn't a competitor before contacting it." + _after_head(explanation))
    elif fit in ("High", "Medium") and icp.workflow and not works:
        if level == "strong" and role["answer"] == "buyer":
            fact = next((e for e in answers_q["workflow"]["evidence"] if e.get("observation_ids")), None)
            if fact:
                note = (f" No passage shows it does this work itself, but its company facts imply it "
                        f"({fact['note'].removeprefix('From company facts: ')}): supporting evidence, not proof, so "
                        "it can't be High.")
            else:
                note = (f" No passage shows it does this work itself, but its site loads {tech} and a need "
                        "criterion is confirmed directly: supporting evidence, not proof, so it can't be High.")
            if fit == "High":
                return "Medium", False, ("Medium fit." + note + _after_head(explanation))
            explanation += note
        else:
            loads = (f" Its site loads {tech}: supporting evidence of the activity, not proof that it does this work "
                     "itself." if tech else "")
            return "Needs review", True, (f"Needs review: {fit} on the criteria, but no passage on its site shows it "
                                          f"does this work itself ({icp.workflow.rstrip('.')})." + loads
                                          + _after_head(explanation))
    if membership.get("overlap") == "adjacent" and membership.get("overlap_quote"):
        explanation += (f" It sells to the people who do this work (“{membership['overlap_quote']}”): a buyer only "
                        "for its own use of it.")
    if works and membership.get("benefit") and fit in ("High", "Medium", "Needs review"):
        explanation += f" How it could benefit: {membership['benefit'].rstrip('.')}."
    return fit, needs_review, explanation


def _work_shown(membership, answers_q):
    """The passage showing the company does the work: the research's quote, or a stored fact's."""
    if membership.get("workflow_quote"):
        return membership["workflow_quote"]
    ev = answers_q["workflow"]["evidence"]
    return ev[0]["quote"] if answers_q["workflow"]["level"] == "direct" and ev else ""


def _after_head(explanation):
    """The explanation without its first sentence (the fit), from the score onwards."""
    at = explanation.find(" Score ")
    return explanation[at:] if at >= 0 else ""


def relation_note(relation):
    """One sentence on how the seller's own site names this company, or None."""
    if not relation:
        return None
    name = relation.get("name") or "it"
    return {"customer": f"The seller's site names {name} as a customer.",
            "partner": f"The seller's site names {name} as a partner.",
            "investor": f"The seller's site names {name} as an investor, not a customer.",
            "press": f"{name} wrote about the seller (its site shows it as press), not a customer.",
            "mentioned": f"{name}'s name or logo appears on the seller's site; no relationship is stated."
            }.get(relation.get("relationship"))


def _explain(breakdown, fit, settled, best, score, coverage, ceiling, failed_gate, open_gate, need, need_shown, icp):
    """Why the company got its fit and score, and what evidence is missing, in plain sentences."""
    numbers = f"Score {score}, from evidence on {coverage}% of the criteria (by weight)."
    if failed_gate:
        head = (f"Low fit: the site contradicts required {_join([_quoted(b) for b in failed_gate])}.")
    elif open_gate:
        unknown_gate = [b["label"] for b in open_gate if b["evidence"] == "missing"]
        implied_gate = [b["label"] for b in open_gate if b["evidence"] == "indirect"]
        why = ([f"required {_join(unknown_gate)} {'has' if len(unknown_gate) == 1 else 'have'} no evidence"]
               if unknown_gate else []) + \
              ([f"required {_join(implied_gate)} {'is' if len(implied_gate) == 1 else 'are'} only implied"]
               if implied_gate else [])
        head = f"Needs review: {' and '.join(why)}."
    elif fit == "Needs review":
        head = f"Needs review: {settled} on the evidence so far, but the missing criteria could make it {best}."
    elif need and settled == "Medium" and fit_tier(score, icp) == "High" and not need_shown:
        head = "Medium fit: it fits, but no need criterion is confirmed directly, so it can't be High."
    else:
        head = f"{fit} fit."
    parts = [head, numbers]
    required = [b for b in breakdown if b["required"]]
    if required and not failed_gate and not open_gate:
        parts.append(f"Required criteria confirmed directly: {_join([b['label'] for b in required])}.")

    if need:
        need_points = sum(b["points"] for b in need)
        need_weight = sum(b["weight"] for b in need)
        fit_items = [b for b in breakdown if b["basis"] == "fit"]
        parts.append(f"Need {need_points} of {need_weight} points"
                     + (f", fit {sum(b['points'] for b in fit_items)} of {sum(b['weight'] for b in fit_items)}."
                        if fit_items else "."))

    by = lambda kind: [b for b in breakdown if b["evidence"] == kind]  # noqa: E731
    if by("direct"):
        parts.append(f"Confirmed: {_join([b['label'] for b in by('direct')])}.")
    if by("indirect"):
        parts.append(f"Implied only (half points, none if required): {_join([b['label'] for b in by('indirect')])}.")
    if by("contradicts") and not failed_gate:
        parts.append(f"Contradicted: {_join([_quoted(b) for b in by('contradicts')])}.")
    aside = [b for b in breakdown if b["evidence"] == "missing" and b.get("set_aside")]
    if aside:
        parts.append("Set aside, as it doesn't show the criterion: "
                     + _join([f"{b['label']} (“{b['set_aside']['quote']}”)" for b in aside]) + ".")
    missing = by("missing")
    if missing:
        parts.append(f"No evidence yet: {_join([b['label'] for b in missing])}"
                     + (f" (up to {ceiling - score} more points)." if ceiling > score else "."))
    return " ".join(parts)


def _quoted(b):
    return f"{b['label']} (“{b['quote']}”)" if b.get("quote") else b["label"]
