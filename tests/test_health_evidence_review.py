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
