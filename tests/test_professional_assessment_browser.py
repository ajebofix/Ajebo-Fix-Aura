"""Synthetic mobile field workflow using actual Flask/Jinja/static assets."""
from urllib.parse import urlsplit
import os
from pathlib import Path
import pytest
from test_assessment_draft_persistence import _assessment_fixture, _login


@pytest.mark.parametrize("engine", ["chromium", "webkit"])
def test_professional_assessment_mobile(app, tmp_path, engine):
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
        browser = getattr(p, engine).launch(headless=True)
        try:
            output = Path(os.getenv("AURA_ASSESSMENT_SCREENSHOTS", str(tmp_path)))
            output.mkdir(parents=True, exist_ok=True)
            for width,height in ([(390,844)] if engine == "webkit" else [(375,812),(768,1024)]):
                page=browser.new_page(viewport={"width":width,"height":height}, is_mobile=engine=="webkit", has_touch=True)
                page.route("**/*", proxy)
                response=page.goto(f"http://aura.test/admin/assessments/{assessment_id}/edit")
                assert response and response.status == 200
                assert page.locator("#system-draft select").count() == 12
                selection=page.locator("#braking_status")
                desired = "critical" if width == 375 else "attention"
                selection.select_option(desired)
                page.locator("#battery_status").select_option("monitoring")
                page.wait_for_function("document.querySelector('#system-save-status').textContent.includes('saved')")
                page.reload()
                assert selection.input_value() == desired
                assert page.locator("#battery_status").input_value() == "monitoring"
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")
                page.screenshot(path=str(output/f"professional-assessment-{width}.png"),full_page=True)
                response=page.goto(f"http://aura.test/admin/assessments/{assessment_id}/findings")
                assert response and response.status == 200
                assert page.locator("select[name=body_area]").count()==1
                assert page.locator("input[capture]").count()==2
                assert page.locator('input[capture][accept="video/*"]').count()==1
                assert page.get_by_text("Preview client report",exact=True).count()==1
                assert page.locator("input[type=file][multiple]:not([capture])").count()==2
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")
                page.screenshot(path=str(output/f"professional-findings-{width}.png"),full_page=True)
                response=page.goto(f"http://aura.test/admin/assessments/{assessment_id}/protocol")
                assert response and response.status==200
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")
                page.locator("#jump").select_option("area3")
                box=page.locator('[data-item="pt-2-1"]')
                box.locator('summary').click()
                box.locator('[name=State]').select_option('monitoring' if width==375 else 'attention')
                box.locator('[role=status]').filter(has_text='Saved').wait_for(timeout=8000)
                page.reload()
                page.locator("#jump").select_option("area3")
                assert box.locator('[name=State]').input_value()==('monitoring' if width==375 else 'attention')
                page.close()
        finally:
            browser.close()
