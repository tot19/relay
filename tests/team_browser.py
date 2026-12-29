# SPDX-License-Identifier: Apache-2.0
"""Called by shared_smoke when TEST_BROWSER=1. Distinct browser contexts and credentials."""

import os
from playwright.sync_api import expect, sync_playwright


def exercise(s):
    base = f"http://127.0.0.1:{s.api_port}/"
    errors = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH") or None, headless=True)

        def login(actor, width):
            page = browser.new_page(viewport={"width": width, "height": 860})
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.on(
                "request",
                lambda req: errors.append("non-local request") if not req.url.startswith(base) else None,
            )
            page.set_default_timeout(14000)
            page.goto(base)
            page.locator('[name="token"]').fill(s.tokens[actor])
            page.locator("#signin button").click()
            expect(page.locator("#identity")).to_contain_text(actor)
            assert not page.locator("#team").count()
            return page

        def click(page, name):
            page.get_by_role("button", name=name, exact=True).click()

        a, b = login("avi", 1280), login("bea", 390)
        click(a, "New run")
        a.locator('[name="case"]').select_option("pool")
        click(a, "Start triage")
        a.locator('[data-act="steer"]').wait_for()
        wid = a.url.split("/")[-1]
        assert wid.startswith("RUN-") and not a.locator('[data-act="approve"]').count()
        # No link navigation, reload or manual fetch. Wait for the second client's poll.
        expect(b.locator(".detail")).to_contain_text(wid, timeout=12000)
        b.locator("a.work[aria-current]").click()
        b.locator('[data-panel="Evidence"]').click()
        b.locator(".artifact a").first.click()
        expect(b.locator("dialog pre")).to_be_visible()
        click(b, "Close")
        b.locator('[data-panel="Overview"]').click()
        assert b.evaluate("document.documentElement.scrollWidth <= innerWidth")
        click(b, "Approve mock note")
        a.locator(".detail").get_by_text("Mock note recorded", exact=True).wait_for()
        click(a, "Review outcome")
        a.locator('[name="seconds"]').fill("58")
        click(a, "Save review")
        expect(a.locator("dialog")).not_to_be_visible()
        reviewed = s.call("bea", "/api/work/" + wid)
        assert reviewed["review"]["actor"] == "avi" and reviewed["notes"][0]["actor"] == "bea"
        outsider = login("cal", 1280)
        assert wid not in outsider.locator("body").inner_text()
        click(b, "Sign out")
        expect(b.locator("#signin")).to_be_visible()
        assert not errors, errors
        print(
            "Chromium",
            browser.version,
            "three sessions, 390px lead, live poll, evidence, approval, review, isolation and sign-out passed",
            flush=True,
        )
        browser.close()
