r"""Take the README's pictures (docs/screenshots/): from Try the demo, and the Quality Lab as the admin.

Start the app first, in its own window (--debug: the demo limit is off, and templates are
read fresh), and let it run:

    cd C:\Users\USER\Documents\Workspace\AI_resume_job_matcher
    .venv\Scripts\flask --app swak run --debug --port 5017

Then, in a second window (Playwright isn't in requirements.txt: borrow another project's):

    cd C:\Users\USER\Documents\Workspace\AI_resume_job_matcher
    ..\expense_tracker\.venv\Scripts\python docs\take_screenshots.py

The Quality Lab is in Settings for the admin only, so its three pictures need an admin account on
this local copy (make one with `.venv\Scripts\flask --app swak create-owner <name>`). Give its name
and password in two environment variables before running (PowerShell):

    $env:SWAK_ADMIN_USER = "<name>"; $env:SWAK_ADMIN_PASSWORD = "<password>"

Without them the Lab pictures are left as they are. The admin sees the demo's runs (made a moment
before by this script) and runs the test set once in practice mode (free) if it has none.

Every other picture is the demo's sample data. tests/test_readme.py checks that the README shows
each picture in docs/screenshots/, and nothing else.
"""
import os
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:5017"
OUT = Path(__file__).parent / "screenshots"
DESKTOP = {"width": 1440, "height": 900}
PHONE = {"width": 390, "height": 844}


def shot(page, name, full=False, element=None):
    time.sleep(0.4)
    if element:
        page.locator(element).screenshot(path=str(OUT / f"{name}.png"))
    else:
        page.screenshot(path=str(OUT / f"{name}.png"), full_page=full)
    print("saved", name)


def close_toasts(page):
    for close in page.locator("[data-toast-close]").all():
        if close.is_visible():
            close.click()


def start_demo(page):
    page.goto(BASE + "/login")
    page.click("button:has-text('Try the demo')")
    page.wait_for_load_state("networkidle")
    close_toasts(page)


def go(page, path):
    page.goto(BASE + path)
    page.wait_for_load_state("networkidle")
    close_toasts(page)


def open_match(page, job_title):
    go(page, "/matches")
    page.click(f".match-table a:has-text('{job_title}')")
    page.wait_for_load_state("networkidle")
    close_toasts(page)


def lab_pictures(browser):
    """The Quality Lab, as the admin (Settings > Quality Lab)."""
    name, password = os.environ.get("SWAK_ADMIN_USER"), os.environ.get("SWAK_ADMIN_PASSWORD")
    if not (name and password):
        print("skipped the Quality Lab pictures: set SWAK_ADMIN_USER and SWAK_ADMIN_PASSWORD")
        return
    page = browser.new_page(viewport=DESKTOP, color_scheme="light")
    go(page, "/login")
    page.fill("input[name=username]", name)
    page.fill("input[name=password]", password)
    page.click("form button[type=submit]")
    page.wait_for_load_state("networkidle")
    go(page, "/settings/lab/tests")
    if page.locator(".tests-layout table").count() == 0:
        page.click("button:has-text('Run the test set')")
        page.click("[data-confirm-ok]")
        page.wait_for_url("**/settings/lab/tests/*")
        go(page, "/settings/lab/tests")
    shot(page, "lab-tests", full=True)
    go(page, "/settings/lab")
    shot(page, "lab-runs")
    go(page, "/settings/lab/problems")
    shot(page, "lab-problems")
    page.close()


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")

        page = browser.new_page(viewport=DESKTOP, color_scheme="light")
        go(page, "/login")
        shot(page, "login")
        start_demo(page)
        shot(page, "home", full=True)

        go(page, "/resumes")
        page.click(".doc-card a:has-text('Data analyst resume')")
        page.wait_for_load_state("networkidle")
        shot(page, "resume", full=True)

        go(page, "/jobs")
        shot(page, "jobs")
        page.click(".job-table a:has-text('Junior BI Analyst')")
        page.wait_for_load_state("networkidle")
        shot(page, "job", full=True)

        open_match(page, "Data Analyst")
        shot(page, "match", full=True)
        shot(page, "why-score", element="#why")
        shot(page, "gaps", element="#gaps")
        page.locator(".fit-have .line-chip").first.click()
        time.sleep(0.6)
        shot(page, "proof")

        open_match(page, "Customer Insights Analyst")
        page.locator(".piece:has-text('Your word')").first.scroll_into_view_if_needed()
        shot(page, "your-word")

        go(page, "/builder")
        shot(page, "builder")
        page.click(".draft-list a:has-text('Junior BI Analyst')")
        page.wait_for_load_state("networkidle")
        close_toasts(page)
        shot(page, "draft", full=True)
        page.goto(page.url.split("#")[0] + "/print")
        page.wait_for_load_state("networkidle")
        shot(page, "draft-print", full=True)
        go(page, "/builder/create")
        shot(page, "builder-create")

        go(page, "/jobs/compare")
        shot(page, "compare", full=True)
        go(page, "/jobs/discover")
        shot(page, "find")
        go(page, "/jobs/new")
        shot(page, "add-job", full=True)
        go(page, "/settings/browser-button")
        shot(page, "send-to-swak", element="#send-to-swak")
        go(page, "/settings/developer")
        page.click(".accordion summary:has-text('Start a match')")
        shot(page, "api", full=True)
        go(page, "/settings/usage")
        shot(page, "settings")
        page.close()

        lab_pictures(browser)

        page = browser.new_page(viewport=DESKTOP, color_scheme="dark")
        start_demo(page)
        open_match(page, "Data Analyst")
        shot(page, "match-dark")
        page.close()

        page = browser.new_page(viewport=PHONE, color_scheme="light", device_scale_factor=2)
        start_demo(page)
        open_match(page, "Data Analyst")
        shot(page, "phone-match")
        summary = page.locator(".fit-menu summary").first
        summary.scroll_into_view_if_needed()
        summary.click()
        time.sleep(0.4)
        shot(page, "phone-change")
        go(page, "/jobs")
        shot(page, "phone-jobs")
        go(page, "/settings/account")
        shot(page, "phone-profile")
        page.close()
        browser.close()


if __name__ == "__main__":
    main()
