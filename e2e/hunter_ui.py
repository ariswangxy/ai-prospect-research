"""Offline browser test of the owner-only Hunter lookup against the mock backend.

    # terminal 1: a fresh mock backend with Hunter faked (monthly cap 2)
    cd backend && MOCK_HUNTER=1 .venv/bin/python ../e2e/mock_backend.py
    # terminal 2: the frontend
    cd frontend && npm run dev
    # terminal 3
    uv run --with playwright python e2e/hunter_ui.py [--headed] [--shots DIR]

The steps run in order against one backend: the Hunter cache and the monthly count carry
over from step to step, as in production. Restart the backend before each run. Nothing is
sent to Hunter or OpenAI.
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
state = {}


def shot(page, name):
    if SHOTS:
        SHOTS.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(SHOTS / f"hunter-{name}.png"))


def calls(page):
    """Requests that reached (fake) Hunter so far."""
    return page.request.get(f"{BASE}/api/_mock/hunter-calls").json()["calls"]


def send(page, text, replies):
    page.locator("#composer").fill(text)
    page.locator("#composer").press("Enter")
    expect(page.get_by_text(REPLY)).to_have_count(replies, timeout=30_000)


def people(page):
    return page.locator("section[aria-label=Prospects]")


def owner_finds_and_verifies_on_click(page):
    run_ids = []
    page.on("request", lambda r: run_ids.extend(re.findall(r"/api/runs/([^/]+)/hunter", r.url)))
    send(page, "I work at Northwind. Find me potential customers.", 1)
    send(page, "Find their CTOs.", 2)
    expect(page.get_by_role("tab", name=re.compile(r"people 2"))).to_have_attribute("aria-selected", "true")
    expect(people(page)).to_contain_text("Not published")

    # Opening a contact sends nothing; one click sends one request.
    page.get_by_role("button", name="Open Tom Park").click()
    panel = page.get_by_role("complementary", name="Tom Park")
    find = panel.get_by_role("button", name="Find email with Hunter")
    expect(find).to_be_visible()
    expect(panel).to_contain_text("Sends name and company domain to Hunter · 1 request")
    assert calls(page) == 0
    shot(page, "1-before")
    find.click()
    expect(panel.get_by_role("link", name=TOM)).to_be_visible(timeout=10_000)
    expect(panel).to_contain_text("Verified")
    expect(panel).to_contain_text("Hunter source alpha-wealth.com/news/tom-park-joins")
    expect(panel).to_contain_text("Delivery is not guaranteed.")
    expect(find).to_be_hidden()
    expect(people(page).locator("tbody")).to_contain_text(TOM)  # the table shows it too
    assert calls(page) == 1
    shot(page, "2-found")

    # A published address is verified, keeping where it was published.
    page.get_by_role("button", name="Open Ana Ruiz").click()
    panel = page.get_by_role("complementary", name="Ana Ruiz")
    expect(panel).to_contain_text("Sends work email to Hunter · 1 request")
    panel.get_by_role("button", name="Verify with Hunter").click()
    expect(panel).to_contain_text("Hunter · Catch-all", timeout=10_000)
    expect(panel).to_contain_text("Published on alpha-wealth.com/team")
    assert calls(page) == 2
    shot(page, "3-verified")
    panel.get_by_role("button", name="Close").click()

    # After a reload the results come from the cache, with no new request.
    page.goto(page.url)
    expect(page.get_by_text(REPLY)).to_have_count(2, timeout=10_000)
    page.get_by_role("tab", name=re.compile(r"people 2")).click()
    expect(people(page).locator("tbody")).to_contain_text(TOM)
    page.get_by_role("button", name="Open Tom Park").click()
    expect(page.get_by_role("complementary", name="Tom Park")).to_contain_text("Hunter source")
    expect(page.get_by_role("button", name="Find email with Hunter")).to_have_count(0)
    page.get_by_role("complementary", name="Tom Park").get_by_role("button", name="Close").click()

    # The owner's export includes it; the public CSV and API do not.
    with page.expect_download() as download:
        people(page).get_by_role("button", name="Export CSV").click()
    text = Path(download.value.path()).read_text()
    assert text.splitlines()[0].endswith(",Hunter check") and TOM in text and "Catch-all" in text, text
    run = run_ids[0]
    public = page.request.get(f"{BASE}/api/runs/{run}/contacts.csv").text()
    assert TOM not in public and "Catch-all" not in public, public
    assert page.request.get(f"{BASE}/api/runs/{run}/hunter").status == 403
    assert page.request.get(f"{BASE}/api/runs/{run}/hunter.csv").status == 403
    assert page.request.get(f"{BASE}/api/runs/{run}/hunter", headers={"X-Access-Code": CODE}).status == 200
    assert calls(page) == 2
    state["url"] = page.url


def a_visitor_never_sees_hunter(page):
    page.goto(state["url"])  # the owner's conversation link, opened without the code
    expect(page.get_by_text(REPLY)).to_have_count(2, timeout=10_000)
    page.get_by_role("tab", name=re.compile(r"people 2")).click()
    expect(people(page).locator("tbody")).to_contain_text("Not published")
    page.get_by_role("button", name="Open Tom Park").click()
    panel = page.get_by_role("complementary", name="Tom Park")
    expect(panel).to_contain_text("No public address found. None is guessed.")
    expect(panel.get_by_role("button", name=re.compile("Hunter"))).to_have_count(0)
    page.get_by_role("button", name="Open Ana Ruiz").click()
    expect(page.get_by_role("complementary", name="Ana Ruiz")).not_to_contain_text("Hunter")
    page.wait_for_timeout(500)
    assert TOM not in page.content() and "Catch-all" not in page.content()
    shot(page, "4-visitor")


def on_a_phone_the_cache_and_cap_hold(page):
    page.set_viewport_size({"width": 390, "height": 844})
    send(page, "I work at Northwind. Find me potential customers.", 1)
    send(page, "Find their CTOs.", 2)
    page.get_by_role("navigation", name="View").get_by_role("button", name=re.compile("prospects", re.I)).click()
    pane = people(page)
    # Tom was looked up in another run: the answer is reused, with no request.
    pane.locator("ul > li > button", has_text="Tom Park").click()
    panel = page.get_by_role("complementary", name="Tom Park")
    expect(panel.get_by_role("link", name=TOM)).to_be_visible()
    expect(panel).to_contain_text("Hunter source")
    panel.get_by_role("button", name="Close").click()
    assert calls(page) == 2
    # Contacts at Beta Advisors (a long press selects it), then a third person passes the
    # monthly cap of 2: a plain message, nothing sent.
    pane.get_by_role("tab", name="companies").click()
    beta = pane.locator("ul > li > button", has_text="beta-advisors.com")
    beta.dispatch_event("pointerdown")
    page.wait_for_timeout(600)
    beta.dispatch_event("pointerup")
    expect(pane.get_by_text("1 selected")).to_be_visible()
    pane.get_by_role("button", name="Find contacts").click()
    page.get_by_role("dialog", name="Find contacts").get_by_role("button", name="Find contacts").click()
    expect(pane).to_contain_text("Maya Patel", timeout=20_000)
    pane.locator("ul > li > button", has_text="Maya Patel").click()
    panel = page.get_by_role("complementary", name="Maya Patel")
    verify = panel.get_by_role("button", name="Verify with Hunter")
    box = verify.bounding_box()
    assert box["x"] >= 0 and box["x"] + box["width"] <= 390 and box["height"] >= 40, box
    verify.click()
    expect(panel.get_by_role("alert")).to_have_text("Monthly Hunter request limit reached.", timeout=10_000)
    expect(verify).to_be_enabled()  # it can be tried again later
    assert calls(page) == 2
    width = page.evaluate("() => [document.documentElement.scrollWidth, window.innerWidth]")
    assert width[0] <= width[1], width
    shot(page, "5-phone-cap")


STEPS = [(owner_finds_and_verifies_on_click, True), (a_visitor_never_sees_hunter, False),
         (on_a_phone_the_cache_and_cap_hold, True)]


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
                break  # later steps build on this one
            context.close()
        browser.close()
    print(f"\n{len(STEPS) - len(failures)}/{len(STEPS)} passed" if not failures else "\nstopped")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
