"""Shared fakes for the AI client and a small researched dataset."""

from types import SimpleNamespace

from prospect.enrichment import CompanyResearch, CriterionAnswer, Evidence
from prospect.icp import DEFAULT_ICP
from prospect.scraper import Page, ScrapeResult

PAGES = [
    Page("https://acme.com", "homepage", "Acme", "Acme Wealth is a fee-only financial advisory firm.\nWe help families plan."),
    Page("https://acme.com/services", "services", "Services", "Comprehensive planning, including estate planning.\nOur team of 40 people."),
]


def answer(cid, status="unknown", quote=None, url="https://acme.com"):
    return CriterionAnswer(criterion_id=cid, status=status,
                           evidence=Evidence(quote=quote, source_url=url) if quote else None)


def acme_research(**overrides):
    data = dict(
        company_name="Acme Wealth", industry="Wealth management", overview="Advisory firm.",
        products_and_services=["Planning"], target_customers="Families",
        employee_count=None, employee_count_text=None, employee_evidence=None,
        answers=[
            answer("financial_advisory_firm", "confirmed", "a fee-only financial advisory firm"),
            answer("serves_individuals_and_families", "confirmed", "We help families plan."),
            answer("comprehensive_financial_planning", "confirmed", "Comprehensive planning", "https://acme.com/services"),
            answer("estate_planning_services", "confirmed", "including estate planning", "https://acme.com/services"),
            answer("employees_11_to_200", "unknown"),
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


def fake_scrape(url):
    if "down" in url:
        return ScrapeResult(url, error="Website returned HTTP 403")
    return ScrapeResult(url, pages=PAGES, favicon="https://acme.com/favicon.ico")


ICP = DEFAULT_ICP
