"""Offline end-to-end tests of the conversation-first flow: proactive next-step questions, quick-reply
chips, natural replies ("yes", "no", "only high fit", "export"), chat actions that update the table,
reloads, failed actions and duplicate clicks. Against the mock backend: nothing is spent.

    # terminal 1: cd backend && .venv/bin/python ../e2e/mock_backend.py
    # terminal 2: cd frontend && npm run dev
    # terminal 3: backend/.venv/bin/python e2e/conversation_ui.py [--headed] [--shots DIR] [--only NAME]
"""

import json
import re
import sys
import time

from playwright.sync_api import expect, sync_playwright

from agent_ui import BASE, REPLY, details, people, research, rows, segment_button, send, shot

scenarios = []


def scenario(fn):
    scenarios.append(fn)
    return fn


def thread(page):
    return page.locator("section[aria-label=Research]")


def chips(page):
    return page.get_by_role("group", name="Suggested replies").get_by_role("button")


def chip(page, name):
    return page.get_by_role("group", name="Suggested replies").get_by_role("button", name=re.compile(name))


def chat_posts(page):
    posts = []
    page.on("request", lambda r: posts.append(r.post_data) if r.method == "POST" and r.url.endswith("/api/chat") else None)
    return posts


CONTACTS_QUESTION = re.compile(r"^Find the CEO or Managing Partner at the \d+ high-fit compan(y|ies)\?$")


@scenario
def research_ends_with_one_question_and_chips(page):
    research(page)
    expect(thread(page).get_by_text(CONTACTS_QUESTION)).to_be_visible()
    expect(chips(page)).to_have_count(3)
    expect(chips(page).first).to_have_text(re.compile(r"Find decision-makers"))
    expect(chips(page).first).to_have_attribute("title", "Uses 1 search")
    expect(chip(page, "Search outpatient clinics")).to_be_visible()  # the other segment, offered
    shot(page, "conv-1-question-and-chips")


@scenario
def a_chip_finds_contacts_then_offers_export(page):
    research(page)
    posts = chat_posts(page)
    chip(page, "Find decision-makers").click()
    # The Find contacts button's search, from the conversation, then the People tab.
    expect(thread(page).get_by_text(re.compile(r"^Found \d+ contacts? across \d+ compan"))).to_be_visible(timeout=30_000)
    thread(page).get_by_text(re.compile(r"^\d+ steps$")).last.click()
    expect(thread(page).get_by_text(re.compile(r"^Finding CEO, Managing Partner at \d+ compan"))).to_be_visible()
    expect(thread(page).get_by_text(re.compile(r"counted as 1 search"))).to_have_count(2)  # research, then contacts
    expect(page.get_by_role("tab", name=re.compile(r"people \d"))).to_have_attribute("aria-selected", "true")
    expect(people(page)).to_contain_text("Ana Ruiz")
    assert len(posts) == 1 and json.loads(posts[0])["action"] == "contacts:high", posts
    expect(thread(page).get_by_text(re.compile(r"^Export the \d+ contacts? with work emails\?$"))).to_be_visible()
    expect(chip(page, "Export contacts")).to_be_visible()
    expect(page.get_by_text(REPLY)).to_have_count(1)  # no second agent reply: built from the results
    shot(page, "conv-2-contacts-then-export")
    # "yes" now means the export: a download, free.
    with page.expect_download() as download:
        send(page, "yes")
    assert download.value.suggested_filename == "contacts.csv"
    expect(thread(page).get_by_text("Downloading the contacts with work emails as CSV.")).to_be_visible()


@scenario
def natural_replies_filter_decline_and_export(page):
    research(page)
    pane = page.locator("section[aria-label=Prospects]")
    send(page, "only high fit")
    expect(thread(page).get_by_text(re.compile(r"^Showing the \d+ high-fit compan"))).to_be_visible(timeout=10_000)
    expect(pane.get_by_role("button", name=re.compile(r"^High \d"))).to_have_attribute("aria-pressed", "true")
    high = int(re.search(r"\d+", thread(page).get_by_text(re.compile(r"^Showing the \d+")).inner_text()).group())
    expect(rows(page)).to_have_count(high)
    expect(chip(page, "Only high fit")).to_have_count(0)  # already shown: not offered again
    shot(page, "conv-3-only-high-fit")
    send(page, "show all")
    expect(rows(page)).to_have_count(3)
    # "no" to the contacts offer: it isn't offered again until the results change.
    send(page, "no thanks")
    expect(thread(page).get_by_text("OK.", exact=True)).to_be_visible(timeout=10_000)
    expect(chip(page, "Find decision-makers")).to_have_count(0)
    with page.expect_download() as download:
        send(page, "export")
    assert download.value.suggested_filename == "prospects.csv"
    expect(page.get_by_text(re.compile(r"counted as 1 search"))).to_have_count(1)  # only the research


@scenario
def typed_yes_runs_the_offered_search(page):
    research(page)
    send(page, "sure")
    expect(thread(page).get_by_text(re.compile(r"^Found \d+ contacts? across"))).to_be_visible(timeout=30_000)
    expect(page.get_by_role("tab", name=re.compile(r"people \d"))).to_have_attribute("aria-selected", "true")


@scenario
def switching_and_searching_segments_in_words(page):
    research(page)
    send(page, "switch to outpatient clinics")
    expect(segment_button(page)).to_contain_text("outpatient clinics", timeout=10_000)
    expect(thread(page).get_by_text("Switched to outpatient clinics. It isn't searched yet.")).to_be_visible()
    expect(thread(page).get_by_text("Search outpatient clinics?", exact=True)).to_be_visible()
    expect(rows(page)).to_have_count(0)
    shot(page, "conv-4-segment-switch")
    send(page, "yes")  # the agent searches it, as if "Search outpatient clinics" had been typed
    expect(page.get_by_text(REPLY)).to_have_count(2, timeout=30_000)
    expect(page.locator("section[aria-label=Prospects]")).to_contain_text("pine-clinic.com")
    send(page, "go back to advisory practices")
    expect(segment_button(page)).to_contain_text("advisory practices for business owners", timeout=10_000)
    expect(rows(page)).to_have_count(3)


@scenario
def criteria_change_in_words(page):
    research(page)
    send(page, "set wealth planning to 10")
    expect(thread(page).get_by_text(re.compile(r"^Wealth planning now weighs 10"))).to_be_visible(timeout=10_000)
    expect(details(page)).to_contain_text(re.compile(r"Wealth planning\*? 10(?!\d)"))
    # Removing one researches again: it waits for a yes, and saying no keeps them.
    send(page, "remove wealth planning")
    expect(thread(page).get_by_text(re.compile(r"Removing Wealth planning means researching the 3 companies again"))
           ).to_be_visible(timeout=10_000)
    expect(chip(page, "Research again")).to_be_visible()
    shot(page, "conv-5-confirm")
    chip(page, "Keep criteria").click()
    expect(thread(page).get_by_text("OK, the criteria stay as they are.")).to_be_visible(timeout=10_000)
    expect(details(page)).to_contain_text("Wealth planning")
    send(page, "edit criteria")
    expect(page.get_by_label("Weight for Wealth planning")).to_be_visible(timeout=10_000)


@scenario
def a_reload_keeps_the_history_and_the_next_step(page):
    research(page)
    chip(page, "Find decision-makers").click()
    expect(thread(page).get_by_text(re.compile(r"^Found \d+ contacts? across"))).to_be_visible(timeout=30_000)
    page.goto(page.url)
    expect(thread(page).get_by_text(re.compile(r"^Found \d+ contacts? across"))).to_be_visible(timeout=10_000)
    expect(thread(page).get_by_text(re.compile(r"^Export the \d+ contacts? with work emails\?$"))).to_be_visible()
    expect(chip(page, "Export contacts")).to_be_visible()
    expect(thread(page).get_by_text(CONTACTS_QUESTION)).to_be_visible()  # the earlier question stays in the history


@scenario
def a_failed_action_keeps_its_chips_and_can_be_tried_again(page):
    research(page)

    def fail(route):
        body = "\n".join(json.dumps(e) for e in [
            {"type": "session", "session_id": re.search(r"session=([a-f0-9]+)", page.url).group(1)},
            {"type": "error", "status": 502, "detail": "Couldn't finish that. Try again, or rephrase it."}]) + "\n"
        route.fulfill(status=200, content_type="application/x-ndjson", body=body)
    page.route("**/api/chat", fail)
    chip(page, "Find decision-makers").click()
    expect(thread(page).get_by_text(re.compile(r"Couldn't finish that"))).to_be_visible(timeout=10_000)
    page.unroute("**/api/chat")
    expect(chip(page, "Find decision-makers")).to_be_visible()  # nothing ran: still offered
    shot(page, "conv-6-failed")
    chip(page, "Find decision-makers").click()
    expect(thread(page).get_by_text(re.compile(r"^Found \d+ contacts? across"))).to_be_visible(timeout=30_000)


@scenario
def a_double_click_sends_one_request(page):
    research(page)
    posts = chat_posts(page)
    chip(page, "Find decision-makers").dblclick()
    expect(thread(page).get_by_text(re.compile(r"^Found \d+ contacts? across"))).to_be_visible(timeout=30_000)
    page.wait_for_timeout(500)
    assert len(posts) == 1, posts


@scenario
def the_toolbar_and_the_chips_stay_in_step(page):
    research(page)
    # The Find contacts button runs the same search; the chips then offer what comes after it.
    page.locator("section[aria-label=Prospects]").get_by_role("button", name="Find contacts").click()
    page.get_by_role("dialog", name="Find contacts").get_by_role("button", name="Find contacts").click()
    expect(page.get_by_text(re.compile(r"^Found \d+ contacts? across"))).to_be_visible(timeout=30_000)
    expect(chip(page, "Export contacts")).to_be_visible(timeout=10_000)
    expect(chip(page, "Find decision-makers")).to_have_count(0)


def main():
    headed = "--headed" in sys.argv
    only = sys.argv[sys.argv.index("--only") + 1] if "--only" in sys.argv else None
    chosen = [f for f in scenarios if not only or only in f.__name__]
    failures = []
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=not headed)
        for fn in chosen:
            context = browser.new_context(viewport={"width": 1400, "height": 900}, accept_downloads=True)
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
                print(f"FAIL  {fn.__name__}: " + (str(exc)[:1500] if only else str(exc).splitlines()[0][:300]))
            context.close()
        browser.close()
    print(f"\n{len(chosen) - len(failures)}/{len(chosen)} passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
