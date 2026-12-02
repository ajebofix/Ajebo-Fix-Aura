"""Synthetic authenticated Chromium sharing journey; no external network."""
from datetime import datetime, timedelta
import re
import os
from pathlib import Path
from urllib.parse import urlsplit
from threading import Thread
from werkzeug.serving import make_server

import pytest

from extensions import db
from test_authority_product_surfaces import _car, _own, _user, PASSWORD
from test_evidence_conflicts import _assessment


def test_sharing_browser_journey(app, tmp_path):
    pw = pytest.importorskip("playwright.sync_api")
    sync_playwright, expect = pw.sync_playwright, pw.expect
    app.config["VEHICLE_RECORD_SHARING_ENABLED"] = True
    owner = _user(suffix=891)
    recipient = _user(suffix=892)
    advisor = _user(suffix=893, role="admin")
    car = _car(suffix=891, model="GLK 350")
    ownership = _own(owner=owner, car=car, suffix=891)
    now = datetime.utcnow()
    _assessment(car, ownership, advisor, now - timedelta(days=2), "critical")
    _assessment(car, ownership, advisor, now - timedelta(days=1), "healthy")
    db.session.commit()
    car_id, email, vin = car.id, recipient.email, car.vin
    owner_email = owner.email
    db.session.remove()
    out = Path(os.environ.get("AURA_F13_BROWSER_SCREENSHOT_DIR", str(tmp_path)))
    out.mkdir(parents=True, exist_ok=True)

    # A real loopback WSGI server exercises redirects, cookies and headers
    # without Playwright's interception limitation on redirect chains.
    server = make_server("127.0.0.1", 0, app)
    base = f"http://127.0.0.1:{server.server_port}"
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()

    def local_only(route):
        if route.request.url.startswith(base + "/"):
            route.continue_()
        else:
            route.abort()

    def login(page, address):
        page.goto(base + "/auth/login")
        page.locator("#identifier").fill(address)
        page.locator("#password").fill(PASSWORD)
        with page.expect_response(lambda response: urlsplit(response.url).path == "/auth/login"
                                  and response.request.method == "POST") as result:
            page.locator("#aura-login-submit").click()
        assert result.value.status == 302
        page.wait_for_load_state("load")

    def capture(page, label, width):
        assert page.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth + 1"), f"{label} overflow at {width}px"
        page.screenshot(path=str(out / f"f13-{label}-{width}.png"), full_page=True, animations="disabled")

    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            try:
                a, b = browser.new_page(), browser.new_page()
                a.route("**/*", local_only)
                b.route("**/*", local_only)
                login(a, owner_email)
                login(b, email)
                for width, height in ((375, 812), (768, 1024), (1440, 900)):
                    a.set_viewport_size({"width": width, "height": height})
                    b.set_viewport_size({"width": width, "height": height})
                    response = a.goto(f"{base}/sharing/vehicles/{car_id}")
                    assert response.status == 200
                    b.goto(base + "/sharing/enroll")
                    b.get_by_label("Current Aura password").fill(PASSWORD)
                    b.get_by_role("checkbox").check()
                    b.get_by_role("button", name="Create opt-in code").click()
                    expect(b.get_by_role("heading", name="Recipient opt-in created")).to_be_visible()
                    opt_in = b.locator(".secret").inner_text()
                    a.get_by_label("Sharing purpose").select_option("buyer")
                    a.get_by_label("Access expires after").select_option("24")
                    capture(a, "manage", width)
                    a.get_by_label("Recipient opt-in code").fill(opt_in)
                    a.get_by_role("button", name="Preview shared record").click()
                    expect(a.get_by_role("heading", name="Preview shared record")).to_be_visible()
                    expect(a.locator("#preview-countdown")).to_have_text(re.compile(r"^\\d+m \\d{2}s$"))
                    assert "Engine: Critical" in a.content() and "Engine: Healthy" in a.content()
                    capture(a, "preview", width)
                    a.get_by_role("checkbox").check()
                    a.get_by_role("button", name="Confirm and generate invitation").click()
                    expect(a.get_by_role("heading", name="Sharing authorization created")).to_be_visible()
                    secret = a.locator(".secret").inner_text()
                    assert len(secret) == 43
                    # Never capture the invitation code screen.
                    b.goto(base + "/sharing/redeem")
                    b.get_by_label("Sharing code").fill(secret)
                    with b.expect_response(lambda response: urlsplit(response.url).path == "/sharing/redeem"
                                           and response.request.method == "POST") as redemption:
                        b.get_by_role("button", name="Open shared record").click()
                    assert redemption.value.status == 303, "Redemption POST did not redirect"
                    b.wait_for_url("**/sharing/records/*", wait_until="load")
                    expect(b.get_by_role("heading", name="Shared vehicle record", exact=True)).to_be_visible()
                    assert "Engine: Critical" in b.content() and "Engine: Healthy" in b.content()
                    assert secret not in b.content() and vin not in b.content() and email not in b.content()
                    assert "Advisor Actions" not in b.content()
                    record_url = b.url
                    capture(b, "recipient", width)
                    b.get_by_role("link", name="Previously received records").click()
                    b.get_by_role("link", name="Open shared record").click()
                    b.wait_for_url(record_url, wait_until="load")
                    a.get_by_role("link", name="Manage sharing authorizations").click()
                    a.get_by_role("button", name="Revoke access").click()
                    expect(a.get_by_role("heading", name="Access revoked")).to_be_visible()
                    assert b.goto(record_url).status == 404
            finally:
                browser.close()
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()
