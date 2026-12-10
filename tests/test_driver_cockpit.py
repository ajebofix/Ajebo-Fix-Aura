"""Driver cockpit presentation and authority regression coverage."""
from __future__ import annotations

import os
import threading

import pytest
from werkzeug.serving import make_server

from test_authority_product_surfaces import _assign, _car, _own, _sign_in, _user
from extensions import db


def _driver_setup(app, client, suffix):
    with app.app_context():
        owner = _user(suffix=suffix)
        driver = _user(suffix=suffix + 1, role="driver")
        car = _car(suffix=suffix, model="S 450")
        other = _car(suffix=suffix + 1, model="G 63")
        _own(owner=owner, car=car, suffix=suffix)
        _own(owner=owner, car=other, suffix=suffix + 1)
        _assign(driver=driver, car=car)
        db.session.commit()
        car_id, other_id = car.id, other.id
        _sign_in(client, driver)
    return car_id, other_id


def test_driver_cockpit_preserves_assigned_vehicle_scope_and_checkin_status(app, client):
    car_id, other_id = _driver_setup(app, client, 110)
    home = client.get("/dashboard/").get_data(as_text=True)
    dashboard = client.get("/driver/dashboard").get_data(as_text=True)
    detail = client.get(f"/driver/cars/{car_id}").get_data(as_text=True)
    checkin = client.get(f"/driver/cars/{car_id}/check-in").get_data(as_text=True)
    for body in (home, dashboard, detail, checkin):
        assert "aura-driver-cockpit" in body
        assert "aura-signature-driver.css" in body
        assert "G 63" not in body
        assert "Financial Records" not in body
    assert "aura-driver-overview" in home and "aura-driver-overview" in dashboard
    assert "aura-driver-vehicle-header" in detail
    assert "Check-in pending" in dashboard
    assert "Today's Check-In Pending" in checkin
    assert "Submit Concern" in detail and "Submit Odometer Reading" in detail
    assert 'name="tyre_warning"' in checkin and 'name="notes"' in checkin
    assert client.get(f"/driver/cars/{other_id}").status_code in (403, 404)
    assert client.get(f"/driver/cars/{other_id}/check-in").status_code in (403, 404)
    assert client.get("/admin/clients").status_code == 403
    with client.session_transaction() as session:
        token = session.get("_csrf_token")
    response = client.post(f"/driver/cars/{car_id}/check-in", data={"csrf_token": token, "tyre_warning": "on", "notes": "Synthetic UI test"}, follow_redirects=True)
    assert response.status_code == 200
    assert "Check-in completed" in response.get_data(as_text=True)
    assert "Today's Check-In Completed" in client.get(f"/driver/cars/{car_id}/check-in").get_data(as_text=True)


def test_driver_cockpit_browser(app, client):
    pw_api = pytest.importorskip("playwright.sync_api")
    car_id, other_id = _driver_setup(app, client, 120)
    cookie = client.get_cookie(app.config["SESSION_COOKIE_NAME"])
    assert cookie
    server = make_server("127.0.0.1", 0, app)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    address = f"http://127.0.0.1:{server.server_port}"
    try:
        with pw_api.sync_playwright() as pw:
            options = {"headless": True}
            if os.getenv("AURA_CHROMIUM_EXECUTABLE"):
                options["executable_path"] = os.environ["AURA_CHROMIUM_EXECUTABLE"]
            browser = pw.chromium.launch(**options)
            for width, height in ((320, 700), (390, 844), (768, 1024), (1440, 900)):
                context = browser.new_context(viewport={"width": width, "height": height})
                context.add_cookies([{"name": cookie.key, "value": cookie.value, "url": address}])
                page = context.new_page()
                page.route("https://fonts.googleapis.com/**", lambda route: route.abort())
                for path in ("/dashboard/", "/driver/dashboard", f"/driver/cars/{car_id}", f"/driver/cars/{car_id}/check-in", f"/mileage/cars/{car_id}/report", "/chat/workspace", "/profile/", "/auth/change-password"):
                    assert page.goto(address + path, wait_until="load").status == 200
                    page.wait_for_function("!document.documentElement.classList.contains('aura-starting')")
                    assert page.locator("body.aura-driver-cockpit").count() == 1
                    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1"), (width, path)
                    dock = page.locator(".aura-mobile-nav")
                    if width <= 900:
                        assert dock.is_visible()
                        if path.startswith(("/driver/", "/mileage/")):
                            assert dock.locator('[aria-current="page"]').inner_text() == "Assigned"
                        assert page.locator(".topbar").bounding_box()["height"] < 185
                    else:
                        assert not dock.is_visible()
                    if path == "/driver/dashboard":
                        assert page.locator(".aura-command-summary strong").all_inner_texts() == ["1", "0", "1"]
                        assert page.locator(".aura-command-pulse .aura-pulse-highlight").evaluate("(el) => getComputedStyle(el).animationName") == "aura-pulse-travel"
                        page.emulate_media(reduced_motion="reduce")
                        assert page.locator(".aura-command-pulse .aura-pulse-highlight").evaluate("(el) => getComputedStyle(el).animationName") == "none"
                        page.emulate_media(reduced_motion="no-preference")
                        if width <= 900:
                            dock.get_by_role("button", name="More").click()
                            page.locator(".sidebar.open").wait_for(state="visible")
                            page.keyboard.press("Escape")
                            page.locator(".sidebar.open").wait_for(state="detached")
                    if path.endswith("check-in"):
                        assert page.get_by_label("Tyre warning / low tyre").is_visible()
                        page.get_by_label("Tyre warning / low tyre").check()
                        assert page.get_by_label("Tyre warning / low tyre").is_checked()
                        page.get_by_label("Notes").fill("Synthetic visual check")
                        assert page.get_by_role("button", name="Submit Check-In").is_visible()
                    if os.getenv("AURA_BROWSER_SCREENSHOT_DIR") and path.startswith("/driver/"):
                        page.screenshot(path=os.path.join(os.environ["AURA_BROWSER_SCREENSHOT_DIR"], f"driver-{width}-{path.split('/')[-1]}.png"), full_page=True, animations="disabled")
                context.close()
            browser.close()
    finally:
        server.shutdown()
        thread.join(timeout=2)
