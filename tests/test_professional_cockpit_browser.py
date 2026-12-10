"""Render real authenticated professional screens at mobile and desktop widths."""
from __future__ import annotations

import os
import threading

import pytest
from werkzeug.serving import make_server

from test_authority_product_surfaces import _sign_in, _user
from extensions import db


def test_professional_cockpit_viewports(app, client):
    playwright = pytest.importorskip("playwright.sync_api")
    with app.app_context():
        admin = _user(suffix=94, role="admin")
        db.session.commit()
        _sign_in(client, admin)
    cookie = client.get_cookie(app.config["SESSION_COOKIE_NAME"])
    assert cookie
    server = make_server("127.0.0.1", 0, app)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    address = f"http://127.0.0.1:{server.server_port}"
    try:
        with playwright.sync_playwright() as pw:
            options = {"headless": True}
            if os.getenv("AURA_CHROMIUM_EXECUTABLE"):
                options["executable_path"] = os.environ["AURA_CHROMIUM_EXECUTABLE"]
            browser = pw.chromium.launch(**options)
            for width, height in ((320, 700), (390, 844), (768, 1024), (1440, 900)):
                context = browser.new_context(viewport={"width": width, "height": height})
                context.add_cookies([{"name": cookie.key, "value": cookie.value, "url": address}])
                page = context.new_page()
                page.route("https://fonts.googleapis.com/**", lambda route: route.abort())
                assert page.goto(address + "/admin/dashboard", wait_until="load").status == 200
                page.wait_for_function("!document.documentElement.classList.contains('aura-starting')")
                assert page.locator(".aura-professional-command").is_visible()
                assert page.locator(".aura-command-pulse .aura-pulse").is_visible()
                assert page.locator(".aura-command-pulse .aura-pulse-highlight").evaluate(
                    "(el) => getComputedStyle(el).animationName"
                ) == "aura-pulse-travel"
                assert page.locator(".aura-command-summary strong").all_inner_texts() == ["0", "0", "0"]
                page.emulate_media(reduced_motion="reduce")
                assert page.locator(".aura-command-pulse .aura-pulse-highlight").evaluate(
                    "(el) => getComputedStyle(el).animationName"
                ) == "none"
                page.emulate_media(reduced_motion="no-preference")
                assert page.locator(".flash").count() <= 1
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
                assert page.locator(".aura-advisor-search input").evaluate(
                    "(el) => getComputedStyle(el).backgroundColor"
                ) == "rgb(11, 20, 34)"
                assert page.locator(".aura-advisor-search").evaluate(
                    "(el) => getComputedStyle(el).backgroundImage.includes('22, 36, 56')"
                )
                dock = page.locator(".aura-professional-nav")
                if width <= 900:
                    assert dock.is_visible()
                    assert dock.locator('[aria-current="page"]').inner_text() == "Console"
                    assert not page.locator(".mobile-toggle").is_visible()
                    assert page.locator(".topbar").bounding_box()["height"] < 185
                    dock.get_by_role("button", name="More").click()
                    page.locator(".sidebar.open").wait_for(state="visible")
                    assert page.locator(".sidebar").get_by_role("link", name="Billing & Accounts").is_visible()
                    page.keyboard.press("Escape")
                    page.locator(".sidebar.open").wait_for(state="detached")
                    assert dock.get_by_role("button", name="More").get_attribute("aria-expanded") == "false"
                else:
                    assert not dock.is_visible()
                    assert page.locator(".sidebar").is_visible()
                if os.getenv("AURA_BROWSER_SCREENSHOT_DIR"):
                    page.screenshot(path=os.path.join(os.environ["AURA_BROWSER_SCREENSHOT_DIR"], f"professional-{width}.png"), full_page=True, animations="disabled")
                # The drawer contains the original admin links; read-only navigation
                # exercises every shared operational area at the narrow phone size.
                paths = ["/admin/clients", "/admin/alerts", "/profile/"]
                if width == 390:
                    paths += page.locator(".side-nav a[href]").evaluate_all(
                        "(links) => links.map(a => a.pathname).filter(p => p !== '/admin/dashboard')"
                    )
                for path in dict.fromkeys(paths):
                    assert page.goto(address + path, wait_until="load").status == 200
                    assert page.locator("body.aura-professional-cockpit").count() == 1
                    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1"), path
                context.close()
            browser.close()
    finally:
        server.shutdown()
        thread.join(timeout=2)
