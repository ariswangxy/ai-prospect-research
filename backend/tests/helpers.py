"""Shared fakes for the AI client and a small researched dataset."""

from types import SimpleNamespace

from prospect.enrichment import CompanyResearch, CriterionAnswer, Evidence
from prospect.icp import DEFAULT_ICP
from prospect.scraper import Page, ScrapeResult

PAGES = [
    Page("https://acme.com", "homepage", "Acme", "Acme Wealth is an independent, fee-only financial advisory firm.\nWe help high-net-worth families plan."),
    Page("https://acme.com/services", "services", "Services", "Comprehensive planning, including estate planning.\nOur team of 40 people works from Denver."),
]


def answer(cid, status="unknown", quote=None, url="https://acme.com", strength=None):
    """A model answer. A confirmed one says direct unless told otherwise, as the live schema requires."""
    return CriterionAnswer(criterion_id=cid, status=status,
                           strength=strength or ("direct" if status == "confirmed" else "none"),
                           evidence=Evidence(quote=quote, source_url=url) if quote else None)


def acme_research(**overrides):
    data = dict(
        company_name="Acme Wealth", industry="Wealth management", overview="Advisory firm.",
        products_and_services=["Planning"], target_customers="Families",
        employee_count=None, employee_count_text=None, employee_evidence=None,
        answers=[
            answer("financial_advisory_firm", "confirmed", "fee-only financial advisory firm"),
            answer("independent_firm", "confirmed", "an independent, fee-only financial advisory firm"),
            answer("serves_hnw_individuals_and_families", "confirmed", "We help high-net-worth families plan."),
            answer("us_based", "unknown"),
        ],
    )
    data.update(overrides)
    return CompanyResearch(**data)


class FakeClient:
    """Stands in for OpenAI(): responses.parse returns a canned object."""

    def __init__(self, parsed):
        self.calls = []
        self.responses = SimpleNamespace(parse=self._parse)
        self._parsed = parsed

    def _parse(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(output_parsed=self._parsed,
                               usage=SimpleNamespace(input_tokens=3000, output_tokens=600))


def fake_scrape(url, **_):
    if "down" in url:
        return ScrapeResult(url, error="Website returned HTTP 403")
    return ScrapeResult(url, pages=PAGES, favicon="https://acme.com/favicon.ico")


ICP = DEFAULT_ICP


def run_views(response):
    """The run views a streaming endpoint sent, one JSON object per line."""
    import json
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("application/x-ndjson")
    return [json.loads(line) for line in response.text.splitlines() if line.strip()]


def start_run(client, body, **kwargs):
    """POST /api/runs and return the run id from the stream's first view."""
    return run_views(client.post("/api/runs", json=body, **kwargs))[0]["id"]
