"""Synthetic mobile field workflow using actual Flask/Jinja/static assets."""
from urllib.parse import urlsplit
import os
from pathlib import Path
import pytest
from test_assessment_draft_persistence import _assessment_fixture, _login


def test_professional_assessment_mobile(app, tmp_path):
    sync_playwright = pytest.importorskip("playwright.sync_api").sync_playwright
    with app.app_context():
        email, assessment_id = _assessment_fixture(suffix=96)
    client = app.test_client()
    _login(client, email)
    def proxy(route):
        url = urlsplit(route.request.url)
        if url.hostname != "aura.test":
            route.abort()
            return
        path = url.path + ("?" + url.query if url.query else "")
        with app.app_context():
            response = client.open(path, method=route.request.method, data=route.request.post_data,
                headers={k:v for k,v in route.request.headers.items() if k.lower() in {"content-type","x-csrf-token"}})
            response.direct_passthrough = False
            route.fulfill(status=response.status_code, content_type=response.content_type,
                body=response.data, headers={"location": response.headers["Location"]} if "Location" in response.headers else {})
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            output = Path(os.getenv("AURA_ASSESSMENT_SCREENSHOTS", str(tmp_path)))
            output.mkdir(parents=True, exist_ok=True)
            for width,height in [(375,812),(768,1024)]:
                page=browser.new_page(viewport={"width":width,"height":height})
                page.route("**/*", proxy)
                response=page.goto(f"http://aura.test/admin/assessments/{assessment_id}/edit")
                assert response and response.status == 200
                assert page.locator("#system-draft select").count() == 12
                selection=page.locator("#braking_status")
                desired = "critical" if width == 375 else "attention"
                selection.select_option(desired)
                page.wait_for_function("document.querySelector('#system-save-status').textContent.includes('saved')")
                page.reload()
                assert selection.input_value() == desired
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")
                page.screenshot(path=str(output/f"professional-assessment-{width}.png"),full_page=True)
                response=page.goto(f"http://aura.test/admin/assessments/{assessment_id}/findings")
                assert response and response.status == 200
                assert page.locator("select[name=body_area]").count()==1
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")
                page.screenshot(path=str(output/f"professional-findings-{width}.png"),full_page=True)
                page.close()
        finally:
            browser.close()
