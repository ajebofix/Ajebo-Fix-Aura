"""Synthetic authenticated Chromium sharing journey; no external network."""
from datetime import datetime, timedelta
import os
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from extensions import db
from test_authority_product_surfaces import _car, _own, _sign_in, _user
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
    owner_client, recipient_client = app.test_client(), app.test_client()
    for client, user in ((owner_client, owner), (recipient_client, recipient)):
        with app.app_context():
            _sign_in(client, user)
            with client.session_transaction() as session:
                assert session.get("_user_id") == str(user.id)
    out = Path(os.environ.get("AURA_F13_BROWSER_SCREENSHOT_DIR", str(tmp_path)))
    out.mkdir(parents=True, exist_ok=True)

    def proxy(route, client):
        req = route.request
        url = urlsplit(req.url)
        if url.hostname != "aura.test" or req.method not in {"GET", "POST"}:
            route.abort()
            return
        target = url.path + ("?" + url.query if url.query else "")
        with app.app_context():
            response = client.open(target, method=req.method, data=req.post_data if req.method == "POST" else None,
                content_type=req.headers.get("content-type") if req.method == "POST" else None)
            response.direct_passthrough = False
            headers = {k: v for k, v in response.headers.items()
                       if k.lower() not in {"content-length", "set-cookie", "transfer-encoding"}}
            route.fulfill(status=response.status_code, headers=headers, body=response.data)

    def capture(page, label, width):
        assert page.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth + 1"), f"{label} overflow at {width}px"
        page.screenshot(path=str(out / f"f13-{label}-{width}.png"), full_page=True, animations="disabled")

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            for width, height in ((375, 812), (768, 1024), (1440, 900)):
                a = browser.new_page(viewport={"width": width, "height": height})
                b = browser.new_page(viewport={"width": width, "height": height})
                try:
                    a.route("**/*", lambda route, request: proxy(route, owner_client))
                    b.route("**/*", lambda route, request: proxy(route, recipient_client))
                    response = a.goto(f"http://aura.test/sharing/vehicles/{car_id}")
                    assert response.status == 200
                    a.get_by_label("Recipient's verified Aura email").fill(email)
                    a.get_by_label("Sharing purpose").select_option("buyer")
                    a.get_by_label("Access expires after").select_option("24")
                    capture(a, "manage", width)
                    a.get_by_role("button", name="Preview shared record").click()
                    expect(a.get_by_role("heading", name="Preview shared record")).to_be_visible()
                    assert "Engine: Critical" in a.content() and "Engine: Healthy" in a.content()
                    capture(a, "preview", width)
                    a.get_by_role("checkbox").check()
                    a.get_by_role("button", name="Confirm and generate invitation").click()
                    expect(a.get_by_role("heading", name="Sharing authorization created")).to_be_visible()
                    secret = a.locator(".secret").inner_text()
                    assert len(secret) == 43
                    # Never capture the invitation code screen.
                    b.goto("http://aura.test/sharing/redeem")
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
                    a.close()
                    b.close()
        finally:
            browser.close()
