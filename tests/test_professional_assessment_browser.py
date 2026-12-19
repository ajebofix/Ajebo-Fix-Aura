"""Synthetic mobile field workflow using actual Flask/Jinja/static assets."""
from urllib.parse import urlsplit
import os
from pathlib import Path
import pytest
from evidence.storage import RetrievedEvidenceObject, StoredEvidenceObject
from test_assessment_draft_persistence import _assessment_fixture, _login
from test_assessment_mobile_media_export import picture


class PrivateFixtureStorage:
    provider_name = "r2"

    def __init__(self):
        self.objects = {}

    def put_bytes(self, object_key, payload, content_type):
        self.objects[object_key] = payload
        return StoredEvidenceObject("r2", object_key, len(payload))

    def get_bytes(self, object_key, max_bytes):
        payload = self.objects[object_key]
        assert len(payload) <= max_bytes
        return RetrievedEvidenceObject("r2", object_key, payload, len(payload))


@pytest.mark.parametrize("engine", ["chromium", "webkit"])
def test_professional_assessment_mobile(app, tmp_path, engine, monkeypatch):
    monkeypatch.setitem(app.config, "EVIDENCE_IMAGE_INTAKE_ENABLED", True)
    monkeypatch.setitem(app.config, "EVIDENCE_RETRIEVAL_ENABLED", True)
    monkeypatch.setitem(app.config, "EVIDENCE_RETENTION_DAYS", "30")
    monkeypatch.setitem(app.config, "EVIDENCE_RETRIEVAL_GRANT_SECONDS", "60")
    monkeypatch.setitem(app.extensions, "evidence_storage_provider", PrivateFixtureStorage())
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
            response = client.open(path, method=route.request.method, data=route.request.post_data_buffer,
                headers={k:v for k,v in route.request.headers.items() if k.lower() in {"content-type","x-csrf-token"}})
            response.direct_passthrough = False
            route.fulfill(status=response.status_code, content_type=response.content_type,
                body=response.data, headers={"location": response.headers["Location"]} if "Location" in response.headers else {})
    with sync_playwright() as p:
        executable = os.getenv("AURA_CHROMIUM_EXECUTABLE") if engine == "chromium" else None
        browser = getattr(p, engine).launch(headless=True, executable_path=executable)
        try:
            output = Path(os.getenv("AURA_ASSESSMENT_SCREENSHOTS", str(tmp_path)))
            output.mkdir(parents=True, exist_ok=True)
            for width,height in ([(390,844)] if engine == "webkit" else [(375,812),(768,1024)]):
                context=browser.new_context(viewport={"width":width,"height":height}, is_mobile=engine=="webkit", has_touch=True)
                page=context.new_page()
                page.route("**/*", proxy)
                response = page.goto("http://aura.test/admin/consultations")
                assert response and response.status == 200
                page.get_by_role("link", name="Continue saved assessment", exact=True).click()
                actions = page.get_by_role("navigation", name="Assessment actions")
                actions.get_by_role("link", name="Preview client report").wait_for(state="visible", timeout=7000)
                assert actions.get_by_role("link", name="Manage client link").is_visible()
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
                if width != 768:
                    photo_marker = "Synthetic steering vibration observed"
                    page.locator('[name="system"]').select_option("suspension_status")
                    page.locator('[name="classification"]').select_option("verified")
                    page.locator('[name="evidence_kind"]').select_option("observation")
                    page.locator('[name="statement"]').fill(photo_marker)
                    page.locator('#af-consent').check()
                    page.locator('input[data-source="library"]').set_input_files(
                        {"name": "synthetic-photo.jpg", "mimeType": "image/jpeg", "buffer": picture("JPEG")}
                    )
                    page.get_by_text("Stored photo verified", exact=False).wait_for(timeout=12000)
                    page.locator('#af-sync').get_by_text("Draft saved on Aura", exact=False).wait_for(timeout=8000)
                    with page.expect_response(
                        lambda response: response.request.method == "POST" and response.url.endswith("/findings"),
                        timeout=8000,
                    ) as save_request:
                        page.get_by_role("button", name="Save finding & evidence").click()
                    assert save_request.value.status == 302, page.locator("body").inner_text()[-1500:]
                    # Reopen through a fresh tab instead of depending on the
                    # test proxy's intercepted form redirect.
                    reopened = page.context.new_page()
                    reopened.route("**/*", proxy)
                    response = reopened.goto(f"http://aura.test/admin/assessments/{assessment_id}/findings")
                    assert response and response.status == 200
                    page.close()
                    page = reopened
                    assert page.locator("article.list-item").filter(has_text=photo_marker).is_visible()
                    assert page.get_by_role("button", name="Download image · private").is_visible()
                response=page.goto(f"http://aura.test/admin/assessments/{assessment_id}/protocol")
                assert response and response.status==200
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")
                page.get_by_role("link", name="Client report options").click()
                assert page.locator("#assessment-reports").is_visible()
                assert page.get_by_role("link", name="Download preliminary PDF").first.is_visible()
                page.go_back()
                page.locator("#jump").select_option("area3")
                box=page.locator('[data-item="pt-2-1"]')
                box.locator('summary').click()
                box.locator('[name=State]').select_option('monitoring' if width==375 else 'attention')
                box.locator('[role=status]').filter(has_text='Saved').wait_for(timeout=8000)
                page.reload()
                page.locator("#jump").select_option("area3")
                assert box.locator('[name=State]').input_value()==('monitoring' if width==375 else 'attention')
                context.close()
        finally:
            browser.close()
