"""Offline browser test of the owner-only Hunter lookups against the mock backend.

    # terminal 1: the mock backend with Hunter faked
    cd backend && MOCK_HUNTER=1 .venv/bin/python ../e2e/mock_backend.py
    # terminal 2: the frontend
    cd frontend && npm run dev
    # terminal 3
    uv run --with playwright python e2e/hunter_ui.py [--headed] [--shots DIR]

Each step resets the Hunter cache, monthly count and automatic passes through the mock's
test controls; the visitor step reuses the owner's conversation from the step before it.
Nothing is sent to Hunter or OpenAI.
"""

import re
import sys
import time
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

BASE = "http://localhost:3010"
SHOTS = Path(sys.argv[sys.argv.index("--shots") + 1]) if "--shots" in sys.argv else None
REPLY = "Mock reply"
CODE = "e2e-owner-code"  # HUNTER_OWNER_CODE in mock_backend.py
TOM = "tom.park@alpha-wealth.com"  # what fake Hunter finds for Tom Park, who publishes no address
FOUND_TOM = "Hunter found 1 work email (1 verified)."
state = {}


def shot(page, name):
    if SHOTS:
        SHOTS.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(SHOTS / f"hunter-{name}.png"))


def control(page, **body):
    """The mock's Hunter test controls (reset, fail, cap). Returns requests made so far."""
    return page.request.post(f"{BASE}/api/_mock/hunter", data=body).json()["calls"]


def calls(page):
    """Requests that reached (fake) Hunter so far."""
    return page.request.get(f"{BASE}/api/_mock/hunter-calls").json()["calls"]


def send(page, text, replies):
    page.locator("#composer").fill(text)
    page.locator("#composer").press("Enter")
    expect(page.get_by_text(REPLY)).to_have_count(replies, timeout=30_000)


def pane(page):
    return page.locator("section[aria-label=Prospects]")


def export(page, option):
    """Export CSV from the People tab with one of its options; returns the file's text."""
    pane(page).get_by_role("button", name="Export CSV").click()
    dialog = page.get_by_role("dialog", name="Export CSV")
    dialog.get_by_label(re.compile(option)).check()
    with page.expect_download() as download:
        dialog.get_by_role("button", name="Download").click()
    return Path(download.value.path()).read_text()


def view(page, name):
    """The Companies / People switch."""
    pane(page).get_by_role("tab", name=re.compile(name, re.I)).click()


def alpha_count(page, emails):
    label = "Show the contacts with a work email at" if emails else "Show the contacts at"
    return pane(page).get_by_role("button", name=re.compile(f"^{label} (Alpha Wealth|alpha-wealth\\.com)$"))


def research_and_find_ctos(page):
    send(page, "I work at Northwind. Find me potential customers.", 1)
    send(page, "Find their CTOs.", 2)


def a_chat_search_looks_up_missing_emails(page):
    control(page, reset=True, fail=False, cap=10)
    run_ids = []
    page.on("request", lambda r: run_ids.extend(re.findall(r"/api/runs/([^/]+)/hunter", r.url)))
    research_and_find_ctos(page)
    # Once the reply is in, Tom (no published address) is looked up without a click; Ana's
    # published address is left alone. Progress shows in the contact search's own summary...
    research = page.locator("section[aria-label=Research]")
    expect(research.get_by_role("status").filter(has_text="Looking up missing work emails · 1 of 1")).to_be_visible(timeout=10_000)
    # ...which then counts what Hunter found: one summary, no separate note.
    expect(research.get_by_text("2 with a work email · 1 found by Hunter")).to_be_visible(timeout=15_000)
    expect(research.get_by_text(FOUND_TOM)).to_have_count(0)
    expect(pane(page).get_by_role("status")).to_have_text(FOUND_TOM)
    expect(pane(page).locator("tbody")).to_contain_text(TOM)
    assert calls(page) == 1
    shot(page, "1-auto")
    page.get_by_role("button", name="Open Tom Park").click()
    panel = page.get_by_role("complementary", name="Tom Park")
    expect(panel.get_by_role("link", name=TOM)).to_be_visible()
    expect(panel).to_contain_text("Hunter source alpha-wealth.com/news/tom-park-joins")
    expect(panel.get_by_role("button", name=re.compile("Hunter"))).to_have_count(0)

    # Verifying a published address stays a click.
    page.get_by_role("button", name="Open Ana Ruiz").click()
    panel = page.get_by_role("complementary", name="Ana Ruiz")
    panel.get_by_role("button", name="Verify with Hunter").click()
    expect(panel).to_contain_text("Hunter · Catch-all", timeout=10_000)
    expect(panel).to_contain_text("Published on alpha-wealth.com/team")
    assert calls(page) == 2
    panel.get_by_role("button", name="Close").click()

    # Companies counts the work emails (Ana's and the one Hunter found) and opens People there.
    view(page, "companies")
    expect(alpha_count(page, emails=True)).to_have_text("2")
    shot(page, "1-companies")
    alpha_count(page, emails=False).click()
    expect(pane(page).get_by_label("Filter by company")).to_have_value("alpha-wealth.com")
    expect(pane(page).get_by_role("button", name=re.compile("^All")).first).to_have_attribute("aria-pressed", "true")
    view(page, "companies")
    alpha_count(page, emails=True).click()
    expect(pane(page).get_by_role("button", name=re.compile("^Has email"))).to_have_attribute("aria-pressed", "true")
    expect(pane(page).locator("tbody tr")).to_have_count(2)
    pane(page).get_by_role("button", name=re.compile("^Verified")).click()
    expect(pane(page).locator("tbody tr")).to_have_count(1)
    expect(pane(page).locator("tbody")).to_contain_text(TOM)
    shot(page, "1-people-verified")

    # A reload shows the cached results and starts no new pass.
    page.goto(page.url)
    expect(page.get_by_text(REPLY)).to_have_count(2, timeout=10_000)
    page.get_by_role("tab", name=re.compile(r"people 2")).click()
    expect(pane(page).locator("tbody")).to_contain_text(TOM)
    page.wait_for_timeout(1500)
    assert calls(page) == 2

    # The owner's export includes it; the public CSV and API do not. Each option is a filter of
    # stored results: no lookups.
    pane(page).get_by_role("button", name="Export CSV").click()
    dialog = page.get_by_role("dialog", name="Export CSV")
    expect(dialog.get_by_label(re.compile("Contacts with emails"))).to_be_checked()
    shot(page, "1-export")
    page.keyboard.press("Escape")
    text = export(page, "Contacts with emails")
    lines = text.splitlines()
    assert lines[0].startswith("Name,Job title,Company,Domain,Work email,Email status,LinkedIn,Role fit (inferred),"
                               "Company fit score,Source,Email source,"), lines[0]
    assert lines[0].endswith(",Hunter check") and TOM in text and "Catch-all" in text, text
    assert len(lines) == 3 and ",Company fit score," in lines[0] and ",100," in lines[1], text
    verified = export(page, "Verified emails only").splitlines()
    assert len(verified) == 2 and TOM in verified[1], verified
    assert len(export(page, "All contacts").splitlines()) == 3  # both have an address
    run = run_ids[0]
    public = page.request.get(f"{BASE}/api/runs/{run}/contacts.csv").text()
    assert TOM not in public and "Catch-all" not in public, public
    for method, path in [("get", "hunter"), ("get", "hunter.csv"), ("post", "hunter/auto")]:
        assert getattr(page.request, method)(f"{BASE}/api/runs/{run}/{path}").status == 403, path
    assert page.request.get(f"{BASE}/api/runs/{run}/hunter", headers={"X-Access-Code": CODE}).status == 200
    assert calls(page) == 2
    state["url"] = page.url


def a_visitor_never_sees_hunter(page):
    page.goto(state["url"])  # the owner's conversation link, opened without the code
    expect(page.get_by_text(REPLY)).to_have_count(2, timeout=10_000)
    page.get_by_role("tab", name=re.compile(r"people 2")).click()
    expect(pane(page).locator("tbody")).to_contain_text("Unavailable")
    expect(pane(page).locator("tbody")).not_to_contain_text("Not looked up")
    # Only published addresses count for visitors: Ana's, not the one Hunter found for Tom.
    view(page, "companies")
    expect(alpha_count(page, emails=True)).to_have_text("1")
    view(page, "people")
    pane(page).get_by_role("button", name="Export CSV").click()
    expect(page.get_by_role("dialog", name="Export CSV").get_by_label(re.compile("Verified emails only"))).to_be_disabled()
    page.keyboard.press("Escape")
    page.get_by_role("button", name="Open Tom Park").click()
    panel = page.get_by_role("complementary", name="Tom Park")
    expect(panel).to_contain_text("No public address found. None is guessed.")
    expect(panel.get_by_role("button", name=re.compile("Hunter"))).to_have_count(0)
    page.wait_for_timeout(1000)
    content = page.content()
    assert TOM not in content and "Catch-all" not in content and "Hunter found" not in content
    assert calls(page) == 2
    shot(page, "2-visitor")


def a_button_search_looks_up_missing_emails(page):
    control(page, reset=True)
    send(page, "I work at Northwind. Find me potential customers.", 1)
    page.get_by_label(re.compile(r"^Select (Alpha Wealth|alpha-wealth\.com)$")).check()
    pane(page).get_by_role("button", name="Find contacts").click()
    dialog = page.get_by_role("dialog", name="Find contacts")
    dialog.get_by_label("Who to reach").fill("CTO")
    dialog.get_by_role("button", name="Find contacts").click()
    research = page.locator("section[aria-label=Research]")
    expect(research.get_by_text(re.compile(r"^Found \d+ contacts?"))).to_be_visible(timeout=20_000)
    expect(research.get_by_text(re.compile(r"1 found by Hunter"))).to_be_visible(timeout=15_000)  # in its summary
    expect(pane(page).locator("tbody")).to_contain_text(TOM)
    assert calls(page) == 1
    shot(page, "3-button")


def a_failed_lookup_can_be_retried_by_hand(page):
    control(page, reset=True, fail=True)
    research_and_find_ctos(page)
    research = page.locator("section[aria-label=Research]")
    expect(research.get_by_text(re.compile(r"Hunter couldn’t complete the lookups: 1 person wasn’t looked up"))).to_be_visible(timeout=15_000)
    page.get_by_role("button", name="Open Tom Park").click()
    panel = page.get_by_role("complementary", name="Tom Park")
    expect(panel).to_contain_text("Automatic lookup failed: Hunter unavailable.")
    find = panel.get_by_role("button", name="Find email with Hunter")
    shot(page, "4-failed")
    control(page, fail=False)
    page.wait_for_timeout(2500)  # the mock's 2 s claim on a failed lookup
    find.click()
    expect(panel.get_by_role("link", name=TOM)).to_be_visible(timeout=10_000)
    expect(panel).not_to_contain_text("Automatic lookup failed")
    assert calls(page) == 2


def on_a_phone_the_monthly_limit_holds(page):
    control(page, reset=True, cap=0)
    page.set_viewport_size({"width": 390, "height": 844})
    research_and_find_ctos(page)
    page.get_by_role("navigation", name="View").get_by_role("button", name=re.compile("prospects", re.I)).click()
    expect(pane(page).get_by_role("status")).to_have_text(
        "The monthly Hunter limit is reached: 1 person wasn’t looked up.", timeout=15_000)
    tom = pane(page).locator("ul > li > button", has_text="Tom Park")
    expect(tom).to_contain_text(re.compile("Unavailable.*Monthly limit reached"))  # not "not found"
    export_bar = pane(page).get_by_role("button", name="Export CSV")
    box = export_bar.bounding_box()
    assert box["width"] >= 300 and box["height"] >= 44, box
    shot(page, "5-phone-people")
    tom.click()
    panel = page.get_by_role("complementary", name="Tom Park")
    expect(panel).to_contain_text("Not looked up: the monthly Hunter limit is reached.")
    expect(panel).not_to_contain_text("Automatic lookup failed")
    find = panel.get_by_role("button", name="Find email with Hunter")
    box = find.bounding_box()
    assert box["x"] >= 0 and box["x"] + box["width"] <= 390 and box["height"] >= 40, box
    expect(find).to_be_disabled()
    panel.get_by_role("button", name="Close").click()
    assert calls(page) == 0
    # The phone's company rows: the email count (Ana's published address) opens People.
    view(page, "companies")
    row = pane(page).locator("ul > li", has_text="alpha-wealth.com")
    expect(row).to_contain_text("1 email")
    shot(page, "5-phone-companies")
    row.get_by_role("button", name="1 email").click()
    expect(pane(page).get_by_role("button", name=re.compile("^Has email"))).to_have_attribute("aria-pressed", "true")
    expect(pane(page).locator("ul > li > button")).to_have_count(1)
    width = page.evaluate("() => [document.documentElement.scrollWidth, window.innerWidth]")
    assert width[0] <= width[1], width
    shot(page, "5-phone-limit")
    control(page, cap=10)


def skipped_contacts_can_be_retried(page):
    control(page, reset=True, cap=0)
    research_and_find_ctos(page)
    status = pane(page).get_by_role("status")
    expect(status).to_have_text("The monthly Hunter limit is reached: 1 person wasn’t looked up.", timeout=15_000)
    expect(status.get_by_role("button")).to_have_count(0)  # nothing to retry while at the limit
    expect(pane(page).locator("tbody tr", has_text="Tom Park")).to_contain_text("Monthly limit reached")
    view(page, "companies")
    expect(alpha_count(page, emails=True)).to_have_text("1")
    # Next month (a higher cap here): the skipped contact can be retried, once.
    control(page, cap=10)
    page.goto(page.url)
    expect(page.get_by_text(REPLY)).to_have_count(2, timeout=10_000)
    view(page, "people")
    retry = pane(page).get_by_role("button", name="Retry 1 skipped")
    expect(retry).to_be_visible(timeout=10_000)
    expect(pane(page).locator("tbody tr", has_text="Tom Park")).to_contain_text("Not looked up yet")
    shot(page, "6-retry")
    assert calls(page) == 0
    retry.click()
    expect(pane(page).locator("tbody")).to_contain_text(TOM, timeout=10_000)
    expect(retry).to_have_count(0)
    assert calls(page) == 1
    view(page, "companies")
    expect(alpha_count(page, emails=True)).to_have_text("2")
    page.goto(page.url)  # answers are kept: nothing to retry, nothing sent again
    expect(page.get_by_text(REPLY)).to_have_count(2, timeout=10_000)
    view(page, "people")
    expect(pane(page).locator("tbody")).to_contain_text(TOM)
    page.wait_for_timeout(1500)
    expect(pane(page).get_by_role("button", name=re.compile("^Retry"))).to_have_count(0)
    assert calls(page) == 1


def the_conversation_offers_the_skipped_lookups(page):
    """The owner's quick reply runs the People tab's Retry skipped: once, its result a local note."""
    control(page, reset=True, cap=0)
    research_and_find_ctos(page)
    expect(pane(page).get_by_role("status")).to_have_text(re.compile("monthly Hunter limit is reached"), timeout=15_000)
    group = page.get_by_role("group", name="Suggested replies")
    expect(group.get_by_role("button", name=re.compile("missing email"))).to_have_count(0)  # nothing to retry yet
    control(page, cap=10)
    page.goto(page.url)
    expect(page.get_by_text(REPLY)).to_have_count(2, timeout=10_000)
    lookup = group.get_by_role("button", name="Find 1 missing email")
    expect(lookup).to_be_visible(timeout=10_000)
    shot(page, "7-chip")
    assert calls(page) == 0
    lookup.click()
    expect(page.locator("section[aria-label=Research]").get_by_text(FOUND_TOM)).to_be_visible(timeout=10_000)
    expect(lookup).to_have_count(0)
    assert calls(page) == 1
    # Asked in words with nothing left to look up: said so, nothing sent.
    page.locator("#composer").fill("find the missing emails")
    page.locator("#composer").press("Enter")
    expect(page.get_by_text("Every contact has already been looked up.")).to_be_visible(timeout=10_000)
    page.wait_for_timeout(1000)
    assert calls(page) == 1


def wealth_com_contacts_and_hunter_in_one_summary(page):
    """Wealth.com's owner says yes to the contact search: the search and the automatic Hunter pass end in
    one summary, then one question."""
    control(page, reset=True, fail=False, cap=10)
    page.locator("#composer").fill("I work at Wealth.com. Find me potential customers.")
    page.locator("#composer").press("Enter")
    research = page.locator("section[aria-label=Research]")
    expect(research.get_by_text("Harbor Lane Wealth fits best. Find their Managing Partner or Head of Planning?",
                                exact=True)).to_be_visible(timeout=30_000)
    page.locator("#composer").fill("yes")
    page.locator("#composer").press("Enter")
    expect(research.get_by_text("Found 2 contacts at 1 company")).to_be_visible(timeout=30_000)
    expect(research.get_by_text("2 with a work email · 1 found by Hunter")).to_be_visible(timeout=15_000)
    expect(research.get_by_text("Cedar Point Advisors is also a fit. Find contacts there too?", exact=True)).to_be_visible()
    expect(research.get_by_text(re.compile(r"^Hunter found"))).to_have_count(0)
    expect(pane(page).locator("tbody")).to_contain_text("omar@harborlane-wealth.com")
    assert calls(page) == 1
    shot(page, "8-wealth-one-summary")


STEPS = [(a_chat_search_looks_up_missing_emails, True), (a_visitor_never_sees_hunter, False),
         (a_button_search_looks_up_missing_emails, True), (a_failed_lookup_can_be_retried_by_hand, True),
         (on_a_phone_the_monthly_limit_holds, True), (skipped_contacts_can_be_retried, True),
         (the_conversation_offers_the_skipped_lookups, True), (wealth_com_contacts_and_hunter_in_one_summary, True)]


def main():
    failures = []
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless="--headed" not in sys.argv)
        for fn, owner in STEPS:
            context = browser.new_context(viewport={"width": 1400, "height": 900})
            if owner:
                context.add_init_script(f"localStorage.setItem('prospect-research-access', '{CODE}')")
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
                print(f"FAIL  {fn.__name__}: {str(exc)[:1200]}")
                if fn is a_chat_search_looks_up_missing_emails:
                    break  # the visitor step needs its conversation
            context.close()
        browser.close()
    print(f"\n{len(STEPS) - len(failures)}/{len(STEPS)} passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
