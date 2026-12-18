"""Contact discovery reliability: wrong-company people, former roles, role relevance, pagination,
sitemaps, parallel profile pages, slow sites, kept contacts and consistent counts."""

import csv
import io
import threading
import time

import pytest
import requests

from prospect import config
from prospect.contacts import TEAM_VERSION, ContactResearcher, export_contacts_csv, summarize
from prospect.personas import classify_rules
from prospect.scraper import PoliteFetcher
from prospect.store import Store
from prospect.team import (extract_people, is_former, match_bio_url, next_page_urls, sitemap_bio_urls,
                           sitemap_team_pages, works_elsewhere)
from tests.fakes import FakeResponse, FakeSession

TARGETS = "CEO, Founder, President, Managing Partner, Head of Financial Planning"


@pytest.fixture(autouse=True)
def no_delay(monkeypatch):
    monkeypatch.setattr("prospect.config.DELAY_BETWEEN_REQUESTS", 0)


class Site(FakeSession):
    """Serves .xml as XML. `down`: every request fails to connect. `slow`: seconds per page."""

    def __init__(self, pages, robots_txt=None, down=False, slow=0.0):
        super().__init__(pages, robots_txt)
        self.down, self.slow = down, slow
        self.lock, self.active, self.most, self.starts = threading.Lock(), 0, 0, []

    def get(self, url, timeout=None):
        if self.down and not url.endswith("/robots.txt"):
            self.requested.append(url)
            raise requests.ConnectionError("connection refused")
        with self.lock:
            self.active += 1
            self.most = max(self.most, self.active)
            self.starts.append((url, time.monotonic()))
        try:
            if self.slow and not url.endswith("/robots.txt"):
                time.sleep(self.slow)
            response = super().get(url, timeout)
            if url.endswith(".xml") and response.status_code == 200:
                response.headers = {"Content-Type": "application/xml"}
            return response
        finally:
            with self.lock:
                self.active -= 1


def researcher(store, session):
    return ContactResearcher(store, fetcher_factory=lambda base: PoliteFetcher(base, session=session,
                                                                               url_check=lambda u: None),
                             ai_enabled=lambda: False)


def run_of(store, domain="acme.com", name="Acme", segment="Independent advisory firms", run_id=None):
    companies = [{"domain": domain, "url": f"https://{domain}", "name": name, "status": "done", "fit": "High"}]
    run_id = run_id or store.create_run("Estate planning software", __import__("prospect.icp", fromlist=["DEFAULT_ICP"])
                                        .DEFAULT_ICP, companies, source="live")
    return {"id": run_id, "prompt": "Estate planning software", "companies": companies, "icp": {"summary": segment}}


def find(store, session, view, persona=TARGETS):
    researcher(store, session).start(view, persona, [c["domain"] for c in view["companies"]], background=False)
    return store.get_contact_job(view["id"]), store.contacts(view["id"])


def card(name, title, href=None):
    link = f'<a href="{href}">View profile</a>' if href else ""
    return f'<div class="card"><h3>{name}</h3><p>{title}</p>{link}</div>'


HOME = '<html><body><nav><a href="/team">Our Team</a></nav><p>Acme Wealth</p></body></html>'


# ---------------------------------------------------------------------------
# Wrong-company people and testimonials
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("title, elsewhere", [
    ("CEO at Box", True), ("Founder @ Cal.com", True), ("CEO, Engaging.io", True), ("VP Sales | Regal", True),
    ("CTO - Acme", False), ("VP, Engineering", False), ("Director, Business Development", False),
    ("Head of Sales - EMEA", False), ("Partner, Wealth Management", False), ("Co-founder & CEO", False),
    ("Chair of the Investment Committee and Chief Strategist", False)])
def test_a_title_naming_another_employer_is_caught(title, elsewhere):
    assert works_elsewhere(title, "Acme", "acme.com") is elsewhere


def test_quotes_and_testimonial_blocks_are_not_read_as_staff():
    html = ("<html><body>" + card("Jane Doe", "Chief Executive Officer")
            + '<blockquote><p>Aaron Levie</p><p>Chief Executive Officer</p></blockquote>'
            + '<section class="customer-testimonials">' + card("Alex Levin", "Chief Executive Officer") + "</section>"
            + '<div id="quote-carousel">' + card("Peer Richelsen", "Founder") + "</div></body></html>")
    assert [p["name"] for p in extract_people(html, "https://acme.com/about", "acme.com")] == ["Jane Doe"]


def test_a_page_of_customer_quotes_is_skipped(tmp_path):
    """Retell's partners page: 'CEO at Box', 'CEO at Regal'... with no quote markup at all."""
    quotes = "<html><body>" + "".join(card(n, f"CEO at {c}") for n, c in
                                       [("Aaron Levie", "Box"), ("Alex Levin", "Regal"), ("Peer Richelsen", "Cal")])
    home = '<html><body><a href="/partners">Partners</a><a href="/about">About</a></body></html>'
    site = Site({"https://acme.com": home, "https://acme.com/partners": quotes + "</body></html>",
                 "https://acme.com/about": "<html><body>" + card("Jane Doe", "Co-founder & CEO") + "</body></html>"})
    store = Store(tmp_path / "c.db")
    job, contacts = find(store, site, run_of(store))
    assert [c["name"] for c in contacts] == ["Jane Doe"]
    assert store.get_team("acme.com")["skipped_pages"] == ["https://acme.com/partners"]


def test_former_retired_and_emeritus_roles_are_left_out(tmp_path):
    assert [is_former(t) for t in ("Chairman Emeritus", "Former CEO", "Retired Partner", "Ex-CTO",
                                   "Executive Director", "Founder")] == [True, True, True, True, False, False]
    team = "<html><body>" + card("Roland Temme", "Chairman Emeritus") + card("Mary Old", "Former CEO") \
        + card("Diane Stinton", "Chief Executive Officer") + "</body></html>"
    site = Site({"https://acme.com": HOME, "https://acme.com/team": team})
    store = Store(tmp_path / "c.db")
    _, contacts = find(store, site, run_of(store))
    assert [c["name"] for c in contacts] == ["Diane Stinton"]


# ---------------------------------------------------------------------------
# Role relevance
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("title, fit", [
    ("Board Member", "Other"), ("Investor", "Other"), ("Independent Director", "Other"),
    ("Co-founder & Board Member", "Decision-maker"), ("Chairman of the Board", "Influencer"),
    ("Chief People Officer", "Other"), ("Chief Marketing Officer", "Other"),
    ("Chief Compliance Officer", "Influencer"), ("Chief Financial Officer", "Influencer"),
    ("President & CEO", "Decision-maker")])
def test_role_relevance(title, fit):
    targets = [t.strip() for t in TARGETS.split(",")]
    assert classify_rules({"title": title}, targets)["persona_fit"] == fit


def test_without_a_persona_executives_are_still_decision_makers():
    assert classify_rules({"title": "Chief Marketing Officer"}, [])["persona_fit"] == "Decision-maker"


# ---------------------------------------------------------------------------
# Pagination
# ---------------------------------------------------------------------------

def test_next_page_links_are_found():
    html = ('<html><head><link rel="next" href="/team/page/2/"></head><body>'
            '<a href="/team?page=3">3</a><a href="/blog?page=2">Blog</a><a href="/team/load">Load more</a></body></html>')
    assert next_page_urls(html, "https://acme.com/team") == [
        "https://acme.com/team/page/2", "https://acme.com/team?page=3", "https://acme.com/team/load"]


def test_a_paged_team_listing_is_followed_to_its_leaders(tmp_path):
    page1 = ('<html><body>' + card("Aaron Able", "Associate Advisor") + card("Abby Baker", "Tax Associate")
             + '<a href="/team?page=2">Next</a></body></html>')
    page2 = '<html><body>' + card("Zoe Chen", "Chief Executive Officer") + card("Zack Doe", "Paraplanner") + '</body></html>'
    site = Site({"https://acme.com": HOME, "https://acme.com/team": page1, "https://acme.com/team?page=2": page2})
    store = Store(tmp_path / "c.db")
    _, contacts = find(store, site, run_of(store))
    assert [c["name"] for c in contacts] == ["Zoe Chen"]
    assert store.get_team("acme.com")["pages"] == ["https://acme.com/team"]


def test_pagination_stops_when_a_page_repeats_and_is_bounded(tmp_path, monkeypatch):
    same = '<html><body>' + card("Aaron Able", "Chief Executive Officer") + '<a rel="next" href="/team/page/2">n</a></body></html>'
    site = Site({"https://acme.com": HOME, "https://acme.com/team": same, "https://acme.com/team/page/2": same})
    store = Store(tmp_path / "c.db")
    find(store, site, run_of(store))
    assert site.requested.count("https://acme.com/team/page/2") == 1  # the same listing: JavaScript paging

    def endless(n):
        nxt = f'<a href="/team?page={n + 1}">Next</a>'
        return "<html><body>" + card(f"Person Number{chr(65 + n)}x", "Chief Executive Officer") + nxt + "</body></html>"
    pages = {"https://acme.com": HOME, "https://acme.com/team": endless(1),
             **{f"https://acme.com/team?page={n}": endless(n) for n in range(2, 20)}}
    site = Site(pages)
    store = Store(tmp_path / "d.db")
    find(store, site, run_of(store))
    assert sum("page=" in u for u in site.requested) == config.MAX_TEAM_PAGINATION


# ---------------------------------------------------------------------------
# Sitemaps
# ---------------------------------------------------------------------------

def xml(*urls, index=False):
    tag = "sitemap" if index else "url"
    return "<?xml version='1.0'?><urlset>" + "".join(f"<{tag}><loc>{u}</loc></{tag}>" for u in urls) + "</urlset>"


def test_team_pages_in_a_sitemap_strongest_first_never_articles_or_translations():
    urls = ["https://acme.com/blog/leadership-lessons", "https://acme.com/de/senior-leadership-team",
            "https://acme.com/join-our-team", "https://acme.com/why-choose-us/team/",
            "https://acme.com/senior-leadership-team", "https://acme.com/?department=leadership",
            "https://acme.com/custom-agents/sales-team-management", "https://other.com/team"]
    assert sitemap_team_pages(urls, "https://acme.com") == [
        "https://acme.com/?department=leadership", "https://acme.com/senior-leadership-team",
        "https://acme.com/why-choose-us/team"]


def test_profile_pages_in_a_sitemap_are_matched_by_name():
    bios = sitemap_bio_urls(["https://acme.com/team/jane-doe-cfp/", "https://acme.com/team/", "https://acme.com/blog/x-y",
                             "https://acme.com/team/john-smith"], "https://acme.com")
    assert bios == ["https://acme.com/team/jane-doe-cfp", "https://acme.com/team/john-smith"]
    assert match_bio_url({"name": "Jane Doe"}, bios) == "https://acme.com/team/jane-doe-cfp"
    assert match_bio_url({"name": "Jane Roe"}, bios) is None


def test_the_sitemap_finds_a_team_page_the_homepage_doesnt_link(tmp_path):
    """Cognigy: the homepage links /about (no names); the sitemap lists /senior-leadership-team."""
    home = '<html><body><a href="/about">About</a></body></html>'
    leaders = "<html><body>" + card("Phil Heltewig", "Chief Executive Officer") + card("Sascha Poggemann", "COO") + "</body></html>"
    site = Site({"https://acme.com": home, "https://acme.com/about": "<html><body><p>Our story.</p></body></html>",
                 "https://acme.com/sitemap_index.xml": xml("https://acme.com/page-sitemap.xml",
                                                           "https://acme.com/post-sitemap.xml", index=True),
                 "https://acme.com/page-sitemap.xml": xml("https://acme.com/", "https://acme.com/senior-leadership-team",
                                                          "https://acme.com/team/phil-heltewig"),
                 "https://acme.com/senior-leadership-team": leaders,
                 "https://acme.com/team/phil-heltewig": '<html><body><a href="https://www.linkedin.com/in/phil-h">in</a>'
                                                        '</body></html>'},
                robots_txt="User-agent: *\nAllow: /\nSitemap: https://acme.com/sitemap_index.xml")
    store = Store(tmp_path / "c.db")
    job, contacts = find(store, site, run_of(store))
    assert [c["name"] for c in contacts][:1] == ["Phil Heltewig"]
    assert contacts[0]["bio_url"] == "https://acme.com/team/phil-heltewig"   # matched through the sitemap
    assert contacts[0]["linkedin"] == "https://www.linkedin.com/in/phil-h"
    assert "https://acme.com/post-sitemap.xml" not in site.requested           # article lists aren't read
    assert not any(u.endswith(("/leadership", "/our-team", "/people")) for u in site.requested)  # not in the sitemap


def test_robots_txt_still_applies_to_sitemap_pages(tmp_path):
    home = '<html><body><p>Acme</p></body></html>'
    site = Site({"https://acme.com": home, "https://acme.com/sitemap.xml": xml("https://acme.com/leadership"),
                 "https://acme.com/leadership": "<html><body>" + card("Jane Doe", "CEO") + "</body></html>"},
                robots_txt="User-agent: *\nDisallow: /leadership")
    store = Store(tmp_path / "c.db")
    job, contacts = find(store, site, run_of(store))
    assert contacts == [] and "https://acme.com/leadership" not in site.requested


# ---------------------------------------------------------------------------
# Profile pages at once, slow sites
# ---------------------------------------------------------------------------

def bios_site(n=4, slow=0.0):
    team = "<html><body>" + "".join(card(f"Person {c}sson", "Managing Partner", f"/team/person-{c.lower()}sson")
                                    for c in "ABCDEFGH"[:n]) + "</body></html>"
    pages = {"https://acme.com": HOME, "https://acme.com/team": team}
    pages |= {f"https://acme.com/team/person-{c.lower()}sson": "<html><body><p>Bio.</p></body></html>" for c in "ABCDEFGH"[:n]}
    return Site(pages, slow=slow)


def test_profile_pages_are_read_a_few_at_a_time_with_the_sites_pacing(tmp_path, monkeypatch):
    monkeypatch.setattr("prospect.config.DELAY_BETWEEN_REQUESTS", 0.05)
    monkeypatch.setattr("prospect.contacts.rank", lambda people, *a, **k: [
        {**p, "persona_fit": "Decision-maker", "relevance": 95, "reason": "r", "basis": "t", "seniority": "Executive",
         "department": "Leadership"} for p in people][: (a[1] if len(a) > 1 and a[1] else None)])
    site = bios_site(4, slow=0.3)
    store = Store(tmp_path / "c.db")
    started = time.monotonic()
    find(store, site, run_of(store))
    bio_starts = sorted(t for u, t in site.starts if "/team/person-" in u)
    assert len(bio_starts) == 4 and site.most >= 2                       # overlapping requests
    assert all(b - a >= 0.045 for a, b in zip(bio_starts, bio_starts[1:]))  # but one start per delay
    assert time.monotonic() - started < 0.3 * 4 + 0.3 * 2 + 0.5            # faster than one at a time


def test_a_slow_site_stops_at_the_deadline_and_isnt_cached_as_teamless(tmp_path, monkeypatch):
    monkeypatch.setattr("prospect.config.CONTACT_COMPANY_SECONDS", 0.5)
    home = '<html><body><a href="/team">Team</a><a href="/people">People</a><a href="/leadership">L</a></body></html>'
    site = Site({"https://acme.com": home}, slow=0.3)
    store = Store(tmp_path / "c.db")
    started = time.monotonic()
    job, _ = find(store, site, run_of(store))
    assert time.monotonic() - started < 2.0
    assert job["companies"]["acme.com"]["status"] == "no_people"
    assert job["companies"]["acme.com"]["error"] == "The website was too slow to read in time."
    assert store.get_team("acme.com") is None  # tried again next time, not "no team page" for a week


def test_a_team_read_by_an_earlier_version_is_read_again(tmp_path):
    store = Store(tmp_path / "c.db")
    store.put_team("acme.com", {"people": [], "pages": [], "profiles": {}, "error": "No public team page found."})
    site = Site({"https://acme.com": HOME, "https://acme.com/team": "<html><body>" + card("Jane Doe", "CEO") + "</body></html>"})
    _, contacts = find(store, site, run_of(store))
    assert [c["name"] for c in contacts] == ["Jane Doe"] and store.get_team("acme.com")["version"] == TEAM_VERSION


# ---------------------------------------------------------------------------
# Kept contacts and consistent counts
# ---------------------------------------------------------------------------

def test_a_retry_that_cant_read_the_site_keeps_the_earlier_contacts(tmp_path):
    team = "<html><body>" + card("Jane Doe", "Chief Executive Officer") + "</body></html>"
    store = Store(tmp_path / "c.db")
    view = run_of(store)
    _, first = find(store, Site({"https://acme.com": HOME, "https://acme.com/team": team}), view)
    assert [c["name"] for c in first] == ["Jane Doe"]
    with store._db() as db:  # the team cache expires: the next search reads the site again
        db.execute("DELETE FROM team_cache")
    job, again = find(store, Site({}, down=True), view)
    assert again == first
    entry = job["companies"]["acme.com"]
    assert entry["status"] == "failed" and entry["kept"] == 1
    assert "couldn’t be read this time, so 1 contact from an earlier search is kept" in job["summary"]
    assert "Found 1 contact across 1 company for Independent advisory firms." in job["summary"]


def test_a_site_without_a_team_page_on_retry_also_keeps_them(tmp_path):
    team = "<html><body>" + card("Jane Doe", "Chief Executive Officer") + "</body></html>"
    store = Store(tmp_path / "c.db")
    view = run_of(store)
    find(store, Site({"https://acme.com": HOME, "https://acme.com/team": team}), view)
    with store._db() as db:
        db.execute("DELETE FROM team_cache")
    job, again = find(store, Site({"https://acme.com": HOME}), view)
    assert [c["name"] for c in again] == ["Jane Doe"] and job["companies"]["acme.com"]["kept"] == 1


def test_chat_people_table_and_csv_agree(tmp_path):
    store = Store(tmp_path / "c.db")
    beta = "<html><body>" + card("Bea Lee", "Chief Executive Officer") + card("Bo Kim", "President") + "</body></html>"
    acme = "<html><body>" + card("Jane Doe", "Chief Executive Officer") + "</body></html>"
    site = Site({"https://acme.com": HOME, "https://acme.com/team": acme,
                 "https://beta.com": HOME.replace("Acme", "Beta"), "https://beta.com/team": beta})
    view = run_of(store)
    view["companies"].append({"domain": "beta.com", "url": "https://beta.com", "name": "Beta", "status": "done", "fit": "High"})
    researcher(store, site).start(view, TARGETS, ["beta.com"], background=False)  # an earlier search
    job, contacts = find(store, site, {**view, "companies": view["companies"]})
    researcher(store, site).start(view, TARGETS, ["acme.com"], background=False)  # this search: one company
    job, contacts = store.get_contact_job(view["id"]), store.contacts(view["id"])
    assert job["summary"].startswith("Found 1 contact across 1 company for Independent advisory firms.")
    assert "The People tab for this segment lists 3 in all, including 2 from earlier searches" in job["summary"]
    rows = list(csv.reader(io.StringIO(export_contacts_csv(contacts, segment="Independent advisory firms"))))
    assert len(rows) - 1 == len(contacts) == 3
    assert rows[0][-1] == "Segment" and {r[-1] for r in rows[1:]} == {"Independent advisory firms"}
    assert summarize(job, contacts) == job["summary"]


def test_each_segment_keeps_its_own_contacts(tmp_path):
    store = Store(tmp_path / "c.db")
    site = Site({"https://acme.com": HOME, "https://acme.com/team": "<html><body>" + card("Jane Doe", "CEO") + "</body></html>"})
    one, two = run_of(store, segment="Segment one"), run_of(store, segment="Segment two")
    find(store, site, one)
    assert len(store.contacts(one["id"])) == 1 and store.contacts(two["id"]) == []
    job, _ = find(store, site, two)
    assert "for Segment two" in job["summary"] and len(store.contacts(one["id"])) == 1


def test_the_agent_tool_reports_the_same_counts_as_the_people_table(tmp_path):
    from prospect import toolkit
    from tests.test_research_agent import contacts_args, with_results
    ctx, _ = with_results(tmp_path)
    out = toolkit.find_contacts(ctx, contacts_args())
    stored = ctx.store.contacts(ctx.session["run_id"])
    assert out["found"] == len(out["contacts"]) == out["in_people_table"] == len(stored)
    assert out["summary"].startswith(f"Found {out['found']} contact")
    assert "Never count contacts yourself" in out["counts"]


# ---------------------------------------------------------------------------
# Titles broken across lines, partner programs
# ---------------------------------------------------------------------------

def test_a_title_broken_across_lines_is_joined():
    html = ("<html><body><div><h3>Benjamin Mayr</h3><p>Vice President,</p><p>Head of Architecture</p><p>,</p>"
            "<p>NiCE</p><p>Cognigy</p></div>"
            "<div><h3>Philipp Heltewig</h3><p>Chief AI Officer &amp; GM,</p><p>NiCE</p><p>Cognigy</p></div>"
            "<div><h3>Jane Doe</h3><p>Chief Executive Officer</p><p>Jane founded the firm in 2004.</p></div></body></html>")
    titles = {p["name"]: p["title"] for p in extract_people(html, "https://cognigy.com/leaders", "cognigy.com")}
    assert titles == {"Benjamin Mayr": "Vice President, Head of Architecture, NiCE Cognigy",
                      "Philipp Heltewig": "Chief AI Officer & GM, NiCE Cognigy", "Jane Doe": "Chief Executive Officer"}
    assert not works_elsewhere(titles["Philipp Heltewig"], "Cognigy", "cognigy.com")


def test_partner_program_entries_are_not_staff(tmp_path):
    from prospect.team import is_partner_listing
    assert is_partner_listing("Gold Retell Partner", "Retell AI") and is_partner_listing("Certified Partner", "Acme")
    assert not any(is_partner_listing(t, "Acme") for t in ("Managing Partner", "Partner", "Senior Partner"))
    partners = "<html><body>" + "".join(card(n, "Gold Acme Partner") for n in ("Smart Agency", "Bright Labs", "Nova Group")) \
        + card("Jane Doe", "Co-founder & CEO") + "</body></html>"
    site = Site({"https://acme.com": '<html><body><a href="/partners">Partners</a></body></html>',
                 "https://acme.com/partners": partners})
    store = Store(tmp_path / "c.db")
    _, contacts = find(store, site, run_of(store))
    assert [c["name"] for c in contacts] == ["Jane Doe"]  # agencies aren't names

    people = "<html><body>" + "".join(card(n, "Gold Acme Partner") for n in ("Brian Smith", "Carla Diaz", "Dev Patel")) \
        + card("Jane Doe", "Co-founder & CEO") + "</body></html>"
    site = Site({"https://acme.com": '<html><body><a href="/partners">Partners</a></body></html>',
                 "https://acme.com/partners": people})
    store = Store(tmp_path / "d.db")
    _, contacts = find(store, site, run_of(store))
    assert contacts == [] and store.get_team("acme.com")["skipped_pages"] == ["https://acme.com/partners"]
