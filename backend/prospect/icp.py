"""Ideal customer profile (ICP): qualification criteria with scoring weights.

Tool: generate_icp() turns a plain-English description into editable criteria.
The model drafts them; Python enforces the rules (3-6 criteria, integer
weights that total exactly 100, none over 40% when there are three or more,
stable ids).

A criterion is required (an organisation can't be a buyer without it) or a signal (it
makes one a better prospect), and its basis is the customer's need (it has the problem the
offering solves) or the product's fit (it can buy and use the offering). Research made
before these existed reads as all signals with no basis, and scores as it did.
"""

import hashlib
import json
import re
from typing import Literal, Optional

from openai import OpenAI
from pydantic import BaseModel, Field

from prospect import config


class Criterion(BaseModel):
    id: str
    label: str
    description: str = Field(description="What evidence on a company website would confirm this")
    weight: int
    required: bool = False  # a gate: rejected means Low fit, not directly confirmed means Needs review
    basis: Optional[Literal["need", "fit"]] = None  # customer need or product fit; None in older research


class ICP(BaseModel):
    summary: str
    criteria: list[Criterion]
    high_threshold: int = 80
    medium_threshold: int = 50
    # What research needs beyond the criteria to tell a buyer from a look-alike: what the seller
    # sells (a company selling the same is a competitor) and the work a buyer does itself that
    # the offering supports (its own operations, not a product it sells to others).
    seller_offering: Optional[str] = None
    workflow: Optional[str] = None
    # Seller-derived, set with the segment (prospect/toolkit.py): phrases naming the seller's own kind
    # of offering, each supported by the seller's saved profile, so a company whose own text names
    # one is a competitor (prospect/qualification.py); and the technology categories
    # (prospect/data/technology_signatures.json) a company doing the workflow would load on its site.
    offering_terms: list[str] = []
    workflow_technologies: list[str] = []


DEFAULT_ICP = ICP(
    summary="Independent US financial advisory firms serving high-net-worth individuals and families",
    criteria=[
        Criterion(id="financial_advisory_firm", label="Financial advisory firm", weight=35,
                  description="The company provides financial advice or wealth management (e.g. an RIA or advisory firm)."),
        Criterion(id="independent_firm", label="Independent", weight=20,
                  description="The firm describes itself as independent: independently owned, not part of a bank, broker-dealer or insurer."),
        Criterion(id="serves_hnw_individuals_and_families", label="High-net-worth individuals and families", weight=30,
                  description="Its clients include wealthy, high-net-worth or ultra-high-net-worth individuals or families, e.g. explicit HNW language or asset minimums."),
        Criterion(id="us_based", label="Based in the US", weight=15,
                  description="The website shows a US headquarters, US office locations or a US presence."),
    ],
)


def slugify(text):
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")[:48] or "criterion"


def normalize_weights(weights):
    """Scale positive weights to integers that total exactly 100 (largest remainder)."""
    weights = [max(0, w) for w in weights] or []
    total = sum(weights)
    if total == 0:
        weights, total = [1] * len(weights), len(weights)
    raw = [w * 100 / total for w in weights]
    result = [int(r) for r in raw]
    by_remainder = sorted(range(len(raw)), key=lambda i: raw[i] - result[i], reverse=True)
    for i in by_remainder[: 100 - sum(result)]:
        result[i] += 1
    return result


MAX_WEIGHT = 40  # no criterion carries more than 40% of the score, when there are three or more


def cap_weights(weights, cap=MAX_WEIGHT):
    """normalize_weights, then no weight above `cap`: the excess goes to the others in proportion
    to their weights. Leaves weights as normalize_weights gives them when the cap can't be met
    (fewer than three criteria)."""
    result = normalize_weights(weights)
    if len(result) * cap < 100 or max(result, default=0) <= cap:
        return result
    raw = [max(0, w) for w in weights]
    if not sum(raw):
        raw = [1] * len(raw)
    shares, fixed = [r * 100 / sum(raw) for r in raw], set()
    while over := [i for i, s in enumerate(shares) if s > cap and i not in fixed]:
        fixed.update(over)
        rest = [i for i in range(len(shares)) if i not in fixed]
        left, base = 100 - cap * len(fixed), sum(raw[i] for i in rest)
        for i in fixed:
            shares[i] = cap
        for i in rest:
            shares[i] = left * (raw[i] / base if base else 1 / len(rest))
    out = [int(s) for s in shares]
    for i in sorted((i for i in range(len(out)) if out[i] < cap), key=lambda i: out[i] - shares[i])[: 100 - sum(out)]:
        out[i] += 1
    return out


def build_icp(summary, drafts):
    """Make a valid ICP from drafts: (label, description, weight), optionally followed by
    required and basis."""
    drafts = [d for d in drafts if d[0].strip()][:6]
    weights = cap_weights([d[2] for d in drafts])
    criteria, seen = [], set()
    for draft, weight in zip(drafts, weights):
        label, description = draft[0], draft[1]
        required = bool(draft[3]) if len(draft) > 3 else False
        basis = draft[4] if len(draft) > 4 and draft[4] in ("need", "fit") else None
        cid = slugify(label)
        while cid in seen:
            cid += "_2"
        seen.add(cid)
        criteria.append(Criterion(id=cid, label=label.strip(), description=description.strip(), weight=weight,
                                  required=required, basis=basis))
    return ICP(summary=summary.strip(), criteria=criteria)


def criteria_hash(icp):
    """Identifies the questions asked (not the weights), so cached research can
    be re-scored with new weights without calling the API again."""
    payload = [(c.id, c.label, c.description) for c in icp.criteria]
    return hashlib.sha256(json.dumps(payload).encode()).hexdigest()[:16]


# Criteria sent with a request: the editor allows 6 and the agent writes 3-5, so these only stop
# oversized requests (each company researched pays for every criterion's text).
MAX_REQUEST_CRITERIA = 10
MAX_LABEL_CHARS, MAX_TEXT_CHARS = 200, 1000


def validate_icp(icp):
    """Return a list of problems that block a research run (empty = OK)."""
    problems = []
    if len(icp.criteria) > MAX_REQUEST_CRITERIA:
        problems.append(f"Use at most {MAX_REQUEST_CRITERIA} criteria")
    if len(icp.summary) > MAX_TEXT_CHARS or any(
            len(c.id) > MAX_LABEL_CHARS or len(c.label) > MAX_LABEL_CHARS or len(c.description) > MAX_TEXT_CHARS
            for c in icp.criteria):
        problems.append("Shorten the criteria: a label can be 200 characters, a description 1,000")
    if not icp.criteria:
        problems.append("Add at least one criterion")
    if sum(c.weight for c in icp.criteria) != 100:
        problems.append("Weights must total 100")
    if any(c.weight < 0 for c in icp.criteria):
        problems.append("Weights can't be negative")
    if len({c.id for c in icp.criteria}) != len(icp.criteria):
        problems.append("Criteria must be unique")
    return problems


# ---------------------------------------------------------------------------
# Tool: generate_icp
# ---------------------------------------------------------------------------

class _DraftCriterion(BaseModel):
    label: str = Field(description="Short criterion name, 2-5 words")
    description: str = Field(description="What a company's own website must say to confirm it")
    weight: int = Field(description="Relative importance, 5-60")


class _DraftICP(BaseModel):
    summary: str = Field(description="One-line description of the ideal customer")
    criteria: list[_DraftCriterion]


ICP_INSTRUCTIONS = """You turn a salesperson's description of their ideal customer into
qualification criteria for researching companies from their public websites.

Rules:
- One criterion per requirement the description actually states, and nothing else.
  "Independent US financial advisory firms serving high-net-worth families" means
  four criteria: financial advisory firm, independent, serves high-net-worth
  individuals or families, based in the US.
- Never add requirements the user didn't ask for: no company size, location,
  industry, technology or service criteria unless the description mentions them.
- What the salesperson sells is context, not a requirement of the customer.
- People or job titles to contact ("identify their foster coordinators", "find the CFO")
  are found separately: never turn them into criteria.
- Return 2 to 6 criteria, each checkable from a company's own website.
- Put the defining criteria first with the highest weights.
- Describe each criterion precisely so a researcher knows what counts as evidence.
"""


def generate_icp(description, client=None, model=None, usage_out=None):
    """Tool: plain-English ICP description -> structured, weighted criteria."""
    client = client or OpenAI()
    response = client.responses.parse(
        model=model or config.OPENAI_MODEL,
        instructions=ICP_INSTRUCTIONS,
        input=description,
        text_format=_DraftICP,
        temperature=0,
    )
    draft = response.output_parsed
    if usage_out is not None and getattr(response, "usage", None):
        from prospect.pricing import response_cost
        u = response.usage
        usage_out.update(calls=1, input_tokens=u.input_tokens, output_tokens=u.output_tokens,
                         cost_usd=response_cost(response, model or config.OPENAI_MODEL))
    if draft is None or not draft.criteria:
        raise ValueError("Could not generate criteria from that description")
    return build_icp(draft.summary, [(c.label, c.description, c.weight) for c in draft.criteria])
