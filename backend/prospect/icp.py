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
    summary="Independent financial advisory firms serving individuals and families",
    criteria=[
        Criterion(id="financial_advisory_firm", label="Financial advisory firm", weight=35,
                  description="The company provides financial advice or wealth management (e.g. an RIA or advisory firm)."),
        Criterion(id="serves_individuals_and_families", label="Serves individuals and families", weight=25,
                  description="The company's clients include individuals, households or families, not only businesses or institutions."),
        Criterion(id="comprehensive_financial_planning", label="Comprehensive financial planning", weight=20,
                  description="Offers holistic planning across areas like retirement, investments, tax, insurance and estate, not just investment management."),
        Criterion(id="estate_planning_services", label="Estate planning services", weight=10,
                  description="Offers or coordinates estate planning (wills, trusts, legacy or estate strategies)."),
        Criterion(id="employees_11_to_200", label="11–200 employees", weight=10,
                  description="The website states a headcount between 11 and 200. A lower bound like 'over 100' does not confirm this."),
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
    weight: int = Field(description="Relative importance, 5-40")


class _DraftICP(BaseModel):
    summary: str = Field(description="One-line description of the ideal customer")
    criteria: list[_DraftCriterion]


ICP_INSTRUCTIONS = """You turn a salesperson's description of their ideal customer into
qualification criteria for researching companies from their public websites.

Rules:
- Return 4 to 6 criteria. Each must be checkable from a company's own website
  (services, customers, size, location), not from private data.
- Put the most important, defining criteria first with the highest weights.
- Use a size criterion (e.g. "11–200 employees") only if size is mentioned or clearly implied.
- Describe each criterion precisely so a researcher knows what counts as evidence.
"""


def generate_icp(description, client=None, model=None):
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
    if draft is None or not draft.criteria:
        raise ValueError("Could not generate criteria from that description")
    return build_icp(draft.summary, [(c.label, c.description, c.weight) for c in draft.criteria])
