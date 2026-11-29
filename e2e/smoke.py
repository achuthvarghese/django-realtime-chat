"""Browser smoke test: sign in, send a message, a second user receives it.

Needs a running server with demo data (DJANGO_DEBUG=true, `seed_demo`), see
docs/testing.md and the `e2e_smoke` job in .github/workflows. Not collected by
pytest (the name doesn't match `test_*.py`).

    BASE_URL=http://127.0.0.1:8000 python e2e/smoke.py
"""

import os
import sys
import time

from playwright.sync_api import expect, sync_playwright

BASE_URL = os.environ.get("BASE_URL", "http://127.0.0.1:8000").rstrip("/")
PASSWORD = "relay-demo-123"
ROOM = "Design team"


def sign_in(browser, username):
    context = browser.new_context(base_url=BASE_URL)
    page = context.new_page()
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto("/account/login/?next=/chat/")
    page.fill("#id_username", username)
    page.fill("#id_password", PASSWORD)
    page.click("button[type=submit]")
    page.wait_for_url("**/chat/**")
    return page, errors


def open_room(page):
    page.locator(".room-link", has_text=ROOM).first.click()
    expect(page.locator("#status[data-state=live]")).to_be_visible(timeout=15000)


def main():
    text = f"smoke test {int(time.time())}"
    with sync_playwright() as p:
        browser = p.chromium.launch(
            executable_path=os.environ.get("CHROMIUM_PATH") or None
        )
        try:
            maya, maya_errors = sign_in(browser, "maya")
            arjun, arjun_errors = sign_in(browser, "arjun")
            open_room(maya)
            open_room(arjun)

            maya.fill("#message", text)
            maya.click("#send")

            expect(arjun.locator("#messages .msg", has_text=text)).to_be_visible(
                timeout=15000
            )
            expect(maya.locator("#messages .msg", has_text=text)).to_be_visible()

            errors = maya_errors + arjun_errors
            if errors:
                raise AssertionError(f"page errors: {errors}")
        except Exception:
            for name, page in (("maya", maya), ("arjun", arjun)):
                page.screenshot(path=f"e2e-failure-{name}.png")
            raise
        finally:
            browser.close()
    print("smoke test passed")


if __name__ == "__main__":
    sys.exit(main())
