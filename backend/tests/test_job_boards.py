"""First-party job boards and what postings say about the company (D-024). No network: fixtures."""

import pathlib

import pytest

from prospect import config, fact_checks, job_text, qualification
from prospect.icp import Criterion
from prospect.sources import job_boards

AB_TEXT = """About the role:
Our Digital Growth team brings buyers to Acme through paid media, search and the website.
You'll own what happens next: the webinars and campaigns that turn interest into opportunities.
Responsibilities:
Administer our HubSpot instance and keep lead routing clean.
Build our first field events program from scratch.
Requirements:
5+ years of experience with Marketo or Pardot.
Experience running paid social and ABM programs.
We want a systems thinker who is obsessed with paid media.
About us:
Our platform helps marketing teams run email and webinar campaigns, and it brings Acme to a new buyer."""


def test_statements_are_classified_into_the_five_kinds():
    sts = job_text.statements(AB_TEXT)
    by = {k: next(st for st in sts if st["quote"].startswith(k)) for k in (
        "Our Digital Growth team brings", "Administer our HubSpot instance", "Build our first field events p",
        "5+ years of experience with Ma", "Experience running paid social", "We want a systems thinker who ",
        "Our platform helps marketing t")}
    assert by["Our Digital Growth team brings"]["class"] == "existing_practice"
    assert by["Our Digital Growth team brings"]["channels"] == ["paid_media", "search", "website"]
    assert by["Administer our HubSpot instance"]["class"] == "existing_practice"
    assert by["Administer our HubSpot instance"]["tools"][0]["level"] == "adopted"
    assert by["Build our first field events p"]["class"] == "planned_capability"
    assert by["5+ years of experience with Ma"]["class"] == "skill_requirement"
    assert all(t["level"] == "mentioned" for t in by["5+ years of experience with Ma"]["tools"])
    assert by["Experience running paid social"]["class"] == "skill_requirement"
    assert by["We want a systems thinker who "]["class"] == "skill_requirement"
    assert by["Our platform helps marketing t"]["class"] == "product_capability"


@pytest.mark.parametrize("sentence, tool", [
    ("Generate 15-20 qualified meetings monthly for Account Executives", None),
    ("Qualified candidates will demonstrate depth in security", None),
    ("Strategic growth: Qualified pipeline and revenue from new applications", None),
    ("What Makes You a Qualified Candidate", None),
    ("Monitor models for drift and retrain them", None),
    ("Lead our Strategic Segment for North America", None),
    ("Strong understanding of MPLS and Segment Routing", None),
    ("We are looking for a Deputy Manager to run the platform team", None),
    ("Drive account engagement with senior executives", None),
    ("Keep routing current in Qualified and our chat inbox", "Qualified"),
    ("Experience with Marketo, Salesforce, Segment, Mixpanel or similar", "Segment"),
    ("Maintain onboarding flows via Greenhouse ATS and our HRIS", "Greenhouse"),
    ("Leverage Greenhouse to track candidate progress", "Greenhouse"),
    ("Experience with marketo or hubspot", "Marketo"),
])
def test_a_tool_name_that_is_an_ordinary_word_counts_only_when_written_as_the_name(sentence, tool):
    named = [t for _, t, _ in job_text.tools(sentence, job_text.classify("duty", sentence)) if t]
    assert (tool in named) if tool else named == [], named


def test_ordinary_word_names_are_data_not_code():
    from prospect import technology
    ordinary, excluded = technology.text_names()
    tools = {n.strip() for cat in technology.categories_full().values() for t in cat["tools"] for n in t.split(" / ")}
    assert ordinary and ordinary <= tools and excluded <= tools
    assert '"Qualified"' not in pathlib.Path(job_text.__file__).read_text()  # the list lives in the catalogue


def _posts():
    return [{"id": "1", "title": "Demand Generation Lead", "url": "https://jobs.ashbyhq.com/acme/1", "posted": "2026-12-01",
             "location": "Remote", "department": "Marketing", "employment": "FullTime", "text": AB_TEXT},
            {"id": "2", "title": "Event Server", "url": "https://jobs.ashbyhq.com/acme/2", "posted": "2026-12-02",
             "location": "Denver", "department": "Operations", "employment": "PartTime",
             "text": "Acme is hiring servers. Pay: $18 per hour plus tips."}]


def test_board_postings_become_first_party_observations():
    obs = job_boards.observe(job_boards.Ashby(), "acme", "https://acme.com/careers", _posts())
    posts = [o for o in obs if o["attribute"] == "job_posting"]
    assert {o["value"]["function"] for o in posts} == {"marketing", None} or len(posts) == 2
    assert all(o["value"]["first_party"] and o["verification"] == "verified_quote" for o in obs)
    kinds = {o["value"]["type"] for o in obs if o["attribute"] == "work_type"}
    assert {"part_time", "hourly"} <= kinds
    practices = [o for o in obs if o["attribute"] == "stated_practice"]
    assert {o["value"]["class"] for o in practices} <= set(job_boards.KEPT)
    assert not any("5+ years" in o["evidence"]["quote"] for o in practices)  # skills are only counted
    tech = {(o["value"]["tool"], o["value"]["level"]) for o in obs if o["category"] == "technology"}
    assert ("HubSpot", "adopted_stated") in tech and ("Marketo", "mentioned_in_posting") in tech


def test_boards_are_found_on_the_companys_pages_and_guesses_need_its_name():
    class P:
        url, assets = "https://acme.com/careers", ["https://boards.greenhouse.io/embed/job_board/js?for=acme",
                                                   "https://acme.wd5.myworkdayjobs.com/en-US/External/job/x"]
    found = {(b.kind, loc) for b, loc, _ in job_boards.find_boards([P()])}
    assert found == {("greenhouse", "acme"), ("workday", "acme.wd5.myworkdayjobs.com/External")}
    assert job_boards.guesses("acme-co.com", "Acme Co") == ["acme-co", "acmeco"]
    named = [{"text": "Acme Co is the leading ..."}, {"text": "At Acme Co we ..."}, {"text": "Join us"}]
    assert job_boards.confirmed(named, "Acme Co", "acme-co.com")
    assert not job_boards.confirmed([{"text": "Another company is hiring"}] * 3, "Acme Co", "acme-co.com")
    # The same name on a board is not enough: its page must link the company's own domain.
    assert job_boards.links_to('<a href="https://www.acme-co.com/">Acme Co</a>', "acme-co.com")
    assert not job_boards.links_to('"publicWebsite":"https://www.acme-co.ai/careers"', "acme-co.com")


def crit(label):
    return Criterion(id="c", label=label, description=label, weight=50, required=True, basis=None)


def _stored(obs):
    return [{**o, "id": f"o{i}", "stale": False, "valid_until": None} for i, o in enumerate(obs)]


def test_d024_is_off_until_adopted_and_then_only_existing_first_party_statements_count(monkeypatch):
    obs = _stored(job_boards.observe(job_boards.Ashby(), "acme", "https://acme.com/careers", _posts()))
    monkeypatch.setattr(config, "JOB_TEXT_EVIDENCE", False)
    off = fact_checks.evaluate(crit("Multi-channel campaigns"), obs)
    assert off is None or off["strength"] != "direct"
    tech_off = fact_checks.evaluate(crit("Use of marketing automation tools"), obs)
    assert tech_off is None or tech_off["strength"] == "indirect"
    monkeypatch.setattr(config, "JOB_TEXT_EVIDENCE", True)
    on = fact_checks.evaluate(crit("Multi-channel campaigns"), obs)
    assert (on["status"], on["strength"], on["check"]) == ("confirmed", "direct", "campaign_channels")
    assert "paid media" in on["note"]
    tech_on = fact_checks.evaluate(crit("Use of marketing automation tools"), obs)
    assert (tech_on["strength"], tech_on["check"]) == ("direct", "technology")
    # Campaigns come from marketing postings only, and "paid" criteria need a paid channel stated.
    sales = [{**o, "value": {**o["value"], "function": "sales"}} if o["attribute"] == "stated_practice" else o for o in obs]
    got = fact_checks.evaluate(crit("Multi-channel campaigns"), sales)
    assert got is None or got["strength"] != "direct"
    assert fact_checks.evaluate(crit("Runs paid demand generation"), obs)["strength"] == "direct"
    no_paid = [{**o, "value": {**o["value"], "channels": [c for c in o["value"]["channels"] if c != "paid_media"]}}
               if o["attribute"] == "stated_practice" else o for o in obs]
    got = fact_checks.evaluate(crit("Runs paid demand generation"), no_paid)
    assert got is None or got["strength"] != "direct"
    # A tool a posting only asks candidates to know is never adoption, with or without D-024.
    skill_only = [o for o in obs if not (o["category"] == "technology" and o["value"]["level"] == "adopted_stated")]
    got = fact_checks.evaluate(crit("Use of marketing automation tools"), skill_only)
    assert got is None
    assert not qualification.stored_technology([o for o in skill_only if o["category"] == "technology"])
    # Planned work and product claims never count.
    planned = [{**o, "value": {**o["value"], "class": "planned_capability"}} if o["attribute"] == "stated_practice" else o
               for o in obs]
    got = fact_checks.evaluate(crit("Multi-channel campaigns"), planned)
    assert got is None or got["strength"] != "direct"


def test_a_shared_buyer_persona_in_postings_never_feeds_the_competitor_check():
    source = (pathlib.Path(qualification.__file__)).read_text()
    assert "stated_practice" not in source and "job_text" not in source
    obs = job_boards.observe(job_boards.Ashby(), "acme", "https://acme.com/careers", _posts())
    product = [o for o in obs if o.get("value", {}).get("class") == "product_capability"]
    assert all(o["category"] == "business_activity" for o in product)


@pytest.mark.parametrize("board", job_boards.BOARDS)
def test_every_board_parses_its_public_shape(board):
    samples = {
        "greenhouse": {"jobs": [{"id": 7, "title": "Line Cook", "absolute_url": "https://job-boards.greenhouse.io/a/jobs/7",
                                 "first_published": "2026-11-01T00:00:00Z", "location": {"name": "Austin"},
                                 "departments": [{"name": "Kitchen"}], "content": "&lt;p&gt;Part-time, $17 per hour&lt;/p&gt;"}]},
        "lever": [{"id": "x", "text": "Line Cook", "hostedUrl": "https://jobs.lever.co/a/x", "descriptionPlain": "Shifts",
                   "categories": {"commitment": "Part-time", "location": "Austin", "team": "Kitchen"}, "lists": []}],
        "ashby": {"jobs": [{"id": "y", "title": "Line Cook", "jobUrl": "https://jobs.ashbyhq.com/a/y",
                            "employmentType": "PartTime", "descriptionPlain": "Cook"}]},
        "workday": {"jobPostings": [{"title": "Line Cook", "externalPath": "/job/Austin/Line-Cook_R1",
                                     "timeType": "Part time", "locationsText": "Austin", "bulletFields": ["R1"]}]},
    }
    detail = {"jobPostingInfo": {"jobDescription": "<p>$17 per hour</p>", "timeType": "Part time"}}
    get = lambda url: detail if "/job/" in url else samples[board.kind]  # noqa: E731
    post = lambda url, body: samples[board.kind]  # noqa: E731
    loc = "a.wd1.myworkdayjobs.com/External" if board.kind == "workday" else "a"
    posts, requests = board.fetch(loc, get, post)
    assert posts and posts[0]["title"] == "Line Cook" and requests >= 1
    obs = job_boards.observe(board, loc, "https://a.com/careers", posts)
    assert "part_time" in {o["value"]["type"] for o in obs if o["attribute"] == "work_type"}


def test_job_board_rules_name_no_company_industry_or_seller():
    for name in ("job_text.py", "sources/job_boards.py"):
        text = (pathlib.Path(job_boards.__file__).parents[1] / name).read_text().lower()
        for term in ("nooks", "different.ai", "instawork", "artly", "barista", "stadium"):
            assert term not in text, (name, term)


def test_provider_postings_dedupe_and_count_at_most_as_indirect():
    from prospect.sources import theirstack
    jobs = [{"id": 1, "job_title": "Event Server (Part-Time)", "short_location": "Denver, CO", "date_posted": "2026-10-01",
             "source_url": "https://www.linkedin.com/jobs/view/1", "url": "https://www.linkedin.com/jobs/view/1",
             "description": "$18 per hour", "closed_at": "2026-10-20T00:00:00Z"},
            {"id": 2, "job_title": "Event Server", "short_location": "Denver, CO", "date_posted": "2026-10-05",
             "source_url": "https://indeed.com/viewjob?jk=2", "url": "https://indeed.com/viewjob?jk=2", "description": "",
             "closed_at": None},
            {"id": 3, "job_title": "Event Server", "short_location": "Denver, CO", "date_posted": "2025-01-05",
             "source_url": "https://acme.com/careers/3", "url": "https://acme.com/careers/3", "description": "part-time",
             "closed_at": "2025-02-01T00:00:00Z"}]
    from datetime import date
    roles = theirstack.dedupe(jobs, today=date(2026, 12, 28))
    assert len(roles) == 2  # the 2025 posting is an earlier role; the two 2026 copies are one syndicated role
    current = next(r for r in roles if r["first_posted"] == "2026-10-01")
    assert current["open"] and current["syndicated"] and current["postings"] == 2
    old = next(r for r in roles if r["first_posted"] == "2025-01-05")
    assert not old["open"] and old["closed_at"]
    obs = _stored(theirstack.observe("acme.com", jobs, today=date(2026, 12, 28)))
    assert not theirstack.dedupe(jobs[1:2], today=date(2027, 12, 1))[0]["open"]  # unclosed but past 200 days
    assert all(o["verification"] == "structured_record" for o in obs)
    got = fact_checks.evaluate(crit("Hourly workforce"), obs)
    assert (got["status"], got["strength"]) == ("confirmed", "indirect")
    assert next(o for o in obs if o["value"]["first_posted"] == "2025-01-05")["value"]["own_site_urls"]


def test_the_credit_ceiling_refuses_a_call_before_it_is_made():
    from prospect.sources import theirstack
    calls = []

    def opener(method, url, body, key):
        calls.append(url)
        return 200, {"X-Credits-Charged": str(body.get("limit", 1))}, {"data": []}
    ts = theirstack.TheirStack(ceiling=7, api_key="k", opener=opener)
    ts.call("/v1/jobs/search", {"limit": 5}, limit=5)
    with pytest.raises(theirstack.CreditCeiling):
        ts.call("/v1/jobs/search", {"limit": 5}, limit=5)
    assert len(calls) == 1 and ts.spent == 5
    assert theirstack.TheirStack(ceiling=1, api_key="").available()[0] is False


def test_tool_name_measurement_reproduces_offline():
    from evals import job_text_case_eval
    r = job_text_case_eval.report()
    assert r["unlabelled"] == []
    assert (r["before"]["tool_mentions"], r["before"]["product"]) == (510, 256)
    assert (r["after"]["tool_mentions"], r["after"]["not_product"]) == (221, 1)
    assert r["observations"]["adopted_after"] == 0 and r["observations"]["added"] == []
