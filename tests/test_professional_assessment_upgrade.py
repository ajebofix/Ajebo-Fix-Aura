from services.assessment_systems import SYSTEMS
from services.assessment_risk_engine import calculate_assessment_risk
from services.assessment_lifecycle import AssessmentLifecycleService
from services.assessment_report_builder import build_assessment_report
from models_professional_assessment import AssessmentFinding, AssessmentReportSnapshot, AssessmentReportVersion
from models import VehicleAssessment, User
from extensions import db
from test_assessment_lifecycle import _create_context


def test_unassessed_systems_never_imply_low_risk():
    assessment = VehicleAssessment()
    assessment.risks = []
    risk = calculate_assessment_risk(assessment)
    assert risk["assessed"] == 0 and risk["score"] is None
    assert risk["level"] == "incomplete"
    assessment.braking_status = "critical"
    assert calculate_assessment_risk(assessment)["level"] == "critical"
    for field in SYSTEMS:
        setattr(assessment, field, "healthy")
    assert calculate_assessment_risk(assessment)["level"] == "healthy"


def test_frozen_report_does_not_include_private_findings_or_mutable_vehicle_data(app):
    with app.app_context():
        owner, advisor, car, ownership, consultation = _create_context(suffix="93")
        assessment = AssessmentLifecycleService.start_or_resume(consultation_id=consultation.id, actor_user_id=advisor.id)
        AssessmentLifecycleService.save_draft(assessment_id=assessment.id, actor_user_id=advisor.id, scalar_updates={field:"not_assessed" for field in SYSTEMS})
        for visibility, statement in (("advisor", "PRIVATE_MARKER"), ("client", "Authorized steering observation")):
            db.session.add(AssessmentFinding(assessment_id=assessment.id, system="suspension_status", classification="verified", evidence_kind="observation", statement=statement, provider="ajebo_fix", priority="investigation", visibility=visibility, disclosure_confirmed=visibility=="client", created_by=advisor.id))
        AssessmentLifecycleService.finalize(assessment_id=assessment.id, actor_user_id=advisor.id)
        db.session.commit()
        assert db.session.get(AssessmentReportSnapshot, assessment.id)
        first = build_assessment_report(assessment=assessment)
        original = db.session.get(AssessmentReportVersion, (assessment.id, first["version"]))
        assert original.pdf.startswith(b"%PDF-")
        original_bytes = original.pdf
        car.current_mileage += 1000
        car.model = "CHANGED MODEL"
        db.session.commit()
        second = build_assessment_report(assessment=assessment)
        assert first == second
        assert "PRIVATE_MARKER" not in str(second)
        assert "Authorized steering observation" in str(second)
        assert second["risk"]["score"] is None
        AssessmentLifecycleService.add_correction(assessment_id=assessment.id, actor_user_id=advisor.id, category="clarification", reason="Synthetic clarification", visibility="client", client_text="Additional test note", idempotency_key="synthetic-archive-1")
        db.session.commit()
        amended = build_assessment_report(assessment=assessment)
        assert amended["version"] != first["version"]
        assert db.session.get(AssessmentReportVersion, (assessment.id, first["version"])).pdf == original_bytes
        assert db.session.get(AssessmentReportVersion, (assessment.id, amended["version"])).pdf.startswith(b"%PDF-")


def test_draft_autosave_and_finding_access(app):
    from test_assessment_draft_persistence import _assessment_fixture, _login, _csrf
    with app.app_context():
        email, assessment_id = _assessment_fixture(suffix=94)
    browser = app.test_client()
    _login(browser, email)
    headers = {"X-CSRF-Token": _csrf(browser)}
    path = f"/admin/assessments/{assessment_id}/system-draft"
    response = browser.post(path, json={"field": "braking_status", "value": "critical", "previous": "not_assessed"}, headers=headers)
    assert response.status_code == 200
    assert response.json["risk"]["level"] == "critical"
    assert browser.post(path, json={"field": "braking_status", "value": "healthy", "previous": "not_assessed"}, headers=headers).status_code == 409
    findings = f"/admin/assessments/{assessment_id}/findings"
    assert browser.get(findings).status_code == 200
    fields = {"csrf_token": _csrf(browser), "system": "bodywork_status", "body_area": "Bonnet", "classification": "confirmed", "evidence_kind": "dtc", "statement": "Synthetic code"}
    assert browser.post(findings, data=fields).status_code == 400
    fields.update(classification="verified", evidence_kind="observation", statement="Synthetic paint finding")
    assert browser.post(findings, data=fields).status_code == 302
    with app.app_context():
        finding = AssessmentFinding.query.filter_by(assessment_id=assessment_id).one()
        assert finding.visibility == "advisor"
        owner_email = db.session.get(VehicleAssessment, assessment_id).consultation.client.email
    outsider = app.test_client()
    _login(outsider, owner_email)
    owner_token = _csrf(outsider)
    assert outsider.post(path, json={"field":"braking_status","value":"healthy","previous":"critical"}, headers={"X-CSRF-Token":owner_token}).status_code in {302, 403}
    assert outsider.get(findings).status_code in {302, 403}
    with app.app_context():
        assert db.session.get(VehicleAssessment, assessment_id).braking_status == "critical"


def test_assessment_payment_requires_native_payment_record():
    from types import SimpleNamespace
    from services.assessment_billing import derive_assessment_payment
    ref = SimpleNamespace(invoice_id="invoice-1")
    invoice = {"id":"invoice-1","kind":"invoice","status":"paid","amount":"50000"}
    inventory = {"state":"linked","documents":[invoice],"payments":[]}
    assert derive_assessment_payment(ref, inventory)["state"] == "pending"
    inventory["payments"] = [{"invoice_id":"invoice-1","amount":"50000","has_receipt":True,"receipt_document_id":"receipt-1"}]
    assert derive_assessment_payment(ref, inventory)["state"] == "confirmed"
    assert derive_assessment_payment(ref, {"state":"unavailable"})["state"] == "unverified"


def test_billing_proposal_authorization_and_retry(app):
    from test_assessment_draft_persistence import _login, _csrf, _assessment_fixture
    from models_professional_assessment import BillingTreatmentProposal
    with app.app_context():
        _, assessment_id = _assessment_fixture(suffix=97)
        assessment = db.session.get(VehicleAssessment, assessment_id)
        consultation = assessment.consultation
        owner, advisor = consultation.client, db.session.get(User, assessment.advisor_id)
        AssessmentLifecycleService.save_draft(assessment_id=assessment.id,
            actor_user_id=advisor.id, scalar_updates={field:"not_assessed" for field in SYSTEMS})
        ids = []
        for visibility in ("client", "advisor"):
            finding = AssessmentFinding(assessment_id=assessment.id, system="suspension_status",
                classification="verified", evidence_kind="observation", statement="Synthetic observation",
                recommendation="Inspect steering", provider="ajebo_fix", priority="essential",
                visibility=visibility, disclosure_confirmed=visibility=="client", created_by=advisor.id)
            db.session.add(finding)
            db.session.flush()
            ids.append(finding.id)
        AssessmentLifecycleService.finalize(assessment_id=assessment.id, actor_user_id=advisor.id)
        db.session.commit()
        aid, advisor_email, owner_email = assessment.id, advisor.email, owner.email
    path = f"/admin/assessments/{aid}/billing-proposal"
    payload = {"confirmed": True, "options": [{"code":"A", "title":"Steering",
        "items":[{"finding_id":ids[0], "category":"labour", "priority":"essential",
                  "description":"Inspect steering"}]}]}
    browser = app.test_client()
    _login(browser, advisor_email)
    with browser.session_transaction() as session:
        assert session.get("_user_id"), "Advisor login did not establish a session"
    headers = {"X-CSRF-Token":_csrf(browser)}
    item = payload["options"][0]["items"][0]
    item["finding_id"] = ids[1]
    rejected = browser.post(path, json=payload, headers=headers)
    assert rejected.status_code == 400, rejected.headers.get("Location")
    item["finding_id"] = ids[0]
    first = browser.post(path, json=payload, headers=headers)
    assert first.status_code == 200
    assert first.json["financial_document_created"] is False
    assert browser.post(path, json=payload, headers=headers).json["proposal_id"] == first.json["proposal_id"]
    item["description"] = "Changed scope"
    assert browser.post(path, json=payload, headers=headers).status_code == 409
    with app.app_context():
        assert BillingTreatmentProposal.query.filter_by(assessment_id=aid).count() == 1


def test_billing_proposal_owner_denied(app):
    from test_assessment_draft_persistence import _assessment_fixture, _csrf
    with app.app_context():
        _, aid = _assessment_fixture(suffix=98)
        email = db.session.get(VehicleAssessment, aid).consultation.client.email
    browser = app.test_client()
    browser.environ_base["REMOTE_ADDR"] = "192.0.2.98"
    browser.get("/auth/login")
    response = browser.post("/auth/login", data={"email":email, "password":"Password123",
        "csrf_token":_csrf(browser)})
    assert response.status_code in {302,303}, response.status_code
    with browser.session_transaction() as session:
        assert session.get("_user_id"), "Owner session absent immediately after login"
    # Obtain a fresh CSRF token without visiting the owner dashboard.
    browser.get("/auth/login")
    response = browser.post(f"/admin/assessments/{aid}/billing-proposal",
        json={"confirmed":True,"options":[]}, headers={"X-CSRF-Token":_csrf(browser)})
    assert response.status_code == 403, response.headers.get("Location")
