"""Read-only cross-role UI smoke matrix on synthetic records and Chromium."""

import os
from threading import Thread

import pytest
from werkzeug.serving import make_server

from extensions import db
from test_authority_product_surfaces import _user, _car, _own, _assign, _sign_in


def test_platform_ui_sweep(app):
    playwright = pytest.importorskip("playwright.sync_api")
    app.config.update(
        VEHICLE_RECORD_SHARING_ENABLED=True,
        VEHICLE_SHARING_PILOT_REQUIRED=False,
        EVIDENCE_IMAGE_INTAKE_ENABLED=True,
        EVIDENCE_TIMELINE_ENABLED=True,
        EVIDENCE_ADVISOR_REVIEW_ENABLED=True,
    )
    users = {
        role: _user(suffix=700 + i, role=role)
        for i, role in enumerate(["user", "driver", "admin", "advisor"])
    }
    car = _car(suffix=700, model="S 450")
    ownership = _own(owner=users["user"], car=car, suffix=700)
    _assign(driver=users["driver"], car=car)
    db.session.commit()
    cid, oid, uid = car.id, ownership.id, users["user"].id
    cookies = {}
    for role, user in users.items():
        with app.app_context():
            client = app.test_client()
            _sign_in(client, user)
            cookies[role] = client.get_cookie(app.config["SESSION_COOKIE_NAME"])
            assert cookies[role]
    server = make_server("127.0.0.1", 0, app)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}"
    paths = {
        "guest": [
            "/",
            "/auth/login",
            "/auth/forgot-password",
            "/auth/signup",
            "/sharing/redeem",
            "/sharing/enroll",
        ],
        "user": [
            "/dashboard/",
            "/cars/my-vehicles",
            "/cars/add",
            "/cars/treatment-plans",
            "/my-financial-records",
            "/sharing/received",
            *[
                f"/cars/{cid}{s}"
                for s in [
                    "",
                    "/billing",
                    "/concerns/add",
                    "/consultations/book",
                    "/faults",
                    "/faults/add",
                    "/health",
                    "/maintenance",
                    "/priority-request",
                    "/priority-status",
                    "/records",
                    "/repair-progress",
                    "/assessment/report",
                    "/report",
                ]
            ],
            f"/cars/{oid}/service/add",
            f"/sharing/vehicles/{cid}",
            f"/health/cars/{cid}/health/records",
            f"/health/cars/{cid}/assessment-evidence/history",
            f"/evidence/vehicles/{cid}/timeline",
            f"/evidence/vehicles/{cid}/submit",
            f"/mileage/cars/{cid}/report",
            f"/clinical_notices/cars/{cid}/health/notices",
            f"/health_trajectory/cars/{cid}/health/trajectory",
        ],
        "driver": [
            "/dashboard/",
            "/driver/dashboard",
            f"/driver/cars/{cid}",
            f"/driver/cars/{cid}/check-in",
            f"/evidence/vehicles/{cid}/submit",
            f"/mileage/cars/{cid}/report",
        ],
        "admin": [
            "/dashboard/",
            "/admin/dashboard",
            "/admin/clients",
            "/admin/clients/new",
            f"/admin/clients/{uid}",
            f"/admin/clients/{uid}/vehicles/new",
            "/admin/access-requests",
            "/admin/alerts",
            "/admin/billing",
            "/admin/concerns",
            "/admin/consultations",
            "/admin/control",
            "/admin/fleet/health",
            "/admin/priority-requests",
            "/admin/treatment-actions",
            "/admin/rina/provider-status",
            "/admin/search",
            "/clinical_notices/advisor/health/notices",
            *[
                f"/admin/cars/{cid}{s}"
                for s in [
                    "",
                    "/billing/preview",
                    "/billing/workspace",
                    "/concerns",
                    "/concerns/add",
                    "/consultations/schedule",
                    "/historical-records",
                    "/historical-records/import",
                    "/historical-service-verification",
                    "/maintenance",
                    "/odometer",
                    "/records",
                    "/repair-progress",
                    "/service/add",
                ]
            ],
            f"/admin/evidence/vehicles/{cid}/pending",
            f"/admin/evidence/vehicles/{cid}/timeline",
            *[
                f"/health/advisor/cars/{cid}/{s}"
                for s in ["evidence-conflicts", "health/records", "observation"]
            ],
        ],
        "advisor": [
            "/dashboard/",
            "/admin/dashboard",
            "/admin/clients",
            "/admin/alerts",
            "/admin/billing",
            f"/admin/cars/{cid}",
        ],
    }
    common = [
        "/profile/",
        "/profile/edit",
        "/profile/privacy",
        "/auth/change-password",
        "/auth/sessions",
        "/chat/workspace",
    ]

    # Advisors are intentionally not administrators in the current authority model.
    denied = {"/admin/clients", "/admin/alerts", "/admin/billing", f"/admin/cars/{cid}"}
    try:
        with playwright.sync_playwright() as pw:
            options = {"headless": True}
            if os.getenv("AURA_CHROMIUM_EXECUTABLE"):
                options["executable_path"] = os.environ["AURA_CHROMIUM_EXECUTABLE"]
            browser = pw.chromium.launch(**options)
            for width in (390, 1440):
                for role, role_paths in paths.items():
                    context = browser.new_context(
                        viewport={"width": width, "height": 844},
                        reduced_motion="reduce",
                    )
                    context.route(
                        "**/*",
                        lambda route: route.continue_()
                        if route.request.url.startswith(url + "/")
                        else route.abort(),
                    )
                    if role in cookies:
                        cookie = cookies[role]
                        context.add_cookies(
                            [{"name": cookie.key, "value": cookie.value, "url": url}]
                        )
                    page = context.new_page()
                    for path in role_paths + (common if role != "guest" else []):
                        response = page.goto(
                            url + path, wait_until="load", timeout=15000
                        )
                        label = f"{role} {path} at {width}px"
                        if role == "advisor" and path in denied:
                            assert response.status == 403, label
                            continue
                        assert response.status == 200, label
                        assert page.evaluate(
                            "document.documentElement.scrollWidth <= innerWidth + 1"
                        ), label
                        if role == "guest":
                            assert page.locator(".sidebar").count() == 0, label
                            continue
                        assert "/auth/login" not in page.url, label
                        if "application/json" in response.headers.get(
                            "content-type", ""
                        ):
                            continue  # JSON endpoint, not a presentation surface.
                        assert (
                            page.locator(
                                "body.aura-app-body, body.aura-sharing-signature"
                            ).count()
                            == 1
                        ), label
                        assert page.locator(".flash").count() <= 1, label
                        assert (
                            page.evaluate("""() => [...document.querySelectorAll(
                            'main input:not([type=hidden]):not([type=submit]):not([type=button]), main select, main textarea'
                        )].filter(e => e.getClientRects().length && getComputedStyle(e).visibility === 'visible'
                            && !e.labels?.length && !e.getAttribute('aria-label') && !e.getAttribute('aria-labelledby'))
                            .map(e => e.name || e.id || e.tagName)""")
                            == []
                        ), label
                        if width == 390 and path == "/dashboard/":
                            more = page.get_by_role("button", name="More", exact=True)
                            more.click()
                            assert (
                                page.locator(".sidebar").get_attribute("aria-modal")
                                == "true"
                            )
                            assert page.locator(".main-panel").evaluate(
                                "(el) => el.inert"
                            )
                            assert page.locator(".sidebar-close").evaluate(
                                "(el) => document.activeElement === el"
                            )
                            page.keyboard.press("Shift+Tab")
                            assert page.locator(".sidebar").evaluate(
                                "(el) => el.contains(document.activeElement)"
                            )
                            page.keyboard.press("Escape")
                            assert more.get_attribute("aria-expanded") == "false"
                            assert not page.locator(".main-panel").evaluate(
                                "(el) => el.inert"
                            )
                            assert more.evaluate(
                                "(el) => document.activeElement === el"
                            )
                        if path == "/profile/":
                            assert (
                                page.locator(".profile-security-icon").first.evaluate(
                                    "(el) => getComputedStyle(el).color"
                                )
                                == "rgb(9, 33, 55)"
                            ), label
                    context.close()
            browser.close()
    finally:
        server.shutdown()
        thread.join(timeout=2)
