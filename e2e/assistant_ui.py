"""Offline end-to-end conversations with the research assistant, one seller each: StepFun,
Instawork, Wealth.com and Artly AI (backend/tests/sellers.py, invented prospects). Each is a
realistic multi-turn exchange in the browser: the first request, the assistant's short take and
its one next question naming the strongest prospects, quick replies and short typed answers,
a decline, a change of segment, weak results, a reload. Against the mock backend: nothing is spent.

    # terminal 1: cd backend && .venv/bin/python ../e2e/mock_backend.py
    # terminal 2: cd frontend && npm run dev
    # terminal 3: backend/.venv/bin/python e2e/assistant_ui.py [--headed] [--shots DIR] [--only NAME]
"""

import json
import re
import sys
import time

from playwright.sync_api import expect, sync_playwright

from agent_ui import BASE, rows, segment_button, send, shot
from conversation_ui import chat_posts, chip, chips, thread

scenarios = []


def scenario(fn):
    scenarios.append(fn)
    return fn


def ask(page, text):
    """The one question under the latest reply."""
    expect(thread(page).get_by_text(text, exact=True).last).to_be_visible(timeout=30_000)


def first_request(page, seller):
    send(page, f"I work at {seller}. Find me potential customers.")
    expect(thread(page).get_by_text(re.compile(r"^I looked for "))).to_be_visible(timeout=30_000)


@scenario
def stepfun_through_the_whole_workflow(page):
    first_request(page, "StepFun")
    # The assistant's own short take (whom it targeted, who stands out), then one question by name.
    expect(thread(page).get_by_text(re.compile(r"customer-support software companies, since their chatbots run on "
                                               r"paid model calls \(likely\)\. Helply stands out"))).to_be_visible()
    ask(page, "Helply fits best. Find their CTO or Head of AI?")
    expect(chips(page)).to_have_count(3)
    expect(chips(page)).to_have_text([re.compile("Find decision-makers"), "Only high fit",
                                      re.compile("Search language-learning apps")])
    # Technical detail stays folded: no cost receipt in the thread.
    expect(thread(page).get_by_text(re.compile(r"counted as 1 search"))).not_to_be_visible()
    shot(page, "assist-1-stepfun-research")

    chip(page, "Find decision-makers").click()
    expect(thread(page).get_by_text("Found 2 contacts at 1 company")).to_be_visible(timeout=30_000)
    expect(thread(page).get_by_text("1 with a work email · 1 without")).to_be_visible()
    expect(page.get_by_role("tab", name=re.compile(r"people \d"))).to_have_attribute("aria-selected", "true")
    ask(page, "Ticketly is also a fit. Find contacts there too?")
    shot(page, "assist-2-stepfun-contacts")

    send(page, "more")  # in context: contacts at the remaining company
    expect(thread(page).get_by_text("Found 3 contacts at 2 companies")).to_be_visible(timeout=30_000)
    ask(page, "Export the contacts with work emails?")
    with page.expect_download() as download:
        send(page, "export")
    assert download.value.suggested_filename == "contacts.csv"
    ask(page, "Search language-learning apps next?")  # exported: on to the next segment, not asked again

    send(page, "next")
    expect(thread(page).get_by_text(re.compile(r"^I looked for language-learning apps"))).to_be_visible(timeout=30_000)
    expect(segment_button(page)).to_contain_text("language-learning apps")
    ask(page, "Lingora fits best. Find their CTO or Head of Product?")
    expect(page.get_by_role("tab", name="Companies")).to_have_attribute("aria-selected", "true")
    shot(page, "assist-3-stepfun-next-segment")


@scenario
def instawork_a_no_a_change_of_segment_and_a_reload(page):
    first_request(page, "Instawork")
    ask(page, "Northgate Logistics fits best. Find their Operations Director or HR Manager?")
    send(page, "only high fit")
    expect(thread(page).get_by_text("Showing the 1 high-fit company.")).to_be_visible(timeout=10_000)
    expect(rows(page)).to_have_count(1)
    send(page, "no thanks")
    expect(thread(page).get_by_text("OK.", exact=True)).to_be_visible(timeout=10_000)
    ask(page, "Search event venues and caterers next?")  # the next way on, offered at once
    shot(page, "assist-4-instawork-declined")
    send(page, "switch to event venues")
    expect(thread(page).get_by_text("Switched to event venues and caterers. It isn't searched yet.")
           ).to_be_visible(timeout=10_000)
    posts = chat_posts(page)
    send(page, "do it")
    expect(thread(page).get_by_text(re.compile(r"^I looked for event venues and caterers"))).to_be_visible(timeout=30_000)
    ask(page, "Riverside Hall fits best. Find their General Manager or Catering Director?")
    assert len(posts) == 1 and json.loads(posts[0])["message"] == "do it"
    page.goto(page.url)  # a reload keeps the conversation, the table and the open question
    expect(thread(page).get_by_text("OK.", exact=True)).to_be_visible(timeout=15_000)
    ask(page, "Riverside Hall fits best. Find their General Manager or Catering Director?")
    expect(segment_button(page)).to_contain_text("event venues and caterers")
    expect(rows(page)).to_have_count(2)


@scenario
def wealth_com_a_question_then_yes_to_the_open_offer(page):
    first_request(page, "Wealth.com")
    ask(page, "Harbor Lane Wealth fits best. Find their Managing Partner or Head of Planning?")
    send(page, "why is Cedar Point Advisors only medium?")
    expect(thread(page).get_by_text(re.compile(r"Cedar Point Advisors's site confirms fiduciary advisers"))
           ).to_be_visible(timeout=30_000)
    # The agent answered; the app's open question still stands, so "yes" runs it.
    send(page, "yes")
    expect(thread(page).get_by_text("Found 2 contacts at 1 company")).to_be_visible(timeout=30_000)
    expect(page.get_by_role("tab", name=re.compile(r"people \d"))).to_have_attribute("aria-selected", "true")
    shot(page, "assist-5-wealth-question-then-yes")


@scenario
def artly_weak_results_suggest_refining_or_another_segment(page):
    first_request(page, "Artly AI")
    ask(page, "Most websites don't state the required criteria plainly. Refine the criteria, or try airport "
              "concession operators?")
    expect(chips(page)).to_have_text(["Edit criteria", re.compile("Search airport concession"),
                                      re.compile("Find more companies")])
    shot(page, "assist-6-artly-weak")
    send(page, "yes")  # two ways on: which?
    expect(thread(page).get_by_text(re.compile(r"^Which would you like\?"))).to_be_visible(timeout=10_000)
    send(page, "try airport concession operators")
    expect(thread(page).get_by_text(re.compile(r"^I looked for airport concession operators"))).to_be_visible(timeout=30_000)
    ask(page, "Jetway Provisions fits best. Find their VP of Concessions or Head of Food and Beverage?")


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
