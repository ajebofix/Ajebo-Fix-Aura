"""Evidence-aware health review regression tests using synthetic records."""
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from services.health_evidence import apply_review_gate, review_freshness, verified_action_outcome

NOW = datetime(2026, 11, 30, 12)


def review(**overrides):
    fields = dict(health_status="healthy", reviewed_by_user_id=1,
                  evidence_context={"token": "reviewed"}, review_due_at=NOW + timedelta(days=1))
    fields.update(overrides)
    return SimpleNamespace(**fields)


@pytest.mark.parametrize("record,token,expected", [
    (None, "reviewed", "attention"),
    (review(reviewed_by_user_id=None), "reviewed", "attention"),
    (review(review_due_at=None), "reviewed", "attention"),
    (review(review_due_at=NOW - timedelta(days=1)), "reviewed", "attention"),
    (review(), "new-record", "attention"),
    (review(), "reviewed", "healthy"),
    (review(health_status="critical"), "reviewed", "critical"),
])
def test_reassurance_requires_matching_current_authorized_review(record, token, expected):
    assert apply_review_gate("healthy", record, token, NOW)[0] == expected


def test_positive_review_cannot_override_critical_or_open_concern():
    assert apply_review_gate("critical", review(), "reviewed", NOW)[0] == "critical"
    assert apply_review_gate("attention", review(), "reviewed", NOW)[0] == "attention"


def test_missing_review_deadline_is_unknown_not_fabricated():
    assert review_freshness(None, NOW) == "unknown"
    assert review_freshness(NOW, NOW) == "review_required"


def test_completed_repair_needs_action_specific_subsequent_outcome():
    action = SimpleNamespace(id=3, treatment_plan_id=9, completed_at=NOW)
    outcome = SimpleNamespace(treatment_action_id=3, treatment_plan_id=9,
        observed_at=NOW + timedelta(hours=1), progression_direction="resolved",
        provenance_kind="professional_observation")
    assert not verified_action_outcome(action, [])
    assert verified_action_outcome(action, [outcome])
    contradiction = SimpleNamespace(**vars(outcome))
    contradiction.progression_direction = "deteriorating"
    assert not verified_action_outcome(action, [outcome, contradiction])
    outcome.observed_at = NOW - timedelta(hours=1)
    assert not verified_action_outcome(action, [outcome])
    outcome.observed_at = NOW + timedelta(hours=1)
    outcome.provenance_kind = "insufficient_evidence"
    assert not verified_action_outcome(action, [outcome])


def test_real_vehicle_without_assessment_remains_under_observation(app):
    from extensions import db
    from models import Car, CarOwnership, User
    from services.vehicle_intelligence import calculate_vehicle_health

    owner = User(name="Synthetic Health Owner", email="health-test@example.com",
                 phone_number="08000009991", role="user", is_active=True)
    owner.set_password("SyntheticPassword123")
    db.session.add(owner)
    db.session.flush()
    car = Car(brand="Mercedes-Benz", model="GLE 450", year=2021,
              vin="AURAHEALTH0000001", current_mileage=28000)
    db.session.add(car)
    db.session.flush()
    ownership = CarOwnership(car_id=car.id, user_id=owner.id, is_active=True,
                             plate_number="HEALTH-QA-1", mileage_at_transfer=28000)
    db.session.add(ownership)
    db.session.commit()
    health = calculate_vehicle_health(car, ownership)
    assert health["health_status"] == "attention"
    assert health["last_assessed_at"] is None
    assert health["status_since"] is None
    assert health["evidence_freshness"] == "unknown"
    assert "No finalized professional assessment is recorded." in health["risk_reasons"]


def test_authenticated_health_review_and_history(app):
    from extensions import db
    from models import Car, CarOwnership, Consultation, User, VehicleAssessment, VehicleHealthSnapshot
    from services.vehicle_intelligence import calculate_vehicle_health

    def user(role, suffix):
        row = User(name=f"Synthetic {role}", email=f"health-review-{suffix}@example.com",
                   phone_number=f"0800000888{suffix}", role=role, is_active=True,
                   email_verified_at=datetime.utcnow())
        row.set_password("SyntheticPassword123")
        db.session.add(row)
        db.session.flush()
        return row

    owner = user("user", 1)
    advisor = user("admin", 2)
    outsider = user("user", 3)
    car = Car(brand="Mercedes-Benz", model="GLE 450", year=2021,
              vin="AURAHEALTH0000002", current_mileage=28000)
    db.session.add(car)
    db.session.flush()
    ownership = CarOwnership(car_id=car.id, user_id=owner.id, is_active=True,
                             plate_number="HEALTH-QA-2", mileage_at_transfer=28000)
    db.session.add(ownership)
    db.session.commit()
    car_id = car.id
    path = f"/admin/cars/{car_id}/health/review"
    history_path = f"/health/cars/{car_id}/health/records"
    advisor_history = f"/health/advisor/cars/{car_id}/health/records"
    due = (datetime.utcnow() + timedelta(days=2)).date().isoformat()
    payload = {"health_status": "healthy", "reason": "Synthetic private review rationale",
               "review_due_at": due}

    def get(browser, url):
        # The app fixture holds a parent app context; isolate request-local
        # Flask-Login caches between independent simulated browsers.
        with app.app_context():
            return browser.get(url)

    def browser_for(account):
        browser = app.test_client()
        get(browser, "/auth/login")
        with browser.session_transaction() as session:
            csrf = session["_csrf_token"]
        with app.app_context():
            response = browser.post("/auth/login", data={"email": account.email,
                "password": "SyntheticPassword123", "csrf_token": csrf})
        assert response.status_code in {302, 303}
        get(browser, "/auth/login")
        with browser.session_transaction() as session:
            assert session.get("_user_id") == str(account.id)
        return browser

    owner_browser = browser_for(owner)
    advisor_browser = browser_for(advisor)
    outsider_browser = browser_for(outsider)

    def submit(browser):
        with browser.session_transaction() as session:
            csrf = session["_csrf_token"]
        with app.app_context():
            return browser.post(path, data={**payload, "csrf_token": csrf})

    assert submit(owner_browser).status_code == 403
    assert submit(outsider_browser).status_code == 403
    assert get(owner_browser, advisor_history).status_code == 403
    assert get(outsider_browser, history_path).status_code == 404
    assert submit(advisor_browser).status_code in {302, 303}
    db.session.expire_all()
    assert VehicleHealthSnapshot.query.count() == 0

    consultation = Consultation(car_id=car_id, ownership_id=ownership.id,
        advisor_id=advisor.id, client_id=owner.id, status="completed", scheduled_for=NOW)
    db.session.add(consultation)
    db.session.flush()
    db.session.add(VehicleAssessment(car_id=car_id, consultation_id=consultation.id,
        advisor_id=advisor.id, finalized_by=advisor.id, status="finalized",
        is_finalized=True, finalized_at=NOW, vin=car.vin, mileage_at_assessment=28000,
        engine_status="healthy", transmission_status="healthy",
        suspension_status="healthy", electrical_status="healthy", cooling_status="healthy"))
    db.session.commit()
    assert calculate_vehicle_health(car, ownership)["health_status"] == "attention"
    assert submit(advisor_browser).status_code in {302, 303}
    db.session.expire_all()
    record = VehicleHealthSnapshot.query.filter_by(triggered_by="advisor_health_review").one()
    assert record.reviewed_by_user_id == advisor.id
    assert record.evidence_context["previous_status"] == "attention"
    assert record.evidence_context["new_status"] == "healthy"
    assert calculate_vehicle_health(car, ownership)["health_status"] == "healthy"
    client_history = get(owner_browser, history_path)
    assert client_history.status_code == 200
    assert "Synthetic private review rationale" not in client_history.get_data(as_text=True)
    assert "evidence_context" not in client_history.get_data(as_text=True)
    professional_history = get(advisor_browser, advisor_history)
    assert professional_history.status_code == 200
    assert professional_history.json["records"][0]["review_reason"] == payload["reason"]
    assert get(owner_browser, f"/cars/{car_id}/health").json["health_status"] == "healthy"
    assert get(outsider_browser, f"/cars/{car_id}/health").status_code == 404
    assert get(owner_browser, f"/cars/{car_id}").status_code == 200
    assert get(advisor_browser, f"/admin/cars/{car_id}").status_code == 200


def test_historical_snapshot_does_not_backdate_current_status():
    from services.health_temporal import latest_documented_status

    snapshot = SimpleNamespace(health_status="attention", created_at=NOW)
    assert latest_documented_status(snapshot, "attention", NOW) == NOW.isoformat()
    assert latest_documented_status(snapshot, "healthy", NOW) is None
    assert latest_documented_status(snapshot, "attention", NOW - timedelta(days=1)) is None
    assert latest_documented_status(None, "attention", NOW) is None


def test_historical_dates_separate_care_from_reviewed_evidence(app):
    from extensions import db
    from models import Car, CarOwnership, Consultation, TreatmentPlan, User, VehicleEvent, VehicleHealthSnapshot
    from services.vehicle_intelligence import calculate_vehicle_health
    from treatment.models import TreatmentAction, TreatmentOutcome

    now = datetime.utcnow()
    old = now - timedelta(days=20)
    earlier = now - timedelta(days=4)
    later = now - timedelta(days=2)
    owner = User(name="Synthetic Date Owner", email="health-dates@example.com",
                 phone_number="08000009992", role="user", is_active=True)
    owner.set_password("SyntheticPassword123")
    advisor = User(name="Synthetic Date Advisor", email="health-dates-advisor@example.com",
                   phone_number="08000009993", role="admin", is_active=True)
    advisor.set_password("SyntheticPassword123")
    db.session.add_all([owner, advisor])
    db.session.flush()
    car = Car(brand="Mercedes-Benz", model="GLK 350", year=2013,
              vin="AURAHEALTH0000003", current_mileage=127000)
    db.session.add(car)
    db.session.flush()
    prior = CarOwnership(car_id=car.id, user_id=owner.id, is_active=False,
                         start_date=old-timedelta(days=10), end_date=old)
    current = CarOwnership(car_id=car.id, user_id=owner.id, is_active=True,
                           start_date=old, plate_number="HEALTH-DATE-3")
    db.session.add_all([prior, current])
    db.session.flush()
    def service(ownership, when, visibility, fingerprint):
        return VehicleEvent(car_id=car.id, ownership_id=ownership.id, event_type="service",
                            title="Synthetic service", event_date=when.date(), visibility=visibility,
                            fingerprint=fingerprint, created_by=advisor.id)
    db.session.add_all([
        service(current, earlier, None, "health-dates-legacy"),
        service(prior, now-timedelta(hours=1), "client", "health-dates-prior"),
        service(current, now-timedelta(hours=1), "advisor", "health-dates-private"),
        VehicleHealthSnapshot(car_id=car.id, ownership_id=current.id, health_score=65,
                              health_status="attention", triggered_by="system", created_at=earlier),
    ])
    db.session.commit()
    health = calculate_vehicle_health(car, current)
    assert health["latest_care_activity_at"] == earlier.date().isoformat()
    assert health["latest_evidence_at"] is None
    assert health["last_assessed_at"] is None
    assert health["status_since"] is None
    assert health["last_documented_status_at"] == earlier.isoformat()
    consultation = Consultation(car_id=car.id, ownership_id=current.id, client_id=owner.id,
                                advisor_id=advisor.id, status="completed", scheduled_for=earlier,
                                completed_at=earlier)
    db.session.add(consultation)
    db.session.flush()
    plan = TreatmentPlan(car_id=car.id, consultation_id=consultation.id, advisor_id=advisor.id,
                         title="Synthetic repair")
    db.session.add(plan)
    db.session.flush()
    action = TreatmentAction(car_id=car.id, treatment_plan_id=plan.id, created_by_user_id=advisor.id,
                             creation_key="health-date-action", title="Synthetic repair", status="completed",
                             completed_at=later, visibility="client")
    db.session.add(action)
    db.session.flush()
    db.session.commit()
    health = calculate_vehicle_health(car, current)
    assert health["latest_care_activity_at"] == later.isoformat()
    assert health["latest_care_activity_source"] == "Treatment completed"
    assert health["latest_evidence_at"] is None
    assert health["health_status"] == "attention"
    assert "Post-repair outcome verification remains outstanding." in health["risk_reasons"]
    observed = now - timedelta(days=1)
    db.session.add(TreatmentOutcome(car_id=car.id, treatment_plan_id=plan.id,
        treatment_action_id=action.id, recorded_by_user_id=advisor.id, recording_key="health-date-outcome",
        progression_direction="resolved", summary="Synthetic outcome", visibility="client",
        provenance_kind="professional_observation", provenance_data={"method": "synthetic"},
        observed_at=observed, created_at=now))
    db.session.commit()
    health = calculate_vehicle_health(car, current)
    assert health["latest_evidence_at"] == observed.isoformat()
    assert health["latest_evidence_recorded_at"] == now.isoformat()
    assert health["latest_professional_care_at"] == now.isoformat()
    assert health["last_assessed_at"] is None
    assert health["health_status"] == "attention"
