"""Idempotent synthetic login fixtures for Aura's *isolated* Signature staging project.

This module is exclusive to the QA branch. It must never be imported by app
startup or run in any environment other than the hard-pinned staging project.
Credentials are read from Railway environment variables, never from source.
"""
from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


STAGING_PROJECT_ID = "4acf602f-11e1-4da5-99e5-d0483ae56374"
STAGING_ENVIRONMENT_ID = "2a158e6f-e984-4092-8e4f-046a403c5752"

ACCOUNTS = (
    ("admin", "admin", "Aura Test Administrator", "staging.admin@example.com", "08000001111"),
    ("owner", "user", "Aura Test Vehicle Owner", "staging.owner@example.com", "08000001112"),
    ("driver", "driver", "Aura Test Driver", "staging.driver@example.com", "08000001113"),
    ("advisor", "advisor", "Aura Test Advisor", "staging.advisor@example.com", "08000001114"),
)


def _require_isolated_staging() -> None:
    guards = {
        "APP_ENV": "staging",
        "RAILWAY_PROJECT_ID": STAGING_PROJECT_ID,
        "RAILWAY_ENVIRONMENT_ID": STAGING_ENVIRONMENT_ID,
        "STAGING_SYNTHETIC_FIXTURES_ENABLED": "true",
    }
    mismatches = [
        key for key, expected in guards.items()
        if os.environ.get(key) != expected
    ]
    if mismatches:
        raise RuntimeError(
            "Synthetic fixture creation refused: wrong staging scope: "
            + ", ".join(mismatches)
        )

    for role, _, _, _, _ in ACCOUNTS:
        value = os.environ.get(f"STAGING_{role.upper()}_PASSWORD", "")
        if len(value) < 20:
            raise RuntimeError(
                f"Missing or too-short STAGING_{role.upper()}_PASSWORD"
            )


def main() -> None:
    _require_isolated_staging()

    from app import create_app
    from extensions import db
    from models import Car, CarDriver, CarFault, CarOwnership, Consultation, User, VehicleAssessment

    app = create_app()
    with app.app_context():
        if db.engine.url.get_backend_name() != "postgresql":
            raise RuntimeError("Synthetic QA requires dedicated PostgreSQL")

        users = {}
        for role, database_role, name, email, phone in ACCOUNTS:
            account = User.query.filter_by(email=email).one_or_none()
            if account is None:
                account = User(
                    name=name, email=email, phone_number=phone,
                    role=database_role, is_active=True,
                )
                db.session.add(account)
            account.name = name
            account.phone_number = phone
            account.role = database_role
            account.is_active = True
            account.email_verified_at = datetime.utcnow()
            account.set_password(
                os.environ[f"STAGING_{role.upper()}_PASSWORD"]
            )
            db.session.flush()
            users[role] = account

        # Clearly fictional example vehicles: only synthetic facts and owner
        # authority are stored; no claims about diagnostics, repairs or billing.
        sample_vehicles = (
            ("AURASTAGE00000001", "S 450", 2021, 46000, "QA-001-LA"),
            ("AURASTAGE00000002", "GLE 450 4MATIC", 2022, 28000, "QA-002-LA"),
            ("AURASTAGEF0500001", "GLK 350", 2013, 127000, "QA-F05-LA"),
        )
        vehicles = []
        for vin, model, year, mileage, plate in sample_vehicles:
            car = Car.query.filter_by(vin=vin).one_or_none()
            if car is None:
                car = Car(
                    brand="Mercedes-Benz", model=model, year=year,
                    vin=vin, current_mileage=mileage,
                    vehicle_identity_source="manual",
                )
                db.session.add(car)
                db.session.flush()

            relationship = CarOwnership.query.filter_by(
                user_id=users["owner"].id, car_id=car.id,
            ).one_or_none()
            if relationship is None:
                db.session.add(CarOwnership(
                    user_id=users["owner"].id,
                    car_id=car.id,
                    plate_number=plate,
                    mileage_at_transfer=mileage,
                    is_active=True,
                ))
            vehicles.append(car)

        # AV-BIP-F05 fictional demonstration. Only this dedicated synthetic
        # VIN is seeded; do not touch unrelated or production vehicles.
        demo = vehicles[2]
        db.session.flush()
        stewardship = CarOwnership.query.filter_by(
            car_id=demo.id, user_id=users["owner"].id, is_active=True,
        ).one()
        for when, finding in (
            (datetime(2026, 11, 24, 10), "critical"),
            (datetime(2026, 11, 28, 14), "healthy"),
        ):
            consultation = Consultation.query.filter_by(
                car_id=demo.id, ownership_id=stewardship.id, scheduled_for=when,
            ).one_or_none()
            if consultation is None:
                consultation = Consultation(
                    car_id=demo.id, ownership_id=stewardship.id,
                    advisor_id=users["admin"].id, client_id=users["owner"].id,
                    status="completed", scheduled_for=when,
                )
                db.session.add(consultation)
                db.session.flush()
            assessment = VehicleAssessment.query.filter_by(
                consultation_id=consultation.id,
            ).one_or_none()
            if assessment is None:
                db.session.add(VehicleAssessment(
                    car_id=demo.id, consultation_id=consultation.id,
                    advisor_id=users["admin"].id, finalized_by=users["admin"].id,
                    status="finalized", is_finalized=True, finalized_at=when,
                    vin=demo.vin, mileage_at_assessment=demo.current_mileage,
                    engine_status=finding, transmission_status="healthy",
                    suspension_status="healthy", electrical_status="healthy",
                    cooling_status="healthy",
                ))
        db.session.flush()
        from services.evidence_conflicts import conflict_projection
        from services.vehicle_intelligence import calculate_vehicle_health
        demo_cases, _, _ = conflict_projection(demo, stewardship)
        if not any(case["kind"] == "critical_change_review" for case in demo_cases):
            raise RuntimeError("Synthetic F05 candidate was not detected")
        demo_health = calculate_vehicle_health(demo, stewardship)
        print("F05 synthetic demonstration vehicle ID:", demo.id,
              "health status:", demo_health["health_status"],
              "reconciliation required:", demo_health["evidence_reconciliation_required"])

        # F08: synthetic concern and test-only protocol on the same demo vehicle.
        from services.observation_protocol import protocol_projection, record_observation
        db.session.commit()
        concern = CarFault.query.filter_by(car_id=demo.id, title="F08 synthetic intermittent symptom").one_or_none()
        if concern is None:
            concern = CarFault(
                car_id=demo.id, reported_by=users["owner"].id,
                title="F08 synthetic intermittent symptom", category="observation",
                description="Fictional QA example, not an actual diagnosis.",
                status="reported", source="client", reported_at=datetime.utcnow(),
            )
            db.session.add(concern)
            db.session.commit()
        items, _, _ = protocol_projection(demo, stewardship)
        if not any(p["concern_id"] == concern.id for p in items):
            record_observation(
                car_id=demo.id, concern_id=concern.id, actor_user_id=users["admin"].id,
                expected_version=0, state="planned", fields={
                    "baseline": "Fictional intermittent symptom for staging validation only.",
                    "conditions": "Synthetic professionally reviewed test conditions.",
                    "method": "Synthetic evidence must demonstrate actual operation and repeat verification.",
                    "escalation": "Escalate if the fictional symptom recurs; no actual driving instruction.",
                    "minimum_hours": "0", "minimum_km": "10",
                    "baseline_km": str(demo.current_mileage),
                    "review_due_at": (datetime.utcnow()+timedelta(days=2)).isoformat(),
                    "technical_basis": "Test-only distance chosen solely to exercise the software gate.",
                    "rationale": "F08 synthetic demonstration of observation exit requirements.",
                },
            )
            db.session.commit()
        items, _, _ = protocol_projection(demo, stewardship, now=datetime.utcnow()+timedelta(days=3))
        protocol = next(p for p in items if p["concern_id"] == concern.id)
        demo_health = calculate_vehicle_health(demo, stewardship)
        if protocol["state"] != "planned" or not protocol["review_due"] or demo_health["health_status"] != "attention":
            raise RuntimeError("F08 synthetic observation did not retain its evidence gate")
        print("F08 synthetic demo: review-date simulation due; protocol remains planned; health=attention; no automatic clearance.")
        driver_link = CarDriver.query.filter_by(
            user_id=users["driver"].id, car_id=vehicles[0].id,
        ).one_or_none()
        if driver_link is None:
            db.session.add(CarDriver(
                user_id=users["driver"].id,
                car_id=vehicles[0].id,
                is_active=True,
            ))

        db.session.commit()
        demo_id = demo.id

        # Exercise authenticated requests against actual staging PostgreSQL.
        # Passwords remain inside the isolated Railway runtime; no raw HTML,
        # tokens, credentials or source records are emitted into logs.
        base_url = "https://aura-signature-staging-staging.up.railway.app"
        owner_path = f"/cars/{demo_id}"
        conflict_path = f"/health/advisor/cars/{demo_id}/evidence-conflicts"
        observation_path = f"/health/advisor/cars/{demo_id}/observation"

        browsers = {}

        def request_as(role, url):
            if role not in browsers:
                browser = app.test_client()
                with app.app_context():
                    browser.get("/auth/login", base_url=base_url)
                    with browser.session_transaction(base_url=base_url) as session:
                        csrf = session.get("_csrf_token")
                    if not csrf:
                        raise RuntimeError(f"F05/F08 staging smoke: {role} login CSRF unavailable")
                    login = browser.post("/auth/login", base_url=base_url, data={
                        "email": users[role].email,
                        "password": os.environ[f"STAGING_{role.upper()}_PASSWORD"],
                        "csrf_token": csrf,
                    })
                    if login.status_code not in (302, 303):
                        raise RuntimeError(f"F05/F08 staging smoke: {role} login failed ({login.status_code})")
                    with browser.session_transaction(base_url=base_url) as session:
                        if session.get("_user_id") != str(users[role].id):
                            raise RuntimeError(f"F05/F08 staging smoke: {role} session not authenticated")
                browsers[role] = browser
            with app.app_context():
                return browsers[role].get(url, base_url=base_url)

        def require(response, status, *markers):
            if response.status_code != status:
                raise RuntimeError(f"F05/F08 staging smoke: expected {status}, got {response.status_code}")
            if any(marker not in response.data for marker in markers):
                raise RuntimeError("F05/F08 staging smoke: expected UI contract marker missing")

        require(request_as("owner", owner_path), 200, b"Observation exit requirements", b"Under Observation", b"Conflicting evidence")
        health_response = request_as("owner", owner_path + "/health")
        require(health_response, 200)
        health_data = health_response.get_json()
        if health_data["health_status"] != "attention" or not health_data["evidence_reconciliation_required"] or health_data["observation_readiness"]["stable_supported"]:
            raise RuntimeError("F05/F08 staging smoke: health API gate mismatch")
        require(request_as("admin", f"/admin/cars/{demo_id}"), 200, b"Observation management", b"Evidence reconciliation workspace")
        require(request_as("admin", conflict_path), 200, b"Decision history", b"Flag a material discrepancy")
        require(request_as("admin", observation_path), 200, b"Observation decision history", b"Define or revise monitoring protocol")
        require(request_as("owner", conflict_path), 403)
        require(request_as("owner", observation_path), 403)
        require(request_as("driver", conflict_path), 403)
        require(request_as("driver", observation_path), 403)
        print("F05/F08 authenticated staging smoke PASS: owner HTML and health API, admin vehicle and both workspaces, owner/driver denied professional routes.")
        # F12: synthetic evidence trace against actual staging PostgreSQL.
        # No real media or credentials are emitted or placed in production.
        from models import VehicleHealthSnapshot
        from services.assessment_trace import historical_projections
        trace = calculate_vehicle_health(demo, stewardship, include_trace=True)["assessment_trace"]
        if not any(g["key"] == "conflict" and g["records"] for g in trace["groups"]):
            raise RuntimeError("F12 missing traceable competing assessment findings")
        if not any(g["key"] == "monitoring" and g["records"] for g in trace["groups"]):
            raise RuntimeError("F12 missing traceable observation protocol")
        require(request_as("owner", owner_path), 200, b"Evidence behind this assessment", b"Finalized professional assessment", b"Professional monitoring decision")
        require(request_as("admin", f"/admin/cars/{demo_id}"), 200, b"Evidence behind this assessment")
        history_path = f"/health/cars/{demo_id}/assessment-evidence/history"
        require(request_as("owner", history_path), 200, b"Past professional health assessments")
        require(request_as("driver", history_path), 404)
        prior = VehicleHealthSnapshot.query.filter_by(car_id=demo_id, ownership_id=stewardship.id,
            triggered_by="advisor_health_review", review_reason="F12 synthetic staging review only").first()
        if prior is None:
            admin = browsers["admin"]
            with admin.session_transaction(base_url=base_url) as session:
                csrf = session["_csrf_token"]
            with app.app_context():
                response = admin.post(f"/admin/cars/{demo_id}/health/review", base_url=base_url, data={
                    "csrf_token": csrf, "health_status": "attention", "reason": "F12 synthetic staging review only",
                    "review_due_at": (datetime.utcnow() + timedelta(days=2)).date().isoformat(),
                })
            if response.status_code not in (302, 303):
                raise RuntimeError("F12 staging professional review could not be recorded")
            db.session.expire_all()
        past = historical_projections(demo, stewardship)
        if not any(not row["trace"]["legacy"] and row["trace"]["groups"] for row in past):
            raise RuntimeError("F12 frozen assessment manifest not found")
        response = request_as("owner", history_path)
        require(response, 200, b"Finalized professional assessment", b"Historical reviews do not establish current vehicle condition")
        if b"F12 synthetic staging review only" in response.data:
            raise RuntimeError("F12 private review rationale exposed")
        print("F12 authenticated staging smoke PASS: current reason-linked evidence, advisor view, frozen historical review, owner access and driver denial; private rationale withheld.")

        # F13: isolated synthetic owner and recipient (driver of another
        # fictional car). Revoke the test grant before the smoke exits.
        # No real clients, email delivery, AI requests, or evidence uploads.
        import re
        from html import unescape
        from sharing.models import VehicleShareGrant, VehicleShareAudit
        if not app.config.get("VEHICLE_RECORD_SHARING_ENABLED"):
            raise RuntimeError("F13 staging requires sharing enabled in isolated QA only")
        manage_path = f"/sharing/vehicles/{demo_id}"
        if app.config.get("VEHICLE_SHARING_PILOT_REQUIRED") is not False:
            raise RuntimeError("F13 staging hard-pinned synthetic exception missing")
        # Simulate the production gate only in this isolated smoke process.
        # Never set real participant IDs in Railway or source.
        previous_required = app.config["VEHICLE_SHARING_PILOT_REQUIRED"]
        previous_ids = app.config["VEHICLE_SHARING_PILOT_ACCOUNT_IDS"]
        try:
            app.config["VEHICLE_SHARING_PILOT_REQUIRED"] = True
            for denied in ("", "*", f'{users["owner"].id},bad'):
                app.config["VEHICLE_SHARING_PILOT_ACCOUNT_IDS"] = denied
                require(request_as("owner", manage_path), 404)
                require(request_as("driver", "/sharing/enroll"), 404)
            app.config["VEHICLE_SHARING_PILOT_ACCOUNT_IDS"] = str(users["owner"].id)
            require(request_as("owner", manage_path), 200, b"Recipient opt-in code")
            require(request_as("driver", "/sharing/enroll"), 404)
            app.config["VEHICLE_SHARING_PILOT_ACCOUNT_IDS"] = f'{users["owner"].id},{users["driver"].id}'
            require(request_as("driver", "/sharing/enroll"), 200, b"Agree to receive a vehicle record")
            require(request_as("admin", "/sharing/enroll"), 404)
        finally:
            app.config["VEHICLE_SHARING_PILOT_REQUIRED"] = previous_required
            app.config["VEHICLE_SHARING_PILOT_ACCOUNT_IDS"] = previous_ids
        print("F13 staging pilot gate PASS: empty, malformed, omitted recipient and outsider denied; eligible synthetic pair admitted.")
        require(request_as("owner", owner_path), 200, b"Share vehicle record")
        require(request_as("owner", manage_path), 200, b"Recipient opt-in code")
        require(request_as("driver", manage_path), 404)
        require(request_as("admin", manage_path), 404)
        require(request_as("driver", "/sharing/enroll"), 200, b"Agree to receive a vehicle record")

        def post_as(role, path, data):
            browser = browsers[role]
            with browser.session_transaction(base_url=base_url) as session:
                csrf = session.get("_csrf_token")
            if not csrf:
                raise RuntimeError("F13 staging CSRF unavailable")
            with app.app_context():
                return browser.post(path, base_url=base_url,
                    data={**data, "csrf_token": csrf})

        def private_value(response, pattern):
            # Never print matching values or response bodies.
            match = re.search(pattern, response.get_data(as_text=True))
            if match is None:
                raise RuntimeError("F13 staging expected private field missing")
            return unescape(match.group(1))

        issued_ref = None
        try:
            require(post_as("driver", "/sharing/enroll", {
                "password": os.environ["STAGING_DRIVER_PASSWORD"]}), 400)
            optin = post_as("driver", "/sharing/enroll", {
                "password": os.environ["STAGING_DRIVER_PASSWORD"], "consent": "yes"})
            require(optin, 200, b"Recipient opt-in created")
            code = private_value(optin, r'class="secret">([A-Za-z0-9_-]{43})<')
            require(post_as("admin", manage_path + "/preview", {
                "recipient_code": code, "purpose": "buyer", "hours": "24"}), 404)
            preview = post_as("owner", manage_path + "/preview", {
                "recipient_code": code, "purpose": "buyer", "hours": "24"})
            require(preview, 200, b"Preview shared record", b"Engine: Critical", b"Engine: Healthy")
            require(preview, 200, b"Confirm before", b'id="preview-countdown"', b"Source and record dates")
            if "script-src 'nonce-" not in preview.headers.get("Content-Security-Policy", ""):
                raise RuntimeError("F13 staging preview countdown CSP missing")

            confirmation = private_value(preview, r'name="confirmation" value="([^"]+)"')
            issue = post_as("owner", "/sharing/confirm", {"confirmation": confirmation, "confirm": "yes"})
            require(issue, 200, b"Sharing authorization created")
            secret = private_value(issue, r'class="secret">([A-Za-z0-9_-]{43})<')
            from services.vehicle_sharing_policy import secret_digest
            db.session.expire_all()
            grant = VehicleShareGrant.query.filter_by(token_hash=secret_digest(secret)).one()
            issued_ref = grant.reference
            path = f"/sharing/records/{issued_ref}"
            require(request_as("driver", path), 404)
            require(post_as("admin", "/sharing/redeem", {"secret": secret}), 404)
            require(post_as("driver", "/sharing/redeem", {"secret": secret}), 303)
            shared = request_as("driver", path)
            require(shared, 200, b"Shared vehicle record", b"Engine: Critical", b"Engine: Healthy")
            require(shared, 200, b" UTC", b"Source and record dates")
            if "script-src" in shared.headers.get("Content-Security-Policy", ""):
                raise RuntimeError("F13 staging recipient script policy widened")

            for private in (demo.vin.encode(), users["owner"].email.encode(), users["driver"].email.encode(),
                            code.encode(), secret.encode(), b"F12 synthetic staging review only"):
                if private in shared.data:
                    raise RuntimeError("F13 staging private disclosure detected")
            if shared.headers.get("Cache-Control") != "no-store" or shared.headers.get("Referrer-Policy") != "no-referrer":
                raise RuntimeError("F13 staging response security header missing")
            require(request_as("admin", path), 404)
            require(request_as("driver", "/sharing/received"), 200, issued_ref.encode())
            require(post_as("owner", f"/sharing/revoke/{issued_ref}", {}), 200, b"Access revoked")
            require(request_as("driver", path), 404)
            db.session.expire_all()
            actions = [a.action for a in VehicleShareAudit.query.filter_by(grant_id=grant.id).order_by(VehicleShareAudit.id).all()]
            if actions != ["created", "redeemed", "accessed", "revoked"]:
                raise RuntimeError("F13 staging audit mismatch")
        finally:
            if issued_ref is not None:
                # Cleanup is limited to the grant created in this smoke.
                from services.vehicle_sharing_service import revoke_share
                revoke_share(actor_id=users["owner"].id, reference=issued_ref)
        print("F13 synthetic authenticated staging smoke PASS: enrollment, preview, conflicting evidence, recipient-only access, protected response, audit and revocation.")

        print(
            "Synthetic Aura staging fixtures verified: "
            "4 role-specific accounts, 3 fictitious vehicles including F05; "
            "no production account/data access."
        )


        # Professional assessment: isolated synthetic vehicle only. Never
        # modify a production customer or a previously finalized record.
        from services.assessment_lifecycle import AssessmentLifecycleService
        from services.assessment_systems import SYSTEMS
        from models_professional_assessment import AssessmentFinding, AssessmentReportVersion
        test_car = vehicles[0]
        if test_car.vin != "AURASTAGE00000001":
            raise RuntimeError("Professional assessment staging VIN guard failed")
        own = CarOwnership.query.filter_by(car_id=test_car.id, user_id=users["owner"].id, is_active=True).one()
        if CarOwnership.query.filter_by(car_id=test_car.id, is_active=True).count() != 1:
            raise RuntimeError("Professional assessment staging ownership guard failed")
        synthetic = {}
        for label, when in (("draft", datetime(2026, 12, 12, 10)), ("finalized", datetime(2026, 12, 12, 11))):
            consult = Consultation.query.filter_by(car_id=test_car.id, ownership_id=own.id, scheduled_for=when).one_or_none()
            if consult is None:
                consult = Consultation(car_id=test_car.id, ownership_id=own.id, client_id=users["owner"].id,
                    advisor_id=users["admin"].id, status="in_progress", scheduled_for=when, started_at=when)
                db.session.add(consult)
                db.session.flush()
            assessment = VehicleAssessment.query.filter_by(consultation_id=consult.id).one_or_none()
            if assessment is None:
                assessment = AssessmentLifecycleService.start_or_resume(consultation_id=consult.id, actor_user_id=users["admin"].id)
                if label == "finalized":
                    AssessmentLifecycleService.save_draft(assessment_id=assessment.id, actor_user_id=users["admin"].id,
                        scalar_updates={**{field:"not_assessed" for field in SYSTEMS}, "suspension_status":"attention",
                                        "assessment_scope":"Synthetic field inspection", "assessment_limitations":"Fictional QA only"})
                    for visibility, marker in (("client","SYNTHETIC AUTHORIZED FINDING"),("advisor","SYNTHETIC PRIVATE FINDING")):
                        db.session.add(AssessmentFinding(assessment_id=assessment.id, system="suspension_status",
                            classification="verified", evidence_kind="observation", statement=marker,
                            recommendation="Synthetic inspection only", visibility=visibility, provider="ajebo_fix",
                            priority="investigation", disclosure_confirmed=visibility=="client", created_by=users["admin"].id))
                    AssessmentLifecycleService.finalize(assessment_id=assessment.id, actor_user_id=users["admin"].id)
            synthetic[label] = assessment.id
        db.session.commit()
        draft_path = f"/admin/assessments/{synthetic['draft']}/edit"
        findings_path = f"/admin/assessments/{synthetic['draft']}/findings"
        report_path = f"/assessments/{synthetic['finalized']}/report"
        require(request_as("admin", draft_path), 200, b"Not assessed", b"Braking systems", b"Bodywork")
        require(request_as("admin", findings_path), 200, b"Evidence-led findings")
        report_response = request_as("owner", report_path)
        require(report_response, 200, b"SYNTHETIC AUTHORIZED FINDING", b"Incomplete")
        if b"SYNTHETIC PRIVATE FINDING" in report_response.data:
            raise RuntimeError("Professional assessment private finding exposed in staging")
        pdf = request_as("owner", report_path + ".pdf")
        require(pdf, 200, b"%PDF-")
        if not AssessmentReportVersion.query.filter_by(assessment_id=synthetic["finalized"]).first():
            raise RuntimeError("Professional assessment immutable PDF archive missing")
        if request_as("driver", report_path).status_code == 200:
            raise RuntimeError("Professional assessment unauthorized driver read")
        print("Professional assessment staging smoke PASS: twelve systems, private findings, scoped owner report, immutable PDF; no live provider or Billing writes.")


if __name__ == "__main__":
    main()
