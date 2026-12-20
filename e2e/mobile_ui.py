"""Mobile checks of the research UI against the mock backend (see agent_ui.py for setup).

    uv run --with playwright python e2e/mobile_ui.py [--shots DIR]

Runs the main flows at phone and small-tablet sizes with touch and checks what breaks
first on small screens: sideways scrolling, controls off screen or too small to tap,
the Research / Prospects switch, dialogs and side panels. Nothing is spent.
"""

import re
import sys
import time
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

BASE = "http://localhost:3010"
SHOTS = Path(sys.argv[sys.argv.index("--shots") + 1]) if "--shots" in sys.argv else None
REPLY = "Mock reply"
DEVICES = {"phone-small": (320, 640), "phone": (390, 844), "tablet": (768, 1024)}


def shot(page, name):
    if SHOTS:
        SHOTS.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(SHOTS / f"{name}.png"))


def no_sideways_scroll(page, where):
    width = page.evaluate("() => [document.documentElement.scrollWidth, window.innerWidth]")
    assert width[0] <= width[1], f"{where}: page scrolls sideways ({width[0]}px content in {width[1]}px)"


OFF_SCREEN = []  # reported with the results; usable but partly cut off


def on_screen(page, locator, where):
    box = locator.bounding_box()
    w = page.viewport_size["width"]
    if not (box and box["x"] >= 0 and box["x"] + box["width"] <= w + 1):
        OFF_SCREEN.append(f"{where} off screen: x {box['x']:.0f} to {box['x'] + box['width']:.0f} in {w}px")


def small_targets(page):
    """Visible buttons, links and inputs under 24 px in either direction (WCAG 2.2 minimum)."""
    return page.evaluate("""() => [...document.querySelectorAll('button, a[href], input, select, textarea, summary')]
      .filter(e => { const r = e.getBoundingClientRect(); const s = getComputedStyle(e);
        return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && (r.width < 24 || r.height < 24)
          && !e.closest('[aria-hidden=true]') && e.type !== 'checkbox' && e.type !== 'radio'; })
      .map(e => (e.getAttribute('aria-label') || e.textContent || e.tagName).trim().slice(0, 30)
        + ' ' + Math.round(e.getBoundingClientRect().width) + 'x' + Math.round(e.getBoundingClientRect().height))""")


def tab(page, name):
    page.get_by_role("navigation", name="View").get_by_role("button", name=re.compile(name, re.I)).click()


def flow(page, device):
    findings = []
    w = page.viewport_size["width"]
    narrow = w < 768
    no_sideways_scroll(page, "start")
    send = lambda t: (page.locator("#composer").fill(t), page.locator("#composer").press("Enter"))  # noqa: E731
    send("I work at Northwind. Find me potential customers.")
    expect(page.locator("section[aria-label=Research]").get_by_text("Reading northwind.ai").first).to_be_visible(timeout=10_000)
    shot(page, f"{device}-1-working")
    expect(page.get_by_text(REPLY)).to_be_attached(timeout=30_000)
    no_sideways_scroll(page, "reply")
    on_screen(page, page.locator("#composer"), "composer")
    shot(page, f"{device}-2-reply")

    # The criteria editor (behind ⋯) fits.
    page.get_by_role("button", name="More").click()
    menu = page.get_by_role("menu", name="More")
    on_screen(page, menu, "more menu")
    menu.get_by_role("menuitem", name="Edit criteria").click()
    no_sideways_scroll(page, "criteria editor")
    shot(page, f"{device}-3-criteria")
    page.get_by_role("button", name="Cancel").click()

    if narrow:  # one pane at a time: the header switches between them
        expect(page.locator("section[aria-label=Prospects]")).to_be_hidden()
        tab(page, "prospects")
        expect(page.locator("section[aria-label=Research]")).to_be_hidden()
    pane = page.locator("section[aria-label=Prospects]")
    # Phones get a vertical list; wider screens the table.
    rows = pane.locator("ul > li button.row-open") if narrow else pane.locator("tbody tr")
    expect(rows).to_have_count(3)
    if narrow:
        expect(pane.get_by_role("region", name="Prospects table")).to_have_count(0)
    no_sideways_scroll(page, "prospects")
    # The segment dropdown shows once, and it and its menu stay on screen.
    selectors = pane.locator("button[aria-haspopup=menu]:not([aria-label^=Sort])")
    expect(selectors).to_have_count(1)
    seg = selectors.first
    on_screen(page, seg, "segment dropdown")
    seg.click()
    on_screen(page, page.get_by_role("menu", name="Customer segments"), "segment menu")
    page.keyboard.press("Escape")
    if not narrow:  # the table scrolls inside its pane, Company in view
        region = page.get_by_role("region", name="Prospects table")
        region.evaluate("el => el.scrollTo({left: 400})")
        page.wait_for_timeout(200)
        company = region.locator("thead th", has_text="Company")
        assert company.bounding_box()["x"] >= region.bounding_box()["x"] - 1, "Company column scrolled away"
        region.evaluate("el => el.scrollTo({left: 0})")
    no_sideways_scroll(page, "table scrolled")
    shot(page, f"{device}-4-prospects")

    # Select a company: a long press on a phone, the checkbox elsewhere.
    if narrow:
        first = rows.first
        first.dispatch_event("pointerdown")
        page.wait_for_timeout(600)
        first.dispatch_event("pointerup")
        expect(pane.get_by_text("1 selected")).to_be_visible()
    else:
        page.get_by_label(re.compile(r"^Select (Alpha Wealth|alpha-wealth\.com)$")).check()
    # Find contacts dialog stays on screen.
    find = pane.get_by_role("button", name="Find contacts")
    on_screen(page, find, "find contacts button")
    find.click()
    dialog = page.get_by_role("dialog", name="Find contacts")
    expect(dialog).to_be_visible()
    on_screen(page, dialog, "find contacts dialog")
    on_screen(page, dialog.get_by_role("button", name="Find contacts"), "dialog button")
    shot(page, f"{device}-5-dialog")
    dialog.get_by_role("button", name="Find contacts").click()
    expect(page.get_by_role("tab", name=re.compile(r"people [1-9]"))).to_have_attribute("aria-selected", "true", timeout=20_000)
    no_sideways_scroll(page, "people")
    shot(page, f"{device}-6-people")

    # A contact opens as a full-width panel that can be closed.
    (pane.locator("ul > li > button") if narrow else pane.locator("tbody tr")).first.click()
    panel = page.get_by_role("complementary")
    expect(panel).to_be_visible()
    on_screen(page, panel, "contact panel")
    page.wait_for_timeout(300)
    shot(page, f"{device}-7-contact")
    panel.get_by_role("button", name="Close").click()

    # Back to the conversation for a follow-up.
    if narrow:
        tab(page, "research")
    send("Find their CTOs.")
    expect(page.get_by_text(REPLY)).to_have_count(2, timeout=30_000)
    no_sideways_scroll(page, "follow-up")
    shot(page, f"{device}-8-followup")
    findings += [f"small tap target: {t}" for t in small_targets(page)]
    findings += OFF_SCREEN
    OFF_SCREEN.clear()
    return findings


def main():
    failures, notes = [], {}
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome")
        for device, (w, h) in DEVICES.items():
            context = browser.new_context(viewport={"width": w, "height": h}, is_mobile=w < 768, has_touch=True,
                                          device_scale_factor=2)
            page = context.new_page()
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            start = time.time()
            try:
                page.goto(BASE)
                page.locator("#composer").wait_for()
                expect(page.get_by_role("button", name="View a sample")).to_be_enabled(timeout=10_000)
                notes[device] = flow(page, device)
                assert not errors, f"page errors: {errors}"
                print(f"PASS  {device} {w}x{h}  ({time.time() - start:.1f}s)")
            except Exception as exc:
                failures.append(device)
                shot(page, f"FAIL-{device}")
                print(f"FAIL  {device} {w}x{h}: {str(exc)[:600]}")
            context.close()
        browser.close()
    for device, found in notes.items():
        for line in sorted(set(found)):
            print(f"  note  {device}: {line}")
    print(f"\n{len(DEVICES) - len(failures)}/{len(DEVICES)} passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
