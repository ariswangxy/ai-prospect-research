"""Ideal customer profile (ICP): qualification criteria with scoring weights.

Tool: generate_icp() turns a plain-English description into editable criteria.
The model drafts them; Python enforces the rules (3-6 criteria, integer
weights that total exactly 100, stable ids).
"""

import hashlib
import json
import re

from openai import OpenAI
from pydantic import BaseModel, Field

from prospect import config


class Criterion(BaseModel):
    id: str
    label: str
    description: str = Field(description="What evidence on a company website would confirm this")
    weight: int


class ICP(BaseModel):
    summary: str
    criteria: list[Criterion]
    high_threshold: int = 80
    medium_threshold: int = 50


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


def build_icp(summary, drafts):
    """Make a valid ICP from (label, description, weight) drafts."""
    drafts = [d for d in drafts if d[0].strip()][:6]
    weights = normalize_weights([d[2] for d in drafts])
    criteria, seen = [], set()
    for (label, description, _), weight in zip(drafts, weights):
        cid = slugify(label)
        while cid in seen:
            cid += "_2"
        seen.add(cid)
        criteria.append(Criterion(id=cid, label=label.strip(), description=description.strip(), weight=weight))
    return ICP(summary=summary.strip(), criteria=criteria)


def criteria_hash(icp):
    """Identifies the questions asked (not the weights), so cached research can
    be re-scored with new weights without calling the API again."""
    payload = [(c.id, c.label, c.description) for c in icp.criteria]
    return hashlib.sha256(json.dumps(payload).encode()).hexdigest()[:16]


def validate_icp(icp):
    """Return a list of problems that block a research run (empty = OK)."""
    problems = []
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
