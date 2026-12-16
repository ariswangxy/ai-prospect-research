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
    assert enrichment.quote_is_supported(Evidence(quote="WE HELP  high-net-worth families plan.", source_url="https://acme.com/"), PAGES)
    assert not enrichment.quote_is_supported(Evidence(quote="We manage $5B", source_url="https://acme.com"), PAGES)


def test_verified_answers_kept():
    answers = enrichment.verify_research(acme_research(), PAGES, ICP)
    assert answers["independent_firm"]["status"] == "confirmed"
    assert answers["us_based"]["status"] == "unknown"


def test_invented_quote_is_downgraded_to_unknown():
    research = acme_research(answers=[answer("independent_firm", "confirmed", "We are proudly independent")])
    answers = enrichment.verify_research(research, PAGES, ICP)
    assert answers["independent_firm"]["status"] == "unknown"
    assert "discarded" in answers["independent_firm"]["note"]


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


def test_quotes_survive_punctuation_and_split_words_but_not_changed_words():
    from types import SimpleNamespace as NS
    from prospect.enrichment import quote_is_supported
    page = NS(url="https://x.org/about", text='We signed a lease for a building ("T he Little Barn ") in Roscoe Village, Chicago.')
    ok = NS(quote="a building ('The Little Barn') in Roscoe Village, Chicago", source_url="https://x.org/about")
    changed = NS(quote="a building ('The Big Barn') in Roscoe Village, Chicago", source_url="https://x.org/about")
    short = NS(quote="T-he", source_url="https://x.org/about")
    assert quote_is_supported(ok, [page]) and not quote_is_supported(changed, [page]) and not quote_is_supported(short, [page])
