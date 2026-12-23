"""Local private-beta rehearsal. Run alongside the iOS test with an empty test DB."""

import os
import re
import tempfile
import time
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import Page, expect, sync_playwright

MARKETING = "http://127.0.0.1:5414"
ADMIN = "http://127.0.0.1:5413"
EMAIL = "test@sample.invalid"


def enrol(page: Page, invite_path: Path) -> None:
    page.goto(MARKETING + "/#waitlist")
    for attempt in range(2):
        if attempt:
            page.locator(".signup-link").press("Enter")
        page.locator("#wl-email").fill(EMAIL)
        page.locator("[name=consent]").press("Space")
        expect(page.locator("[name=consent]")).to_be_checked()
        page.locator(".signup-submit").press("Enter")
        expect(page.locator(".signup-done")).to_contain_text(EMAIL, timeout=15000)
    page.goto(f"{ADMIN}/admin")
    page.locator("[name=username]").fill("Rehearsal")
    page.locator("[name=password]").fill(os.environ["BETA_ADMIN_PASSWORD"])
    page.get_by_role("button", name="Sign in", exact=True).press("Enter")
    row = page.locator(".admin-row").filter(
        has=page.locator(f'a[href="mailto:{EMAIL}"]')
    )
    expect(row).to_have_count(1)
    row.get_by_role("button", name="Approve", exact=True).press("Enter")
    url = row.get_by_label("Tester invite link").input_value()
    token = parse_qs(urlsplit(url).query).get("invite", [""])[0]
    if not re.fullmatch(r"[a-zA-Z0-9_-]{20,}", token):
        raise RuntimeError("No valid tester invite in the approval response")
    page.get_by_role("button", name="Test orders", exact=True).press("Enter")
    page.get_by_text("Simulation only.", exact=False).wait_for()
    expect(page.locator(".admin-empty")).to_be_visible()
    # Hand off atomically with owner-only permissions. Never send or log the link.
    with tempfile.NamedTemporaryFile(dir=invite_path.parent, delete=False) as output:
        output.write(token.encode())
    os.replace(output.name, invite_path)
    print("Signup and approval complete. Awaiting test checkout.", flush=True)


def await_status(page: Page, status: str, index: int = 0) -> None:
    deadline = time.monotonic() + 150
    refresh = page.get_by_role("button", name="Refresh", exact=True)
    line = page.locator(".order-line").nth(index)
    while time.monotonic() < deadline:
        expect(refresh).to_be_enabled(timeout=10000)
        if page.locator(".order-view .admin-error").count():
            raise RuntimeError("Dashboard could not load test orders")
        if line.locator(f'[data-status="{status}"]').is_visible():
            expect(page.locator(".order-list button")).to_have_count(1)
            return
        page.wait_for_timeout(900)
        refresh.press("Enter")
    raise TimeoutError(f"Piece {index} did not reach {status}")


def fulfil(page: Page) -> None:
    line = page.locator(".order-line").first
    await_status(page, "pending")
    page.reload()
    expect(
        page.get_by_role("button", name="Test orders", exact=True)
    ).to_have_attribute("aria-pressed", "true")
    expect(line.locator('[data-status="pending"]')).to_be_visible()
    for label, status in [
        ("Mark secured", "secured"),
        ("Simulate dispatch", "dispatched"),
        ("Mark delivered", "delivered"),
        ("Mark return received", "returned"),
        ("Simulate refund", "refunded"),
    ]:
        if status == "returned":
            await_status(page, "return_requested")
        line.get_by_role("button", name=label, exact=True).press("Enter")
        expect(line.locator(f'[data-status="{status}"]')).to_be_visible(timeout=10000)
        print(f"Test piece {status}", flush=True)
    second = page.locator(".order-line").nth(1)
    third = page.locator(".order-line").nth(2)
    second.get_by_role("button", name="Mark sold out").press("Enter")
    second.get_by_role("button", name="Offer replacement").press("Enter")
    second.get_by_label("Replacement name").fill("Olive twill trousers")
    second.get_by_label("Price (£)").fill("59.95")
    second.get_by_role("button", name="Send test offer").press("Enter")
    expect(second.locator('[data-status="offered"]')).to_be_visible()
    await_status(page, "pending", 1)
    third.get_by_role("button", name="Mark sold out").press("Enter")
    expect(third.locator('[data-status="unavailable"]')).to_be_visible()
    await_status(page, "refunded", 2)
    for label, status in [
        ("Mark secured", "secured"),
        ("Simulate dispatch", "dispatched"),
        ("Mark delivered", "delivered"),
    ]:
        second.get_by_role("button", name=label, exact=True).press("Enter")
        expect(second.locator(f'[data-status="{status}"]')).to_be_visible()
    page.reload()
    expect(page.locator(".order-total")).to_contain_text("£59.95")
    expect(page.locator(".order-list button")).to_have_count(1)
    expect(page.locator(".order-view .order-notice")).to_have_text("")
    expect(line.locator('[data-status="refunded"]')).to_be_visible()
    print("Dashboard verified the final £59.95 total after reload.", flush=True)
    if path := os.environ.get("BETA_OUTPUT_PATH"):
        page.locator(".order-log summary").press("Enter")
        page.screenshot(path=path, full_page=True)


def main() -> None:
    executable = os.environ.get("BROWSER_PATH")
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=executable)
        try:
            page = browser.new_page(
                reduced_motion="reduce", viewport={"width": 1360, "height": 1100}
            )
            page.set_default_timeout(15000)
            page.route(
                "**/*",
                lambda route: (
                    route.continue_()
                    if route.request.url.startswith((MARKETING + "/", ADMIN + "/"))
                    else route.abort()
                ),
            )
            page.on(
                "pageerror", lambda error: print("Page error", error.name, flush=True)
            )
            enrol(page, Path(os.environ["BETA_INVITE_PATH"]))
            fulfil(page)
            page.get_by_role("button", name="Liked outfits").press("Enter")
            expect(page.locator(".review-grid form")).to_have_count(1)
            page.get_by_label("Public outfit title").fill("A Sunday by the sea")
            page.get_by_role("button", name="Feature on website").press("Enter")
            remove = page.get_by_role("button", name="Remove from website")
            expect(remove).to_be_visible()
            visitor = browser.new_page()
            visitor.route("https://**", lambda route: route.abort())
            visitor.goto(MARKETING)
            expect(visitor.locator(".lookbook summary").first).to_contain_text("A Sunday by the sea")
            remove.press("Enter")
            expect(page.get_by_role("button", name="Feature on website")).to_be_visible()
            with visitor.expect_response("**/api/featured-outfits") as response:
                visitor.reload()
            assert response.value.json()["looks"] == []
            expect(visitor.locator(".lookbook summary")).to_have_count(6)
            print("Tester like, staff approval, public gallery and withdrawal passed.", flush=True)
        finally:
            browser.close()


if __name__ == "__main__":
    main()
