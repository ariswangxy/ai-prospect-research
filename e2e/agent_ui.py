"""Offline end-to-end tests of the research UI against the mock backend.

    # terminal 1: the backend with OpenAI and the web faked (port 8010, where Next proxies /api)
    cd backend && .venv/bin/python ../e2e/mock_backend.py
    # terminal 2: the frontend
    cd frontend && npm run dev
    # terminal 3
    uv run --with playwright python e2e/agent_ui.py [--headed] [--slow] [--shots DIR] [--only NAME]

Uses the installed Chrome. Each scenario starts from a fresh page. Nothing is spent:
the mock backend never calls OpenAI or real websites.
"""

import json
import re
import sys
import time
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

BASE = "http://localhost:3010"
SHOTS = Path(sys.argv[sys.argv.index("--shots") + 1]) if "--shots" in sys.argv else None
REPLY = "Mock reply"

results = []


def scenario(fn):
    results.append(fn)
    return fn


def rows(page):
    return page.locator("section[aria-label=Prospects] tbody tr")


def send(page, text):
    box = page.locator("#composer")
    box.fill(text)
    box.press("Enter")


def shot(page, name):
    if SHOTS:
        SHOTS.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(SHOTS / f"{name}.png"))


def research(page, text="I work at Northwind. Find me potential customers.", replies=1):
    send(page, text)
    expect(page.get_by_text(REPLY)).to_have_count(replies, timeout=30_000)


def disclosure(page, title):
    """A collapsed section in the conversation (Research details, Full reply), opened."""
    box = page.locator("section[aria-label=Research] details").filter(
        has=page.locator(":scope > summary", has_text=re.compile(rf"^{re.escape(title)}"))).last
    if box.get_attribute("open") is None:
        box.locator(":scope > summary").click()
    return box


def details(page):
    """Research details: the segment, criteria, steps, full reply and usage behind the summary."""
    return disclosure(page, "Research details")


def criterion(page, label, weight):
    """The criteria in use (under Research details) include this one, with this weight."""
    expect(details(page)).to_contain_text(re.compile(rf"{re.escape(label)}\*? {weight}\b"), timeout=10_000)


def segment_button(page):
    """The segment dropdown at the top of the prospects pane."""
    return page.locator("section[aria-label=Prospects] button[aria-haspopup=menu]").first


def full_reply(page):
    details(page)
    return disclosure(page, "Full reply")


@scenario
def one_message_researches_end_to_end(page):
    send(page, "I work at Northwind. Find me potential customers.")
    # Real tool events stream in while the agent works...
    expect(page.locator("section[aria-label=Research]").get_by_text("Reading northwind.ai").first).to_be_visible(timeout=10_000)
    expect(page.get_by_role("status").get_by_text("Searching the web for advisory practices for business owners").first).to_be_visible(timeout=10_000)
    # ...and the table fills before the reply arrives.
    rows(page).first.wait_for(timeout=15_000)
    assert page.get_by_text(REPLY).count() == 0, "the table should fill before the reply"
    shot(page, "1-working")
    expect(page.get_by_text(REPLY)).to_be_attached(timeout=30_000)
    expect(rows(page)).to_have_count(3)
    expect(page.get_by_text(re.compile(r"counted as 1 search"))).to_be_attached()
    # The reply becomes a short summary built from the table: the count, fits and top matches.
    research = page.locator("section[aria-label=Research]")
    expect(research.get_by_text("Found 3 prospects")).to_be_visible()
    expect(research.get_by_text("Top matches")).to_be_visible()
    expect(research.get_by_text("Research complete")).to_have_count(0)
    # Everything else sits under Research details.
    box = details(page)
    expect(box).to_contain_text("advisory practices for business owners")
    expect(box).to_contain_text("Northwind")
    expect(box).to_contain_text("CEO, Managing Partner")
    expect(page.get_by_text(re.compile(r"counted as 1 search"))).to_be_visible()
    criterion(page, "Independent advisory firm", 40)
    criterion(page, "Serves families", 40)
    assert "session=" in page.url
    # The agent's own reply is kept, behind a disclosure.
    expect(full_reply(page).get_by_text(REPLY)).to_be_visible()
    shot(page, "1-done")


@scenario
def results_arrive_progressively(page):
    send(page, "I work at Northwind. Find me potential customers.")
    pane = page.locator("section[aria-label=Prospects]")
    # The segment and its criteria show as soon as the agent sets them, before any company.
    expect(segment_button(page)).to_contain_text("advisory practices for business owners", timeout=15_000)
    expect(pane.get_by_text("advisory practices for business owners", exact=True)).to_have_count(1)  # named once
    expect(pane.get_by_text(re.compile(r"Independent advisory firm 40 · Serves families 40 · Wealth planning 20"))
           ).to_be_visible()
    assert rows(page).count() == 0, "the criteria should show before the first company"
    shot(page, "progressive-criteria")
    # Gamma's first pass is scored at once, marked preliminary while its follow-up reads another page.
    preliminary = pane.get_by_label("Preliminary: still collecting evidence")
    expect(preliminary).to_be_visible(timeout=20_000)
    assert page.get_by_text(REPLY).count() == 0, "a preliminary score shows before the reply"
    gamma = rows(page).filter(has_text="gamma-capital.com")
    expect(gamma).to_contain_text("Preliminary")
    shot(page, "progressive-preliminary")
    gamma.click()
    panel = page.locator("aside[aria-label='Gamma Capital'], aside[aria-label='gamma-capital.com']")
    expect(panel.get_by_text(re.compile(r"Preliminary\. Still reading pages for Serves families"))
           ).to_be_visible()
    # Once the follow-up is read, the mark goes and the final score stands.
    expect(preliminary).to_have_count(0, timeout=20_000)
    expect(gamma).to_contain_text("High")
    expect(panel.get_by_text(re.compile(r"Preliminary\. Still reading"))).to_have_count(0)
    expect(page.get_by_text(REPLY)).to_be_attached(timeout=30_000)


@scenario
def a_company_website_alone_starts_research(page):
    """Onboarding: the first screen asks for the company; its website alone is the whole request."""
    expect(page.get_by_role("heading", name="What’s your company’s name or website?")).to_be_visible()
    expect(page.get_by_placeholder("Enter a company name or website...")).to_be_visible()
    pane = page.locator("section[aria-label=Prospects]")
    expect(pane.get_by_text("Your scored prospects appear here.")).to_be_visible()
    expect(pane.get_by_role("link", name="Export")).to_have_count(0)
    send(page, "northwind.ai")
    # The results pane shows how far research has got while the table is empty...
    expect(pane.get_by_label("In progress")).to_be_visible(timeout=10_000)
    expect(pane.get_by_text("Finding companies")).to_be_visible()
    shot(page, "onboarding-progress")
    expect(page.get_by_text(REPLY)).to_be_attached(timeout=30_000)
    # ...and the seller was researched without being asked to "find customers".
    expect(details(page)).to_contain_text("Northwind")
    expect(rows(page)).to_have_count(3)
    expect(pane.get_by_role("link", name="Export")).to_be_visible()
    shot(page, "onboarding-done")


@scenario
def each_customer_segment_has_its_own_table(page):
    research(page)
    seg = segment_button(page)
    expect(seg).to_contain_text("advisory practices for business owners")
    seg.click()
    menu = page.get_by_role("menu", name="Customer segments")
    items = menu.get_by_role("menuitemradio")
    expect(items).to_have_count(2)
    expect(items.nth(0)).to_have_attribute("aria-checked", "true")
    expect(menu).to_contain_text("Not searched yet")  # unsearched segments live inside the dropdown
    menu.get_by_role("menuitemradio", name="outpatient clinics").click()
    expect(page.get_by_text("Not searched yet.", exact=True)).to_be_visible()
    expect(page.get_by_role("button", name="Search this segment")).to_have_attribute(
        "title", re.compile(r"Runs clinics 40 · Online booking 40"))
    expect(rows(page)).to_have_count(0)
    shot(page, "segment-2")
    page.goto(page.url)  # the segment in use is kept with the conversation
    expect(seg).to_contain_text("outpatient clinics", timeout=10_000)
    seg.click()
    menu.get_by_role("menuitemradio", name="advisory practices for business owners").click()
    expect(rows(page)).to_have_count(3)
    criterion(page, "Independent advisory firm", 40)


def chat_posts(page):
    """Agent turns this page sends (each may be charged), counted from now."""
    posts = []
    page.on("request", lambda r: posts.append(r.url) if r.method == "POST" and r.url.endswith("/api/chat") else None)
    return posts


def at_bottom(page, overflowing=False):
    """The conversation is scrolled to its latest message (and, if asked, is long enough to scroll)."""
    gap, extra = page.evaluate("""() => {
        const el = document.querySelector("section[aria-label=Research] .overflow-y-auto");
        return [el.scrollHeight - el.scrollTop - el.clientHeight, el.scrollHeight - el.clientHeight];
    }""")
    assert not overflowing or extra > 100, f"the conversation fits on screen ({extra}px): nothing to scroll"
    return gap < 4


@scenario
def search_this_segment_is_one_click(page):
    research(page)
    seg = segment_button(page)
    posts = chat_posts(page)
    seg.click()
    page.get_by_role("menu", name="Customer segments").get_by_role("menuitemradio", name="outpatient clinics").click()
    expect(page.get_by_text("Not searched yet.", exact=True)).to_be_visible()
    page.wait_for_timeout(500)
    assert posts == [], posts  # choosing a segment is free
    page.locator("#composer").fill("a draft of my own")
    button = page.get_by_role("button", name="Search this segment")
    button.evaluate("b => { b.click(); b.click(); }")  # a double click, before React re-renders
    # Sent at once, no Enter: the message and live progress show in the conversation.
    research_pane = page.locator("section[aria-label=Research]")
    expect(research_pane.get_by_text("Search outpatient clinics", exact=True)).to_be_visible()
    expect(research_pane.locator("[role=status][aria-live=polite]")).to_be_visible(timeout=10_000)
    expect(page.locator("#composer")).to_have_value("a draft of my own")  # what was typed stays
    shot(page, "search-segment-running")
    # The segment stays selected and its table fills as companies are researched.
    expect(seg).to_contain_text("outpatient clinics")
    expect(rows(page).first).to_be_visible(timeout=20_000)
    expect(page.get_by_text(REPLY)).to_have_count(2, timeout=30_000)
    page.wait_for_timeout(300)
    assert at_bottom(page), "conversation not scrolled to the latest message"
    expect(seg).to_contain_text("outpatient clinics")
    expect(rows(page)).to_have_count(3)
    criterion(page, "Runs clinics", 40)  # the segment's saved criteria
    assert len(posts) == 1, posts  # one turn, one charge
    shot(page, "search-segment-done")
    # The first segment and the conversation before are untouched.
    expect(research_pane.get_by_text("I work at Northwind. Find me potential customers.")).to_be_attached()
    seg.click()
    page.get_by_role("menu", name="Customer segments").get_by_role("menuitemradio", name="advisory practices for business owners").click()
    expect(rows(page)).to_have_count(3)
    criterion(page, "Independent advisory firm", 40)
    assert len(posts) == 1, posts


@scenario
def search_this_segment_on_a_phone(page):
    page.set_viewport_size({"width": 360, "height": 640})
    research(page)
    nav = page.get_by_role("navigation", name="View")
    nav.get_by_role("button", name=re.compile("prospects", re.I)).click()
    posts = chat_posts(page)
    segment_button(page).click()
    page.get_by_role("menu", name="Customer segments").get_by_role("menuitemradio", name="outpatient clinics").click()
    page.get_by_role("button", name="Search this segment").click()
    # The conversation comes to the front with the message and its progress, scrolled to them.
    research_pane = page.locator("section[aria-label=Research]")
    expect(research_pane).to_be_visible()
    expect(research_pane.get_by_text("Search outpatient clinics", exact=True)).to_be_in_viewport()
    expect(page.get_by_text(REPLY)).to_have_count(2, timeout=30_000)
    page.wait_for_timeout(300)
    assert at_bottom(page, overflowing=True), "conversation not scrolled to the latest message"
    shot(page, "search-segment-phone")
    nav.get_by_role("button", name=re.compile("prospects", re.I)).click()
    expect(segment_button(page)).to_contain_text("outpatient clinics")
    expect(page.locator("section[aria-label=Prospects] ul > li button.row-open")).to_have_count(3)
    width = page.evaluate("() => [document.documentElement.scrollWidth, window.innerWidth]")
    assert width[0] <= width[1], width
    assert len(posts) == 1, posts


@scenario
def a_reload_restores_the_conversation_and_table(page):
    research(page)
    url = page.url
    page.goto(url)
    expect(page.get_by_text(REPLY)).to_be_attached(timeout=10_000)
    expect(page.get_by_text("I work at Northwind. Find me potential customers.")).to_be_visible()
    expect(rows(page)).to_have_count(3)
    criterion(page, "Independent advisory firm", 40)


@scenario
def new_weights_rescore_without_research(page):
    research(page)
    before = page.locator("section[aria-label=Prospects] tbody").inner_text()
    page.get_by_role("button", name="More").click()  # secondary actions live behind ⋯
    page.get_by_role("menuitem", name="Edit criteria").click()
    page.get_by_label("Weight for Independent advisory firm").fill("20")
    page.get_by_label("Weight for Serves families").fill("60")
    expect(page.get_by_text("New weights: free.")).to_be_visible()
    page.get_by_role("button", name="Rescore").click()
    criterion(page, "Independent advisory firm", 20)
    criterion(page, "Serves families", 60)
    expect(rows(page)).to_have_count(3)
    page.wait_for_timeout(500)
    assert page.locator("section[aria-label=Prospects] tbody").inner_text() != before, "scores should change"


@scenario
def changed_criteria_research_the_same_companies_again(page):
    research(page)
    details(page).get_by_role("button", name="Edit", exact=True).click()
    page.get_by_label("Criterion").first.fill("Independent advisory practice")
    expect(page.get_by_text("Changed criteria: 1 search.")).to_be_visible()
    page.get_by_role("button", name="Research 3 companies again").click()
    criterion(page, "Independent advisory practice", 40)
    expect(rows(page)).to_have_count(3)
    expect(page.locator("section[aria-label=Prospects]")).to_contain_text("Independent advisory practice")


@scenario
def follow_ups_build_on_the_conversation(page):
    research(page)
    research(page, "Try clinics instead.", replies=2)
    expect(page.locator("section[aria-label=Prospects]")).to_contain_text("pine-clinic.com")
    criterion(page, "Runs clinics", 40)
    expect(page.get_by_text(re.compile(r"counted as 1 search"))).to_have_count(2)
    shot(page, "5-follow-up")


@scenario
def websites_the_user_adds_are_researched(page):
    page.get_by_role("button", name="Add companies").click()
    page.get_by_role("button", name="Paste websites").click()
    page.get_by_label("Company websites").fill("acme.com\nzen-spa.com")
    page.get_by_role("button", name="Add", exact=True).click()
    expect(page.get_by_text(re.compile(r"2 companies · pasted"))).to_be_visible()
    research(page, "Score these for my scheduling tool")
    expect(page.get_by_text(re.compile(r"Websites: acme.com, zen-spa.com"))).to_be_visible()
    expect(rows(page)).to_have_count(2)
    expect(page.locator("section[aria-label=Prospects]")).to_contain_text("acme.com")


@scenario
def the_company_panel_explains_the_evidence_and_researches_deeper(page):
    """Why this company, what is missing, and "Research deeper": web search (faked in the mock, with
    its real client and credit caps) finds a page of its site that research never read."""
    page.get_by_role("button", name="Add companies").click()
    page.get_by_role("button", name="Paste websites").click()
    page.get_by_label("Company websites").fill("zen-spa.com")
    page.get_by_role("button", name="Add", exact=True).click()
    research(page, "Score these for my scheduling tool")
    rows(page).filter(has_text="zen-spa.com").click()
    panel = page.locator("aside[aria-label='Zen Spa'], aside[aria-label='zen-spa.com']")
    missing = panel.locator("section[aria-label='Missing information']")
    expect(missing).to_be_visible(timeout=10_000)
    expect(missing).to_contain_text("No evidence yet")
    missing.get_by_role("button", name="Research deeper").click()
    # The search found its careers page; the mock's model reads it and answers every open criterion, so
    # nothing is missing any more and the page is listed with its sources.
    expect(missing).to_have_count(0, timeout=30_000)
    expect(panel).to_contain_text("3 of 3 stated")
    # When the website behind those quotes was last read.
    expect(panel).to_contain_text(re.compile(r"stated on the site · read \w{3} \d{1,2}, \d{4}"))
    expect(rows(page).filter(has_text="zen-spa.com")).not_to_contain_text("Preliminary")
    intel = panel.locator("details").filter(has=page.locator("summary", has_text="Company intelligence"))
    intel.locator("summary").click()
    # A page of its own site the search found, read and verified like its website: a first-party fact.
    expect(intel).to_contain_text("Web search, its own site")
    expect(intel).to_contain_text("Quote verified on the page")
    expect(intel).to_contain_text(re.compile(r"checked \w{3} \d{1,2}, \d{4}"))
    shot(page, "company-panel-deeper")


@scenario
def out_of_credits_keeps_the_partial_results(page):
    # The research ran; the account runs dry before the reply. The reply comes from the table
    # (no model call), saying why, instead of an error that would send the user to start over.
    send(page, "I work at Northwind. credits test")
    research = page.locator("section[aria-label=Research]")
    expect(research.locator("p:visible").filter(has_text=re.compile(r"research finished and is saved, but the written summary couldn't be "
                                           r"generated .*spending limit for this project has been reached"))
           ).to_be_visible(timeout=30_000)
    expect(research.get_by_role("button", name=re.compile(r"alpha-wealth\.com|Alpha Wealth")).first).to_be_visible()
    expect(rows(page)).to_have_count(3)
    expect(page.get_by_text(re.compile(r"Send your message again"))).to_have_count(0)  # it wouldn't help
    expect(page.locator("#composer")).to_be_enabled()
    # Keep the failure visible, but leave the per-company fallback list in Full reply.
    assert "evidence on " not in research.inner_text()
    assert page.evaluate("document.documentElement.scrollHeight <= window.innerHeight")
    # The app should fill the resized viewport even after scrolling past the final row.
    initial = page.viewport_size
    try:
        for height in (530, 940):
            page.set_viewport_size({"width": 1280, "height": height})
            rows(page).last.hover()
            page.mouse.wheel(0, 1200)
            page.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve(true))))")
            assert page.evaluate("""() => {
                const root = document.documentElement;
                const bottom = selector => document.querySelector(selector).getBoundingClientRect().bottom;
                return getComputedStyle(root).overscrollBehaviorY === 'none'
                    && window.scrollY === 0 && document.querySelector('header').getBoundingClientRect().top === 0
                    && ['Research', 'Prospects'].every(name =>
                        Math.abs(bottom('section[aria-label="' + name + '"]') - window.innerHeight) <= 1)
                    && Math.abs(bottom('#composer') - window.innerHeight) < 60;
            }""")
    finally:
        page.set_viewport_size(initial)
    shot(page, "7-no-credits")
    expect(full_reply(page)).to_contain_text("researched and scored")


@scenario
def a_refused_message_can_be_retried(page):
    calls = []

    def refuse(route):
        calls.append(1)
        route.fulfill(status=429, content_type="application/json",
                      body=json.dumps({"detail": "You've used today's 10 free messages."}))
    page.route("**/api/chat", refuse)
    send(page, "Find advisory firms")
    expect(page.get_by_text(re.compile(r"Not sent\. You've used today's 10 free messages\."))).to_be_visible()
    page.get_by_role("button", name="Retry").click()
    expect(page.get_by_text(re.compile(r"Not sent\."))).to_have_count(1)
    assert len(calls) == 2
    expect(page.get_by_text("Find advisory firms")).to_have_count(1)  # the retry replaces the failed message


@scenario
def a_cut_off_stream_is_reported(page):
    body = "\n".join(json.dumps(e) for e in [
        {"type": "session", "session_id": "0123456789abcdef"},
        {"type": "progress", "text": "Reading example.com"}]) + "\n"
    page.route("**/api/chat", lambda r: r.fulfill(status=200, content_type="application/x-ndjson", body=body))
    send(page, "I work at Example. Find customers.")
    expect(page.get_by_text(re.compile(r"The reply didn’t arrive"))).to_be_visible(timeout=10_000)
    expect(page.get_by_text("1 step")).to_be_visible()  # what it did is still shown
    expect(page.locator("#composer")).to_be_enabled()


@scenario
def a_silent_server_times_out(page):
    """Slow (45 s): no event at all, not even a ping. Skipped unless --slow."""
    if "--slow" not in sys.argv:
        return
    page.route("**/api/chat", lambda route: None)  # never answers
    send(page, "I work at Example. Find customers.")
    expect(page.get_by_text(re.compile(r"stopped responding"))).to_be_visible(timeout=60_000)
    expect(page.locator("#composer")).to_be_enabled()


@scenario
def a_question_back_waits_for_the_answer(page):
    research(page, "help me", replies=0)
    expect(page.get_by_text("Which company do you sell for")).to_be_visible(timeout=10_000)
    expect(disclosure(page, "Details")).to_contain_text("counted as 1 message")  # usage, folded away
    assert rows(page).count() == 0


@scenario
def greetings_never_reach_the_agent(page):
    calls = []
    page.on("request", lambda r: "/api/chat" in r.url and calls.append(r.url))
    send(page, "hi")
    expect(page.get_by_text("Hi! (mock) Tell me what you sell.")).to_be_visible(timeout=10_000)
    assert not calls


@scenario
def the_sample_still_uses_the_free_cached_flow(page):
    page.get_by_role("button", name="View a sample").click()
    page.get_by_role("button", name="Run research").click(timeout=10_000)
    rows(page).first.wait_for(timeout=15_000)
    expect(page.get_by_text(re.compile(r"Sample data"))).to_be_visible()


# --------------------------------------------------------------------------- contacts (phase 4)

def people(page):
    return page.locator("section[aria-label=Prospects] tbody")


def tick(page, name, domain):
    page.get_by_label(re.compile(rf"^Select ({name}|{re.escape(domain)})$")).check()


@scenario
def buyer_roles_are_recommended_and_contacts_stay_optional(page):
    research(page)
    expect(details(page)).to_contain_text("CEO, Managing Partner")  # under Research details
    expect(page.get_by_role("tab", name=re.compile(r"^people$", re.I))).to_be_visible()  # nothing found unasked
    page.get_by_role("tab", name=re.compile("people")).click()
    expect(page.get_by_text("No contacts yet.")).to_be_visible()


@scenario
def find_their_ctos_in_the_conversation(page):
    research(page)
    send(page, "Find their CTOs.")
    expect(page.get_by_role("status").get_by_text(re.compile(r"Finding CTO at 2 companies")).first).to_be_visible(timeout=10_000)
    expect(page.get_by_text(REPLY)).to_have_count(2, timeout=30_000)
    # The table switches to the people found, each with its source.
    expect(page.get_by_role("tab", name=re.compile(r"people 2"))).to_have_attribute("aria-selected", "true")
    expect(people(page)).to_contain_text("Tom Park")
    expect(people(page)).to_contain_text("Chief Technology Officer")
    expect(people(page)).to_contain_text("ana.ruiz@alpha-wealth.com")
    expect(people(page)).to_contain_text("Published")
    expect(people(page)).to_contain_text("Unavailable")
    expect(people(page)).to_contain_text("alpha-wealth.com/team")
    shot(page, "4-ctos")
    page.get_by_role("button", name="Open Tom Park").click()
    panel = page.get_by_role("complementary", name="Tom Park")
    expect(panel).to_contain_text("No public address found. None is guessed.")
    page.get_by_role("button", name="Open Ana Ruiz").click()
    panel = page.get_by_role("complementary", name="Ana Ruiz")
    expect(panel.get_by_role("link", name="linkedin.com/in/ana-ruiz-example")).to_be_visible()
    expect(panel).to_contain_text("Shown publicly; not checked by a verification service.")
    shot(page, "4-contact")


@scenario
def select_companies_and_click_find_contacts(page):
    research(page)
    tick(page, "Alpha Wealth", "alpha-wealth.com")
    tick(page, "Beta Advisors", "beta-advisors.com")
    page.locator("section[aria-label=Prospects]").get_by_role("button", name="Find contacts").click()
    dialog = page.get_by_role("dialog", name="Find contacts")
    expect(dialog.get_by_label("Who to reach")).to_have_value("CEO, Managing Partner")  # the agent's recommendation
    expect(dialog.get_by_label(re.compile("Selected companies"))).to_be_checked()
    shot(page, "5-dialog")
    dialog.get_by_role("button", name="Find contacts").click()
    expect(page.get_by_text("Found 3 contacts at 2 companies")).to_be_visible(timeout=20_000)
    expect(page.get_by_role("tab", name=re.compile(r"people 3"))).to_have_attribute("aria-selected", "true")
    expect(people(page)).to_contain_text("maya.patel@beta-advisors.com")
    # The agent knows about them in the next turn: follow-ups still work.
    research(page, "Find their CTOs.", replies=2)
    shot(page, "5-done")


@scenario
def the_agent_searches_the_ticked_companies(page):
    research(page)
    tick(page, "Beta Advisors", "beta-advisors.com")
    # A request in general words is the Find contacts button's search, run without the agent.
    send(page, "Find contacts at these companies.")
    expect(page.get_by_text("Found 1 contact at 1 company")).to_be_visible(timeout=20_000)
    expect(page.get_by_text(REPLY)).to_have_count(1)
    expect(people(page)).to_contain_text("Maya Patel")
    expect(people(page)).not_to_contain_text("Ana Ruiz")
    step = page.get_by_text("Finding CEO, Managing Partner at 1 company")
    expect(step).to_be_hidden()  # the steps fold once the reply is in
    page.get_by_text(re.compile(r"^\d+ steps$")).last.click()
    expect(step).to_be_visible()


@scenario
def a_guessed_email_never_reaches_the_screen(page):
    research(page)
    research(page, "Find their CTOs and guess their emails.", replies=2)
    # The reply lists people line by line: kept under the contact search's details, opened here.
    expect(disclosure(page, "Research steps").get_by_text(re.compile(r"\[no published email\]"))).to_be_visible()
    assert "tom.park@alpha-wealth.com" not in page.content()


@scenario
def contacts_survive_a_reload(page):
    research(page)
    research(page, "Find their CTOs.", replies=2)
    page.goto(page.url)
    expect(page.get_by_text(REPLY)).to_have_count(2, timeout=10_000)
    page.get_by_role("tab", name=re.compile(r"people 2")).click()
    expect(people(page)).to_contain_text("Tom Park")


@scenario
def replies_render_links_bold_and_lists(page):
    research(page)
    reply = full_reply(page)
    link = reply.get_by_role("link", name="alpha-wealth.com")
    expect(link).to_have_attribute("href", "https://alpha-wealth.com/")
    expect(link).to_have_attribute("target", "_blank")
    assert "noopener" in (link.get_attribute("rel") or "")
    expect(reply.locator("li")).to_have_count(3)                        # "- " lines are a list
    expect(reply.locator("strong", has_text="High").first).to_be_visible()   # **High**
    # A link to a page no tool saw is plain text, and no raw Markdown is left on screen.
    expect(reply.get_by_text("a made-up page")).to_be_visible()
    expect(reply.get_by_role("link", name="a made-up page")).to_have_count(0)
    assert "](" not in reply.inner_text() and "**" not in reply.inner_text()


SEGMENT = "advisory practices for business owners"
SEGMENT_SNAPSHOT = """seg => {
  const pane = document.querySelector('section[aria-label=Prospects]');
  const selectors = [...pane.querySelectorAll('button[aria-haspopup=menu]')]
    .filter(b => !(b.getAttribute('aria-label') || '').startsWith('Sort')).length;
  const texts = [...pane.querySelectorAll('*')].filter(e => e.children.length === 0 && e.textContent.trim() === seg).length;
  return {selectors, texts, rows: pane.querySelectorAll('tbody tr').length};
}"""


def watch(page, snapshot, arg=None, until=lambda: False):
    """Snapshots of the page every 50 ms until the reply arrives (or `until`)."""
    seen = []
    deadline = time.time() + 45
    while time.time() < deadline:
        seen.append(page.evaluate(snapshot, arg))
        if page.get_by_text(REPLY).count() or until():
            break
        page.wait_for_timeout(50)
    seen.append(page.evaluate(snapshot, arg))
    return seen


@scenario
def the_segment_selector_shows_once(page):
    """Regression: during research the segment appeared twice above the table."""
    send(page, "I work at Northwind. Find me potential customers.")
    seen = watch(page, SEGMENT_SNAPSHOT, SEGMENT)  # loading and streaming, then done
    assert any(s["selectors"] == 1 and s["rows"] == 0 for s in seen), "no selector before the first company"
    assert any(s["selectors"] == 1 and s["rows"] > 0 for s in seen), "no selector while the table fills"
    bad = [s for s in seen if s["selectors"] > 1 or s["texts"] > 1]
    assert not bad, f"segment shown twice: {bad[:3]}"
    # Switching segments, a reload, and switching back: still once each time.
    seg = segment_button(page)
    seg.click()
    page.get_by_role("menu", name="Customer segments").get_by_role("menuitemradio", name="outpatient clinics").click()
    expect(page.get_by_text("Not searched yet.", exact=True)).to_be_visible()
    for where in ("switched", "reloaded", "switched back"):
        if where == "reloaded":
            page.goto(page.url)
            expect(seg).to_contain_text("outpatient clinics", timeout=10_000)
        if where == "switched back":
            seg.click()
            page.get_by_role("menu", name="Customer segments").get_by_role("menuitemradio", name=SEGMENT).click()
            expect(rows(page)).to_have_count(3)
        name = SEGMENT if where == "switched back" else "outpatient clinics"
        snap = page.evaluate(SEGMENT_SNAPSHOT, name)
        assert snap["selectors"] == 1 and snap["texts"] == 1, f"{where}: {snap}"


PROGRESS_SNAPSHOT = r"""() => {
  const status = document.querySelector('section[aria-label=Research] [role=status]');
  const current = status && [...status.querySelectorAll('li')].find(li => li.querySelector('[aria-label="In progress"]'));
  const steps = status ? status.querySelectorAll('details li .animate-spin').length : 0;
  const rows = [...document.querySelectorAll('section[aria-label=Prospects] tbody tr')];
  const preliminary = rows.filter(r => r.querySelector('[aria-label^="Preliminary"]')).length;
  const final = rows.filter(r => /\b(High|Medium|Low|Needs review)\b/.test(r.innerText)
    && !r.querySelector('[aria-label^="Preliminary"]')).length;
  return {current: current ? current.innerText.trim() : null, steps, final, preliminary, total: rows.length};
}"""


@scenario
def progress_counts_only_final_scores(page):
    """Regression: "Evaluating prospects · 10 of 10 scored" kept spinning while the reply was written."""
    send(page, "I work at Northwind. Find me potential customers.")
    seen = watch(page, PROGRESS_SNAPSHOT)
    evaluating = [s for s in seen if s["current"] and s["current"].startswith("Evaluating prospects")]
    assert evaluating, "never saw the evaluating stage"
    for s in evaluating:
        m = re.search(r"(\d+) of (\d+) scored", s["current"])
        assert m, s
        scored, total = int(m.group(1)), int(m.group(2))
        assert scored == s["final"], f"a preliminary or unread company counted as scored: {s}"
        assert scored < total, f"all scored but still evaluating: {s}"
        if s["preliminary"]:
            assert f"{s['preliminary']} preliminary" in s["current"], f"preliminary not counted apart: {s}"
    assert any(s["preliminary"] for s in evaluating), "the preliminary score was never seen while evaluating"
    # Once every company is settled, only the reply is left: one line, no stale step, no spinning steps.
    finalizing = [s for s in seen if s["current"] and s["current"].startswith("Finalizing")]
    assert finalizing, "never showed Finalizing results..."
    assert all(s["current"] == "Finalizing results..." and s["steps"] == 0 for s in finalizing), finalizing[:3]
    after = seen[seen.index(finalizing[0]):]
    assert not any(s["current"] and s["current"].startswith("Evaluating") for s in after), "went back to evaluating"
    expect(page.get_by_text("Finalizing results...")).to_have_count(0)  # gone with the reply


TABLE_EDGES = """() => {
  const region = document.querySelector('[role=region][aria-label="Prospects table"]');
  const wrap = region.parentElement;
  const th = name => [...region.querySelectorAll('thead th')].find(h => h.innerText.trim() === name || (name === 'select' && h.querySelector('.sr-only')));
  const r = region.getBoundingClientRect();
  return {more_left: wrap.dataset.moreLeft === 'true', more_right: wrap.dataset.moreRight === 'true',
          scroll: region.scrollLeft, max: region.scrollWidth - region.clientWidth,
          select_left: Math.round(th('select').getBoundingClientRect().left - r.left),
          company_left: Math.round(th('Company').getBoundingClientRect().left - r.left),
          select_width: Math.round(th('select').getBoundingClientRect().width)};
}"""


@scenario
def a_wide_table_scrolls_with_the_company_column_in_view(page):
    page.set_viewport_size({"width": 1024, "height": 800})
    research(page)
    region = page.get_by_role("region", name="Prospects table")
    start = page.evaluate(TABLE_EDGES)
    assert start["max"] > 0 and start["more_right"] and not start["more_left"], start  # the fade shows more
    region.evaluate("el => el.scrollTo({left: 300})")
    page.wait_for_timeout(200)
    mid = page.evaluate(TABLE_EDGES)
    assert mid["scroll"] > 0 and mid["more_left"], mid
    # The checkboxes and the Company column stay put while the rest scrolls under them.
    assert mid["select_left"] == 0 and mid["company_left"] == mid["select_width"], mid
    expect(page.get_by_label(re.compile(r"^Select (Alpha Wealth|alpha-wealth\.com)$"))).to_be_in_viewport()
    region.evaluate("el => el.scrollTo({left: el.scrollWidth})")
    page.wait_for_timeout(200)
    assert not page.evaluate(TABLE_EDGES)["more_right"]  # nothing more to the right: no fade


@scenario
def the_segment_menu_fits_a_small_tablet(page):
    page.set_viewport_size({"width": 768, "height": 900})
    research(page)
    pane = page.locator("section[aria-label=Prospects]").bounding_box()
    seg = segment_button(page)
    box = seg.bounding_box()
    assert box["x"] >= pane["x"] and box["x"] + box["width"] <= pane["x"] + pane["width"] + 1, (box, pane)
    seg.click()
    menu = page.get_by_role("menu", name="Customer segments").bounding_box()
    assert menu["x"] >= 0 and menu["x"] + menu["width"] <= 768 + 1, menu


def main():
    headed = "--headed" in sys.argv
    failures, chosen = [], []
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=not headed)
        only = sys.argv[sys.argv.index("--only") + 1] if "--only" in sys.argv else None
        chosen = [f for f in results if not only or only in f.__name__]
        for fn in chosen:
            context = browser.new_context(viewport={"width": 1400, "height": 900})
            page = context.new_page()
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            start = time.time()
            try:
                page.goto(BASE)
                page.locator("#composer").wait_for()
                expect(page.get_by_role("button", name="View a sample")).to_be_enabled(timeout=10_000)
                fn(page)
                assert not errors, f"page errors: {errors}"
                print(f"PASS  {fn.__name__}  ({time.time() - start:.1f}s)")
            except Exception as exc:
                failures.append(fn.__name__)
                shot(page, f"FAIL-{fn.__name__}")
                print(f"FAIL  {fn.__name__}: " + (str(exc)[:1200] if only else str(exc).splitlines()[0][:300]))
            context.close()
        browser.close()
    print(f"\n{len(chosen) - len(failures)}/{len(chosen)} passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
