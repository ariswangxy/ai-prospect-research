"""Offline end-to-end tests of the research UI against the mock backend.

    # terminal 1: the backend with OpenAI and the web faked (port 8010, where Next proxies /api)
    cd backend && .venv/bin/python ../e2e/mock_backend.py
    # terminal 2: the frontend
    cd frontend && npm run dev
    # terminal 3
    uv run --with playwright python e2e/agent_ui.py [--headed] [--shots DIR]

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


@scenario
def one_message_researches_end_to_end(page):
    send(page, "I work at Northwind. Find me potential customers.")
    # Real tool events stream in while the agent works...
    expect(page.get_by_text("Reading northwind.ai")).to_be_visible(timeout=10_000)
    expect(page.get_by_role("status").get_by_text("Searching the web for independent advisory firms")).to_be_visible(timeout=10_000)
    # ...and the table fills before the reply arrives.
    rows(page).first.wait_for(timeout=15_000)
    assert page.get_by_text(REPLY).count() == 0, "the table should fill before the reply"
    shot(page, "1-working")
    expect(page.get_by_text(REPLY)).to_be_visible(timeout=30_000)
    expect(rows(page)).to_have_count(3)
    expect(page.get_by_text(re.compile(r"counted as 1 search"))).to_be_visible()
    expect(page.get_by_text("Looking for independent advisory firms · selling for Northwind")).to_be_visible()
    expect(page.get_by_text(re.compile(r"Independent advisory firm 60 · Serves families 40"))).to_be_visible()
    assert "session=" in page.url
    # The steps fold into one line once the reply is in.
    expect(page.get_by_text(re.compile(r"^\d+ steps$"))).to_be_visible()
    shot(page, "1-done")


@scenario
def a_reload_restores_the_conversation_and_table(page):
    research(page)
    url = page.url
    page.goto(url)
    expect(page.get_by_text(REPLY)).to_be_visible(timeout=10_000)
    expect(page.get_by_text("I work at Northwind. Find me potential customers.")).to_be_visible()
    expect(rows(page)).to_have_count(3)
    expect(page.get_by_text(re.compile(r"Independent advisory firm 60"))).to_be_visible()


@scenario
def new_weights_rescore_without_research(page):
    research(page)
    before = page.locator("section[aria-label=Prospects] tbody").inner_text()
    page.get_by_role("button", name="Edit").click()
    page.get_by_label("Weight for Independent advisory firm").fill("20")
    page.get_by_label("Weight for Serves families").fill("80")
    expect(page.get_by_text("Same criteria, new weights: free.")).to_be_visible()
    page.get_by_role("button", name="Rescore").click()
    expect(page.get_by_text(re.compile(r"Independent advisory firm 20 · Serves families 80"))).to_be_visible(timeout=10_000)
    expect(rows(page)).to_have_count(3)
    page.wait_for_timeout(500)
    assert page.locator("section[aria-label=Prospects] tbody").inner_text() != before, "scores should change"


@scenario
def changed_criteria_research_the_same_companies_again(page):
    research(page)
    page.get_by_role("button", name="Edit").click()
    page.get_by_label("Criterion").first.fill("Independent advisory practice")
    expect(page.get_by_text("Changed criteria: counts as 1 search.")).to_be_visible()
    page.get_by_role("button", name="Research 3 companies again").click()
    expect(page.get_by_text(re.compile(r"Independent advisory practice 60"))).to_be_visible(timeout=20_000)
    expect(rows(page)).to_have_count(3)
    expect(page.locator("section[aria-label=Prospects]")).to_contain_text("Independent advisory practice")


@scenario
def follow_ups_build_on_the_conversation(page):
    research(page)
    research(page, "Try clinics instead.", replies=2)
    expect(page.locator("section[aria-label=Prospects]")).to_contain_text("pine-clinic.com")
    expect(page.get_by_text(re.compile(r"Runs clinics 60"))).to_be_visible()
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
def out_of_credits_keeps_the_partial_results(page):
    send(page, "I work at Northwind. credits test")
    expect(page.get_by_text(re.compile(r"spending limit for this project has been reached"))).to_be_visible(timeout=30_000)
    expect(page.get_by_text(re.compile(r"Results so far are in the table"))).to_be_visible()
    expect(rows(page)).to_have_count(3)
    expect(page.get_by_text(re.compile(r"Send your message again"))).to_have_count(0)  # it wouldn't help
    expect(page.locator("#composer")).to_be_enabled()
    shot(page, "7-no-credits")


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
    expect(page.get_by_text(re.compile(r"counted as 1 message"))).to_be_visible()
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
    page.get_by_role("button", name="Try the sample").click()
    page.get_by_role("button", name="Run research").click(timeout=10_000)
    rows(page).first.wait_for(timeout=15_000)
    expect(page.get_by_text(re.compile(r"Sample data"))).to_be_visible()


def main():
    headed = "--headed" in sys.argv
    failures = []
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=not headed)
        for fn in results:
            context = browser.new_context(viewport={"width": 1400, "height": 900})
            page = context.new_page()
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            start = time.time()
            try:
                page.goto(BASE)
                page.locator("#composer").wait_for()
                expect(page.get_by_role("button", name="Try the sample")).to_be_enabled(timeout=10_000)
                fn(page)
                assert not errors, f"page errors: {errors}"
                print(f"PASS  {fn.__name__}  ({time.time() - start:.1f}s)")
            except Exception as exc:
                failures.append(fn.__name__)
                shot(page, f"FAIL-{fn.__name__}")
                print(f"FAIL  {fn.__name__}: {str(exc).splitlines()[0][:300]}")
            context.close()
        browser.close()
    print(f"\n{len(results) - len(failures)}/{len(results)} passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
