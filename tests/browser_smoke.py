"""Optional UI smoke test against a local server. No OpenAI credentials used."""
from pathlib import Path
from playwright.sync_api import sync_playwright


def check(browser, width):
    page = browser.new_page(viewport={"width": width, "height": 812})
    page.set_default_timeout(5000)
    replies = iter([503, 200])

    def stub(route):
        status = next(replies)
        route.fulfill(status=status, content_type="application/json",
                      body=Path("tests/fixtures/chat.json").read_text())

    page.route("**/api/chat", stub)
    page.goto("http://127.0.0.1:8000/")
    assert page.title().startswith("Milo")
    assert page.locator(".brand strong").inner_text() == "Milo"
    welcome = " ".join([page.title(), page.locator("body").inner_text(),
                        page.locator("#question").get_attribute("placeholder")])
    assert "optisigns" not in welcome.casefold()
    assert page.evaluate("document.body.scrollWidth <= innerWidth")
    page.screenshot(path=f"tmp/welcome-{width}.png")
    page.locator("[data-question]").first.click()
    page.locator(".retry").click()
    page.get_by_text("Sample answer").wait_for()
    assert page.locator(".reply-author").inner_text() == "Milo"
    assert page.locator("#transcript a").get_attribute("href").endswith("/articles/123")
    assert page.locator(".turn").count() == 1
    page.locator(".new-chat").click()
    page.locator("#welcome").wait_for()
    page.close()


if __name__ == "__main__":
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        for width in (1440, 375):
            check(browser, width)
        browser.close()
