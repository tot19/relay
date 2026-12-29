# SPDX-License-Identifier: Apache-2.0
"""Drive the real CLI/server and Chromium. Creates a fresh disposable database."""

import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def exercise(base, env):
    def cli(*args):
        raw = subprocess.check_output([sys.executable, "lab.py", *args], cwd=ROOT, env=env, timeout=30)
        return json.loads(raw)

    errors = []
    outside = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH") or None, headless=True)
        print("Chromium", browser.version, flush=True)
        page = browser.new_page(viewport={"width": 1380, "height": 880})
        page.set_default_timeout(6000)
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on(
            "request",
            lambda request: outside.append(request.url) if not request.url.startswith(base) else None,
        )

        def click(name):
            page.get_by_role("button", name=name, exact=True).click()

        def visible(text):
            expect(page.get_by_text(text, exact=False).first).to_be_visible()

        def fit():
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), page.url

        page.goto(base)
        visible("Approve mock note")
        fit()
        data = cli("signal", "pool", "--incident", "BP-800", "--event-id", "browser-check")
        wid = data["id"]
        page.goto(base + data["fragment"])
        visible(wid)
        click("Replay")
        visible("Duplicate ignored")
        page.locator('[data-panel="Timeline"]').click()
        visible("Captured ticket")
        page.locator('[data-panel="Evidence"]').click()
        page.locator(".artifact a").first.click()
        expect(page.locator("dialog pre")).to_be_visible()
        visible("SHA-256")
        click("Close")
        page.locator('[data-panel="Overview"]').click()
        click("Approve mock note")
        visible("Mock note recorded")
        click("Review outcome")
        page.locator('input[name="seconds"]').fill("73")
        click("Save review")
        expect(page.locator("dialog")).not_to_be_visible()
        result = cli("show", wid)
        assert result["review"]["verdict"] == "accept" and len(result["notes"]) == 1
        print(
            "CLI → work link → duplicate → timeline → evidence → approval → review → CLI passed",
            flush=True,
        )

        click("New run")
        click("Request")
        page.locator('[name="case"]').select_option("old")
        page.locator('[name="goal"]').fill("Check fixture freshness.")
        click("Start triage")
        visible("Check fixture freshness.")
        visible("No fresh metric")
        assert cli("show", page.url.split("/")[-1])["source"] == "user"
        click("New run")
        page.locator('[name="case"]').select_option("pool")
        click("Start triage")
        visible("Approve mock note")
        active = page.url.split("/")[-1]
        click("Advance signal")
        page.locator('[name="case"]').select_option("settlement")
        click("Start triage")
        visible("High-impact signal")
        assert cli("show", active)["rev"] == 2
        expect(page.locator('[data-act="approve"]')).to_have_count(0)
        click("Review outcome")
        page.locator('[name="verdict"]').select_option("reject")
        page.locator('[name="seconds"]').fill("89")
        click("Save review")
        visible("Rejected")
        assert cli("show", active)["notes"] == []
        print("User request, signal advance, escalation and rejection passed", flush=True)

        page.get_by_role("link", name="Evals").click()
        visible("Case results")
        click("Run evaluation")
        page.locator('[name="trials"]').fill("2")
        click("Run comparison")
        visible("12 / 12 passed")
        click("Show all trials")
        expect(page.locator(".repeat-trial:visible")).to_have_count(6)
        page.get_by_role("link", name="Value", exact=True).click()
        visible("Verified savings")
        click("Propose runbook")
        visible("Checks to implement")
        page.locator('button[data-name^="plan-"]').click()
        visible("Published by local")
        assert cli("list")["skills"][0]["stage"] == "approved"
        print("Repeated evaluation, value ledger, runbook proposal and publication passed", flush=True)

        page.set_viewport_size({"width": 390, "height": 844})
        for key in ("Value", "Evals", "Skills", "Inbox"):
            page.get_by_role("link", name=key, exact=True).click()
            expect(page.locator("nav [aria-current]")).to_have_text(key)
            fit()
        page.locator("a.work").first.click()
        expect(page.locator(".detail")).to_be_visible()
        fit()
        page.get_by_role("link", name="Back to inbox").click()
        expect(page.locator(".list")).to_be_visible()
        page.locator("#team").select_option("harbor")
        visible("No ticket writes")
        page.locator("a.work").first.click()
        expect(page.locator(".detail")).to_be_visible()
        expect(page.locator('[data-act="approve"]')).to_have_count(0)
        fit()
        assert not errors, errors
        assert not outside, outside
        print(
            "390px navigation, team switch, read-only state and browser network scope passed", flush=True
        )
        browser.close()


def main():
    with tempfile.TemporaryDirectory() as home:
        env = {key: value for key, value in os.environ.items() if not key.startswith("RELAY_")}
        env.update(RELAY_HOME=home, RELAY_TOOLS="direct", RELAY_PROVIDER="rules")
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        base = f"http://127.0.0.1:{port}/"
        proc = subprocess.Popen(
            [sys.executable, "lab.py", "serve", "--port", str(port)], cwd=ROOT, env=env
        )
        try:
            client = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            for _ in range(100):
                try:
                    with client.open(base + "health", timeout=1) as res:
                        assert res.status == 200
                    break
                except OSError:
                    time.sleep(0.1)
            else:
                raise RuntimeError("Server did not start")
            exercise(base, env)
        finally:
            proc.terminate()
            proc.wait(timeout=5)


if __name__ == "__main__":
    main()
