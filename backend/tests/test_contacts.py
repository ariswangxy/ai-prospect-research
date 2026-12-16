"""Contact discovery: extraction, de-duplication, persona matching, email waterfall, pipeline."""

import json
from types import SimpleNamespace

import pytest

from prospect import agent
from prospect.contacts import ContactResearcher, export_contacts_csv, filter_contacts, summarize
from prospect.email_waterfall import Budget, EmailFound, find_work_email
from prospect.personas import classify_ai, classify_rules, department, parse_persona, rank, seniority
from prospect.scraper import PoliteFetcher
from prospect.store import Store
from prospect.team import (ai_extract_people, candidate_team_urls, extract_bio, extract_people, is_work_email_for,
                           looks_like_name, looks_like_title, merge_people)
from tests.fakes import FakeSession

HOME = """<html><body><nav><a href="/about">About</a><a href="/leadership">Leadership</a>
<a href="/careers">Careers</a></nav><p>Acme Wealth</p></body></html>"""

LEADERSHIP = """<html><body>
<header role="banner"><a href="/">Acme</a></header>
<h1>Meet Our Leadership</h1>
<p>We help families plan.</p>
<div class="card"><h3>Jane Doe, CFP®</h3><p>Chief Executive Officer</p><a href="/team/jane-doe">View Profile</a></div>
<div class="card"><h3>John Q. Smith</h3><span>CFA</span><p>Managing Partner</p><a href="/team/john-smith">Learn More</a></div>
<div class="card"><h3>Ana de la Cruz</h3><p>Director of Financial Planning</p></div>
<div class="card"><h3>Client Service</h3><p>Associate Advisor</p></div>
<div class="card"><h3>Bob Lee</h3><p>Client Service Associate</p><a href="mailto:bob.lee@acme.com">Email</a></div>
<a href="mailto:info@acme.com">info@acme.com</a>
<a href="mailto:jane.doe@gmail.com">x</a>
<script type="application/ld+json">{"@context":"https://schema.org","@graph":[{"@type":"Person","name":"Mary Major",
"jobTitle":"Chief Operating Officer","email":"mailto:mmajor@acme.com","sameAs":["https://www.linkedin.com/in/mary-major"]}]}</script>
</body></html>"""

JANE_BIO = """<html><body><h1>Jane Doe</h1>
<p>Jane founded Acme in 2004 and leads the firm's planning practice, working with families across Colorado.</p>
<a href="mailto:jane.doe@acme.com">Email Jane</a><a href="mailto:info@acme.com">General</a>
<a href="https://www.linkedin.com/company/acme">Acme on LinkedIn</a>
<a href="https://www.linkedin.com/in/jane-doe-cfp/">LinkedIn</a></body></html>"""

PAGES = {"https://acme.com": HOME, "https://acme.com/leadership": LEADERSHIP, "https://acme.com/team/jane-doe": JANE_BIO}


def fetcher_factory(pages=PAGES, robots=None):
    session = FakeSession(pages, robots_txt=robots)
    factory = lambda base: PoliteFetcher(base, session=session, url_check=lambda u: None)  # noqa: E731
    factory.session = session
    return factory


def run_view(domains=("acme.com",)):
    return {"id": "r1", "prompt": "Estate planning software for advisory firms",
            "companies": [{"domain": d, "url": f"https://{d}", "name": d.split(".")[0].title(), "status": "done",
                           "fit": "High"} for d in domains]}


@pytest.fixture(autouse=True)
def no_delay(monkeypatch):
    monkeypatch.setattr("prospect.config.DELAY_BETWEEN_REQUESTS", 0)


# --- Phase 1: discovery and extraction ----------------------------------------

def test_names_and_titles():
    assert looks_like_name("Kris Venne, CFP®") and looks_like_name("Blair duQuesnay, CFP® CFA®")
    assert looks_like_name("Ana de la Cruz") and looks_like_name("Jorge Paganín")
    for not_a_name in ("Client Service", "Learn More", "Greater Denver Area", "Wealth Management Team", "OUR LEADERSHIP"):
        assert not looks_like_name(not_a_name)
    assert looks_like_title("CEO") and looks_like_title("Director of Tax Services")
    assert not looks_like_title("I help families plan for the future.") and not looks_like_title("Schedule a Call")


def test_team_page_candidates_prefer_site_links_and_skip_careers():
    urls = candidate_team_urls(HOME, "https://acme.com")
    assert urls[0] == "https://acme.com/leadership"
    assert "https://acme.com/careers" not in urls and "https://acme.com/team" in urls


def test_extracts_people_with_sources_and_profile_links():
    people = {p["name"]: p for p in extract_people(LEADERSHIP, "https://acme.com/leadership", "acme.com")}
    assert set(people) == {"Jane Doe", "John Q. Smith", "Ana de la Cruz", "Bob Lee", "Mary Major"}
    jane = people["Jane Doe"]
    assert jane["title"] == "Chief Executive Officer" and jane["credentials"] == "CFP®"
    assert jane["bio_url"] == "https://acme.com/team/jane-doe" and jane["source_url"] == "https://acme.com/leadership"
    assert people["John Q. Smith"]["title"] == "Managing Partner"  # skips the credential line
    mary = people["Mary Major"]
    assert mary["method"] == "structured data" and mary["linkedin"] == "https://www.linkedin.com/in/mary-major"
    assert mary["emails"][0]["email"] == "mmajor@acme.com"


def test_only_personal_work_emails_at_the_company_domain():
    people = {p["name"]: p for p in extract_people(LEADERSHIP, "https://acme.com/leadership", "acme.com")}
    assert [e["email"] for e in people["Bob Lee"]["emails"]] == ["bob.lee@acme.com"]
    assert people["Jane Doe"]["emails"] == []  # info@ is shared, gmail is personal
    assert is_work_email_for("jdoe@acme.com", "Jane Doe", "acme.com")
    assert not is_work_email_for("info@acme.com", "Jane Doe", "acme.com")
    assert not is_work_email_for("jane.doe@gmail.com", "Jane Doe", "acme.com")
    assert not is_work_email_for("someone@acme.com", "Jane Doe", "acme.com")


def test_bio_page_gives_bio_email_and_linkedin():
    jane = next(p for p in extract_people(LEADERSHIP, "https://acme.com/leadership", "acme.com") if p["name"] == "Jane Doe")
    bio = extract_bio(JANE_BIO, "https://acme.com/team/jane-doe", jane, "acme.com")
    assert bio["bio"].startswith("Jane founded Acme")
    assert bio["emails"] == ["jane.doe@acme.com"]
    assert bio["linkedin"] == "https://www.linkedin.com/in/jane-doe-cfp"


def test_dedupes_across_pages_by_identity():
    a = extract_people(LEADERSHIP, "https://acme.com/leadership", "acme.com")
    b = extract_people("<div><h3>Jane Doe</h3><p>CEO</p></div><div><h3>Bob Lee</h3><p>Associate</p></div>",
                       "https://acme.com/team", "acme.com")
    merged = merge_people([a, b])
    assert sum(p["name"] == "Jane Doe" for p in merged) == 1
    assert len(merged) == len(a)


def test_ai_extraction_keeps_only_names_on_the_page():
    parsed = SimpleNamespace(people=[SimpleNamespace(name="Jane Doe", title="Chief Executive Officer"),
                                     SimpleNamespace(name="Made Up", title="CEO")])
    client = SimpleNamespace(responses=SimpleNamespace(parse=lambda **k: SimpleNamespace(
        output_parsed=parsed, usage=SimpleNamespace(input_tokens=100, output_tokens=20))))
    people, usage = ai_extract_people("Jane Doe\nChief Executive Officer", "https://acme.com/x", client)
    assert [p["name"] for p in people] == ["Jane Doe"] and usage["cost_usd"] > 0


# --- Phase 2: persona matching ------------------------------------------------

def test_parses_natural_language_personas():
    assert parse_persona("Find CEOs, Managing Partners, and Heads of Financial Planning at all high-fit companies.") == \
        ["CEO", "Managing Partner", "Head of Financial Planning"]
    assert parse_persona("decision-makers") == []


def test_seniority_and_department_are_inferred_from_titles():
    assert seniority("Chief Executive Officer") == "Executive" and seniority("Director of Tax") == "Senior"
    assert seniority("Client Service Associate") == "Individual" and department("Senior Wealth Manager") == "Financial planning"


@pytest.mark.parametrize("title, cls", [
    ("Chief Executive Officer", "Decision-maker"),   # CEO == chief executive officer
    ("Managing Partner", "Decision-maker"),
    ("Director of Financial Planning", "Influencer"),  # same function, senior
    ("Chief Compliance Officer", "Influencer"),        # executive, not a target
    ("Client Service Associate", "Other"),
])
def test_rules_classify_against_the_persona(title, cls):
    targets = ["CEO", "Managing Partner", "Head of Financial Planning"]
    assert classify_rules({"title": title}, targets)["persona_fit"] == cls


def test_without_a_persona_executives_are_decision_makers():
    assert classify_rules({"title": "President"}, [])["persona_fit"] == "Decision-maker"


def test_rank_returns_top_n_best_first():
    people = [{"id": str(i), "name": n, "title": t} for i, (n, t) in
              enumerate([("A B", "Client Service Associate"), ("C D", "CEO"), ("E F", "Director of Tax"), ("G H", "COO")])]
    top = rank(people, ["CEO"], per_company=3)
    assert [p["name"] for p in top] == ["C D", "G H", "E F"]
    assert top[0]["seniority"] == "Executive" and top[0]["basis"] == "title rules"


def test_ai_judgements_ignore_unknown_ids_and_are_labelled():
    parsed = SimpleNamespace(people=[
        SimpleNamespace(id="1", persona_fit="Decision-maker", relevance=150, reason="Owns planning."),
        SimpleNamespace(id="zzz", persona_fit="Decision-maker", relevance=90, reason="Invented.")])
    client = SimpleNamespace(responses=SimpleNamespace(parse=lambda **k: SimpleNamespace(
        output_parsed=parsed, usage=SimpleNamespace(input_tokens=10, output_tokens=5))))
    result, _ = classify_ai([{"id": "1", "name": "A B", "title": "COO"}], ["CEO"], "ctx", client)
    assert set(result) == {"1"} and result["1"]["relevance"] == 100 and result["1"]["basis"] == "AI"


# --- Email waterfall -----------------------------------------------------------

class Provider:
    def __init__(self, name, result=None, cost=0.0, boom=False):
        self.name, self.result, self.cost_per_lookup, self.boom, self.calls = name, result, cost, boom, 0

    def enabled(self):
        return True

    def find(self, contact):
        self.calls += 1
        if self.boom:
            raise TimeoutError
        return self.result


class Verifier:
    name, cost_per_check = "Verifier", 0.01

    def __init__(self, status):
        self.status = status

    def enabled(self):
        return True

    def verify(self, email):
        return self.status


def test_waterfall_stops_at_first_hit():
    first, second = Provider("site", EmailFound("a@acme.com", "https://acme.com")), Provider("paid", cost=0.05)
    r = find_work_email({}, [first, second])
    assert r["email"] == "a@acme.com" and r["email_status"] == "Published" and r["email_provider"] == "site"
    assert second.calls == 0 and r["email_cost_usd"] == 0


def test_waterfall_falls_back_past_errors_and_reports_unavailable():
    r = find_work_email({}, [Provider("down", boom=True), Provider("empty")])
    assert r["email"] is None and r["email_status"] == "Unavailable"
    assert [a["outcome"] for a in r["email_attempts"]] == ["error: TimeoutError", "not found"]


def test_only_a_verifier_can_mark_verified():
    found = Provider("site", EmailFound("a@acme.com", "u"))
    assert find_work_email({}, [found], Verifier("Verified"))["email_status"] == "Verified"
    assert find_work_email({}, [found], Verifier("Catch-all"))["email_status"] == "Catch-all"
    assert find_work_email({}, [found], Verifier("nonsense"))["email_status"] == "Unverified"


def test_budget_skips_paid_providers():
    paid = Provider("paid", EmailFound("a@acme.com", None), cost=1.0)
    r = find_work_email({}, [paid], budget=Budget(limit_usd=0.5))
    assert paid.calls == 0 and r["email_status"] == "Unavailable" and "budget" in r["email_attempts"][0]["outcome"]


# --- Pipeline ---------------------------------------------------------------------

def researcher(tmp_path, factory=None):
    store = Store(tmp_path / "c.db")
    return ContactResearcher(store, fetcher_factory=factory or fetcher_factory(), ai_enabled=lambda: False), store


def test_end_to_end_finds_ranks_and_enriches(tmp_path):
    r, store = researcher(tmp_path)
    job = r.start(run_view(), "CEOs and Managing Partners", ["acme.com"], background=False)
    contacts = store.contacts("r1")
    assert job["state"] == "done" and job["companies"]["acme.com"]["status"] == "done"
    assert [c["name"] for c in contacts] == ["Jane Doe", "John Q. Smith", "Mary Major"]
    jane = contacts[0]
    assert jane["persona_fit"] == "Decision-maker" and jane["email"] == "jane.doe@acme.com"
    assert jane["email_status"] == "Published" and jane["email_source_url"] == "https://acme.com/team/jane-doe"
    assert jane["linkedin"] == "https://www.linkedin.com/in/jane-doe-cfp" and jane["bio"]
    assert contacts[1]["email_status"] == "Unavailable" and contacts[1]["email"] is None
    assert job["summary"] == ("Found 3 contacts across 1 company. "
                              "2 have published work email and 1 has no available email.")


def test_second_search_reuses_cached_pages(tmp_path):
    factory = fetcher_factory()
    r, store = researcher(tmp_path, factory)
    r.start(run_view(), "CEO", ["acme.com"], background=False)
    before = len(factory.session.requested)
    job = r.start(run_view(), "COO", ["acme.com"], background=False)
    assert len(factory.session.requested) == before and job["companies"]["acme.com"]["cached"]
    assert store.contacts("r1")[0]["name"] == "Mary Major"


def test_robots_txt_is_respected(tmp_path):
    r, store = researcher(tmp_path, fetcher_factory(robots="User-agent: *\nDisallow: /"))
    job = r.start(run_view(), "CEO", ["acme.com"], background=False)
    assert job["companies"]["acme.com"]["status"] == "failed" and "robots" in job["companies"]["acme.com"]["error"]
    assert store.contacts("r1") == []


def test_company_without_team_page(tmp_path):
    r, _ = researcher(tmp_path, fetcher_factory({"https://acme.com": "<p>Hello</p>"}))
    job = r.start(run_view(), "CEO", ["acme.com"], background=False)
    assert job["companies"]["acme.com"]["status"] == "no_people"
    assert "doesn’t list a team publicly" in job["summary"]


def test_rerank_uses_cache_without_fetching(tmp_path):
    factory = fetcher_factory()
    r, store = researcher(tmp_path, factory)
    r.start(run_view(), "CEO", ["acme.com"], background=False)
    before = len(factory.session.requested)
    out = r.rerank(run_view(("acme.com", "other.com")), "Director of Financial Planning", ["acme.com", "other.com"])
    assert out["not_researched"] == ["other.com"] and len(factory.session.requested) == before
    assert store.contacts("r1")[0]["name"] == "Ana de la Cruz"


def test_filters_and_export(tmp_path):
    r, store = researcher(tmp_path)
    r.start(run_view(), "CEO", ["acme.com"], background=False)
    contacts = store.contacts("r1")
    published = filter_contacts(contacts, email_status=["Published"])
    assert published["count"] == 2
    csv_text = export_contacts_csv(contacts, published["ids"])
    assert csv_text.count("\n") == 3 and "Persona fit (inferred)" in csv_text and "jane.doe@acme.com" in csv_text


def test_summary_counts_come_from_results():
    job = {"companies": {"a.com": {"status": "done"}, "b.com": {"status": "failed"}}}
    contacts = [{"domain": "a.com", "email_status": "Verified"}, {"domain": "a.com", "email_status": "Unavailable"}]
    assert summarize(job, contacts) == ("Found 2 contacts across 1 company. 1 has a verified work email and "
                                        "1 has no available email. 1 website couldn’t be read.")


# --- Agent ---------------------------------------------------------------------------

def chat_ctx(tmp_path):
    r, store = researcher(tmp_path)
    view = {**run_view(), "contacts": []}
    from api import scope_domains
    return agent.ChatContext("r1", view["companies"], None, lambda d: "", view=view, contacts=r, scope=scope_domains), store


def test_offline_agent_finds_filters_and_exports_contacts(tmp_path, monkeypatch):
    ctx, store = chat_ctx(tmp_path)
    reply = agent.offline_chat(ctx, "Find decision-makers at all high-fit companies.")
    action = reply["actions"][0]
    assert reply["reply"].startswith("Looking for CEO, Founder") and action["type"] == "find_contacts"
    # The browser then starts the search as a streaming request; do the same here.
    ctx.researcher.start(ctx.view, action["persona"], action["domains"], background=False)
    assert len(store.contacts("r1")) == 3

    ctx.actions = []
    reply = agent.offline_chat(ctx, "Show me only contacts with verified work emails.")
    assert "None are verified" in reply["reply"] and reply["actions"][0]["ids"] == []

    ctx.actions = []
    reply = agent.offline_chat(ctx, "Who is most likely to purchase estate planning software?")
    assert "Jane Doe" in reply["reply"] and "inferred" in reply["reply"]

    ctx.actions = []
    reply = agent.offline_chat(ctx, "Export all qualified contacts.")
    assert reply["actions"][0]["type"] == "export" and "contacts.csv" in reply["actions"][0]["url"]


def test_agent_tools_never_invent_contacts(tmp_path):
    ctx, _ = chat_ctx(tmp_path)
    assert "error" in ctx.call("enrich_work_email", {"contact": "Nobody Here"})
    assert "error" in ctx.call("extract_team_members", {"company": "acme"})


def test_contact_tool_specs_are_strict():
    for spec in agent.CONTACT_TOOL_SPECS:
        assert spec["strict"] and set(spec["parameters"]["required"]) == set(spec["parameters"]["properties"])
    json.dumps(agent.TOOL_SPECS)


def test_service_pages_are_not_team_pages():
    home = ('<a href="/wealth-management/estate-planning">Estate</a><a href="/financial-advisors-in-boston">Boston</a>'
            '<a href="/team">Our Team</a><a href="/our-story/leadership">Leadership</a>')
    urls = candidate_team_urls(home, "https://acme.com")
    assert urls[:2] == ["https://acme.com/our-story/leadership", "https://acme.com/team"]
    assert not any("wealth-management" in u or "boston" in u for u in urls)


def test_board_members_employed_elsewhere_are_dropped():
    from prospect.team import works_elsewhere
    assert works_elsewhere("CEO, Engaging.io", "HubSpot", "hubspot.com")
    assert not works_elsewhere("President, Wealth Enhancement Trust Services", "Wealth Enhancement", "wealthenhancement.com")
    assert not works_elsewhere("Co-Founder, CEO", "HubSpot", "hubspot.com")


def test_senior_roles_outside_the_target_area_are_not_influencers():
    assert classify_rules({"title": "Art Director"}, ["CEO", "Head of Financial Planning"])["persona_fit"] == "Other"
    assert classify_rules({"title": "Director of Wealth Planning"}, ["CEO", "Head of Financial Planning"])["persona_fit"] == "Influencer"
