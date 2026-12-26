"""Checks on what a reply claims, against the stored records (no AI).

Two claims the instructions forbid and a reader can't check: presenting a company as strong while
its fit is Needs review or Low, and saying an organisation the seller names buys or uses the
offering when the seller's own site doesn't show that (only its logo, or a partner, investor or
press mention). A reply that makes either is sent back once with the reason (Policy.review).
"""

import re

from prospect.customers import contains

QUALIFIED = ("High", "Medium")
# Words that present a company as a good prospect.
_HIGHLIGHT = re.compile(r"\b(stands? out|stood out|standouts?|strong(est)?|top|best|promising|great fit|ideal|"
                        r"excellent|leading|prime|first choice|front-?runners?|most likely|good fit|perfect fit|"
                        r"key prospects?|worth (contacting|pursuing))\b", re.I)
# Words that say an organisation buys or uses the seller's offering.
_RELATION = re.compile(r"\b(customers?|clients?|uses?|used by|using|deployed|deploys|works? with|trusted by|chose|"
                       r"adopted|relies on|rely on|buys?|bought|signed)\b", re.I)
# A sentence that already says the relationship isn't confirmed.
_HEDGED = re.compile(r"\b(logos?|shown|appears?|mentions?|mentioned|not (a )?confirmed|unconfirmed|no relationship|"
                     r"unverified|only names?)\b", re.I)
_SENTENCE = re.compile(r"(?<=[.!?])\s+|\n+")


def _sentences(text):
    return [s.strip() for s in _SENTENCE.split(text or "") if s.strip()]


def _label(c):
    return c.get("name") or c["domain"].split(".")[0]


def false_highlights(reply, companies):
    """[(company, sentence)]: a company below Medium named in a sentence that presents it as strong."""
    out = []
    for s in _sentences(reply):
        if not _HIGHLIGHT.search(s):
            continue
        for c in companies:
            if c.get("fit") not in QUALIFIED and c.get("fit") and (contains(s, _label(c)) or c["domain"] in s):
                out.append((c, s))
    return out


def unsupported_relations(reply, seller):
    """[(record, sentence)]: an organisation the seller names, said to buy or use its offering, when the
    seller's site only shows it as a logo, partner, investor or press (or the record is unverified)."""
    seller = seller or {}
    company = (seller.get("company") or "").strip()
    records = [r for r in seller.get("customers") or []
               if not (r.get("relationship") == "customer" and r.get("verified"))]
    out = []
    for s in _sentences(reply):
        if not _RELATION.search(s) or _HEDGED.search(s):
            continue
        about_seller = (company and contains(s, company)) or re.search(r"\b(its|their)\b", s, re.I)
        if not about_seller:
            continue
        for r in records:
            if contains(s, r["name"]):
                out.append((r, s))
    return out


def reply_problems(reply, session, store):
    """A reason to send the reply back, or None."""
    from prospect.research import run_view
    companies = []
    for run_id in session.get("runs") or []:
        run = store.get_run(run_id)
        companies += (run_view(run, store) if run else {}).get("companies", [])
    problems = []
    seen = set()
    for c, _ in false_highlights(reply, companies):
        if c["domain"] not in seen:
            seen.add(c["domain"])
            problems.append(f"{_label(c)} is {c['fit']} (score {c.get('score')})")
    reasons = []
    if problems:
        reasons.append("The reply presents " + "; ".join(problems) + " as a strong prospect. Present only High or "
                       "Medium companies that way; for the others say what evidence is missing.")
    claimed = {}
    for r, _ in unsupported_relations(reply, session.get("seller")):
        claimed.setdefault(r["name"], r)
    if claimed:
        what = "; ".join(f"{name} ({'unverified' if r.get('relationship') == 'customer' else 'its site shows it as ' + _as(r)})"
                         for name, r in claimed.items())
        reasons.append(f"The reply says the seller's offering is bought or used by {what}. Only confirmed "
                       "customers may be described that way: name the others as logos, partners, investors or "
                       "press, or leave them out.")
    return " ".join(reasons) or None


def _as(record):
    return {"mentioned": "a logo or name only", "partner": "a partner", "investor": "an investor",
            "press": "press"}.get(record.get("relationship"), record.get("relationship") or "a name")
