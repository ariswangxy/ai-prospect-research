from openai.lib._pydantic import to_strict_json_schema

from prospect import enrichment
from prospect.enrichment import CompanyResearch, Evidence
from tests.helpers import ICP, PAGES, FakeClient, acme_research, answer


def test_prompt_fences_website_text_as_untrusted():
    prompt = enrichment.build_prompt(PAGES, ICP)
    fence = prompt.split("<")[1].split(">")[0]
    assert fence.startswith("WEBSITE_DATA_")
    assert prompt.count(fence) == 3  # mentioned once, opened, closed
    assert "financial_advisory_firm: Financial advisory firm" in prompt


def test_quote_check_is_forgiving_about_formatting_only():
    assert enrichment.quote_is_supported(Evidence(quote="WE HELP  families plan.", source_url="https://acme.com/"), PAGES)
    assert not enrichment.quote_is_supported(Evidence(quote="We manage $5B", source_url="https://acme.com"), PAGES)


def test_verified_answers_kept():
    answers = enrichment.verify_research(acme_research(), PAGES, ICP)
    assert answers["estate_planning_services"]["status"] == "confirmed"
    assert answers["employees_11_to_200"]["status"] == "unknown"


def test_invented_quote_is_downgraded_to_unknown():
    research = acme_research(answers=[answer("estate_planning_services", "confirmed", "We are estate experts")])
    answers = enrichment.verify_research(research, PAGES, ICP)
    assert answers["estate_planning_services"]["status"] == "unknown"
    assert "discarded" in answers["estate_planning_services"]["note"]


def test_missing_and_unexpected_criteria_handled():
    research = acme_research(answers=[answer("made_up_criterion", "confirmed", "We help families plan.")])
    answers = enrichment.verify_research(research, PAGES, ICP)
    assert set(answers) == {c.id for c in ICP.criteria}
    assert all(a["status"] == "unknown" for a in answers.values())


def test_unverified_employee_count_is_dropped():
    research = acme_research(employee_count=500, employee_count_text="500 staff",
                             employee_evidence=Evidence(quote="500 staff", source_url="https://acme.com"))
    enrichment.verify_research(research, PAGES, ICP)
    assert research.employee_count is None


def test_enrich_company_returns_profile_answers_and_usage():
    client = FakeClient(acme_research())
    profile, answers, usage = enrichment.enrich_company(PAGES, ICP, client=client, model="m")
    assert profile["company_name"] == "Acme Wealth" and "answers" not in profile
    assert client.calls[0]["text_format"] is CompanyResearch
    assert usage["input_tokens"] == 3000 and usage["cost_usd"] > 0


def test_schema_valid_for_strict_structured_outputs():
    schema = to_strict_json_schema(CompanyResearch)
    assert set(schema["required"]) == set(schema["properties"])
