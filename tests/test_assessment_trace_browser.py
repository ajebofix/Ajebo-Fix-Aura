"""F12 browser layout regression with synthetic, authenticated Flask responses."""
from datetime import datetime, timedelta
from pathlib import Path
import os
from urllib.parse import urlsplit

import pytest

from extensions import db
from models import CarFault
from test_authority_product_surfaces import _car, _own, _sign_in, _user
from test_evidence_conflicts import _assessment


def test_assessment_trace_browser_layout(app, tmp_path):
    sync_playwright = pytest.importorskip("playwright.sync_api").sync_playwright
    owner = _user(suffix=731)
    advisor = _user(suffix=732, role="admin")
    car = _car(suffix=731)
    ownership = _own(owner=owner, car=car, suffix=731)
    db.session.add(CarFault(
        car_id=car.id, reported_by=owner.id, source="client",
        title="Synthetic steering observation", category="steering",
        description="Fictional browser QA only", status="reported",
        reported_at=datetime.utcnow(),
    ))
    _assessment(car, ownership, advisor, datetime.utcnow(), "healthy")
    db.session.commit()
    car_id = car.id
    owner_client, admin_client = app.test_client(), app.test_client()
    # Distinct contexts prevent Flask-Login caching the previous role in g.
    owner_id, advisor_id = owner.id, advisor.id
    with app.app_context():
        _sign_in(owner_client, owner)
        with owner_client.session_transaction() as session:
            assert session.get("_user_id") == str(owner_id)
    with app.app_context():
        _sign_in(admin_client, advisor)
        with admin_client.session_transaction() as session:
            assert session.get("_user_id") == str(advisor_id)
    with app.app_context():
        form = admin_client.get(f"/admin/cars/{car_id}")
        assert form.status_code == 200
    with app.app_context():
        with admin_client.session_transaction() as session:
            csrf = session.get("_csrf_token")
            assert csrf, "Authenticated advisor form did not issue a CSRF token"
        result = admin_client.post(f"/admin/cars/{car_id}/health/review", data={
            "csrf_token": csrf, "health_status": "attention",
            "reason": "PRIVATE F12 BROWSER QA RATIONALE",
            "review_due_at": (datetime.utcnow() + timedelta(days=2)).date().isoformat(),
        })
        assert result.status_code in (302, 303)

    surfaces = (
        ("owner", owner_client, f"/cars/{car_id}"),
        ("advisor", admin_client, f"/admin/cars/{car_id}"),
        ("history", owner_client, f"/health/cars/{car_id}/assessment-evidence/history"),
    )
    for label, client, path in surfaces:
        with app.app_context():
            response = client.get(path)
            assert response.status_code == 200, f"{label}: authenticated HTTP {response.status_code}"
            assert b"aura-assessment-trace" in response.data, f"{label}: missing trace"

    out = Path(os.environ.get("AURA_F12_BROWSER_SCREENSHOT_DIR", str(tmp_path)))
    out.mkdir(parents=True, exist_ok=True)

    # Render the actual authenticated Flask/Jinja response and served static
    # assets in Chromium. No staging credentials or external requests needed.
    def proxy(route, client):
        url = urlsplit(route.request.url)
        if url.hostname != "aura.test" or route.request.method != "GET":
            route.abort()
            return
        target = url.path + ("?" + url.query if url.query else "")
        with app.app_context():
            response = client.get(target)
            response.direct_passthrough = False
            route.fulfill(status=response.status_code,
                          content_type=response.content_type,
                          body=response.data,
                          headers={"location": response.headers["Location"]}
                          if "Location" in response.headers else {})

    with sync_playwright() as playwright:
        options = {"headless": True}
        if os.environ.get("AURA_CHROMIUM_EXECUTABLE"):
            options["executable_path"] = os.environ["AURA_CHROMIUM_EXECUTABLE"]
        browser = playwright.chromium.launch(**options)
        try:
            for width, height in ((375, 812), (768, 1024), (1440, 900)):
                for label, client, path in surfaces:
                    page = browser.new_page(viewport={"width": width, "height": height},
                                            device_scale_factor=1)
                    try:
                        page.route("**/*", lambda route, request, c=client: proxy(route, c))
                        response = page.goto("http://aura.test" + path, wait_until="load")
                        assert response is not None and response.status == 200
                        trace = page.locator(".aura-assessment-trace").first
                        assert trace.count() == 1
                        # The owner cockpit intentionally starts on identity; exercise
                        # the actual Health navigation rather than bypassing its hidden group.
                        if label == "owner":
                            dock = page.locator(".aura-record-dock")
                            dock.get_by_role("link", name="Health & concerns").click()
                            assert dock.get_by_role("link", name="Health & concerns").get_attribute("aria-current") == "location"
                        # Ancestor disclosure sections may start collapsed.
                        trace.evaluate("""el => {
                            for (let node = el; node; node = node.parentElement) {
                                if (node.tagName === 'DETAILS') node.open = true;
                            }
                        }""")
                        trace.scroll_into_view_if_needed()
                        assert trace.is_visible()
                        groups = trace.locator("details.aura-trace-group")
                        assert groups.count() > 0
                        for group in groups.all():
                            group.evaluate("el => { el.open = true; }")
                        assert trace.locator(".aura-trace-record").count() > 0
                        assert trace.evaluate("""el => {
                            const r = el.getBoundingClientRect();
                            return r.width > 0 && r.left >= -1 &&
                                r.right <= window.innerWidth + 1 &&
                                el.scrollWidth <= el.clientWidth + 1;
                        }"""), f"Trace overflow on {label} at {width}px"
                        assert page.evaluate(
                            "() => document.documentElement.scrollWidth <= window.innerWidth + 1"
                        ), f"Page overflow on {label} at {width}px"
                        if label != "advisor":
                            assert "PRIVATE F12 BROWSER QA RATIONALE" not in page.content()
                        page.screenshot(path=str(out / f"f12-{label}-{width}.png"),
                                        full_page=True, animations="disabled")
                    finally:
                        page.close()
        finally:
            browser.close()
