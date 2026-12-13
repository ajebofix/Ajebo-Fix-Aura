"""Test the closed-by-default live staff surface without real data."""
from datetime import datetime

import pytest

from extensions import db
from models import User
from partnerships.prince_models import PrinceMembership, PrinceTenant


PROJECT = "11111111-1111-4111-8111-111111111111"
ENVIRONMENT = "22222222-2222-4222-8222-222222222222"
PASSWORD = "SyntheticStaffTestPassword!"


@pytest.fixture
def live(app, monkeypatch):
    for name, value in {
        "RAILWAY_PROJECT_ID": PROJECT, "PRINCE_LIVE_EXPECTED_PROJECT_ID": PROJECT,
        "RAILWAY_ENVIRONMENT_ID": ENVIRONMENT,
        "PRINCE_LIVE_EXPECTED_ENVIRONMENT_ID": ENVIRONMENT,
        "PRINCE_STAGING_SYNTHETIC_SEED": "false",
    }.items():
        monkeypatch.setenv(name, value)
    app.config.update(APP_ENV="prince-live-pilot", PRINCE_LIVE_PILOT_LOCKDOWN=True,
                      PRINCE_STAGING_LOCKDOWN=False, AURA_PRINCE_PILOT_API_ENABLED=False)
    tenant = PrinceTenant(slug="prince", display_name="Synthetic Prince",
                         active=True, intake_enabled=False)
    user = User(name="Synthetic staff", email="staff@example.test",
                phone_number="synthetic-staff", role="user", is_active=True,
                email_verified_at=datetime.utcnow())
    user.set_password(PASSWORD)
    db.session.add_all([tenant, user])
    db.session.flush()
    member = PrinceMembership(tenant_id=tenant.id, user_id=user.id,
                              role="principal", active=True)
    db.session.add(member)
    db.session.commit()
    return member.id


def _sign_in(client, password=PASSWORD):
    assert client.get("/prince-staff").status_code == 200
    with client.session_transaction() as sess:
        csrf = sess["_csrf_token"]
    return client.post("/prince-staff", data={
        "email": "staff@example.test", "password": password, "csrf_token": csrf,
    })


def test_disabled_by_default(client):
    assert client.get("/prince-staff").status_code == 404


def test_live_staff_only_and_no_workshop_data(live, client):
    assert client.get("/prince-staff/ready").status_code == 404
    assert _sign_in(client).status_code == 303
    assert client.get("/prince-staff/ready").status_code == 200
    for path in ("/dashboard", "/cars", "/admin", "/prince-demo",
                 "/pilot/workshops/prince/jobs", "/pilot/workshops/prince/finance"):
        assert client.get(path).status_code == 404
    with client.session_transaction() as sess:
        csrf = sess["_csrf_token"]
    assert client.post("/pilot/workshops/prince/intake", json={},
                       headers={"X-CSRF-Token": csrf}).status_code == 404
    assert client.post("/prince-staff/sign-out", data={"csrf_token": csrf}).status_code == 303
    assert client.get("/prince-staff/ready").status_code == 404


def test_bad_password_and_csrf(live, client):
    assert _sign_in(client, "incorrect").status_code == 401
    assert client.post("/prince-staff", data={"email": "staff@example.test",
                                            "password": PASSWORD}).status_code == 400


def test_membership_revoked(live, client):
    assert _sign_in(client).status_code == 303
    member = db.session.get(PrinceMembership, live)
    member.active = False
    db.session.commit()
    assert client.get("/prince-staff/ready").status_code == 404


def test_misconfiguration_fails_closed(live, client, monkeypatch):
    monkeypatch.setenv("RAILWAY_PROJECT_ID", "wrong")
    assert client.get("/prince-staff").status_code == 503
    assert client.get("/dashboard").status_code == 503


def test_api_cannot_be_enabled_in_staff_rehearsal(live, app, client):
    app.config["AURA_PRINCE_PILOT_API_ENABLED"] = True
    assert client.get("/prince-staff").status_code == 503


def test_demo_seed_cannot_be_enabled(live, client, monkeypatch):
    monkeypatch.setenv("PRINCE_STAGING_SYNTHETIC_SEED", "true")
    assert client.get("/prince-staff").status_code == 503


def test_live_environment_without_lockdown_denied(live, app, client):
    app.config["PRINCE_LIVE_PILOT_LOCKDOWN"] = False
    assert client.get("/dashboard").status_code == 503


def test_workshop_requires_approved_notice_and_staff(live, app, client, monkeypatch):
    app.config["PRINCE_LIVE_WORKSHOP_APPROVED"] = True
    monkeypatch.setenv("PRINCE_LIVE_PRIVACY_NOTICE_VERSION", "prince-notice-v1")
    tenant = PrinceTenant.query.filter_by(slug="prince").one()
    tenant.approved_privacy_notice_version = "different-version"
    tenant.intake_enabled = True
    db.session.commit()
    assert _sign_in(client).status_code == 303
    assert client.get("/pilot/workshops/prince/operator").status_code == 404
    tenant = PrinceTenant.query.filter_by(slug="prince").one()
    tenant.approved_privacy_notice_version = "prince-notice-v1"
    db.session.commit()
    assert client.get("/prince-staff/ready").status_code == 303
    assert client.get("/pilot/workshops/prince/operator").status_code == 200
    with client.session_transaction() as sess:
        csrf = sess["_csrf_token"]
    payload = {"full_name": "Synthetic consenting customer", "vehicle_brand": "Toyota",
               "vehicle_model": "Camry", "privacy_notice_version": "prince-notice-v1",
               "participation_confirmed": True}
    response = client.post("/pilot/workshops/prince/intake", json=payload,
                           headers={"X-CSRF-Token": csrf})
    assert response.status_code == 201
    job_id = response.json["job_id"]
    customer_id = response.json["customer_id"]
    root = "/pilot/workshops/prince"
    for path in (f"/jobs/{job_id}/invoice", f"/jobs/{job_id}/clinical",
                 f"/customers/{customer_id}/private", "/finance"):
        assert client.get(root + path).status_code == 404
    assert client.get("/cars").status_code == 404
    app.config["PRINCE_LIVE_WORKSHOP_APPROVED"] = False
    assert client.get(root + "/jobs").status_code == 404


def test_written_customer_authorization_release(live, app, client, monkeypatch):
    app.config["PRINCE_LIVE_WORKSHOP_APPROVED"] = True
    monkeypatch.setenv("PRINCE_LIVE_PRIVACY_NOTICE_VERSION", "prince-notice-v1")
    tenant = PrinceTenant.query.filter_by(slug="prince").one()
    tenant.approved_privacy_notice_version = "prince-notice-v1"
    tenant.intake_enabled = True
    db.session.commit()
    assert _sign_in(client).status_code == 303
    client.get("/pilot/workshops/prince/operator")
    with client.session_transaction() as sess:
        headers = {"X-CSRF-Token": sess["_csrf_token"]}
    root = "/pilot/workshops/prince"
    intake = client.post(root + "/intake", json={
        "full_name": "Synthetic consenting customer", "vehicle_brand": "Toyota",
        "vehicle_model": "Camry", "privacy_notice_version": "prince-notice-v1",
        "participation_confirmed": True,
    }, headers=headers)
    assert intake.status_code == 201
    job = root + "/jobs/" + str(intake.json["job_id"])
    draft = client.post(job + "/estimates", json={
        "expected_version": 0, "discount_kobo": 0, "items": [{
            "category": "labour", "description": "Inspect suspension",
            "quantity": 1, "unit_kobo": 100000,
        }],
    }, headers=headers)
    assert draft.status_code == 201
    assert client.post(job + "/estimates/1/approve", json={
        "approval_note": "Reviewed exact proposed inspection scope and charge.",
    }, headers=headers).status_code == 200
    path = job + "/estimates/1/authorization"
    payload = {"expected_sequence": 0, "decision": "accepted", "channel": "written_message",
               "evidence_reference": "Test record ABC confirms exact estimate version and amount.",
               "customer_decision_attested": True}
    assert client.post(path, json=payload, headers=headers).status_code == 404
    app.config["PRINCE_LIVE_AUTHORIZATION_APPROVED"] = True
    assert client.post(path, json={**payload, "channel": "phone"}, headers=headers).status_code == 400
    assert client.post(path, json={**payload, "customer_decision_attested": False},
                       headers=headers).status_code == 400
    assert client.post(path, json={**payload, "evidence_reference": "Demo: sample authorization reference"},
                       headers=headers).status_code == 400
    assert client.post(path, json=payload, headers=headers).status_code == 201
    assert client.get(path).json["state"] == "accepted"
    assert client.post(path, json=payload, headers=headers).status_code == 409
    assert client.post(path, json={**payload, "expected_sequence": 1, "decision": "withdrawn"},
                       headers=headers).status_code == 201
    assert client.get(path).json["state"] == "withdrawn"
    assert client.get(job + "/invoice").status_code == 404
    assert client.get(job + "/clinical").status_code == 404


def test_live_finance_requires_release_and_verified_allocation(live, app, client, monkeypatch):
    app.config.update(PRINCE_LIVE_WORKSHOP_APPROVED=True,
                      PRINCE_LIVE_AUTHORIZATION_APPROVED=True)
    monkeypatch.setenv("PRINCE_LIVE_PRIVACY_NOTICE_VERSION", "prince-notice-v1")
    tenant = PrinceTenant.query.filter_by(slug="prince").one()
    tenant.approved_privacy_notice_version = "prince-notice-v1"
    tenant.intake_enabled = True
    db.session.commit()
    assert _sign_in(client).status_code == 303
    client.get("/pilot/workshops/prince/operator")
    with client.session_transaction() as sess:
        headers = {"X-CSRF-Token": sess["_csrf_token"]}
    root = "/pilot/workshops/prince"
    def post(path, payload):
        return client.post(path, json=payload, headers=headers)
    created = post(root + "/intake", {
        "full_name": "Synthetic finance customer", "vehicle_brand": "Toyota",
        "vehicle_model": "Camry", "privacy_notice_version": "prince-notice-v1",
        "participation_confirmed": True,
    })
    assert created.status_code == 201
    job = root + "/jobs/" + str(created.json["job_id"])
    assert post(job + "/estimates", {
        "expected_version": 0, "discount_kobo": 0, "items": [{
            "category": "labour", "description": "Inspection service",
            "quantity": 1, "unit_kobo": 100000,
        }],
    }).status_code == 201
    assert post(job + "/estimates/1/approve", {
        "approval_note": "Reviewed the exact inspection scope and amount.",
    }).status_code == 200
    assert post(job + "/estimates/1/authorization", {
        "expected_sequence": 0, "decision": "accepted", "channel": "written_message",
        "evidence_reference": "Test reference ABC records approval of exact estimate.",
        "customer_decision_attested": True,
    }).status_code == 201
    for old, new in (("draft", "awaiting_approval"), ("awaiting_approval", "approved")):
        assert post(job + "/lifecycle", {
            "expected_status": old, "new_status": new,
            "reason": "Reviewed the workshop records for progression.",
            "closure_disposition": None, "follow_up_plan": None,
        }).status_code == 200
    assert client.get(job + "/invoice").status_code == 404
    app.config["PRINCE_LIVE_FINANCE_APPROVED"] = True
    assert client.get(job + "/estimates/1/print").status_code == 200
    payload = {"expected_version": 1, "expected_authorization_sequence": 1,
               "issue_reason": "Recorded exact accepted inspection scope and amount.",
               "issue_attested": True}
    issued = post(job + "/invoice", payload)
    assert issued.status_code == 201
    assert issued.json["invoice"]["reference"].startswith("INV-PAC-")
    assert post(job + "/invoice", payload).status_code == 409
    path = job + "/invoice/payments"
    import re
    invoice_page = client.get(job + "/invoice").get_data(as_text=True)
    match = re.search(r'<input type="hidden" name="reference" value="(PAC-PAY-AUTO-[A-F0-9]{24})">', invoice_page)
    assert match and "Aura automatically assigns a unique internal payment reference" in invoice_page
    second_page = client.get(job + "/invoice").get_data(as_text=True)
    assert match.group(1) not in second_page
    pay = {"reference": match.group(1), "method": "cash", "amount_kobo": 40000}
    assert post(path, {**pay, "reference": "DEMO-TEST-A"}).status_code == 400
    reported = post(path, pay)
    assert reported.status_code == 201
    assert reported.json["outstanding_kobo"] == 100000
    assert reported.json["records"][-1]["reference"] == pay["reference"]
    assert post(path, pay).status_code == 409
    item = path + "/" + str(reported.json["records"][0]["id"])
    assert post(item + "/receipt", {"receipt_attested": True}).status_code == 409
    reviewed = post(item + "/review", {"decision": "verified",
        "review_note": "Checked the separately retained cash record for this allocation.",
        "review_attested": True})
    assert reviewed.status_code == 200
    assert reviewed.json["outstanding_kobo"] == 60000
    assert post(item + "/receipt", {"receipt_attested": True}).status_code == 201
    assert client.get(item + "/receipt/print").status_code == 200
    assert client.get(job + "/invoice").status_code == 200
    assert client.get(root + "/finance").status_code == 200
    reversed_payment = post(item + "/reverse", {
        "reason": "Recorded a test correction to the original allocation.",
        "reversal_attested": True})
    assert reversed_payment.status_code == 200
    assert reversed_payment.json["outstanding_kobo"] == 100000
    proposal_path = job + "/invoice/supplements"
    supplement = post(proposal_path, {"expected_version": 0, "discount_kobo": 0,
        "items": [{"category": "parts", "description": "Additional engine mount",
                   "quantity": 1, "unit_kobo": 25000}]})
    assert supplement.status_code == 201
    assert client.get(proposal_path + "/1/print").status_code == 200
    assert client.get(path).json["outstanding_kobo"] == 100000
    assert post(proposal_path + "/1/decision", {"decision": "invoiced",
        "approval_note": "Written approval of the additional scope and exact total, reference ABC.",
        "attested": True}).status_code == 200
    assert client.get(path).json["outstanding_kobo"] == 125000
    assert client.get(job + "/invoice/statement").status_code == 200
    assert client.get(job + "/clinical").status_code == 404
    app.config["PRINCE_LIVE_FINANCE_APPROVED"] = False
    assert client.get(root + "/finance").status_code == 404
    assert client.get(job + "/invoice/statement").status_code == 404


def _staff_post(client, path, payload):
    with client.session_transaction() as sess:
        csrf = sess["_csrf_token"]
    return client.post(path, data={**payload, "csrf_token": csrf})


def test_browser_staff_admin_is_separately_gated(live, app, client):
    assert _sign_in(client).status_code == 303
    assert client.get("/prince-staff/accounts").status_code == 404
    app.config["PRINCE_LIVE_STAFF_ADMIN_APPROVED"] = True
    assert client.get("/prince-staff/accounts").status_code == 200
    assert client.get("/pilot/workshops/prince/operator").status_code == 404


def test_principal_creates_staff_and_corrects_own_email(live, app, client):
    from partnerships.prince_models import PrinceAudit
    from security.session_registry import UserSession

    app.config["PRINCE_LIVE_STAFF_ADMIN_APPROVED"] = True
    assert client.get("/prince-staff/accounts").status_code == 404
    assert _sign_in(client).status_code == 303
    assert client.get("/prince-staff/accounts").status_code == 200
    payload = {"name": "Fictional new principal", "email": "new-staff@example.org",
               "role": "principal", "new_password": PASSWORD,
               "confirm_password": PASSWORD, "current_password": PASSWORD,
               "identity_attested": "yes"}
    path = "/prince-staff/accounts/create"
    assert _staff_post(client, path, {**payload, "current_password": "wrong"}).status_code == 403
    assert _staff_post(client, path, {**payload, "identity_attested": ""}).status_code == 400
    assert _staff_post(client, path, payload).status_code == 303
    assert _staff_post(client, path, payload).status_code == 409
    user = User.query.filter_by(email=payload["email"]).one()
    assert user.check_password(PASSWORD)
    assert PrinceMembership.query.filter_by(user_id=user.id).one().role == "principal"
    original = User.query.filter_by(email="staff@example.test").one()
    original_id = original.id
    assert _staff_post(client, "/prince-staff/accounts/email", {
        "email": "corrected-staff@example.org", "identity_attested": "yes",
        "current_password": PASSWORD}).status_code == 303
    assert db.session.get(User, original_id).email == "corrected-staff@example.org"
    assert UserSession.query.filter_by(user_id=original_id, revoked_at=None).count() == 0
    assert PrinceAudit.query.filter_by(target_kind="staff_account").count() == 2
    assert client.get("/prince-staff/accounts").status_code == 404


def test_operator_cannot_create_or_suspend_staff(live, app, client):
    app.config["PRINCE_LIVE_STAFF_ADMIN_APPROVED"] = True
    member = db.session.get(PrinceMembership, live)
    member.role = "operator"
    db.session.commit()
    assert _sign_in(client).status_code == 303
    page = client.get("/prince-staff/accounts")
    assert page.status_code == 200 and b"Staff roster" not in page.data
    assert _staff_post(client, "/prince-staff/accounts/create", {
        "current_password": PASSWORD}).status_code == 404
    assert _staff_post(client, f"/prince-staff/accounts/{live}/suspend", {
        "current_password": PASSWORD}).status_code == 404


def test_suspension_scoped_to_operator_and_revokes_access(live, app, client):
    app.config["PRINCE_LIVE_STAFF_ADMIN_APPROVED"] = True
    assert _sign_in(client).status_code == 303
    assert client.get("/prince-staff/accounts").status_code == 200
    payload = {"name": "Fictional operator", "email": "operator@example.org",
               "role": "operator", "new_password": PASSWORD,
               "confirm_password": PASSWORD, "current_password": PASSWORD,
               "identity_attested": "yes"}
    assert _staff_post(client, "/prince-staff/accounts/create", payload).status_code == 303
    user = User.query.filter_by(email=payload["email"]).one()
    operator = PrinceMembership.query.filter_by(user_id=user.id).one()
    assert _staff_post(client, f"/prince-staff/accounts/{live}/suspend", {
        "current_password": PASSWORD}).status_code == 404
    assert _staff_post(client, f"/prince-staff/accounts/{operator.id}/suspend", {
        "current_password": PASSWORD}).status_code == 303
    assert not db.session.get(PrinceMembership, operator.id).active
    assert PrinceTenant.query.filter_by(slug="prince").one().intake_enabled is False


def test_principal_corrects_another_principals_role(live, app, client):
    from partnerships.prince_models import PrinceAudit
    from security.session_registry import UserSession

    app.config["PRINCE_LIVE_STAFF_ADMIN_APPROVED"] = True
    assert _sign_in(client).status_code == 303
    assert client.get("/prince-staff/accounts").status_code == 200
    payload = {"name": "Fictional second principal", "email": "second@example.org",
               "role": "principal", "new_password": PASSWORD,
               "confirm_password": PASSWORD, "current_password": PASSWORD,
               "identity_attested": "yes"}
    assert _staff_post(client, "/prince-staff/accounts/create", payload).status_code == 303
    user = User.query.filter_by(email=payload["email"]).one()
    user_id = user.id
    target_id = PrinceMembership.query.filter_by(user_id=user_id).one().id
    other = app.test_client()
    # The shared fixture keeps an application context open. Give each
    # simulated browser request its own context, as in real HTTP traffic.
    with app.app_context():
        assert other.get("/prince-staff").status_code == 200
    with app.app_context():
        assert _staff_post(other, "/prince-staff", {
            "email": payload["email"], "password": PASSWORD}).status_code == 303
    with app.app_context():
        assert b"Staff roster" in other.get("/prince-staff/accounts").data
    path = f"/prince-staff/accounts/{target_id}/role"
    change = {"expected_role": "principal", "role": "operator",
              "role_confirmed": "yes", "current_password": PASSWORD}
    assert b"Change staff role" in client.get("/prince-staff/accounts").data
    assert client.post(path, data=change).status_code == 400
    assert _staff_post(client, path, {**change, "current_password": "wrong"}).status_code == 403
    assert _staff_post(client, path, change).status_code == 303
    assert db.session.get(PrinceMembership, target_id).role == "operator"
    assert db.session.get(User, user_id).check_password(PASSWORD)
    assert db.session.get(PrinceMembership, live).role == "principal"
    assert UserSession.query.filter_by(user_id=user_id, revoked_at=None).count() == 0
    assert PrinceAudit.query.filter_by(target_id=user_id,
                                      action="live_staff_demoted_to_operator").count() == 1
    with app.app_context():
        assert other.get("/prince-staff/accounts").status_code != 200
    with app.app_context():
        assert other.get("/prince-staff").status_code == 200
    with app.app_context():
        assert _staff_post(other, "/prince-staff", {
            "email": payload["email"], "password": PASSWORD}).status_code == 303
    with app.app_context():
        page = other.get("/prince-staff/accounts")
        assert page.status_code == 200 and b"Staff roster" not in page.data
    assert _staff_post(client, path, change).status_code == 409
    assert PrinceTenant.query.filter_by(slug="prince").one().intake_enabled is False


def test_staff_role_correction_rejects_self_and_cross_tenant(live, app, client):
    app.config["PRINCE_LIVE_STAFF_ADMIN_APPROVED"] = True
    tenant = PrinceTenant(slug="other", display_name="Other synthetic workshop", active=True)
    outsider = User(name="Fictional outsider", email="outsider@example.org",
                    phone_number="other-synthetic", role="user", is_active=True,
                    email_verified_at=datetime.utcnow())
    outsider.set_password(PASSWORD)
    db.session.add_all([tenant, outsider])
    db.session.flush()
    foreign = PrinceMembership(tenant_id=tenant.id, user_id=outsider.id,
                               role="principal", active=True)
    db.session.add(foreign)
    db.session.commit()
    foreign_id = foreign.id
    assert _sign_in(client).status_code == 303
    assert client.get("/prince-staff/accounts").status_code == 200
    change = {"expected_role": "principal", "role": "operator",
              "role_confirmed": "yes", "current_password": PASSWORD}
    assert _staff_post(client, f"/prince-staff/accounts/{live}/role", change).status_code == 404
    assert _staff_post(client, f"/prince-staff/accounts/{foreign_id}/role", change).status_code == 404
    assert db.session.get(PrinceMembership, foreign_id).role == "principal"
    assert db.session.get(PrinceMembership, live).role == "principal"


def test_operator_cannot_promote_staff(live, app, client):
    app.config["PRINCE_LIVE_STAFF_ADMIN_APPROVED"] = True
    member = db.session.get(PrinceMembership, live)
    member.role = "operator"
    db.session.commit()
    assert _sign_in(client).status_code == 303
    assert client.get("/prince-staff/accounts").status_code == 200
    assert _staff_post(client, f"/prince-staff/accounts/{live}/role", {
        "expected_role": "operator", "role": "principal",
        "role_confirmed": "yes", "current_password": PASSWORD}).status_code == 404
    assert db.session.get(PrinceMembership, live).role == "operator"


def test_live_staff_ux_assets_are_narrowly_public(live, client):
    page = client.get("/prince-staff")
    assert page.status_code == 200
    assert b"Welcome back" in page.data
    assert b"prince_live_staff.css" in page.data
    assert client.get("/static/css/prince_live_staff.css").status_code == 200
    assert client.get("/static/img/prince-workshop-logo-pilot.jpg").status_code == 200
    assert client.get("/static/js/prince_management.js").status_code == 404
    assert client.get("/static/css/prince_management.css").status_code == 404
    assert client.get("/prince-staff/accounts").status_code == 404


def test_staff_ux_defaults_to_operator_and_shows_role_context(live, app, client):
    app.config["PRINCE_LIVE_STAFF_ADMIN_APPROVED"] = True
    assert _sign_in(client).status_code == 303
    landing = client.get("/prince-staff/ready")
    assert b"Customer intake is not open" in landing.data
    assert b"Manage staff and account details" in landing.data
    page = client.get("/prince-staff/accounts")
    assert page.status_code == 200
    assert b'id="roster"' in page.data
    assert b'name="role" value="operator" checked' in page.data
    assert b"Recommended for staff" in page.data
    assert b'id="my-account"' in page.data


def test_workshop_ux_keeps_release_locks_visible(live, app, client, monkeypatch):
    app.config.update(PRINCE_LIVE_WORKSHOP_APPROVED=True,
                      PRINCE_LIVE_STAFF_ADMIN_APPROVED=True)
    monkeypatch.setenv("PRINCE_LIVE_PRIVACY_NOTICE_VERSION", "prince-notice-v1")
    tenant = PrinceTenant.query.filter_by(slug="prince").one()
    tenant.approved_privacy_notice_version = "prince-notice-v1"
    db.session.commit()
    assert _sign_in(client).status_code == 303
    operator = client.get("/pilot/workshops/prince/operator")
    assert operator.status_code == 200
    assert b"live-release-note" in operator.data
    assert b"My account" in operator.data
    assert b"Customer intake is locked" in operator.data
    assert b'id="prince-intake-form"' not in operator.data
    assert client.get("/pilot/workshops/prince/finance").status_code == 404


def test_initial_release_approval_is_principal_only_and_preserves_config_gates(live, app, client, monkeypatch):
    from partnerships.prince_models import PrinceAudit
    app.config.update(PRINCE_LIVE_STAFF_ADMIN_APPROVED=True,
                      PRINCE_LIVE_WORKSHOP_APPROVED=False,
                      PRINCE_LIVE_AUTHORIZATION_APPROVED=False,
                      PRINCE_LIVE_FINANCE_APPROVED=False)
    path = "/prince-staff/release"
    assert client.get(path).status_code == 404
    assert _sign_in(client).status_code == 303
    assert client.get(path).status_code == 200
    assert b"Workshop launch" in client.get(path).data
    payload = dict(privacy="yes", processors="yes", backup="yes", staff="yes",
                   billing="yes", scope="yes", notice_version="prince-notice-v1",
                   approval_phrase="APPROVE PRINCE PILOT", current_password=PASSWORD)
    assert client.post(path, data=payload).status_code == 400
    assert _staff_post(client, path, {**payload, "processors": ""}).status_code == 400
    assert _staff_post(client, path, {**payload, "current_password": "incorrect"}).status_code == 403
    tenant = PrinceTenant.query.filter_by(slug="prince").one()
    assert tenant.approved_privacy_notice_version is None and not tenant.intake_enabled
    assert _staff_post(client, path, payload).status_code == 303
    assert tenant.approved_privacy_notice_version == "prince-notice-v1"
    assert tenant.intake_enabled
    assert PrinceAudit.query.filter_by(action="initial_live_release_attested").count() == 1
    assert client.get("/pilot/workshops/prince/operator").status_code == 404
    assert _staff_post(client, path, payload).status_code == 409
    monkeypatch.setenv("PRINCE_LIVE_PRIVACY_NOTICE_VERSION", "prince-notice-v1")
    app.config["PRINCE_LIVE_WORKSHOP_APPROVED"] = True
    assert client.get("/pilot/workshops/prince/operator").status_code == 200
    assert client.get("/pilot/workshops/prince/finance").status_code == 404


def test_operator_cannot_attest_release(live, app, client):
    app.config["PRINCE_LIVE_STAFF_ADMIN_APPROVED"] = True
    member = db.session.get(PrinceMembership, live)
    member.role = "operator"
    db.session.commit()
    assert _sign_in(client).status_code == 303
    assert client.get("/prince-staff/ready").status_code == 200
    assert client.get("/prince-staff/release").status_code == 404
    assert _staff_post(client, "/prince-staff/release", {"current_password": PASSWORD}).status_code == 404
    assert PrinceTenant.query.filter_by(slug="prince").one().intake_enabled is False


def test_vehicle_details_require_addendum_and_reject_duplicate_vin(live, app, client, monkeypatch):
    from partnerships.prince_models import PrinceVehicle, PrinceCustomer
    app.config.update(PRINCE_LIVE_WORKSHOP_APPROVED=True, PRINCE_LIVE_STAFF_ADMIN_APPROVED=True)
    monkeypatch.setenv("PRINCE_LIVE_PRIVACY_NOTICE_VERSION", "prince-notice-v1")
    tenant = PrinceTenant.query.filter_by(slug="prince").one()
    tenant.approved_privacy_notice_version = "prince-notice-v1"
    tenant.intake_enabled = True
    db.session.commit()
    assert _sign_in(client).status_code == 303
    root = "/pilot/workshops/prince"
    client.get(root + "/operator")
    with client.session_transaction() as sess:
        csrf = sess["_csrf_token"]
    data = {"full_name": "Synthetic customer", "vehicle_brand": "Mercedes-Benz",
            "vehicle_model": "C300", "privacy_notice_version": "prince-notice-v1",
            "participation_confirmed": True, "vin": "WDDGF8AB1CA000001",
            "colour": "Silver", "engine_number": "M272-TEST", "odometer_km": 0,
            "vehicle_details_confirmed": True}
    def post(payload):
        return client.post(root + "/intake", json=payload, headers={"X-CSRF-Token": csrf})
    assert post(data).status_code == 400
    assert _staff_post(client, "/prince-staff/release/vehicle-details",
                       {"current_password": PASSWORD, "vehicle_details_attested": "yes"}).status_code == 303
    assert post({**data, "vehicle_details_confirmed": False}).status_code == 400
    assert post({**data, "vin": "INVALID"}).status_code == 400
    assert post(data).status_code == 201
    vehicle = PrinceVehicle.query.one()
    assert vehicle.vin == data["vin"] and vehicle.colour == "Silver" and vehicle.odometer_km == 0
    assert post({**data, "vin": data["vin"].lower()}).status_code == 409
    assert PrinceCustomer.query.count() == 1
    assert b"WDDGF8AB1CA000001" in client.get(root + "/operator").data


def test_prince_self_password_change(live, app, client):
    app.config["PRINCE_LIVE_STAFF_ADMIN_APPROVED"] = True
    assert _sign_in(client).status_code == 303
    assert client.get("/prince-staff/accounts").status_code == 200
    new = "DifferentSyntheticPassphrase!"
    response = _staff_post(client, "/prince-staff/accounts/password",
                           {"current_password": PASSWORD, "new_password": new, "confirm_password": new})
    assert response.status_code == 303
    assert _sign_in(client).status_code == 401
    assert _sign_in(client, new).status_code == 303


def test_recovery_code_is_one_use_and_principal_issued(live, app, client):
    import re
    from security.session_registry import UserSession
    app.config["PRINCE_LIVE_STAFF_ADMIN_APPROVED"] = True
    tenant = PrinceTenant.query.filter_by(slug="prince").one()
    user = User(name="Synthetic second staff", email="second@staff.test",
                phone_number="synthetic-second", role="user", is_active=True,
                email_verified_at=datetime.utcnow())
    user.set_password(PASSWORD)
    db.session.add(user)
    db.session.flush()
    member = PrinceMembership(tenant_id=tenant.id, user_id=user.id,
                              role="operator", active=True)
    db.session.add(member)
    db.session.commit()
    assert _sign_in(client).status_code == 303
    assert client.get("/prince-staff/accounts").status_code == 200
    path = f"/prince-staff/accounts/{member.id}/recovery"
    response = _staff_post(client, path, {"current_password": PASSWORD, "identity_attested": "yes"})
    assert response.status_code == 200
    code = re.search(rb"<code>([A-Za-z0-9_-]+)</code>", response.data).group(1).decode()
    assert member.reset_code_hash and member.reset_code_hash != code
    assert _staff_post(client, "/prince-staff/sign-out", {}).status_code == 303
    path = "/prince-staff/reset-password"
    assert client.get(path).status_code == 200
    new = "RecoveredSyntheticPassphrase!"
    payload = {"email": user.email, "recovery_code": code,
               "new_password": new, "confirm_password": new}
    assert _staff_post(client, path, {**payload, "recovery_code": "invalid"}).status_code == 400
    assert _staff_post(client, path, payload).status_code == 200
    assert user.check_password(new) and member.reset_code_hash is None
    assert UserSession.query.filter_by(user_id=user.id, revoked_at=None).count() == 0
    client.get(path)
    assert _staff_post(client, path, payload).status_code == 400


def test_returning_vehicle_reuses_records_and_preserves_history(live, app, client, monkeypatch):
    from partnerships.prince_models import PrinceCustomer, PrinceJob, PrinceVehicle, PrinceAudit
    app.config.update(PRINCE_LIVE_WORKSHOP_APPROVED=True, PRINCE_LIVE_STAFF_ADMIN_APPROVED=True)
    monkeypatch.setenv("PRINCE_LIVE_PRIVACY_NOTICE_VERSION", "prince-notice-v1")
    tenant = PrinceTenant.query.filter_by(slug="prince").one()
    tenant.approved_privacy_notice_version = "prince-notice-v1"
    tenant.vehicle_details_notice_version = "prince-vehicle-details-v1"
    tenant.intake_enabled = True
    db.session.commit()
    root = "/pilot/workshops/prince"
    assert _sign_in(client).status_code == 303
    assert client.get(root + "/operator").status_code == 200
    with client.session_transaction() as sess:
        csrf = sess["_csrf_token"]
    def post(path, data):
        return client.post(root + path, json=data, headers={"X-CSRF-Token": csrf})
    intake = {"full_name": "Synthetic driver", "vehicle_brand": "Mercedes-Benz",
              "vehicle_model": "C300", "privacy_notice_version": "prince-notice-v1",
              "participation_confirmed": True, "vehicle_details_confirmed": True,
              "vin": "WDDGF8AB1CA000001", "registration_number": "ABC-123-XY",
              "odometer_km": 50000, "reported_concern": "Initial service"}
    assert post("/intake", intake).status_code == 201
    old_job = PrinceJob.query.one()
    vehicle = PrinceVehicle.query.one()
    query = {"identifier_type": "plate", "identifier": "abc 123 xy"}
    lookup = post("/returning-vehicle/lookup", query)
    assert lookup.status_code == 200 and lookup.json["active_job_exists"]
    assert lookup.json["history"][0]["odometer_km"] == 50000
    payload = {**query, "vehicle_id": vehicle.id, "reported_concern": "New concern",
               "odometer_km": 51000, "privacy_notice_version": "prince-notice-v1",
               "ownership_confirmed": True, "participation_confirmed": True}
    assert post("/returning-vehicle/jobs", payload).status_code == 409
    old_job.status = "closed"
    db.session.commit()
    assert post("/returning-vehicle/jobs", {**payload, "ownership_confirmed": False}).status_code == 400
    assert post("/returning-vehicle/jobs", {**payload, "vehicle_id": vehicle.id + 1}).status_code == 409
    assert post("/returning-vehicle/jobs", payload).status_code == 201
    assert PrinceCustomer.query.count() == 1 and PrinceVehicle.query.count() == 1
    assert PrinceJob.query.count() == 2
    assert old_job.reported_concern == "Initial service" and old_job.visit_odometer_km == 50000
    assert PrinceJob.query.order_by(PrinceJob.id.desc()).first().visit_odometer_km == 51000
    assert PrinceAudit.query.filter_by(action="returning_vehicle_job_created").count() == 1
    assert post("/returning-vehicle/jobs", payload).status_code == 409
    assert post("/intake", {**intake, "vin": "WDDGF8AB1CA000002",
                            "registration_number": "abc 123 xy"}).status_code == 409


def test_returning_vehicle_operator_cannot_lookup_unassigned(live, app, client, monkeypatch):
    from partnerships.prince_models import PrinceCustomer, PrinceJob, PrinceVehicle
    app.config.update(PRINCE_LIVE_WORKSHOP_APPROVED=True, PRINCE_LIVE_STAFF_ADMIN_APPROVED=True)
    monkeypatch.setenv("PRINCE_LIVE_PRIVACY_NOTICE_VERSION", "prince-notice-v1")
    tenant = PrinceTenant.query.filter_by(slug="prince").one()
    tenant.approved_privacy_notice_version = "prince-notice-v1"
    tenant.vehicle_details_notice_version = "prince-vehicle-details-v1"
    tenant.intake_enabled = True
    member = db.session.get(PrinceMembership, live)
    member.role = "operator"
    other = User(name="Synthetic other staff", email="other@staff.test",
                 phone_number="synthetic-other", role="user", is_active=True,
                 email_verified_at=datetime.utcnow())
    other.set_password(PASSWORD)
    db.session.add(other)
    db.session.flush()
    db.session.add(PrinceMembership(tenant_id=tenant.id, user_id=other.id, role="principal", active=True))
    customer = PrinceCustomer(tenant_id=tenant.id, full_name="Synthetic other customer",
                              intake_by_user_id=other.id, privacy_notice_version="prince-notice-v1",
                              participation_confirmed=True)
    db.session.add(customer)
    db.session.flush()
    vehicle = PrinceVehicle(tenant_id=tenant.id, customer_id=customer.id, brand="Toyota",
                            model="Camry", vin="WDDGF8AB1CA000001",
                            details_notice_version="prince-vehicle-details-v1")
    db.session.add(vehicle)
    db.session.flush()
    db.session.add(PrinceJob(tenant_id=tenant.id, customer_id=customer.id, vehicle_id=vehicle.id,
                             assigned_user_id=other.id, status="closed"))
    db.session.commit()
    assert _sign_in(client).status_code == 303
    root = "/pilot/workshops/prince"
    assert client.get(root + "/operator").status_code == 200
    with client.session_transaction() as sess:
        csrf = sess["_csrf_token"]
    for query in ({"identifier_type": "vin", "identifier": vehicle.vin},
                  {"identifier_type": "record", "identifier": str(vehicle.id)}):
        response = client.post(root + "/returning-vehicle/lookup", json=query,
                               headers={"X-CSRF-Token": csrf})
        assert response.status_code == 404
        assert b"Synthetic other customer" not in response.data


def test_customer_estimate_copy_preserves_approved_total_and_audit(live, app, client, monkeypatch):
    from partnerships.prince_models import PrinceAudit, PrinceEstimate, PrinceCustomerAuthorization
    app.config.update(PRINCE_LIVE_WORKSHOP_APPROVED=True, PRINCE_LIVE_STAFF_ADMIN_APPROVED=True,
                      PRINCE_LIVE_AUTHORIZATION_APPROVED=True, PRINCE_LIVE_FINANCE_APPROVED=True)
    monkeypatch.setenv("PRINCE_LIVE_PRIVACY_NOTICE_VERSION", "prince-notice-v1")
    tenant = PrinceTenant.query.filter_by(slug="prince").one()
    tenant.approved_privacy_notice_version = "prince-notice-v1"
    tenant.intake_enabled = True
    db.session.commit()
    assert _sign_in(client).status_code == 303
    root = "/pilot/workshops/prince"
    client.get(root + "/operator")
    with client.session_transaction() as sess:
        csrf = sess["_csrf_token"]
    def post(path, data):
        return client.post(path, json=data, headers={"X-CSRF-Token": csrf})
    created = post(root + "/intake", {"full_name": "Synthetic customer", "vehicle_brand": "Toyota",
                                      "vehicle_model": "Camry", "privacy_notice_version": "prince-notice-v1",
                                      "participation_confirmed": True})
    assert created.status_code == 201
    job = root + "/jobs/" + str(created.json["job_id"])
    assert post(job + "/estimates", {"expected_version": 0, "discount_kobo": 10000,
                "items": [{"category": "labour", "description": "Inspection service",
                           "quantity": 1, "unit_kobo": 110000}]}).status_code == 201
    path = job + "/estimates/1/customer-copy"
    assert _staff_post(client, path, {"issue_attested": "yes"}).status_code == 404
    assert post(job + "/estimates/1/approve", {"approval_note": "Private approval note for test scope."}).status_code == 200
    assert client.get(path).status_code == 405 or client.get(path).status_code == 404
    assert client.post(path, data={"issue_attested": "yes"}).status_code == 400
    assert _staff_post(client, path, {}).status_code == 400
    internal = client.get(job + "/estimates/1/print")
    assert b"NOT FOR CUSTOMER ISSUE" in internal.data
    copy = _staff_post(client, path, {"issue_attested": "yes"})
    assert copy.status_code == 200
    assert b"NOT FOR CUSTOMER ISSUE" not in copy.data
    assert b"Private approval note" not in copy.data and b"Synthetic staff" not in copy.data
    assert b"princeautomobileclinic@gmail.com" in copy.data
    assert "₦1,000.00".encode() in copy.data
    assert PrinceEstimate.query.one().total_kobo == 100000
    assert PrinceCustomerAuthorization.query.count() == 0
    assert _staff_post(client, path, {"issue_attested": "yes"}).status_code == 200
    assert PrinceAudit.query.filter_by(action="customer_estimate_issued").count() == 1
    assert PrinceAudit.query.filter_by(action="customer_estimate_copy_generated").count() == 1
    workspace = client.get(job + "/estimate")
    assert b'class="customer-estimate-form" method="post"' in workspace.data
    assert b"Approved estimate preserved." in workspace.data
    assert b"This estimate workspace is locked for changes." not in workspace.data
    assert b"Prepared by Synthetic staff" in workspace.data
    assert b"Customer Estimate Issued" in workspace.data
    audit = client.get("/prince-staff/audit?kind=estimate")
    assert audit.status_code == 200 and b"Customer Estimate Issued" in audit.data
    member = db.session.get(PrinceMembership, live)
    member.role = "operator"
    db.session.commit()
    assert client.get("/prince-staff/audit").status_code == 404
    assert _staff_post(client, path, {"issue_attested": "yes"}).status_code == 404


def test_approved_estimate_category_correction_preserves_original(live, app, client, monkeypatch):
    from partnerships.prince_models import PrinceAudit, PrinceEstimate
    app.config.update(PRINCE_LIVE_WORKSHOP_APPROVED=True, PRINCE_LIVE_STAFF_ADMIN_APPROVED=True,
                      PRINCE_LIVE_AUTHORIZATION_APPROVED=True, PRINCE_LIVE_FINANCE_APPROVED=True)
    monkeypatch.setenv("PRINCE_LIVE_PRIVACY_NOTICE_VERSION", "prince-notice-v1")
    tenant = PrinceTenant.query.filter_by(slug="prince").one()
    tenant.approved_privacy_notice_version = "prince-notice-v1"
    tenant.intake_enabled = True
    db.session.commit()
    assert _sign_in(client).status_code == 303
    root = "/pilot/workshops/prince"
    client.get(root + "/operator")
    with client.session_transaction() as sess:
        csrf = sess["_csrf_token"]
    def post(path, data):
        return client.post(path, json=data, headers={"X-CSRF-Token": csrf})
    created = post(root + "/intake", {"full_name": "Synthetic customer", "vehicle_brand": "Toyota",
                                      "vehicle_model": "Camry", "privacy_notice_version": "prince-notice-v1",
                                      "participation_confirmed": True})
    assert created.status_code == 201
    job = root + "/jobs/" + str(created.json["job_id"])
    assert b"Choose Parts, Labour or Other" in client.get(job + "/estimate").data
    assert post(job + "/estimates", {"expected_version": 0, "discount_kobo": 0,
                "items": [{"category": "parts", "description": "AC workmanship",
                           "quantity": 1, "unit_kobo": 1000000},
                          {"category": "parts", "description": "Technician for electrical system",
                           "quantity": 1, "unit_kobo": 3500000}]}).status_code == 201
    assert post(job + "/estimates/1/approve", {"approval_note": "Reviewed original test estimate."}).status_code == 200
    path = job + "/estimates/1/correct-categories"
    assert b"Correct item categories" in client.get(job + "/estimate").data
    assert post(path, {"categories": ["labour", "labour"], "correction_attested": False}).status_code == 400
    assert post(path, {"categories": ["parts", "parts"], "correction_attested": True}).status_code == 400
    result = post(path, {"categories": ["labour", "labour"], "correction_attested": True})
    assert result.status_code == 201
    assert result.json["estimate"]["version"] == 2
    versions = PrinceEstimate.query.order_by(PrinceEstimate.version).all()
    assert versions[0].approved_at and versions[1].approved_at is None
    assert versions[0].total_kobo == versions[1].total_kobo == 4500000
    assert [item["category"] for item in versions[0].items] == ["parts", "parts"]
    assert [item["category"] for item in versions[1].items] == ["labour", "labour"]
    assert PrinceAudit.query.filter_by(action="estimate_category_correction_created").count() == 1
    assert client.get(job + "/estimates/1/print").status_code == 404
    assert post(path, {"categories": ["labour", "labour"], "correction_attested": True}).status_code == 409
    assert post(job + "/estimates/2/approve", {"approval_note": "Verified corrected labour classification."}).status_code == 200
    assert _staff_post(client, job + "/estimates/2/customer-copy", {"issue_attested": "yes"}).status_code == 200
    assert post(job + "/estimates/2/correct-categories",
                {"categories": ["parts", "parts"], "correction_attested": True}).status_code == 409


def test_live_principal_customer_name_correction(live, app, client, monkeypatch):
    from partnerships.prince_models import PrinceAudit, PrinceCustomer, PrinceJob
    app.config["PRINCE_LIVE_WORKSHOP_APPROVED"] = True
    monkeypatch.setenv("PRINCE_LIVE_PRIVACY_NOTICE_VERSION", "prince-notice-v1")
    tenant = PrinceTenant.query.filter_by(slug="prince").one()
    tenant.approved_privacy_notice_version = "prince-notice-v1"
    tenant.intake_enabled = True
    db.session.commit()
    root = "/pilot/workshops/prince"
    assert client.get(root + "/customers").status_code == 404
    assert _sign_in(client).status_code == 303
    assert client.get(root + "/operator").status_code == 200
    with client.session_transaction() as sess:
        csrf = sess["_csrf_token"]
    response = client.post(root + "/intake", json={
        "full_name": "Synthetic misspelling", "vehicle_brand": "Toyota",
        "vehicle_model": "Camry", "privacy_notice_version": "prince-notice-v1",
        "participation_confirmed": True}, headers={"X-CSRF-Token": csrf})
    assert response.status_code == 201
    customer_id, job_id = response.json["customer_id"], response.json["job_id"]
    path = root + f"/customers/{customer_id}/edit"
    assert b"Edit customer details" in client.get(root + "/manage").data
    assert b"Edit customer details" in client.get(root + "/operator").data
    assert b"Synthetic misspelling" in client.get(root + "/customers").data
    assert b"Synthetic misspelling" in client.get(path).data
    payload = {"expected_name": "Synthetic misspelling",
               "full_name": "Synthetic corrected name", "same_customer": "yes"}
    assert client.post(path, data=payload).status_code == 400
    assert _staff_post(client, path, {**payload, "same_customer": ""}).status_code == 400
    assert _staff_post(client, path, {**payload, "full_name": "name@example.test"}).status_code == 400
    assert _staff_post(client, path, {**payload, "phone_number": "x"}).status_code == 400
    assert _staff_post(client, path, {**payload, "expected_name": "Stale"}).status_code == 409
    assert _staff_post(client, path, payload).status_code == 303
    assert db.session.get(PrinceCustomer, customer_id).full_name == "Synthetic corrected name"
    assert db.session.get(PrinceJob, job_id).customer_id == customer_id
    assert client.get(root + f"/jobs/{job_id}").json["full_name"] == "Synthetic corrected name"
    event = PrinceAudit.query.filter_by(action="customer_name_corrected", target_id=customer_id).one()
    assert event.actor_user_id == db.session.get(PrinceMembership, live).user_id
    assert _staff_post(client, path, payload).status_code == 409
    assert client.get(root + f"/customers/{customer_id}/private").status_code == 404
    other_tenant = PrinceTenant(slug="other", display_name="Other workshop", active=True, intake_enabled=True)
    db.session.add(other_tenant)
    db.session.flush()
    other_customer = PrinceCustomer(tenant_id=other_tenant.id, full_name="Synthetic other",
        intake_by_user_id=event.actor_user_id, privacy_notice_version="prince-notice-v1",
        participation_confirmed=True)
    db.session.add(other_customer)
    db.session.commit()
    assert client.get(root + f"/customers/{other_customer.id}/edit").status_code == 404
    assert _staff_post(client, root + f"/customers/{other_customer.id}/edit", payload).status_code == 404
    member = db.session.get(PrinceMembership, live)
    member.role = "operator"
    db.session.commit()
    assert b"Edit customer details" not in client.get(root + "/operator").data
    assert client.get(root + "/customers").status_code == 404
    assert client.get(path).status_code == 404
    assert _staff_post(client, path, payload).status_code == 404


def test_live_principal_extended_customer_profile(live, app, client, monkeypatch):
    import re
    from partnerships.prince_models import PrinceAudit, PrinceCustomer, PrinceJob, PrinceVehicle
    from security.field_encryption import decrypt_profile_value
    app.config.update(PRINCE_LIVE_WORKSHOP_APPROVED=True, PRINCE_LIVE_STAFF_ADMIN_APPROVED=True)
    monkeypatch.setenv("PRINCE_LIVE_PRIVACY_NOTICE_VERSION", "prince-notice-v1")
    tenant = PrinceTenant.query.filter_by(slug="prince").one()
    tenant.approved_privacy_notice_version = "prince-notice-v1"
    tenant.intake_enabled = True
    db.session.commit()
    root = "/pilot/workshops/prince"
    assert _sign_in(client).status_code == 303
    assert client.get(root + "/operator").status_code == 200
    with client.session_transaction() as sess:
        csrf = sess["_csrf_token"]
    data = {"full_name": "Synthetic vehicle customer", "vehicle_brand": "Toyota",
            "vehicle_model": "Camry", "privacy_notice_version": "prince-notice-v1",
            "participation_confirmed": True}
    result = client.post(root + "/intake", json=data, headers={"X-CSRF-Token": csrf})
    assert result.status_code == 201
    customer_id, job_id = result.json["customer_id"], result.json["job_id"]
    other = client.post(root + "/intake", json={**data, "full_name":"Synthetic other customer"},
                        headers={"X-CSRF-Token": csrf})
    assert other.status_code == 201
    vehicle = PrinceVehicle.query.filter_by(customer_id=customer_id).one()
    vehicle_id = vehicle.id
    other_vehicle = PrinceVehicle.query.filter_by(customer_id=other.json["customer_id"]).one()
    other_vehicle_id = other_vehicle.id
    page = root + f"/customers/{customer_id}/edit"
    contact_path = root + f"/customers/{customer_id}/contacts"
    vehicle_path = root + f"/customers/{customer_id}/vehicles/{vehicle_id}/edit"
    assert b"Contact details are locked" in client.get(page).data
    assert _staff_post(client, contact_path, {}).status_code == 404
    assert _staff_post(client, "/prince-staff/release/contact-details",
                       {"contact_details_attested":"yes", "current_password":"wrong"}).status_code == 403
    assert _staff_post(client, "/prince-staff/release/contact-details",
                       {"contact_details_attested":"yes", "current_password":PASSWORD}).status_code == 303
    assert _staff_post(client, "/prince-staff/release/vehicle-details",
                       {"vehicle_details_attested":"yes", "current_password":PASSWORD}).status_code == 303
    html = client.get(page).data
    assert b"Delivery address" in html and b"VIN / chassis number" in html
    contact_token, vehicle_token = re.findall(rb'name="expected_token" value="([a-f0-9]+)"', html)
    contacts = dict(expected_token=contact_token.decode(), contact_confirmed="yes",
        phone_number="08000000000", alternate_phone="+2348000000001", email="synthetic@example.test",
        home_address="Synthetic home", delivery_address="Synthetic delivery")
    assert _staff_post(client, contact_path, {**contacts, "contact_confirmed":""}).status_code == 400
    assert _staff_post(client, contact_path, {**contacts, "phone_number":"invalid"}).status_code == 400
    assert _staff_post(client, contact_path, contacts).status_code == 303
    stored = db.session.get(PrinceCustomer, customer_id)
    assert stored.phone_ciphertext != contacts["phone_number"]
    assert decrypt_profile_value(stored.phone_ciphertext) == contacts["phone_number"]
    assert decrypt_profile_value(stored.alternate_phone_ciphertext) == contacts["alternate_phone"]
    assert decrypt_profile_value(stored.delivery_address_ciphertext) == contacts["delivery_address"]
    assert stored.contact_notice_version == "prince-contact-details-v1"
    assert _staff_post(client, contact_path, contacts).status_code == 409
    assert b"Synthetic delivery" in client.get(page).data
    assert b"Synthetic delivery" not in client.get(root + "/operator").data
    assert client.get(root + f"/customers/{customer_id}/private").status_code == 404
    vehicle_data = dict(expected_token=vehicle_token.decode(), same_vehicle="yes",
        brand="Mercedes-Benz", model="C300", year="2013", vin="WDDGF81X1DA123456",
        registration_number="ABC 123 XY", colour="Black", engine_number="123456",
        trim="Sport", engine_type="V6", fuel_type="Petrol", transmission="Automatic",
        body_type="Sedan", odometer_km="123456", vehicle_details_confirmed="yes")
    assert _staff_post(client, vehicle_path, {**vehicle_data, "same_vehicle":""}).status_code == 400
    assert _staff_post(client, vehicle_path, vehicle_data).status_code == 303
    stored_vehicle = db.session.get(PrinceVehicle, vehicle_id)
    assert stored_vehicle.brand == "Mercedes-Benz" and stored_vehicle.odometer_km == 123456
    job = db.session.get(PrinceJob, job_id)
    assert job.vehicle_id == vehicle_id and job.customer_id == customer_id and job.visit_odometer_km is None
    assert _staff_post(client, vehicle_path, vehicle_data).status_code == 409
    other_page = root + f"/customers/{other.json['customer_id']}/edit"
    other_token = re.findall(rb'name="expected_token" value="([a-f0-9]+)"', client.get(other_page).data)[1]
    other_path = root + f"/customers/{other.json['customer_id']}/vehicles/{other_vehicle_id}/edit"
    assert _staff_post(client, other_path, {**vehicle_data, "expected_token":other_token.decode()}).status_code == 409
    assert _staff_post(client, root + f"/customers/{customer_id}/vehicles/{other_vehicle_id}/edit", vehicle_data).status_code == 404
    assert PrinceAudit.query.filter_by(action="private_contact_updated", target_id=customer_id).count() == 1
    assert PrinceAudit.query.filter_by(action="vehicle_details_corrected", target_id=vehicle_id).count() == 1
    member = db.session.get(PrinceMembership, live)
    member.role = "operator"
    db.session.commit()
    assert client.get(page).status_code == 404
    assert _staff_post(client, contact_path, contacts).status_code == 404
    assert _staff_post(client, vehicle_path, vehicle_data).status_code == 404


def test_browser_session_expiry_redirects_only_known_html_pages(live, app, client, monkeypatch):
    app.config["PRINCE_LIVE_WORKSHOP_APPROVED"] = True
    monkeypatch.setenv("PRINCE_LIVE_PRIVACY_NOTICE_VERSION", "prince-notice-v1")
    tenant = PrinceTenant.query.filter_by(slug="prince").one()
    tenant.approved_privacy_notice_version = "prince-notice-v1"
    tenant.intake_enabled = True
    db.session.commit()
    root = "/pilot/workshops/prince"
    html = {"Accept": "text/html,application/xhtml+xml"}
    assert client.get(root + "/customers", headers=html).status_code == 303
    assert client.get(root + "/customers", headers={"Accept": "application/json"}).status_code == 404
    assert client.get(root + "/jobs", headers=html).status_code == 404
    assert client.get("/pilot/workshops/other/customers", headers=html).status_code == 404
    assert client.get("/cars", headers=html).status_code == 404
    assert client.get(root + "/jobs/123/clinical", headers=html).status_code == 404
    result = _sign_in(client)
    assert result.status_code == 303 and result.location.endswith(root + "/customers")
    assert client.get(result.location, headers=html).status_code == 200
    member = db.session.get(PrinceMembership, live)
    member.role = "operator"
    db.session.commit()
    assert client.get(root + "/customers", headers=html).status_code == 404


def test_live_job_intelligence_uses_review_evidence_and_verified_local_dtc(live, app, client, monkeypatch):
    from partnerships.prince_models import PrinceJobEntry, PrinceEntryReview, PrinceJob, PrinceCustomer, PrinceVehicle
    from models import DiagnosticCodeDefinition
    app.config["PRINCE_LIVE_WORKSHOP_APPROVED"] = True
    monkeypatch.setenv("PRINCE_LIVE_PRIVACY_NOTICE_VERSION", "prince-notice-v1")
    tenant = PrinceTenant.query.filter_by(slug="prince").one()
    tenant.approved_privacy_notice_version = "prince-notice-v1"
    tenant.intake_enabled = True
    db.session.commit()
    root = "/pilot/workshops/prince"
    assert _sign_in(client).status_code == 303
    assert client.get(root + "/operator").status_code == 200
    with client.session_transaction() as sess:
        csrf = sess["_csrf_token"]
    response = client.post(root + "/intake", json={"full_name":"Synthetic customer",
        "vehicle_brand":"Toyota", "vehicle_model":"Camry", "privacy_notice_version":"prince-notice-v1",
        "participation_confirmed":True, "reported_concern":"Synthetic concern"},
        headers={"X-CSRF-Token":csrf})
    assert response.status_code == 201
    job_id = response.json["job_id"]
    user_id = db.session.get(PrinceMembership, live).user_id
    rows = [PrinceJobEntry(tenant_id=tenant.id, job_id=job_id, category=category,
             body=body, recorded_by_user_id=user_id) for category, body in
            [("diagnostic_finding","Synthetic P0300 and P0001"),
             ("reported_work","Synthetic workshop activity"),
             ("outstanding_concern","Synthetic follow-up")]]
    db.session.add_all(rows)
    db.session.add(DiagnosticCodeDefinition(code="P0300", manufacturer="GENERIC", is_generic=True,
        description="Synthetic verified reference", source="manual", last_verified_at=datetime.utcnow()))
    db.session.flush()
    db.session.add(PrinceEntryReview(tenant_id=tenant.id, job_id=job_id, entry_id=rows[1].id,
        decision="work_confirmed", basis="direct_inspection", review_note="Synthetic review",
        reviewed_by_user_id=user_id))
    db.session.commit()
    path = root + f"/jobs/{job_id}/intelligence"
    page = client.get(path)
    assert page.status_code == 200
    assert b"Synthetic verified reference" in page.data and b"P0300" in page.data
    assert b"P0001" in page.data and b"No verified local definition" in page.data
    assert b"No overall health score" in page.data and b"Synthetic customer" not in page.data
    assert b"Synthetic workshop activity" not in page.data
    assert b"Aura Intelligence" in client.get(root + "/manage").data
    assert b"Aura Intelligence" in client.get(root + "/operator").data
    assert client.get(root + f"/jobs/{job_id}/clinical").status_code == 404
    member = db.session.get(PrinceMembership, live)
    member.role = "operator"
    db.session.commit()
    assert client.get(path).status_code == 200
    # Missing jobs and the wrong tenant continue returning 404.
    assert client.get(root + "/jobs/999999/intelligence").status_code == 404
    assert client.get(path.replace("/prince/", "/other/")).status_code == 404
    other_user = User(name="Synthetic other operator", email="other-operator@example.test",
                      phone_number="synthetic-other-operator", role="user", is_active=True,
                      email_verified_at=datetime.utcnow())
    other_user.set_password(PASSWORD)
    db.session.add(other_user)
    db.session.flush()
    db.session.add(PrinceMembership(tenant_id=tenant.id, user_id=other_user.id, role="operator", active=True))
    db.session.get(PrinceJob, job_id).assigned_user_id = other_user.id
    db.session.commit()
    assert client.get(path).status_code == 404


def test_live_vehicle_history_scoped_and_evidence_bounded(live, app, client, monkeypatch):
    from datetime import timedelta
    from partnerships.prince_models import PrinceCustomer, PrinceVehicle, PrinceJob, PrinceJobEntry, PrinceEntryReview
    from models import Car, VehicleEvent
    app.config["PRINCE_LIVE_WORKSHOP_APPROVED"] = True
    monkeypatch.setenv("PRINCE_LIVE_PRIVACY_NOTICE_VERSION", "prince-notice-v1")
    tenant = PrinceTenant.query.filter_by(slug="prince").one()
    tenant.approved_privacy_notice_version = "prince-notice-v1"
    tenant.vehicle_details_notice_version = "prince-vehicle-details-v1"
    tenant.intake_enabled = True
    user_id = db.session.get(PrinceMembership, live).user_id
    customer = PrinceCustomer(tenant_id=tenant.id, full_name="Private example name",
        intake_by_user_id=user_id, privacy_notice_version="prince-notice-v1", participation_confirmed=True)
    db.session.add(customer)
    db.session.flush()
    vehicle = PrinceVehicle(tenant_id=tenant.id, customer_id=customer.id, brand="Toyota", model="Camry",
        vin="1HGCM82633A004352", details_notice_version="prince-vehicle-details-v1")
    other = PrinceVehicle(tenant_id=tenant.id, customer_id=customer.id, brand="Toyota", model="Other")
    db.session.add_all([vehicle, other])
    db.session.flush()
    now = datetime.utcnow()
    jobs = [PrinceJob(tenant_id=tenant.id, customer_id=customer.id, vehicle_id=v.id,
        assigned_user_id=user_id, created_at=now + timedelta(days=i), status="draft",
        visit_odometer_km=km, visit_notice_version="prince-vehicle-details-v1")
        for i, (v, km) in enumerate([(vehicle, 100000), (vehicle, 99000), (other, 200000)])]
    db.session.add_all(jobs)
    db.session.flush()
    for j, body in [(jobs[0], "P0300 P0300 P0123"), (jobs[1], "P0300"), (jobs[2], "P0123 P0999")]:
        db.session.add(PrinceJobEntry(tenant_id=tenant.id, job_id=j.id, category="diagnostic_finding",
            body=body, recorded_by_user_id=user_id))
    db.session.add(PrinceJobEntry(tenant_id=tenant.id, job_id=jobs[1].id, category="outstanding_concern",
        body="Private free text", recorded_by_user_id=user_id))
    db.session.commit()
    path = f"/pilot/workshops/prince/vehicles/{vehicle.id}/intelligence"
    assert client.get(path, headers={"Accept":"text/html"}).status_code == 303
    assert _sign_in(client).status_code == 303
    page = client.get(path)
    assert page.status_code == 200
    assert b"P0300" in page.data and b"P0123" not in page.data and b"P0999" not in page.data
    assert b"100,000 km" in page.data and b"99,000 km" in page.data and b"200,000 km" not in page.data
    assert b"later visit has a lower" in page.data
    assert b"Transfer disabled" in page.data and b"Present" in page.data and b"not verified" in page.data
    assert b"Private example name" not in page.data and b"Private free text" not in page.data
    assert vehicle.vin.encode() not in page.data
    assert "no-store" in page.headers["Cache-Control"]
    assert Car.query.count() == VehicleEvent.query.count() == 0
    assert client.get("/pilot/workshops/other/vehicles/%d/intelligence" % vehicle.id).status_code == 404
    assert client.get("/pilot/workshops/prince/vehicles/999999/intelligence").status_code == 404
    tenant.vehicle_details_notice_version = None
    db.session.commit()
    page = client.get(path)
    assert b"100,000 km" not in page.data and b"Missing or incomplete" in page.data
    member = db.session.get(PrinceMembership, live)
    member.role = "operator"
    db.session.commit()
    assert client.get(path).status_code == 404


def test_vin_decode_is_scoped_read_only_without_separate_approval(live, app, client, monkeypatch):
    from intelligence.providers.base import IntelligenceResult
    from intelligence.vin_decoder import VINDecoderService
    from partnerships.prince_models import PrinceCustomer, PrinceVehicle, PrinceJob
    from models import Car, VehicleProfile
    calls = []
    def decode(self, vin):
        calls.append(vin)
        return IntelligenceResult(success=True, source="nhtsa", data={
            "vin":vin, "make":"Mercedes-Benz", "model":"C-Class", "year":"2018",
            "trim":"C300", "engine":"M274", "fuel_type":"Gasoline", "body_style":"Sedan",
            "customer":"Private", "email":"private@example.test"})
    monkeypatch.setattr(VINDecoderService, "preview", decode)
    app.config["PRINCE_LIVE_WORKSHOP_APPROVED"] = True
    monkeypatch.setenv("PRINCE_LIVE_PRIVACY_NOTICE_VERSION", "prince-notice-v1")
    tenant = PrinceTenant.query.filter_by(slug="prince").one()
    tenant.approved_privacy_notice_version = "prince-notice-v1"
    tenant.intake_enabled = True
    tenant.vehicle_details_notice_version = "prince-vehicle-details-v1"
    db.session.commit()
    url = "/pilot/workshops/prince/vin/decode"
    assert _sign_in(client).status_code == 303
    page = client.get("/pilot/workshops/prince/operator").data
    assert b"Aura VIN Decoder" in page and b"data-vin-authorized" not in page
    with client.session_transaction() as sess:
        csrf = sess["_csrf_token"]
    headers = {"X-CSRF-Token":csrf}
    vin = "WDDGF8AB1EA123456"
    assert client.post(url, json={"vin":vin, "lookup_authorized":True}).status_code == 400
    for payload in [{"vin":"INVALID"},
                    {"vin":vin,"lookup_authorized":True,"name":"Private"}]:
        assert client.post(url, json=payload, headers=headers).status_code == 400
    assert calls == []
    response = client.post(url, json={"vin":vin.lower()}, headers=headers)
    assert response.status_code == 200
    assert response.json["fields"] == {"brand":"Mercedes-Benz","model":"C-Class","year":2018,"trim":"C300",
        "engine_type":"M274","fuel_type":"Gasoline","body_type":"Sedan"}
    assert vin.encode() not in response.data and b"Private" not in response.data
    assert calls == [vin]
    assert "no-store" in response.headers["Cache-Control"]
    assert PrinceCustomer.query.count() == PrinceVehicle.query.count() == PrinceJob.query.count() == Car.query.count() == VehicleProfile.query.count() == 0
    assert client.post(url.replace("/prince/", "/other/"), json={"vin":vin,"lookup_authorized":True}, headers=headers).status_code == 404
    member = db.session.get(PrinceMembership, live)
    member.role = "operator"
    db.session.commit()
    assert client.post(url, json={"vin":vin,"lookup_authorized":True}, headers=headers).status_code == 200
    tenant.intake_enabled = False
    db.session.commit()
    assert client.post(url, json={"vin":vin,"lookup_authorized":True}, headers=headers).status_code == 404
    tenant.intake_enabled = True
    tenant.vehicle_details_notice_version = None
    db.session.commit()
    assert client.post(url, json={"vin":vin,"lookup_authorized":True}, headers=headers).status_code == 404


def test_live_clinical_preparation_is_local_bound_and_withdrawable(live, app, client, monkeypatch):
    from partnerships.prince_models import (PrinceCustomer, PrinceVehicle, PrinceJob,
        PrinceJobEntry, PrinceEntryReview, PrinceJobTransition, PrinceLiveClinicalPreparation, PrinceClinicalHandoff)
    from models import Car, VehicleEvent
    app.config["PRINCE_LIVE_WORKSHOP_APPROVED"] = True
    monkeypatch.setenv("PRINCE_LIVE_PRIVACY_NOTICE_VERSION", "prince-notice-v1")
    tenant = PrinceTenant.query.filter_by(slug="prince").one()
    tenant.approved_privacy_notice_version = "prince-notice-v1"
    tenant.vehicle_details_notice_version = "prince-vehicle-details-v1"
    user_id = db.session.get(PrinceMembership, live).user_id
    customer = PrinceCustomer(tenant_id=tenant.id, full_name="Synthetic customer", intake_by_user_id=user_id,
        privacy_notice_version="prince-notice-v1", participation_confirmed=True)
    db.session.add(customer)
    db.session.flush()
    vehicle = PrinceVehicle(tenant_id=tenant.id, customer_id=customer.id, brand="Toyota", model="Camry",
        vin="1HGCM82633A004352", details_notice_version="prince-vehicle-details-v1")
    db.session.add(vehicle); db.session.flush()
    job = PrinceJob(tenant_id=tenant.id, customer_id=customer.id, vehicle_id=vehicle.id, assigned_user_id=user_id, status="closed")
    db.session.add(job); db.session.flush()
    entry = PrinceJobEntry(tenant_id=tenant.id, job_id=job.id, category="reported_work", body="Synthetic work", recorded_by_user_id=user_id)
    db.session.add(entry); db.session.flush()
    db.session.add(PrinceEntryReview(tenant_id=tenant.id, job_id=job.id, entry_id=entry.id,
        decision="work_confirmed", basis="direct_inspection", review_note="Synthetic review", reviewed_by_user_id=user_id))
    db.session.add(PrinceJobTransition(tenant_id=tenant.id, job_id=job.id, previous_status="in_progress",
        new_status="closed", reason="Synthetic closure", closure_disposition="no_follow_up_identified", changed_by_user_id=user_id))
    db.session.commit()
    assert _sign_in(client).status_code == 303
    base = f"/pilot/workshops/prince/jobs/{job.id}"
    page = client.get(base + "/intelligence")
    assert b"Record local preparation" in page.data
    with client.session_transaction() as sess:
        csrf = sess["_csrf_token"]
    import re
    token = re.search(rb'name="expected_token" value="([a-f0-9]{64})"', page.data).group(1).decode()
    payload = {"csrf_token":csrf, "identity_checked":"yes", "consent_confirmed":"yes",
        "notice_version":"prince-central-preparation-v1", "consent_channel":"signed_document",
        "evidence_reference":"AUTH-0042", "expected_token":token}
    url = base + "/clinical-preparation"
    assert client.post(url, data={**payload, "consent_confirmed":"no"}).status_code == 400
    assert client.post(url, data={**payload, "expected_token":"0"*64}).status_code == 409
    assert client.post(url, data=payload).status_code == 303
    assert client.post(url, data=payload).status_code == 409
    assert b"Local preparation recorded" in client.get(base + "/intelligence").data
    record = PrinceLiveClinicalPreparation.query.one()
    assert record.withdrawn_at is None and record.identity_token != vehicle.vin
    assert Car.query.count() == VehicleEvent.query.count() == PrinceClinicalHandoff.query.count() == 0
    vehicle.vin = "1HGCM82633A004353"
    db.session.commit()
    assert b"Preparation stale" in client.get(base + "/intelligence").data
    member = db.session.get(PrinceMembership, live); member.role = "operator"; db.session.commit()
    assert b"Clinical handoff preparation" not in client.get(base + "/intelligence").data
    assert client.post(url + "/withdraw", data={"csrf_token":csrf, "withdraw_confirmed":"yes"}).status_code == 404
    member.role = "principal"; db.session.commit()
    assert client.post(url + "/withdraw", data={"csrf_token":csrf, "withdraw_confirmed":"yes"}).status_code == 303
    assert b"Authorization withdrawn" in client.get(base + "/intelligence").data
    assert client.post(url + "/withdraw", data={"csrf_token":csrf, "withdraw_confirmed":"yes"}).status_code == 409
    assert client.get(base + "/clinical").status_code == 404


def test_vin_preview_imported_fin_and_provider_make_only(live, app, client, monkeypatch):
    from unittest.mock import Mock
    app.config["PRINCE_LIVE_WORKSHOP_APPROVED"] = True
    monkeypatch.setenv("PRINCE_LIVE_PRIVACY_NOTICE_VERSION", "prince-notice-v1")
    tenant = PrinceTenant.query.filter_by(slug="prince").one()
    tenant.approved_privacy_notice_version = "prince-notice-v1"
    tenant.vehicle_details_notice_version = "prince-vehicle-details-v1"
    tenant.intake_enabled = True
    db.session.commit()
    assert _sign_in(client).status_code == 303
    assert client.get("/pilot/workshops/prince/operator").status_code == 200
    with client.session_transaction() as sess:
        csrf = sess["_csrf_token"]
    headers = {"X-CSRF-Token":csrf}
    url = "/pilot/workshops/prince/vin/decode"
    provider = Mock()
    monkeypatch.setattr("intelligence.providers.nhtsa.requests.get", provider)
    result = client.post(url, json={"vin":"WDD2040482A123456"}, headers=headers)
    assert result.status_code == 200 and result.json["quality"] == "catalog"
    assert result.json["fields"]["model"] == "C-Class 204"
    assert "year" not in result.json["fields"] and not provider.called
    result = client.post(url, json={"vin":"WDD2211561A123456"}, headers=headers)
    assert result.status_code == 200 and result.json["fields"] == {
        "brand":"Mercedes-Benz", "model":"S-Class 221", "trim":"S 350",
        "engine_type":"M272.965", "fuel_type":"Petrol", "body_type":"Saloon (long wheelbase)",
        "transmission":"Automatic (7G-Tronic)",
    }
    assert not provider.called
    assert b"WDD2211561A123456" not in result.data
    provider.return_value.json.return_value = {"Results":[{"Make":"TOYOTA","Model":"","ModelYear":"2002","ErrorCode":"6,8"}]}
    result = client.post(url, json={"vin":"JTDBR32E720123456"}, headers=headers)
    assert result.status_code == 200 and result.json["fields"] == {"brand":"TOYOTA"}
    assert result.json["quality"] == "make_only"
    assert provider.call_args.args[0].endswith("JTDBR32E*20?format=json")
    from requests import Timeout
    provider.side_effect = Timeout("private url")
    result = client.post(url, json={"vin":"5UXWX7C50BA003928"}, headers=headers)
    assert result.status_code == 503 and result.json["code"] == "provider_unavailable"
    assert b"private url" not in result.data


def test_intake_session_recovery_and_vehicle_notice_validation(live, app, client, monkeypatch):
    from partnerships.prince_models import PrinceCustomer, PrinceJob, PrinceVehicle
    from security.session_registry import UserSession
    app.config["PRINCE_LIVE_WORKSHOP_APPROVED"] = True
    monkeypatch.setenv("PRINCE_LIVE_PRIVACY_NOTICE_VERSION", "prince-notice-v1")
    tenant = PrinceTenant.query.filter_by(slug="prince").one()
    tenant.approved_privacy_notice_version = "prince-notice-v1"
    tenant.vehicle_details_notice_version = "prince-vehicle-details-v1"
    tenant.intake_enabled = True
    db.session.commit()
    root = "/pilot/workshops/prince"
    session_url = root + "/session"
    assert client.get(session_url).status_code == 401
    assert client.get(session_url).json == {"code": "sign_in_required"}
    assert client.get("/pilot/workshops/other/session").status_code == 404
    assert _sign_in(client).status_code == 303
    page = client.get(root + "/operator")
    assert page.status_code == 200 and b"data-session-url" in page.data and b"data-intake-sign-in" in page.data
    status = client.get(session_url)
    assert status.status_code == 200 and set(status.json) == {"csrf_token"}
    assert "no-store" in status.headers["Cache-Control"]
    token = status.json["csrf_token"]
    payload = {"full_name":"Synthetic new customer", "vehicle_brand":"Mercedes-Benz",
        "vehicle_model":"S-Class 221", "vin":"WDD2211561A123456",
        "privacy_notice_version":"prince-notice-v1", "participation_confirmed":True}
    response = client.post(root + "/intake", json=payload, headers={"X-CSRF-Token":token})
    assert response.status_code == 400 and response.json["code"] == "vehicle_details_confirmation_required"
    assert PrinceCustomer.query.count() == 0
    # Revoke the current server-side session, then reauthenticate like a tab left open.
    UserSession.query.filter_by(revoked_at=None).update({"expires_at": datetime(2000, 1, 1)})
    db.session.commit()
    assert client.get(session_url).status_code == 401
    assert PrinceCustomer.query.count() == 0
    assert _sign_in(client).status_code == 303
    new_token = client.get(session_url).json["csrf_token"]
    assert new_token != token
    payload["vehicle_details_confirmed"] = True
    assert client.post(root + "/intake", json=payload, headers={"X-CSRF-Token":token}).status_code == 400
    response = client.post(root + "/vin/decode", json={"vin":payload["vin"]}, headers={"X-CSRF-Token":new_token})
    assert response.status_code == 200 and response.json["fields"]["model"] == "S-Class 221"
    response = client.post(root + "/intake", json=payload, headers={"X-CSRF-Token":new_token})
    assert response.status_code == 201
    assert PrinceCustomer.query.count() == PrinceVehicle.query.count() == PrinceJob.query.count() == 1
    assert client.post(root + "/intake", json=payload, headers={"X-CSRF-Token":new_token}).status_code == 409
    assert PrinceCustomer.query.count() == 1
    # Revocation or unrelated tenant cannot be bypassed with the refreshed token.
    member = db.session.get(PrinceMembership, live)
    member.active = False
    db.session.commit()
    assert client.get(session_url).status_code == 401
    assert client.post(root + "/intake", json=payload, headers={"X-CSRF-Token":new_token}).status_code == 404


def test_clk240_preview_reference_options_not_saveable_fields(live, app, client, monkeypatch):
    app.config["PRINCE_LIVE_WORKSHOP_APPROVED"] = True
    monkeypatch.setenv("PRINCE_LIVE_PRIVACY_NOTICE_VERSION", "prince-notice-v1")
    tenant = PrinceTenant.query.filter_by(slug="prince").one()
    tenant.approved_privacy_notice_version = "prince-notice-v1"
    tenant.vehicle_details_notice_version = "prince-vehicle-details-v1"
    tenant.intake_enabled = True
    db.session.commit()
    assert _sign_in(client).status_code == 303
    root = "/pilot/workshops/prince"
    token = client.get(root + "/session").json["csrf_token"]
    response = client.post(root + "/vin/decode", json={"vin":"WDB2093611F123456"}, headers={"X-CSRF-Token":token})
    assert response.status_code == 200
    assert response.json["fields"] == {"brand":"Mercedes-Benz", "model":"CLK-Class 209", "trim":"CLK 240",
        "engine_type":"M112.912", "fuel_type":"Petrol", "body_type":"Coupe"}
    assert response.json["reference"] == {"designation":"209.361", "production_period":"2002–2005",
        "transmission_options":["6-speed manual","5-speed automatic"]}
    assert b"WDB2093611F123456" not in response.data
    assert client.post(root + "/vin/decode", json={"vin":"WDB2093611F12345"}, headers={"X-CSRF-Token":token}).status_code == 400
